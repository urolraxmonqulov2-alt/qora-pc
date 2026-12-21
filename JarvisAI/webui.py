"""Qora Shahzoda: Jarvis uslubidagi oyna (brauzer oynasi, qo'shimcha kutubxona kerak emas).

Kichik mahalliy server (faqat 127.0.0.1) + Edge/Chrome ning "ilova" oynasi.
Himoya: tasodifiy kalit (token), Host va Origin tekshiruvi."""
import json
import os
import queue
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import confirm
import voice

import paths

BASE_DIR = paths.app_dir()
RES_DIR = paths.res_dir()


_SKIP = {".venv", ".venv312", "venv", "build", "dist", "__pycache__", ".git", "data", ".idea"}


def _walk_files(names):
    """Loyiha ichidagi shu nomli fayllar: (o'zgarish vaqti, papka, nom)."""
    found = []
    roots = [BASE_DIR] if BASE_DIR == RES_DIR else [BASE_DIR, RES_DIR]
    for top in roots:
      for root, dirs, files in os.walk(top):
        dirs[:] = [d for d in dirs if d not in _SKIP]
        for n in names:
            if n in files:
                try:
                    found.append((os.path.getmtime(os.path.join(root, n)), root, n))
                except OSError:
                    pass
    return sorted(found, reverse=True)


def _find_ui():
    """Avval aynan assets/ui/index.html, bo'lmasa eng yangisini topadi."""
    for base in (BASE_DIR, RES_DIR):
        fp = os.path.join(base, "assets", "ui", "index.html")
        if os.path.isfile(fp):
            return os.path.dirname(fp), "index.html"
    for _, root, n in _walk_files(("index.html", "index.html.html", "index.html.txt")):
        try:
            with open(os.path.join(root, n), "rb") as f:
                if b"Qora" in f.read(60000):
                    return root, n
        except OSError:
            pass
    return None, None


def _find_asset(name):
    """Rasm va boshqa fayllarni (masalan hero.jpg) eng yangi nusxasi bilan topadi."""
    cand = _walk_files((name,))
    return os.path.join(cand[0][1], name) if cand else None


UI_DIR, UI_FILE = _find_ui()
print("[Oyna] interfeys fayli:", os.path.join(UI_DIR, UI_FILE) if UI_FILE else None)
TOKEN = secrets.token_urlsafe(16)

_clients = []  # har bir SSE ulanish uchun navbat
_clients_lock = threading.Lock()
_ever_connected = threading.Event()
_last_status = []
_last_msgs = []  # yangi ochilgan oyna oxirgi suhbatni ko'rsin


def broadcast(msg: dict) -> None:
    if msg.get("t") == "status":
        _last_status[:] = [msg]
    if msg.get("t") == "msg":
        _last_msgs.append(msg)
        del _last_msgs[:-30]
    with _clients_lock:
        for q in _clients:
            q.put(msg)


# ---------- lab harakati: ovoz ma'lumoti oynaga yuboriladi ----------
def _lip_hook(data):
    broadcast({"t": "lip", **data})


try:
    voice.SPEECH_HOOK = _lip_hook
except Exception:
    pass


# ---------- tasdiq oynasi ----------
_pending = {}


def ask_confirm(question: str) -> bool:
    cid = secrets.token_hex(4)
    ev = threading.Event()
    _pending[cid] = [ev, False]
    broadcast({"t": "confirm", "id": cid, "question": question})
    voice.speak(f"{question} Oynada ha yoki yo'qni bosing.")
    ev.wait(60)
    ok = _pending.pop(cid, [None, False])[1]
    return bool(ok)  # javob bo'lmasa: bajarilmaydi


# ---------- ma'lumotlar ----------
def _stats_loop() -> None:
    try:
        import psutil
    except ImportError:
        return
    psutil.cpu_percent()
    while True:
        try:
            b = psutil.sensors_battery()
            broadcast({
                "t": "stats", "cpu": psutil.cpu_percent(), "ram": psutil.virtual_memory().percent,
                "disk": psutil.disk_usage(os.path.abspath(os.sep)).percent,
                "battery": None if b is None else round(b.percent), "plugged": bool(b and b.power_plugged),
            })
        except Exception:
            pass
        time.sleep(2)


def _model_info(bridge) -> dict:
    import config
    try:
        import cloud
        has_key = bool(cloud._load_key())
    except Exception:
        has_key = False
    return {"t": "info", "cloud": bool(config.CLOUD_ENABLED and has_key),
            "local": config.MODEL, "whisper": "small", "tts": "Sardor"}


def _state(bridge) -> dict:
    return {"t": "state", "speaking": voice.is_speaking(), "listening": bridge.state.get("listening", True),
            "voice": bool(getattr(voice, "VOICE_ENABLED", True)), "mic_ready": bridge.ears_ready}


class Handler(BaseHTTPRequestHandler):
    bridge = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _authorized(self, query=None) -> bool:
        if not self._host_ok():
            return False
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost"):
            return False
        tok = self.headers.get("X-Token") or (query or {}).get("k", [""])[0]
        return secrets.compare_digest(tok, TOKEN)

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if not self._host_ok():
            return self._send(403, b"yoq")
        if u.path in ("/", "/index.html"):
            if not self._authorized(q):
                return self._send(403, b"kalit kerak")
            if not UI_FILE:
                return self._send(500, "index.html topilmadi".encode())
            with open(os.path.join(UI_DIR, UI_FILE), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if u.path == "/api/events":
            if not self._authorized(q):
                return self._send(403, b"kalit kerak")
            return self._events()
        if u.path.startswith("/assets/ui/"):
            name = os.path.basename(u.path)
            fp = _find_asset(name)
            if fp and os.path.isfile(fp):
                ctype = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}.get(name.rsplit(".", 1)[-1].lower(), "application/octet-stream")
                with open(fp, "rb") as f:
                    return self._send(200, f.read(), ctype)
        self._send(404, b"topilmadi")

    def _events(self):
        q = queue.Queue()
        with _clients_lock:
            _clients.append(q)
        _ever_connected.set()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            first = [_model_info(self.bridge), _state(self.bridge)] + _last_status + _last_msgs
            for m in first:
                self.wfile.write(f"data: {json.dumps(m)}\n\n".encode())
            self.wfile.flush()
            while True:
                try:
                    m = q.get(timeout=1)
                    self.wfile.write(f"data: {json.dumps(m)}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (OSError, ValueError):
            pass
        finally:
            with _clients_lock:
                if q in _clients:
                    _clients.remove(q)

    def _upload(self):
        """Oynaga tashlangan fayl: video -> data/montaj_in; rasm -> Photoshop (yoki to=montaj bo'lsa montaj_in)."""
        import re as _re
        u = urlparse(self.path)
        q = parse_qs(u.query)
        name = (q.get("name", ["fayl"])[0] or "fayl")[:80]
        to_montaj = q.get("to", [""])[0] == "montaj"
        n = int(self.headers.get("Content-Length") or 0)
        ext = os.path.splitext(name)[1].lower()
        VEXT = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv")
        IEXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")
        is_video = ext in VEXT
        if ext in (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"):
            return self._upload_music(name, ext)
        limit = 2 * 1024 ** 3 if (is_video or to_montaj) else 25 * 1024 * 1024
        if n <= 0 or n > limit:
            return self._send(413, "fayl hajmi juda katta".encode())
        base = _re.sub(r"[^\w.-]+", "_", os.path.splitext(name)[0]) or "fayl"
        if is_video or to_montaj:
            import tools_montaj
            if not is_video and ext not in IEXT:
                ext = ".jpg"
            files = tools_montaj.media()
            nn = len(files) + 1
            path = os.path.join(tools_montaj.in_dir(), f"{nn:02d}_{base}{ext}")
        else:
            import tools_photo
            if ext not in IEXT:
                ext = ".jpg"
            path = os.path.join(tools_photo.inbox(), f"{base}_{int(time.time())}{ext}")
        left = n
        with open(path, "wb") as f:
            while left > 0:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if is_video or to_montaj:
            import tools_montaj
            cnt = len(tools_montaj.media())
            broadcast({"t": "msg", "role": "user", "text": f"[montaj] {os.path.basename(path)}"})
            broadcast({"t": "msg", "role": "bot", "text": f"Montaj ro'yxatida {cnt} ta fayl. Yana tashlang yoki ayting: "
                       "videolarimni birlashtir / reels yasa / montaj qil: matn... (ro'yxatni tozalash: montajni tozala)."})
        else:
            import tools_photo
            tools_photo.set_last(path)
            try:  # gologramma oynasi ochiq bo'lsa, tashlangan rasm darrov gologrammaga aylanadi
                import tools_holo
                if tools_holo.active():
                    tools_holo.show_image(path)
            except Exception as _e:
                print("[Gologramma]", _e)
            broadcast({"t": "msg", "role": "user", "text": f"[rasm] {os.path.basename(path)}"})
            broadcast({"t": "msg", "role": "bot", "text": "Rasmni qabul qildim. Endi ayting yoki yozing: rasmni yaxshila, "
                       "fonni olib tashla, fonni oq qil, ramka qo'y, rasmga yozuv qo'y: ... "
                       "(bir nechta rasm tashlasangiz: kollaj qil). Gologramma qilish uchun: rasmni gologramma qil."})
        self._send(200, b"{}", "application/json")

    def _upload_music(self, name, ext):
        import re as _re, tools_montaj
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 200 * 1024 * 1024:
            return self._send(413, "musiqa hajmi juda katta".encode())
        d = os.path.join(paths.app_dir(), "data", "musiqa")
        os.makedirs(d, exist_ok=True)
        base = _re.sub(r"[^\w.-]+", "_", os.path.splitext(name)[0]) or "musiqa"
        path = os.path.join(d, base + ext)
        left = n
        with open(path, "wb") as f:
            while left > 0:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                f.write(chunk); left -= len(chunk)
        broadcast({"t": "msg", "role": "user", "text": f"[musiqa] {os.path.basename(path)}"})
        broadcast({"t": "msg", "role": "bot", "text": "Musiqani qabul qildim. Montajda shu musiqaning ritmiga moslab effekt qo'yaman. "
                   "(Qaytarish: musiqani olib tashla.)"})
        self._send(200, b"{}", "application/json")

    def do_POST(self):
        if not self._authorized():
            return self._send(403, b"kalit kerak")
        if self.path.startswith("/api/upload"):
            try:
                return self._upload()
            except Exception as e:
                return self._send(500, str(e)[:200].encode("utf-8", "replace"))
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 100000)
            data = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._send(400, b"xato")
        b = self.bridge
        if self.path == "/api/send":
            b.send_text(str(data.get("text", ""))[:20000])
        elif self.path == "/api/toggle":
            if data.get("what") == "mic":
                b.set_listening(bool(data.get("value")))
            elif data.get("what") == "voice":
                voice.VOICE_ENABLED = bool(data.get("value"))
            broadcast(_state(b))
        elif self.path == "/api/confirm":
            item = _pending.get(str(data.get("id")))
            if item:
                item[1] = bool(data.get("answer"))
                item[0].set()
        else:
            return self._send(404, b"topilmadi")
        self._send(200, b"{}", "application/json")


# ---------- oyna ochish ----------
def _find_browser():
    local = os.environ.get("LOCALAPPDATA", "")
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    cands = [
        os.path.join(pf86, r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(pf, r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(pf, r"Google\Chrome\Application\chrome.exe"),
        os.path.join(pf86, r"Google\Chrome\Application\chrome.exe"),
        os.path.join(local, r"Google\Chrome\Application\chrome.exe"),
    ]
    for c in cands:
        if os.path.isfile(c):
            return c
    return shutil.which("msedge") or shutil.which("chrome") or shutil.which("google-chrome") or shutil.which("chromium")


def open_window(url: str):
    exe = _find_browser()
    if exe:
        profile = os.path.join(tempfile.gettempdir(), "qora_shahzoda_profile")
        try:
            return subprocess.Popen([exe, f"--app={url}", "--window-size=1440,860",
                                     f"--user-data-dir={profile}", "--no-first-run"])
        except OSError:
            pass
    import webbrowser
    webbrowser.open(url)
    return None


def run(brain, core) -> None:
    from gui import Bridge  # CustomTkinter bo'lmasa ham Bridge ishlaydi

    bridge = Bridge(brain, core)
    Handler.bridge = bridge
    confirm.set_handler(ask_confirm)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def pump():  # Bridge navbatidagi hodisalarni oynaga uzatadi
        while True:
            kind, text = bridge.events.get()
            if kind in ("user", "bot"):
                broadcast({"t": "msg", "role": kind, "text": text})
            elif kind == "status":
                broadcast({"t": "status", "text": text})
                broadcast(_state(bridge))
            elif kind == "quit":
                broadcast({"t": "quit"})
                time.sleep(1)
                os._exit(0)

    def ticker():
        last = None
        while True:
            s = _state(bridge)
            if s != last:
                broadcast(s)
                last = s
            time.sleep(0.15)

    for fn in (pump, ticker, _stats_loop):
        threading.Thread(target=fn, daemon=True).start()
    bridge.start()

    url = f"http://127.0.0.1:{port}/?k={TOKEN}"
    if UI_FILE:
        print(f"[Oyna] sahifa: {os.path.join(UI_DIR, UI_FILE)}")
        print(f"[Oyna] rasm:   {_find_asset('hero.jpg') or 'hero.jpg TOPILMADI (loyiha papkasiga qo`ying)'}")
    else:
        print("[Oyna] XATO: index.html topilmadi. Uni shu papkaga qo'ying:")
        print(f"        {os.path.join(BASE_DIR, 'assets', 'ui', 'index.html')}")
        print("[Oyna] Loyiha papkasidagi .html fayllar:")
        for root, dirs, files in os.walk(BASE_DIR):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("build", "dist", "__pycache__")]
            for fn in files:
                if fn.lower().endswith((".html", ".htm", ".txt")) and "requirements" not in fn:
                    print("        ", os.path.join(root, fn))
    print(f"[Oyna] {url}")
    open_window(url)

    # Oyna yopilsa (hamma ulanish uzilsa) dastur ham yopiladi
    empty_since = None
    while True:
        time.sleep(1)
        with _clients_lock:
            n = len(_clients)
        if n == 0 and _ever_connected.is_set():
            empty_since = empty_since or time.time()
            if time.time() - empty_since > 8:
                break
        else:
            empty_since = None
    bridge.stop.set()
    os._exit(0)

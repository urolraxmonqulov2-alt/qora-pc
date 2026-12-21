"""Qora Shahzoda: qo'l bilan boshqariladigan gologramma.

Kompyuter kamerasi ochiladi, qo'lingiz MediaPipe orqali kuzatiladi va ekrandagi 3D buyum
(mashina, samolyot, Yer shari...) qo'lingizga qarab aylanadi, suriladi, kattalashadi.
Hammasi kompyuterning o'zida ishlaydi: kamera tasviri hech qayerga yuborilmaydi.

Alohida oyna: kichik mahalliy server (faqat 127.0.0.1) + Edge/Chrome "ilova" oynasi.
Asosiy oyna (webui) yoki fon (tray) rejimidan mustaqil, shuning uchun hamma rejimda ishlaydi.

Sinab ko'rish:  python tools_holo.py
"""
import hashlib
import json
import mimetypes
import os
import queue
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import paths

# kalit -> (nomi, tanib olinadigan so'z boshlari)
MODELS = {
    "car": ("Mashina", ("mashin", "moshin", "avtomobil", "avto")),
    "plane": ("Samolyot", ("samolyot", "samalyot", "samalet", "aeroplan", "uchoq", "reys")),
    "earth": ("Yer shari", ("globus", "sayyora", "dunyo", "planeta", "earth", "yershar")),
    "atom": ("Atom", ("atom",)),
    "dna": ("DNK", ("dnk", "dna", "dnq", "spiral")),
    "cube": ("Kristall", ("kristal", "kub", "kubik", "kvadrat")),
}
_EXT = {".js": "text/javascript; charset=utf-8", ".html": "text/html; charset=utf-8", ".json": "application/json",
        ".wasm": "application/wasm", ".glb": "model/gltf-binary", ".gltf": "model/gltf+json",
        ".css": "text/css", ".png": "image/png", ".jpg": "image/jpeg"}

print("[Gologramma] modul yuklandi (v4: 3D)")

IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
_images = {}            # id -> rasm fayli yo'li (faqat shu ro'yxatdagi fayllar beriladi)

_lock = threading.Lock()
_server = None          # (ThreadingHTTPServer, port)
_token = secrets.token_urlsafe(16)
_clients = []           # ochiq gologramma oynalari (SSE navbatlari)
_proc = None            # brauzer jarayoni
_last_open = 0.0


# ---------------------------------------------------------------- fayllar
def holo_dir() -> str:
    """assets/holo papkasi (loyiha yonida yoki .exe ichida)."""
    for base in (paths.app_dir(), paths.res_dir()):
        d = os.path.join(base, "assets", "holo")
        if os.path.isfile(os.path.join(d, "holo.html")):
            return d
    return os.path.join(paths.app_dir(), "assets", "holo")


def models_dir() -> str:
    """O'zingizning .glb modellaringiz: assets/holo/models (yoki .exe yonidagi models)."""
    return os.path.join(holo_dir(), "models")


def _user_models() -> list:
    found = {}
    for d in (os.path.join(paths.app_dir(), "assets", "holo", "models"), models_dir()):
        try:
            for fn in sorted(os.listdir(d)):
                if fn.lower().endswith((".glb", ".gltf")):
                    found.setdefault(fn, d)
        except OSError:
            pass
    return [{"file": fn, "name": os.path.splitext(fn)[0].replace("_", " ").replace("-", " ").title(),
             "url": "/models/" + fn} for fn in found], found


def _safe_join(base: str, rel: str):
    full = os.path.normpath(os.path.join(base, rel))
    if os.path.commonpath([os.path.abspath(base), os.path.abspath(full)]) != os.path.abspath(base):
        return None
    return full if os.path.isfile(full) else None


# ---------------------------------------------------------------- server
class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _host_ok(self) -> bool:
        return (self.headers.get("Host") or "").split(":")[0] in ("127.0.0.1", "localhost")

    def _authorized(self, q) -> bool:
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost"):
            return False
        return secrets.compare_digest((q.get("k", [""])[0] or ""), _token)

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", cache="no-store"):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass

    def _file(self, path):
        ext = os.path.splitext(path)[1].lower()
        ctype = _EXT.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"
        try:
            size = os.path.getsize(path)
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "max-age=3600")
            self.end_headers()
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(1 << 20)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except OSError:
            pass

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b"yoq")
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            if not self._authorized(q):
                return self._send(403, b"kalit kerak")
            fp = os.path.join(holo_dir(), "holo.html")
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    html = f.read().replace("__TOKEN__", _token)
            except OSError:
                return self._send(500, "assets/holo/holo.html topilmadi".encode())
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if u.path == "/events":
            if not self._authorized(q):
                return self._send(403, b"kalit kerak")
            return self._events()
        if u.path == "/models.json":
            items, _ = _user_models()
            return self._send(200, json.dumps(items).encode(), "application/json")
        if u.path.startswith("/lib/"):
            fp = _safe_join(os.path.join(holo_dir(), "lib"), unquote(u.path[5:]))
            return self._file(fp) if fp else self._send(404, b"topilmadi")
        if u.path.startswith("/img/"):
            fp = _images.get(os.path.basename(unquote(u.path)))
            return self._file(fp) if fp and os.path.isfile(fp) else self._send(404, b"topilmadi")
        if u.path.startswith("/models/"):
            _, where = _user_models()
            name = os.path.basename(unquote(u.path))
            if name in where:
                return self._file(os.path.join(where[name], name))
        self._send(404, b"topilmadi")

    def do_POST(self):
        if not self._host_ok():
            return self._send(403, b"yoq")
        u = urlparse(self.path)
        if not self._authorized(parse_qs(u.query)):
            return self._send(403, b"kalit kerak")
        if u.path == "/bye":
            _broadcast({"cmd": "bye"})
            return self._send(200, b"{}", "application/json")
        if u.path == "/gen":                      # oynaga tashlangan rasm -> haqiqiy 3D model
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n <= 0 or n > 30 * 1024 * 1024:
                return self._send(413, json.dumps({"ok": False, "text": "Rasm hajmi noto'g'ri (30 MB gacha)."}).encode(),
                                  "application/json")
            data = self.rfile.read(n)
            ext = _sniff_image(data)
            if not ext:
                return self._send(200, json.dumps({"ok": False, "text": "Bu rasm fayliga o'xshamaydi."}).encode(),
                                  "application/json")
            d = os.path.join(tempfile.gettempdir(), "qora_holo_up")
            os.makedirs(d, exist_ok=True)
            fp = os.path.join(d, secrets.token_hex(4) + ext)
            with open(fp, "wb") as f:
                f.write(data)
            name = (parse_qs(u.query).get("name", [""])[0] or "")[:80]
            note, _ = generate_3d(fp, label=name, send_cached=True, temp=True)
            return self._send(200, json.dumps({"ok": bool(note), "text": note.strip()}).encode(), "application/json")
        self._send(404, b"topilmadi")

    def _events(self):
        qq = queue.Queue()
        with _lock:
            _clients.append(qq)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            self.wfile.write(b": hi\n\n")
            self.wfile.flush()
            while True:
                try:
                    m = qq.get(timeout=1)
                    if m.get("cmd") == "bye":
                        break
                    self.wfile.write(f"data: {json.dumps(m)}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (OSError, ValueError):
            pass
        finally:
            with _lock:
                if qq in _clients:
                    _clients.remove(qq)


def _broadcast(msg: dict) -> int:
    with _lock:
        for qq in list(_clients):
            qq.put(msg)
        return len(_clients)


def _ensure_server() -> int:
    global _server
    with _lock:
        if _server:
            return _server[1]
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        _server = (srv, srv.server_address[1])
        return _server[1]


# ---------------------------------------------------------------- oyna
def _find_browser():
    local = os.environ.get("LOCALAPPDATA", "")
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    for c in (
        os.path.join(pf86, r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(pf, r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(pf, r"Google\Chrome\Application\chrome.exe"),
        os.path.join(pf86, r"Google\Chrome\Application\chrome.exe"),
        os.path.join(local, r"Google\Chrome\Application\chrome.exe"),
    ):
        if os.path.isfile(c):
            return c
    return shutil.which("msedge") or shutil.which("chrome") or shutil.which("google-chrome") or shutil.which("chromium")


def monitors() -> list:
    """Ulangan ekranlar ro'yxati (faqat Windows): [{x, y, w, h, primary}]."""
    if os.name != "nt":
        return []
    try:
        import ctypes
        from ctypes import wintypes
        out = []

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        proc_t = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
                                    ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

        def cb(hmon, hdc, rect, lparam):
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(mi)
            ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
            r = mi.rcMonitor
            out.append({"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top,
                        "primary": bool(mi.dwFlags & 1)})
            return 1

        ctypes.windll.user32.EnumDisplayMonitors(None, None, proc_t(cb), 0)
        return out
    except Exception:
        return []


def _projector_monitor():
    """Proyektor = asosiy bo'lmagan birinchi ekran. Topilmasa None."""
    for m in monitors():
        if not m["primary"]:
            return m
    return None


def _open_window(url: str, monitor=None):
    """Alohida profilli "ilova" oynasi. Kamera ruxsati faqat shu mahalliy sahifaga avtomatik beriladi.
    monitor berilsa, oyna o'sha ekranda to'liq ekran ochiladi (proyektor uchun)."""
    exe = _find_browser()
    if exe:
        profile = os.path.join(tempfile.gettempdir(), "qora_holo_profile")
        args = [exe, f"--app={url}", f"--user-data-dir={profile}",
                "--no-first-run", "--no-default-browser-check", "--test-type",     # --test-type: "qo'llab-quvvatlanmaydigan bayroq" ogohlantirishini yashiradi
                "--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required"]
        if monitor:
            args += [f"--window-position={monitor['x']},{monitor['y']}",
                     f"--window-size={monitor['w']},{monitor['h']}", "--start-fullscreen"]
        else:
            args += ["--window-size=1180,780"]
        try:
            return subprocess.Popen(args)
        except OSError:
            pass
    import webbrowser
    webbrowser.open(url)
    return None


def active() -> bool:
    """Gologramma oynasi hozir ochiqmi."""
    with _lock:
        return bool(_clients)


def find_model(text: str):
    """Gapdan buyum kalitini topadi (masalan 'mashinani ko'rsat' -> 'car'), topilmasa None."""
    low = (text or "").lower().replace("\u2019", "'").replace("`", "'")
    words = re.findall(r"[\w']+", low)
    for key, (_, stems) in MODELS.items():
        if any(w.startswith(stem) for w in words for stem in stems):
            return key
    if "yer" in words or "yerni" in words:   # "yer shari", "yerni ko'rsat"
        return "earth"
    _, where = _user_models()
    for fn in where:
        stem = os.path.splitext(fn)[0].lower().replace("_", " ").replace("-", " ")
        if stem and stem in low.replace("_", " ").replace("-", " "):
            return "glb:" + fn
    return None


def _label(key: str) -> str:
    if key in MODELS:
        return MODELS[key][0]
    return key.split(":", 1)[-1]


# ---------------------------------------------------------------- tashqi funksiyalar
def _launch(first_msg=None, projector=False, pyramid=False) -> bool:
    """Oynani ochadi (ochiq bo'lmasa). Ulangach first_msg yuboriladi. False: yaqinda ochilgan, kuting."""
    global _proc, _last_open
    if time.time() - _last_open < 6:   # ikki marta bosilsa ikkita oyna ochilmasin
        if first_msg:
            _after_connect(first_msg)
        return False
    _last_open = time.time()
    port = _ensure_server()
    url = f"http://127.0.0.1:{port}/?k={_token}" + ("&pj=1" if projector else "") + ("&py=1" if pyramid else "")
    _proc = _open_window(url, _projector_monitor() if projector else None)
    if first_msg:
        _after_connect(first_msg)
    return True


def _after_connect(msg: dict):
    def later():
        for _ in range(60):
            if active():
                time.sleep(1.5)  # sahna tayyor bo'lsin
                _broadcast(msg)
                return
            time.sleep(0.5)
    threading.Thread(target=later, daemon=True).start()


def show(model=None, projector=False, pyramid=False) -> str:
    """Gologramma oynasini ochadi. model: ixtiyoriy buyum; projector: ikkinchi ekranda (proyektor) to'liq ekran;
    pyramid: piramida (4 ko'rinish) rejimi."""
    if not os.path.isfile(os.path.join(holo_dir(), "holo.html")):
        return "Gologramma fayllari topilmadi. assets/holo papkasini loyihaga qo'ying."
    key = find_model(model) if model else None
    note = ""
    if projector and not _projector_monitor():
        note = (" Ikkinchi ekran (proyektor) topilmadi: proyektorni ulab, Win va P tugmalarini bosib "
                "'Kengaytirish' ni tanlang. Hozircha shu ekranda ochdim.")
    if active():
        if projector:      # oyna boshqa ekranga o'tishi uchun qayta ochiladi
            close()
            for _ in range(30):
                time.sleep(0.2)
                if not active():
                    break
            global _last_open
            _last_open = 0.0
        else:
            if pyramid:
                _broadcast({"cmd": "pyramid", "on": True})
            if key:
                _broadcast({"cmd": "model", "name": key})
                return f"{_label(key)} gologrammasini ko'rsatyapman."
            return "Piramida rejimini yoqdim." if pyramid else "Gologramma oynasi allaqachon ochiq."
    if not _launch({"cmd": "model", "name": key} if key else None, projector, pyramid):
        return "Gologramma oynasi ochilmoqda."
    what = (" proyektorda" if projector else "") + (" piramida rejimida" if pyramid else "")
    if what:
        return f"Gologramma oynasini{what} ochdim.{note}"
    return ("Gologramma oynasini ochdim. Qo'lingizni kameraga ko'rsating: bosh va ko'rsatkich barmoqni "
            "tegizib aylantiring, musht qilib suring, ikki qo'l bilan kattalashtiring.")


# ---------------------------------------------------------------- rasm -> gologramma
def _desktop_dir() -> str:
    try:
        import tools_pc
        d = tools_pc.known_dirs().get("Desktop")
        if d and os.path.isdir(d):
            return d
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]+", " ", (t or "").lower().replace("\u2019", "'"))).strip()


def find_image(query: str = ""):
    """Rasmni topadi. Nom aytilmasa: oxirgi tashlangan rasm, bo'lmasa ish stolidagi eng yangi rasm.
    Nom aytilsa: ish stolidan, topilmasa kompyuter bo'ylab qidiradi."""
    q = _norm(query)
    desk = _desktop_dir()
    try:
        desk_imgs = sorted((os.path.join(desk, n) for n in os.listdir(desk) if n.lower().endswith(IMG_EXT)),
                           key=os.path.getmtime, reverse=True)
    except OSError:
        desk_imgs = []
    if not q:
        try:
            import tools_photo
            p = tools_photo.last_image()
            if p:
                return p
        except Exception:
            pass
        return desk_imgs[0] if desk_imgs else None
    toks = q.split()
    for p in desk_imgs:
        stem = _norm(os.path.splitext(os.path.basename(p))[0])
        if all(t in stem for t in toks):
            return p
    try:
        import tools_pc
        for p in tools_pc.find_files(query, limit=25):
            if p.lower().endswith(IMG_EXT):
                return p
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- rasm -> haqiqiy 3D model (TripoSR)
_gen_lock = threading.Lock()
_gen_busy = False
_hint_shown = False
_FAKE3D = os.environ.get("QORA_HOLO_FAKE3D") == "1"      # faqat sinov uchun: model o'rniga tayyor shakl


def _sniff_image(b: bytes):
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if b[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return ".webp"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if b[:2] == b"BM":
        return ".bmp"
    return None


def _stem(name: str) -> str:
    s = os.path.splitext(os.path.basename(name or ""))[0].replace(" ", "_")
    s = re.sub(r"[^A-Za-z0-9_-]+", "", s)
    return (s or "buyum")[:16]


def _sha(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:5]


def img3d_ready() -> bool:
    if _FAKE3D:
        return True
    try:
        import tools_img3d
        return tools_img3d.available()
    except Exception:
        return False


def _model3d_msg(fn: str, force=False) -> dict:
    return {"cmd": "model3d", "file": fn, "url": "/models/" + fn, "force": force,
            "name": os.path.splitext(fn)[0].replace("_", " ").replace("-", " ").title()}


def generate_3d(path: str, label=None, send_cached=False, temp=False):
    """Rasmdan haqiqiy 3D modelni FONDA yasaydi, tayyor bo'lgach oynaga yuboradi.
    (xabar, tayyor_fayl) qaytaradi. xabar bo'sh: 3D ishlamaydi. tayyor_fayl: bu rasm uchun model oldin yasalgan."""
    global _gen_busy, _hint_shown
    if not img3d_ready():
        if temp:
            _rm(path)
        if _hint_shown:
            return "", None
        _hint_shown = True
        try:
            import tools_img3d
            why = tools_img3d.local_block_reason() if tools_img3d.ready() else ""
        except Exception:
            why = ""
        if why:
            return (f" To'liq 3D ishlamaydi: {why}. Kuchliroq kompyuterda yoki internet xizmati "
                    "(.env: TRIPO_API_KEY=...) bilan ishlaydi."), None
        return (" Rasmdagi buyumning to'liq 3D modeli kerak bo'lsa, .env fayliga TRIPO_API_KEY=... "
                "(yoki FAL_KEY=...) qatorini qo'shib, Qora Shahzodani qayta ishga tushiring."), None
    try:
        fn = f"{_stem(label or path)}_{_sha(path)}_3d.glb"
    except OSError:
        return "", None
    md = models_dir()
    os.makedirs(md, exist_ok=True)
    out = os.path.join(md, fn)
    if os.path.isfile(out):
        if temp:
            _rm(path)
        if send_cached and active():
            _broadcast(_model3d_msg(fn, force=True))
        return " Bu rasmning 3D modeli oldin yasalgan, uni ochdim.", fn
    with _gen_lock:
        if _gen_busy:
            if temp:
                _rm(path)
            return " Boshqa 3D model yasalyapti, tugashini kuting.", None
        _gen_busy = True
    threading.Thread(target=_gen_worker, args=(path, out, fn, temp), daemon=True).start()
    return " Haqiqiy 3D model yasalmoqda (odatda 1-3 daqiqa), tayyor bo'lgach o'zi almashadi.", None


def _rm(p):
    try:
        os.remove(p)
    except OSError:
        pass


def _gen_worker(path, out, fn, temp):
    global _gen_busy
    st = {"p": 1, "t": "boshlanmoqda", "run": True}
    t0 = time.time()

    def ticker():
        while st["run"]:
            s = int(time.time() - t0)
            _broadcast({"cmd": "status", "text": f"3D model yasalmoqda: {st['t']} ({st['p']}%) {s // 60}:{s % 60:02d}"})
            time.sleep(2)

    threading.Thread(target=ticker, daemon=True).start()

    def prog(p, t):
        st["p"], st["t"] = p, t

    try:
        import tools_img3d
        ok, why = tools_img3d.generate(path, out, prog, fake=_FAKE3D)
        st["run"] = False
        if ok:
            if not _broadcast(_model3d_msg(fn)):
                print(f"[Gologramma] 3D model tayyor (oyna yopiq): {out}")
        else:
            print("[Gologramma] 3D xato:", why)
            _broadcast({"cmd": "status", "text": "3D model yasalmadi: " + why[:140], "ms": 10000})
    except Exception as e:
        st["run"] = False
        print("[Gologramma] 3D xato:", e)
        _broadcast({"cmd": "status", "text": "3D model yasalmadi: " + str(e)[:140], "ms": 10000})
    finally:
        st["run"] = False
        if temp:
            _rm(path)
        with _gen_lock:
            _gen_busy = False


def show_image(path: str) -> str:
    """Rasm faylini gologrammaga aylantiradi (oyna ochiq bo'lmasa, avval ochadi)."""
    if not path or not os.path.isfile(path) or not path.lower().endswith(IMG_EXT):
        return "Rasm topilmadi."
    try:
        if os.path.getsize(path) > 40 * 1024 * 1024:
            return "Rasm juda katta (40 megabaytdan oshmasin)."
    except OSError:
        return "Rasmni o'qib bo'lmadi."
    if not os.path.isfile(os.path.join(holo_dir(), "holo.html")):
        return "Gologramma fayllari topilmadi. assets/holo papkasini loyihaga qo'ying."
    note, cached = generate_3d(path)
    if cached:                  # bu rasmning 3D modeli tayyor: relyef kerak emas
        msg = _model3d_msg(cached, force=True)
    else:                       # darrov relyef ko'rinadi, 3D tayyor bo'lgach almashadi
        iid = secrets.token_hex(4) + os.path.splitext(path)[1].lower()
        _images[iid] = path
        msg = {"cmd": "image", "url": "/img/" + iid, "name": os.path.basename(path)}
    if active():
        _broadcast(msg)
    else:
        _launch(msg)
    return (f"{os.path.basename(path)} rasmini gologrammaga aylantiryapman.{note} "
            "Qo'lingiz bilan boshqarishingiz mumkin.")


def show_image_query(query: str = "") -> str:
    p = find_image(query)
    if not p:
        if (query or "").strip():
            return f"'{query}' nomli rasm topilmadi. Rasm ish stolida bo'lsa, nomini aniq ayting."
        return ("Rasm topilmadi. Rasmni asosiy oynaga yoki gologramma oynasiga tashlang, "
                "yoki ish stolidagi rasm nomini ayting.")
    return show_image(p)


def close() -> str:
    global _proc
    if not active() and not (_proc and _proc.poll() is None):
        return "Gologramma oynasi ochiq emas."
    _broadcast({"cmd": "close"})
    p = _proc

    def killer():
        time.sleep(2.5)
        if p and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass
    threading.Thread(target=killer, daemon=True).start()
    return "Gologramma oynasini yopdim."


def command(cmd: str, value=None) -> str:
    """Ochiq oynaga buyruq: model | next | prev | bigger | smaller | reset | spin_on | spin_off | camera_on | camera_off."""
    cmd = (cmd or "").lower()
    if not active():
        if cmd == "model" and value:
            return show(value)
        return "Gologramma oynasi ochiq emas. 'Gologrammani och' deng."
    if cmd == "model":
        key = find_model(str(value or ""))
        if not key:
            return "Bunday buyum yo'q. Mashina, samolyot, Yer shari, atom, DNK yoki kristall deng."
        _broadcast({"cmd": "model", "name": key})
        return f"{_label(key)}."
    table = {
        "next": ({"cmd": "next"}, "Keyingi buyum."),
        "prev": ({"cmd": "prev"}, "Oldingi buyum."),
        "bigger": ({"cmd": "scale", "mul": 1.35}, "Kattalashtirdim."),
        "smaller": ({"cmd": "scale", "mul": 1 / 1.35}, "Kichiklashtirdim."),
        "reset": ({"cmd": "reset"}, "Asl holatiga qaytardim."),
        "spin_on": ({"cmd": "spin", "on": True}, "Aylantiryapman."),
        "spin_off": ({"cmd": "spin", "on": False}, "Aylanish to'xtadi."),
        "pyramid_on": ({"cmd": "pyramid", "on": True}, "Piramida rejimini yoqdim. Piramidani markazdagi kvadratga qo'ying."),
        "pyramid_off": ({"cmd": "pyramid", "on": False}, "Piramida rejimini o'chirdim."),
        "projector_on": ({"cmd": "projector", "on": True}, "Proyektor rejimi yoqildi: fon sof qora."),
        "projector_off": ({"cmd": "projector", "on": False}, "Proyektor rejimi o'chirildi."),
        "gap_up": ({"cmd": "gap", "d": 0.04}, "Markaz oralig'ini kattalashtirdim."),
        "gap_down": ({"cmd": "gap", "d": -0.04}, "Markaz oralig'ini kichiklashtirdim."),
        "camera_on": ({"cmd": "camera", "on": True}, "Kamera ko'rinishi yoqildi."),
        "camera_off": ({"cmd": "camera", "on": False}, "Kamera ko'rinishi yashirildi."),
    }
    if cmd not in table:
        return "Bu gologramma buyrug'ini bilmayman."
    msg, say = table[cmd]
    _broadcast(msg)
    return say


if __name__ == "__main__":
    import sys
    print(show(sys.argv[1] if len(sys.argv) > 1 else None))
    try:
        while True:
            time.sleep(1)
            if _last_open and not active() and time.time() - _last_open > 20:
                break
    except KeyboardInterrupt:
        pass

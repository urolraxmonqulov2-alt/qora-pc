"""Kompyuterxona serveri (admin kompyuterida ishlaydi).

Mijoz kompyuterlari shu serverga o'zlari ulanadi (har 2 soniyada "men shu yerdaman" deb yozadi va
buyruq bor-yo'qligini so'raydi). Shuning uchun mijoz kompyuterlarda hech qanday port ochish kerak emas.

Veb-panel:  http://<admin-IP>:8765/   (kirishda token so'raladi)
Faqat standart kutubxona ishlatiladi (qo'shimcha o'rnatish yo'q).

Xavfsizlik: hamma so'rov X-Token sarlavhasi bilan tekshiriladi. Token data/club.json da saqlanadi.
Tarmoq: faqat ishonchli (o'zingizning) mahalliy tarmoqda ishlating."""
import hmac
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import paths

PORT = 8765
ONLINE_SECONDS = 12         # shuncha vaqt xabar bermasa, "o'chiq" deb hisoblanadi
CONFIG_FILE = os.path.join(paths.app_dir(), "data", "club.json")
MAX_BODY = 2_500_000        # ekran surati uchun (taxminan 2,5 MB)
ALLOWED_CMDS = {"lock", "unlock", "shutdown", "restart", "message", "session", "add_time",
                "screenshot", "close_window", "kill_process", "clear_session", "close_all"}

_lock = threading.Lock()
pcs = {}                    # id -> {"name","ip","last","status","queue","shot","shot_time"}
_server = None


# ---------------------------------------------------------------- sozlama / token
def load_config() -> dict:
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    changed = False
    if not cfg.get("token"):
        cfg["token"] = secrets.token_urlsafe(18)
        changed = True
    if not cfg.get("port"):
        cfg["port"] = PORT
        changed = True
    if changed:
        os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    return cfg


def local_ip() -> str:
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


# ---------------------------------------------------------------- holat bilan ishlash (admin tomoni)
def _pc(pc_id: str) -> dict:
    return pcs.setdefault(pc_id, {"name": f"PK-{pc_id}", "ip": "", "last": 0.0, "status": {},
                                  "queue": [], "shot": None, "shot_time": 0.0})


def snapshot() -> list:
    """Panel va ovozli buyruqlar uchun hamma kompyuterning holati."""
    now = time.time()
    out = []
    with _lock:
        for pc_id, p in pcs.items():
            st = p["status"]
            online = now - p["last"] < ONLINE_SECONDS
            end = st.get("session_end") or 0
            out.append({
                "id": pc_id, "name": p["name"], "ip": p["ip"], "online": online,
                "locked": bool(st.get("locked")), "title": st.get("title", ""),
                "idle": st.get("idle", 0),
                "left": max(0, int(end - now)) if end else None,
                "shot_time": p["shot_time"],
            })
    out.sort(key=lambda x: (0, int(x["id"])) if x["id"].isdigit() else (1, x["id"]))
    return out


def resolve_targets(targets) -> list:
    """['all'] yoki ['3','5'] -> mavjud kompyuter identifikatorlari (faqat ulangan/ma'lum kompyuterlar)."""
    with _lock:
        known = list(pcs.keys())
    if targets in ("all", ["all"]):
        return known
    return [t for t in (str(x) for x in targets) if t in known]


def send_command(targets, cmd: str, args=None) -> list:
    """Buyruqni kompyuterlar navbatiga qo'yadi. Qaysilarga qo'yilganini qaytaradi."""
    if cmd not in ALLOWED_CMDS:
        raise ValueError("noma'lum buyruq")
    ids = resolve_targets(targets)
    with _lock:
        for pc_id in ids:
            q = pcs[pc_id]["queue"]
            if len(q) < 20:
                q.append({"cmd": cmd, "args": args or {}, "id": secrets.token_hex(4)})
    return ids


def get_shot(pc_id: str):
    with _lock:
        p = pcs.get(pc_id)
        return (p["shot"], p["shot_time"]) if p else (None, 0.0)


def wait_for_shot(pc_id: str, since: float, timeout: float = 8.0):
    """Mijoz ekran suratini yuborguncha kutadi. Surat baytlari yoki None."""
    end = time.time() + timeout
    while time.time() < end:
        shot, t = get_shot(pc_id)
        if shot and t > since:
            return shot
        time.sleep(0.25)
    return None


# ---------------------------------------------------------------- HTTP
def _load_panel() -> str:
    for base in (paths.res_dir(), os.path.dirname(os.path.abspath(__file__)), paths.app_dir()):
        try:
            with open(os.path.join(base, "club_panel.html"), encoding="utf-8") as f:
                return f.read()
        except OSError:
            continue
    return "<h1>club_panel.html topilmadi</h1>"


PANEL_HTML = _load_panel()


class Handler(BaseHTTPRequestHandler):
    server_version = "QoraClub/1.0"

    def log_message(self, *a):  # konsolni to'ldirmaslik uchun
        pass

    # --- yordamchilar
    def _auth(self) -> bool:
        token = self.headers.get("X-Token", "")
        return hmac.compare_digest(token, self.server.token)

    def _send(self, code: int, body: bytes, ctype: str = "application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("juda katta")
        return self.rfile.read(n) if n else b""

    # --- GET
    def do_GET(self):
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            return self._send(200, PANEL_HTML.encode("utf-8"), "text/html; charset=utf-8")
        if not self._auth():
            return self._json(401, {"error": "token"})
        q = parse_qs(url.query)
        if url.path == "/api/pcs":
            return self._json(200, {"pcs": snapshot(), "time": time.time()})
        if url.path == "/api/shot":
            shot, _ = get_shot((q.get("id") or [""])[0])
            if not shot:
                return self._json(404, {"error": "surat yo'q"})
            return self._send(200, shot, "image/jpeg")
        self._json(404, {"error": "topilmadi"})

    # --- POST
    def do_POST(self):
        if not self._auth():
            return self._json(401, {"error": "token"})
        url = urlparse(self.path)
        try:
            raw = self._body()
            if url.path == "/api/shot":                       # mijoz: ekran surati (jpeg)
                pc_id = (parse_qs(url.query).get("id") or [""])[0]
                with _lock:
                    p = _pc(pc_id)
                    p["shot"], p["shot_time"] = raw, time.time()
                return self._json(200, {"ok": True})
            data = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"error": "noto'g'ri so'rov"})

        if url.path == "/api/poll":                           # mijoz: holat + buyruq olish
            pc_id = str(data.get("id", "")).strip()[:20]
            if not pc_id:
                return self._json(400, {"error": "id"})
            with _lock:
                p = _pc(pc_id)
                p["last"] = time.time()
                p["ip"] = self.client_address[0]
                if data.get("name"):
                    p["name"] = str(data["name"])[:30]
                if isinstance(data.get("status"), dict):
                    p["status"] = {k: data["status"][k] for k in ("locked", "title", "idle", "session_end")
                                   if k in data["status"]}
                cmds, p["queue"] = p["queue"], []
            return self._json(200, {"cmds": cmds})

        if url.path == "/api/cmd":                            # admin paneli: buyruq yuborish
            cmd = data.get("cmd")
            if cmd not in ALLOWED_CMDS:
                return self._json(400, {"error": "noma'lum buyruq"})
            ids = send_command(data.get("targets", []), cmd, data.get("args"))
            return self._json(200, {"sent": ids})
        self._json(404, {"error": "topilmadi"})


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def start(host: str = "0.0.0.0"):
    """Serverni fonda ishga tushiradi. (token, port) qaytaradi. Allaqachon ishlayotgan bo'lsa, shuni qaytaradi."""
    global _server
    cfg = load_config()
    if _server is not None:
        return cfg["token"], cfg["port"]
    srv = _Server((host, int(cfg["port"])), Handler)
    srv.token = cfg["token"]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    _server = srv
    return cfg["token"], cfg["port"]


def stop() -> None:
    global _server
    if _server is not None:
        _server.shutdown()
        _server.server_close()
        _server = None

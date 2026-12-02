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
DISCOVERY_PORT = 8766       # mijozlar adminni topishi uchun (UDP)
ONLINE_SECONDS = 12         # shuncha vaqt xabar bermasa, "o'chiq" deb hisoblanadi
CONFIG_FILE = os.path.join(paths.app_dir(), "data", "club.json")
MAX_BODY = 2_500_000        # ekran surati uchun (taxminan 2,5 MB)
ALLOWED_CMDS = {"open_app", "report", "scan", "set_id", "lock", "unlock", "shutdown", "restart", "message", "session", "add_time",
                "screenshot", "close_window", "kill_process", "clear_session", "close_all"}

PAIR_MINUTES = 30            # yangi kompyuterlarni ulash oynasi (admin ruxsat bergandan keyin)
_pair_until = 0.0
_secrets = set()             # ulangan mijozlarning shaxsiy kalitlari (xotirada)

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
        cfg["token"] = secrets.token_urlsafe(18)          # ADMIN tokeni: buyruq yuborish, panel
        changed = True
    if not cfg.get("client_token"):
        cfg["client_token"] = secrets.token_urlsafe(18)   # MIJOZ tokeni: faqat "men shu yerdaman" va javob berish
        changed = True
    if not cfg.get("port"):
        cfg["port"] = PORT
        changed = True
    if changed:
        os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    return cfg


def _save_config(cfg: dict) -> None:
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


def _reload_secrets() -> None:
    global _secrets
    _secrets = {v for v in load_config().get("clients", {}).values() if v}


def pair_open(minutes: int = PAIR_MINUTES) -> str:
    global _pair_until
    _pair_until = time.time() + max(1, int(minutes)) * 60
    return f"Yangi kompyuterlarni ulash {int(minutes)} daqiqaga ochildi."


def pair_close() -> str:
    global _pair_until
    _pair_until = 0.0
    return "Yangi kompyuterlarni ulash yopildi."


def pair_left() -> int:
    return max(0, int(_pair_until - time.time()))


def pair(host: str):
    """Mijoz shaxsiy kalit oladi (faqat ulash oynasi ochiq bo'lsa). Kalit yoki None."""
    host = (host or "").strip()[:40]
    if not host or pair_left() <= 0:
        return None
    with _lock:
        cfg = load_config()
        clients = cfg.setdefault("clients", {})
        if host not in clients:
            clients[host] = secrets.token_urlsafe(24)
            _save_config(cfg)
        secret = clients[host]
    _reload_secrets()
    return secret


def forget(pc_id: str) -> str:
    """Kompyuterni tizimdan chiqaradi: kaliti bekor bo'ladi, qayta ulanish uchun yana ruxsat kerak."""
    pc_id = str(pc_id)
    with _lock:
        cfg = load_config()
        host = next((h for h, v in cfg.get("hosts", {}).items() if str(v) == pc_id), None)
        if not host or host not in cfg.get("clients", {}):
            return f"{pc_id}-kompyuter ulangan ro'yxatda yo'q."
        del cfg["clients"][host]
        _save_config(cfg)
        pcs.pop(pc_id, None)
    _reload_secrets()
    return f"{pc_id}-kompyuter ro'yxatdan chiqarildi."


def set_start_locked(on: bool) -> None:
    with _lock:
        cfg = load_config()
        cfg["start_locked"] = bool(on)
        _save_config(cfg)


def assign_id(host: str) -> str:
    """Kompyuter nomiga (hostname) o'zgarmas raqam beradi: birinchi ulangan = 1, keyingisi = 2 ..."""
    host = (host or "").strip()[:40] or "noma'lum"
    with _lock:
        cfg = load_config()
        hosts = cfg.setdefault("hosts", {})
        if host in hosts:
            return str(hosts[host])
        used = {int(v) for v in hosts.values() if str(v).isdigit()}
        used |= {int(k) for k in pcs if k.isdigit()}
        n = 1
        while n in used:
            n += 1
        hosts[host] = str(n)
        _save_config(cfg)
        return str(n)


def renumber(old: str, new: str) -> str:
    """Kompyuter raqamini almashtiradi (stol raqamiga moslash uchun). Band bo'lsa, xato matni qaytaradi."""
    old, new = str(old), str(new)
    if not new.isdigit():
        return "Yangi raqam faqat son bo'lishi kerak."
    with _lock:
        cfg = load_config()
        hosts = cfg.setdefault("hosts", {})
        if new in hosts.values() or new in pcs:
            return f"{new} raqami band."
        host = next((h for h, v in hosts.items() if str(v) == old), None)
        if host is None:
            return f"{old}-kompyuter topilmadi."
        hosts[host] = new
        _save_config(cfg)
        if old in pcs:  # mijoz buyruqni eski raqam bilan oladi, keyin yangisi bilan ulanadi
            pcs[old]["queue"].append({"cmd": "set_id", "args": {"id": new}, "id": secrets.token_hex(4)})
            pcs[old]["moved_to"] = new
    return f"{old}-kompyuter endi {new} raqami bilan."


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
                                  "queue": [], "shot": None, "shot_time": 0.0,
                                  "report": None, "report_time": 0.0})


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


def get_report(pc_id: str):
    with _lock:
        p = pcs.get(pc_id)
        return (p["report"], p["report_time"]) if p else (None, 0.0)


def wait_for_reports(pc_ids, since: float, timeout: float = 25.0) -> dict:
    """Mijozlar hisobot yuborguncha kutadi. {id: hisobot} (kelganlari)."""
    end = time.time() + timeout
    got = {}
    while time.time() < end and len(got) < len(pc_ids):
        for i in pc_ids:
            rep, t = get_report(i)
            if rep is not None and t > since:
                got[i] = rep
        if len(got) < len(pc_ids):
            time.sleep(0.4)
    return got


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
    def _auth(self, admin: bool = True) -> bool:
        """admin=True: faqat admin tokeni. admin=False: mijoz yoki admin tokeni (mijoz endpointlari)."""
        token = self.headers.get("X-Token", "")
        if hmac.compare_digest(token, self.server.token):
            return True
        if admin or not token:
            return False
        if hmac.compare_digest(token, self.server.client_token):   # qo'lda yozilgan umumiy mijoz tokeni (ixtiyoriy)
            return True
        return any(hmac.compare_digest(token, sct) for sct in list(_secrets))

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
        if url.path == "/api/hello":                          # mijoz adminni shu yo'l bilan tanib oladi (token kerak emas)
            return self._json(200, {"qora": 1, "port": self.server.server_address[1]})
        if not self._auth():
            return self._json(401, {"error": "token"})
        q = parse_qs(url.query)
        if url.path == "/api/pcs":
            return self._json(200, {"pcs": snapshot(), "time": time.time()})
        if url.path == "/api/report":
            rep, t = get_report((q.get("id") or [""])[0])
            return self._json(200 if rep is not None else 404, {"report": rep, "time": t})
        if url.path == "/api/shot":
            shot, _ = get_shot((q.get("id") or [""])[0])
            if not shot:
                return self._json(404, {"error": "surat yo'q"})
            return self._send(200, shot, "image/jpeg")
        self._json(404, {"error": "topilmadi"})

    # --- POST
    def do_POST(self):
        url = urlparse(self.path)
        if url.path == "/api/pair":                           # mijoz: kalit so'raydi (token kerak emas, ruxsat oynasi kerak)
            try:
                host = str(json.loads(self._body().decode("utf-8") or "{}").get("host", ""))
            except (ValueError, UnicodeDecodeError):
                return self._json(400, {"error": "noto'g'ri so'rov"})
            secret = pair(host)
            if not secret:
                return self._json(403, {"error": "pairing_closed"})
            return self._json(200, {"secret": secret})
        client_path = url.path in ("/api/poll", "/api/shot", "/api/report_post")
        if not self._auth(admin=not client_path):
            return self._json(401, {"error": "token"})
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

        if url.path == "/api/report_post":                    # mijoz: xavfsizlik hisoboti
            pc_id = str(data.get("id", "")).strip()[:20]
            rep = data.get("report")
            if pc_id and isinstance(rep, dict):
                with _lock:
                    p = _pc(pc_id)
                    p["report"], p["report_time"] = rep, time.time()
            return self._json(200, {"ok": True})

        if url.path == "/api/poll":                           # mijoz: holat + buyruq olish
            pc_id = str(data.get("id", "")).strip()[:20]
            host = str(data.get("host", "")).strip()[:40]
            if not pc_id:
                if not host:
                    return self._json(400, {"error": "id"})
                pc_id = assign_id(host)          # raqamni admin o'zi beradi
            with _lock:
                p = _pc(pc_id)
                if host and p["name"].startswith("PK-"):
                    p["name"] = host
                p["last"] = time.time()
                p["ip"] = self.client_address[0]
                if data.get("name"):
                    p["name"] = str(data["name"])[:30]
                if isinstance(data.get("status"), dict):
                    p["status"] = {k: data["status"][k] for k in ("locked", "title", "idle", "session_end")
                                   if k in data["status"]}
                cmds, p["queue"] = p["queue"], []
                if p.get("moved_to"):
                    pcs.pop(pc_id, None)
            return self._json(200, {"cmds": cmds, "id": pc_id,
                                    "start_locked": bool(load_config().get("start_locked"))})

        if url.path == "/api/admin":                          # admin paneli: ulash oynasi, chiqarish
            act = data.get("action")
            if act == "pair_open":
                return self._json(200, {"msg": pair_open(int(data.get("minutes") or PAIR_MINUTES))})
            if act == "pair_close":
                return self._json(200, {"msg": pair_close()})
            if act == "forget":
                return self._json(200, {"msg": forget(str(data.get("id", "")))})
            return self._json(400, {"error": "noma'lum amal"})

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


def _udp_responder(port: int, tcp_port: int) -> None:
    """Mijozlar "QORA?" deb keng ko'lamli (broadcast) so'rov yuborsa, javob beradi: serverni topishadi."""
    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", port))
    except OSError:
        sock.close()
        return
    reply = json.dumps({"qora": 1, "port": tcp_port}).encode()
    while True:
        try:
            data, addr = sock.recvfrom(256)
            if data.strip() == b"QORA?":
                sock.sendto(reply, addr)
        except OSError:
            return


def start(host: str = "0.0.0.0"):
    """Serverni fonda ishga tushiradi. (token, port) qaytaradi. Allaqachon ishlayotgan bo'lsa, shuni qaytaradi."""
    global _server
    cfg = load_config()
    if _server is not None:
        return cfg["token"], cfg["port"]
    srv = _Server((host, int(cfg["port"])), Handler)
    srv.token = cfg["token"]
    srv.client_token = cfg["client_token"]
    _reload_secrets()
    if not cfg.get("clients"):          # birinchi marta: hali birorta kompyuter ulanmagan - ulash oynasi o'zi ochiladi
        pair_open(PAIR_MINUTES)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=_udp_responder, args=(DISCOVERY_PORT, int(cfg["port"])), daemon=True).start()
    _server = srv
    return cfg["token"], cfg["port"]


def stop() -> None:
    global _server
    if _server is not None:
        _server.shutdown()
        _server.server_close()
        _server = None

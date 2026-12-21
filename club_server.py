"""Kompyuterxona serveri (admin kompyuterida ishlaydi).

Mijoz kompyuterlari shu serverga o'zlari ulanadi (har 2 soniyada "men shu yerdaman" deb yozadi va
buyruq bor-yo'qligini so'raydi). Shuning uchun mijoz kompyuterlarda hech qanday port ochish kerak emas.

Veb-panel:  http://<admin-IP>:8765/   (kirishda token so'raladi)
Faqat standart kutubxona ishlatiladi (qo'shimcha o'rnatish yo'q).

Xavfsizlik: hamma so'rov X-Token sarlavhasi bilan tekshiriladi. Token data/club.json da saqlanadi.
Tarmoq: faqat ishonchli (o'zingizning) mahalliy tarmoqda ishlating."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import socket
import struct
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import club_web
import paths

PORT = 8765
DISCOVERY_PORT = 8766       # mijozlar adminni topishi uchun (UDP)
ONLINE_SECONDS = 12         # shuncha vaqt xabar bermasa, "o'chiq" deb hisoblanadi
CONFIG_FILE = os.path.join(paths.app_dir(), "data", "club.json")
MAX_BODY = 4_000_000        # ekran surati uchun (taxminan 2,5 MB)
ALLOWED_CMDS = {"open_app", "report", "scan", "set_id", "lock", "unlock", "shutdown", "restart", "message", "session", "add_time",
                "screenshot", "close_window", "kill_process", "clear_session", "close_all"}

PAIR_MINUTES = 30            # yangi kompyuterlarni ulash oynasi (admin ruxsat bergandan keyin)
_pair_until = 0.0
_secrets = set()             # ulangan mijozlarning shaxsiy kalitlari (xotirada)

WALL_SECONDS = 0.5          # devor ochiq bo'lsa, mijozlar shuncha soniyada bir kichik surat yuboradi (o'zgargan bo'lsa)
WALL_THUMB_W = 320          # devor uchun surat kengligi
WALL_FOCUS_W = 1100         # tanlangan (ochilgan) kompyuter uchun kattaroq
WALL_FOCUS_SECONDS = 0.2
WALL_ACTIVE = 15            # panel shuncha soniya so'rov yubormasa, devor "o'chiq" hisoblanadi
LONGPOLL = 8.0              # mijoz so'rovi shuncha vaqt "ushlab turiladi": buyruq kelsa shu zahoti javob beriladi
LONGPOLL_WALL = 2.0         # devor ochiq paytda qisqaroq (oyna sarlavhasi tez yangilansin)
WALL_HOLD = 5.0             # panel so'rovi yangi surat kelguncha shuncha kutadi
_wall_until = 0.0
_focus = {"id": "", "until": 0.0}
_wall_seq = 0               # har bir yangi surat/holat o'zgarishida oshadi

_lock = threading.Lock()
_cv = threading.Condition(_lock)    # buyruq, devor, translyatsiya o'zgarsa kutayotganlar uyg'otiladi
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


# ---------------------------------------------------------------- saytlarni cheklash (siyosat)
DEFAULT_POLICY = {"mode": "off", "block": [], "allow": [], "kill_browsers": True, "kill_vpn": True, "no_extensions": True}


def _web_cfg(cfg=None) -> dict:
    cfg = cfg if cfg is not None else load_config()
    w = cfg.setdefault("web", {})
    if "global" not in w:
        w["global"] = dict(DEFAULT_POLICY)
    w.setdefault("pcs", {})
    return w


def effective_policy(pc_id=None) -> dict:
    """Kompyuter uchun amaldagi siyosat (domenlar ochilgan holda) + versiya belgisi."""
    w = _web_cfg()
    base = w["pcs"].get(str(pc_id)) if pc_id is not None else None
    pol = dict(DEFAULT_POLICY)
    pol.update(base or w["global"])
    out = {"mode": pol["mode"] if pol["mode"] in ("off", "block", "allow") else "off",
           "block": club_web.expand(pol.get("block")), "allow": club_web.expand(pol.get("allow")),
           "kill_browsers": bool(pol.get("kill_browsers", True)), "kill_vpn": bool(pol.get("kill_vpn", True)),
           "no_extensions": bool(pol.get("no_extensions", True))}
    out["ver"] = hashlib.md5(json.dumps(out, sort_keys=True).encode()).hexdigest()[:12]
    return out


def _blocked_hit(pc_id, title: str) -> bool:
    if not title:
        return False
    pol = effective_policy(pc_id)
    if pol["mode"] != "block":
        return False
    low = title.lower()
    for d in pol["block"]:
        label = d.split(".")[0]
        if len(label) >= 4 and label in low:
            return True
    return False


def web_update(targets, action: str, names=None, mode=None) -> str:
    """action: mode | add_block | remove_block | add_allow | remove_allow | clear | reset_pc.
    targets: 'all' yoki kompyuter raqamlari. names: brend, domen yoki to'plam nomlari (ijtimoiy, video, vpn)."""
    names = [str(n) for n in (names or [])]
    doms = club_web.expand(names)
    with _lock:
        cfg = load_config()
        w = _web_cfg(cfg)
        if targets in ("all", ["all"]):
            holders = [w["global"]]
            if action in ("mode", "clear"):
                w["pcs"] = {}                     # umumiy qoida individuallarni bekor qiladi
        else:
            holders = []
            for t in [str(x) for x in targets]:
                if action == "reset_pc":
                    w["pcs"].pop(t, None)
                    continue
                holders.append(w["pcs"].setdefault(t, dict(w["global"])))
        for h in holders:
            h.setdefault("block", []); h.setdefault("allow", [])
            if action == "mode" and mode in ("off", "block", "allow"):
                h["mode"] = mode
            elif action == "add_block":
                h["block"] = list(dict.fromkeys(list(h["block"]) + (doms or names)))
                if h.get("mode", "off") == "off":
                    h["mode"] = "block"
            elif action == "remove_block":
                gone = set(doms) | set(names)
                h["block"] = [d for d in club_web.expand(h["block"]) if d not in gone]
            elif action == "add_allow":
                h["allow"] = list(dict.fromkeys(list(h["allow"]) + (doms or names)))
                h["mode"] = "allow"
            elif action == "remove_allow":
                gone = set(doms) | set(names)
                h["allow"] = [d for d in club_web.expand(h["allow"]) if d not in gone]
            elif action == "clear":
                h["block"] = []; h["allow"] = []; h["mode"] = "off"
        _save_config(cfg)
        _pol_cache.clear()
    return "ok"


def web_summary(pc_id=None) -> str:
    pol = effective_policy(pc_id)
    if pol["mode"] == "off":
        return "Sayt cheklovi o'chiq."
    if pol["mode"] == "allow":
        return f"Faqat {len(pol['allow'])} ta saytga ruxsat: " + ", ".join(pol["allow"][:10])
    return f"{len(pol['block'])} ta sayt taqiqlangan: " + ", ".join(pol["block"][:12]) + (" ..." if len(pol["block"]) > 12 else "")


def _host_to_id(host: str):
    return load_config().get("hosts", {}).get(host)


# ---------------------------------------------------------------- ekranlar devori
def _bump_wall() -> int:
    """_lock ushlab turilgan holda chaqiriladi."""
    global _wall_seq
    _wall_seq += 1
    _cv.notify_all()
    return _wall_seq


def wall_touch(focus: str = "") -> None:
    global _wall_until
    now = time.time()
    with _cv:
        was = now < _wall_until
        _wall_until = now + WALL_ACTIVE
        changed = not was
        if focus:
            if _focus["id"] != str(focus) or now >= _focus["until"]:
                changed = True
            _focus["id"], _focus["until"] = str(focus), now + WALL_ACTIVE
        elif _focus["id"] and now < _focus["until"]:
            _focus["until"] = 0.0
            changed = True
        if changed:
            _cv.notify_all()               # mijozlar tezlikni darhol bilib olsin


def wall_active() -> bool:
    return time.time() < _wall_until


def wall_params(pc_id: str):
    """Mijozga qaytariladigan (soniya, kenglik): 0 bo'lsa surat yubormaydi."""
    now = time.time()
    if now >= _wall_until:
        return 0, 0
    if _focus["id"] == str(pc_id) and now < _focus["until"]:
        return WALL_FOCUS_SECONDS, WALL_FOCUS_W
    n = len(pcs)                           # kompyuter ko'p bo'lsa, tarmoq to'lib qolmasin
    secs = WALL_SECONDS if n <= 40 else 1.0 if n <= 100 else 2.0
    return secs, WALL_THUMB_W


_pol_cache = {}


def _cached_policy(pc_id) -> dict:
    now = time.time()
    hit = _pol_cache.get(pc_id)
    if hit and now - hit[0] < 2.0:
        return hit[1]
    pol = effective_policy(pc_id)
    _pol_cache[pc_id] = (now, pol)
    return pol


def wall_data(since: int = 0) -> dict:
    """Devor uchun holat. Surat (img) faqat `since` dan keyin o'zgargan kompyuterlar uchun beriladi."""
    now = time.time()
    out = []
    with _lock:
        seq = _wall_seq
        if since > seq:
            since = 0                       # server qayta ishga tushgan
        items = list(pcs.items())
    for pc_id, p in items:
        st = p["status"]
        online = now - p["last"] < ONLINE_SECONDS
        end = st.get("session_end") or 0
        title = st.get("title", "")
        blocked = False
        if online and title:
            pol = _cached_policy(pc_id)
            if pol["mode"] == "block":
                low = title.lower()
                blocked = any(len(d.split(".")[0]) >= 4 and d.split(".")[0] in low for d in pol["block"])
        thumb = p.get("thumb")
        fresh = bool(thumb) and now - p["thumb_time"] < 30 and online
        out.append({"id": pc_id, "name": p["name"], "online": online, "locked": bool(st.get("locked")),
                    "title": title, "left": max(0, int(end - now)) if end else None, "blocked": blocked,
                    "agent": dict(p.get("agent") or {}), "t": p["thumb_time"], "has_img": fresh,
                    "img": base64.b64encode(thumb).decode() if fresh and p.get("thumb_seq", 0) > since else None})
    out.sort(key=lambda x: (0, int(x["id"])) if x["id"].isdigit() else (1, x["id"]))
    return {"pcs": out, "seq": seq, "time": now}


def wall_wait(since: int, timeout: float = WALL_HOLD) -> None:
    """Yangi surat/holat kelguncha kutadi (panel so'rovi shu zahoti javob olsin)."""
    end = time.time() + timeout
    with _cv:
        if since > _wall_seq:
            return
        while _wall_seq <= since and time.time() < end:
            _cv.wait(min(0.5, max(0.01, end - time.time())))


# ---------------------------------------------------------------- holat bilan ishlash (admin tomoni)
def _pc(pc_id: str) -> dict:
    return pcs.setdefault(pc_id, {"name": f"PK-{pc_id}", "ip": "", "last": 0.0, "status": {},
                                  "queue": [], "shot": None, "shot_time": 0.0,
                                  "report": None, "report_time": 0.0,
                                  "thumb": None, "thumb_time": 0.0, "thumb_seq": 0, "agent": {},
                                  "host": "", "rc": [], "mac_t": 0.0})


def snapshot() -> list:
    """Panel va ovozli buyruqlar uchun hamma kompyuterning holati."""
    now = time.time()
    out = []
    cfg = load_config()
    macs = cfg.get("macs", {})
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
                "shot_time": p["shot_time"], "thumb_time": p["thumb_time"],
                "agent": dict(p.get("agent") or {}),
                "blocked": _blocked_hit(pc_id, st.get("title", "")) if online else False,
                "mac": bool(macs.get(p.get("host") or p["name"])),
            })
        known = {h: str(i) for h, i in cfg.get("hosts", {}).items()}
        have_clients = cfg.get("clients", {})
        for host, pc_id in known.items():          # server qayta yoqilgan: ma'lum, lekin hozir o'chiq kompyuterlar ham ko'rinsin
            if pc_id in pcs or host not in have_clients:
                continue
            out.append({"id": pc_id, "name": host, "ip": "", "online": False, "locked": False, "title": "", "idle": 0,
                        "left": None, "shot_time": 0.0, "thumb_time": 0.0, "agent": {}, "blocked": False,
                        "mac": bool(macs.get(host))})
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
        _cv.notify_all()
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


# ---------------------------------------------------------------- admin ekranini hammaga ko'rsatish (translyatsiya)
DEMO_FPS = 8
DEMO_WIDTH = 1280
DEMO_QUALITY = 55
DEMO_MAX_MIN = 180          # unutib qoldirilsa, shuncha daqiqadan keyin o'zi to'xtaydi
_demo = {"on": False, "all": False, "targets": set(), "seq": 0, "frame": None, "block": True, "since": 0.0,
         "frames": 0, "bytes": 0, "gen": 0}
_demo_cv = threading.Condition()
_demo_source = None         # sinov uchun: () -> PIL.Image (yo'q bo'lsa, haqiqiy ekran olinadi)


_my_ip = {"ip": "", "t": 0.0}
_exclude_local = True      # adminning o'z kompyuteriga translyatsiya yuborilmaydi (o'ziga o'zi aks-sado bo'lmasin)


def _is_local_pc(pc_id: str) -> bool:
    p = pcs.get(pc_id)
    if not p or not _exclude_local:
        return False
    if time.time() - _my_ip["t"] > 60:
        _my_ip["ip"], _my_ip["t"] = local_ip(), time.time()
    return p.get("ip") in ("127.0.0.1", "::1", _my_ip["ip"])


def demo_member(pc_id: str) -> bool:
    if not _demo["on"] or _is_local_pc(str(pc_id)):
        return False
    return _demo["all"] or str(pc_id) in _demo["targets"]


def _grab_screen():
    if _demo_source is not None:
        return _demo_source()
    from PIL import ImageGrab
    return ImageGrab.grab(all_screens=False).convert("RGB")


def _draw_cursor(img, scale: float):
    """Ekran suratiga sichqoncha ko'rsatkichini chizadi (suratda u yo'q) - faqat Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes
        from PIL import ImageDraw
        pt = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        x, y = pt.x * scale, pt.y * scale
        poly = [(x, y), (x, y + 18), (x + 5, y + 14), (x + 9, y + 22), (x + 12, y + 20), (x + 8, y + 13), (x + 14, y + 13)]
        d = ImageDraw.Draw(img)
        d.polygon(poly, fill=(255, 255, 255), outline=(0, 0, 0))
    except Exception:
        pass


def _demo_loop(gen: int) -> None:
    import io
    prev = None
    errors = 0
    while _demo["on"] and _demo["gen"] == gen:
        t0 = time.time()
        if t0 - _demo["since"] > DEMO_MAX_MIN * 60:
            demo_stop()
            break
        try:
            img = _grab_screen()
            scale = 1.0
            if img.width > DEMO_WIDTH:
                scale = DEMO_WIDTH / img.width
                img = img.resize((DEMO_WIDTH, int(img.height * scale)))
            _draw_cursor(img, scale)
            raw = img.tobytes()
            if raw != prev:                       # o'zgarmagan kadr yuborilmaydi (tarmoq tejaladi)
                prev = raw
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=DEMO_QUALITY)
                with _demo_cv:
                    _demo["frame"] = buf.getvalue()
                    _demo["seq"] += 1
                    _demo["frames"] += 1
                    _demo["bytes"] += len(_demo["frame"])
                    _demo_cv.notify_all()
            errors = 0
        except Exception as e:
            errors += 1
            if errors == 1:
                print(f"[Translyatsiya] ekranni olib bo'lmadi: {type(e).__name__}: {e}")
            if errors > 20:
                demo_stop()
                break
        n = len(_demo["targets"]) if not _demo["all"] else len(pcs)
        fps = DEMO_FPS if n <= 30 else max(3, DEMO_FPS // 2)
        time.sleep(max(0.0, 1.0 / fps - (time.time() - t0)))


def demo_start(targets="all", block=None) -> list:
    """Admin ekranini tanlangan (yoki hamma) kompyuterlarga ko'rsatishni boshlaydi. Qaysilarga ketganini qaytaradi."""
    cfg = load_config()
    ids = [i for i in resolve_targets(targets) if not _is_local_pc(i)]
    if not ids and targets not in ("all", ["all"]):
        return []
    with _demo_cv:
        global DEMO_FPS, DEMO_WIDTH, DEMO_QUALITY
        DEMO_FPS = max(1, min(30, int(cfg.get("demo_fps", DEMO_FPS))))
        DEMO_WIDTH = max(640, min(2560, int(cfg.get("demo_width", DEMO_WIDTH))))
        DEMO_QUALITY = max(20, min(90, int(cfg.get("demo_quality", DEMO_QUALITY))))
        _demo["gen"] += 1
        gen = _demo["gen"]
        _demo.update(on=True, all=targets in ("all", ["all"]), targets=set(ids), seq=0, frame=None, frames=0, bytes=0,
                     since=time.time(), block=bool(cfg.get("demo_block_input", True) if block is None else block))
    threading.Thread(target=_demo_loop, args=(gen,), daemon=True).start()
    with _cv:
        _cv.notify_all()
    return ids


def demo_stop() -> bool:
    was = _demo["on"]
    with _demo_cv:
        _demo["on"] = False
        _demo_cv.notify_all()
    with _cv:
        _cv.notify_all()
    return was


def demo_status() -> dict:
    return {"on": bool(_demo["on"]), "all": _demo["all"], "targets": sorted(_demo["targets"]),
            "block": _demo["block"], "kbps": 0}


# ---------------------------------------------------------------- masofadan boshqarish (devordan ochib, sichqoncha bilan)
RC_IDLE = 30.0              # panel shuncha soniya jim tursa, boshqaruv o'zi to'xtaydi
_rc = {}                    # pc_id -> oxirgi faollik vaqti
RC_KINDS = {"m", "d", "u", "w", "k"}


def rc_allowed() -> bool:
    return bool(load_config().get("remote_control", True))


def rc_active(pc_id: str) -> bool:
    t = _rc.get(str(pc_id))
    return bool(t) and time.time() - t < RC_IDLE


def rc_start(pc_id: str) -> str:
    pc_id = str(pc_id)
    if not rc_allowed():
        return "Masofadan boshqarish sozlamada o'chirilgan (club.json: remote_control)."
    with _cv:
        p = pcs.get(pc_id)
        if not p or time.time() - p["last"] >= ONLINE_SECONDS:
            return f"{pc_id}-kompyuter ulanmagan."
        _rc[pc_id] = time.time()
        p["rc"] = []
        _cv.notify_all()
    return ""


def rc_stop(pc_id: str) -> None:
    pc_id = str(pc_id)
    with _cv:
        _rc.pop(pc_id, None)
        if pc_id in pcs:
            pcs[pc_id]["rc"] = []
        _cv.notify_all()


def rc_events(pc_id: str, events) -> int:
    """Panel hodisalarini mijoz navbatiga qo'yadi (faqat boshqaruv yoqilgan bo'lsa)."""
    pc_id = str(pc_id)
    if not rc_active(pc_id):
        return -1
    clean = []
    for e in (events or [])[:200]:
        if not isinstance(e, dict) or e.get("t") not in RC_KINDS:
            continue
        try:
            ev = {"t": e["t"]}
            if "x" in e:
                ev["x"] = min(1.0, max(0.0, float(e["x"])))
                ev["y"] = min(1.0, max(0.0, float(e["y"])))
            if e["t"] in ("d", "u"):
                ev["b"] = e.get("b") if e.get("b") in ("l", "r", "m") else "l"
            if e["t"] == "w":
                ev["dy"] = max(-2400, min(2400, int(e.get("dy", 0))))
            if e["t"] == "k":
                ev["vk"] = max(1, min(254, int(e.get("vk", 0))))
                ev["d"] = 1 if e.get("d") else 0
        except (TypeError, ValueError):
            continue
        clean.append(ev)
    with _cv:
        p = pcs.get(pc_id)
        if not p:
            return -1
        _rc[pc_id] = time.time()
        q = p["rc"]
        for ev in clean:
            if ev["t"] == "m" and q and q[-1]["t"] == "m":
                q[-1] = ev                         # ketma-ket harakatlardan oxirgisi yetarli
            else:
                q.append(ev)
        if len(q) > 400:
            del q[:len(q) - 400]
        _cv.notify_all()
    return len(clean)


# ---------------------------------------------------------------- o'chiq kompyuterni yoqish (Wake-on-LAN)
def _mac_norm(mac: str) -> str:
    m = "".join(c for c in (mac or "").lower() if c in "0123456789abcdef")
    return ":".join(m[i:i + 2] for i in range(0, 12, 2)) if len(m) == 12 and m != "0" * 12 and m != "f" * 12 else ""


def _arp_mac(ip: str) -> str:
    """IP bo'yicha MAC manzil (ARP jadvali). Faqat bitta tarmoqdagi kompyuter uchun to'g'ri."""
    if not ip or ip.startswith("127."):
        return ""
    try:
        if sys.platform == "win32":
            out = subprocess.run(["arp", "-a", ip], capture_output=True, text=True, timeout=5,
                                 creationflags=0x08000000).stdout
        else:
            out = open("/proc/net/arp").read()
        for line in out.splitlines():
            parts = line.split()
            if parts and parts[0] == ip:
                for x in parts[1:]:
                    m = _mac_norm(x) if len(x) in (17,) else ""
                    if m:
                        return m
    except Exception:
        pass
    return ""


def _learn_mac(pc_id: str, host: str, ip: str, reported: str) -> None:
    """Kompyuterning MAC manzilini eslab qoladi (o'chiq paytda yoqish uchun)."""
    mac = _arp_mac(ip) or _mac_norm(reported)
    if not mac or not host:
        return
    with _lock:
        cfg = load_config()
        macs = cfg.setdefault("macs", {})
        if macs.get(host) != mac:
            macs[host] = mac
            _save_config(cfg)


def _wol_destinations() -> list:
    dests = {"255.255.255.255"}
    ips = {local_ip()}
    try:
        ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    for ip in ips:
        if ip.count(".") == 3 and not ip.startswith("127."):
            dests.add(ip.rsplit(".", 1)[0] + ".255")
    dests.update(str(x) for x in load_config().get("wol_targets", []))
    return sorted(dests)


def _send_magic(mac: str) -> None:
    pkt = b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) * 16
    ips = {""}
    try:
        ips.update(i for i in socket.gethostbyname_ex(socket.gethostname())[2] if not i.startswith("127."))
    except OSError:
        pass
    for src in ips:                                    # har bir tarmoq kartasidan yuboriladi
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            if src:
                s.bind((src, 0))
            for dst in _wol_destinations():
                for port in (9, 7):
                    try:
                        s.sendto(pkt, (dst, port))
                    except OSError:
                        pass
        except OSError:
            pass
        finally:
            s.close()


def wake(targets="all") -> dict:
    """Yoqish signalini yuboradi. {'sent': [...], 'no_mac': [...], 'online': [...]}"""
    cfg = load_config()
    id2host = {str(v): h for h, v in cfg.get("hosts", {}).items()}
    macs = cfg.get("macs", {})
    ids = list(id2host) if targets in ("all", ["all"]) else [str(t) for t in targets]
    now = time.time()
    res = {"sent": [], "no_mac": [], "online": []}
    for i in ids:
        p = pcs.get(i)
        if p and now - p["last"] < ONLINE_SECONDS:
            res["online"].append(i)
            continue
        mac = macs.get(id2host.get(i, ""))
        if not mac:
            res["no_mac"].append(i)
            continue
        _send_magic(mac)
        res["sent"].append(i)
    return res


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

    def _demo_stream(self, pc_id: str):
        """[4 bayt uzunlik][JPEG] ... ketma-ket. 0 = "tirikman" belgisi, 0xFFFFFFFF = tamom."""
        if not demo_member(pc_id):
            return self._json(410, {"error": "translyatsiya yo'q"})
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        last = 0
        try:
            while True:
                with _demo_cv:
                    if _demo["on"] and _demo["seq"] == last:
                        _demo_cv.wait(2.0)
                    on, seq, frame = _demo["on"], _demo["seq"], _demo["frame"]
                if not on or not demo_member(pc_id):
                    self.wfile.write(b"\xff\xff\xff\xff")
                    break
                if seq != last and frame:
                    self.wfile.write(struct.pack(">I", len(frame)) + frame)
                    last = seq
                else:
                    self.wfile.write(b"\x00\x00\x00\x00")
                self.wfile.flush()
        except OSError:
            pass

    # --- GET
    def do_GET(self):
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            return self._send(200, PANEL_HTML.encode("utf-8"), "text/html; charset=utf-8")
        if url.path == "/api/hello":                          # mijoz adminni shu yo'l bilan tanib oladi (token kerak emas)
            return self._json(200, {"qora": 1, "port": self.server.server_address[1]})
        if url.path == "/api/policy":                         # mijoz agenti: sayt siyosatini oladi
            if not self._auth(admin=False):
                return self._json(401, {"error": "token"})
            host = (parse_qs(url.query).get("host") or [""])[0][:40]
            return self._json(200, {"web": effective_policy(_host_to_id(host))})
        if url.path == "/api/demo":                           # mijoz: admin ekrani oqimi
            if not self._auth(admin=False):
                return self._json(401, {"error": "token"})
            return self._demo_stream((parse_qs(url.query).get("id") or [""])[0])
        if not self._auth():
            return self._json(401, {"error": "token"})
        q = parse_qs(url.query)
        if url.path == "/api/wall":                           # panel: o'zgargan kichik suratlar (yangisi kelguncha kutadi)
            try:
                since = int((q.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            wall_touch((q.get("focus") or [""])[0])
            wall_wait(since)
            wall_touch((q.get("focus") or [""])[0])
            return self._json(200, wall_data(since))
        if url.path == "/api/web":
            w = _web_cfg()
            return self._json(200, {"global": effective_policy(None), "pcs": {k: effective_policy(k) for k in w["pcs"]},
                                    "summary": web_summary()})
        if url.path == "/api/pcs":
            return self._json(200, {"pcs": snapshot(), "time": time.time(), "demo": demo_status(),
                                    "rc_allowed": rc_allowed()})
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
        client_path = url.path in ("/api/poll", "/api/shot", "/api/report_post", "/api/thumb", "/api/agent_post")
        if url.path in ("/api/demo", "/api/rc", "/api/wake"):
            client_path = False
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
            if url.path == "/api/thumb":                      # mijoz: devor uchun kichik surat
                q = parse_qs(url.query)
                pc_id = (q.get("id") or [""])[0]
                with _cv:
                    p = _pc(pc_id)
                    p["thumb_time"] = time.time()
                    if raw and not q.get("same"):             # "same": surat o'zgarmadi, faqat tirikligini bildiradi
                        p["thumb"] = raw
                        p["thumb_seq"] = _bump_wall()
                return self._json(200, {"ok": True})
            data = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"error": "noto'g'ri so'rov"})

        if url.path == "/api/agent_post":                     # mijoz agenti: siyosat qo'llandimi, administrator huquqi bormi
            host = str(data.get("host", ""))[:40]
            pid = _host_to_id(host)
            if pid:
                with _lock:
                    _pc(str(pid))["agent"] = {"ver": str(data.get("ver", ""))[:16], "admin": bool(data.get("admin")),
                                              "ok": bool(data.get("ok")), "err": str(data.get("err", ""))[:120],
                                              "t": time.time()}
            return self._json(200, {"ok": True})

        if url.path == "/api/web":                            # panel: sayt cheklovini o'zgartirish
            act = str(data.get("action", ""))
            if act not in ("mode", "add_block", "remove_block", "add_allow", "remove_allow", "clear", "reset_pc"):
                return self._json(400, {"error": "noma'lum amal"})
            web_update(data.get("targets", "all"), act, data.get("names"), data.get("mode"))
            return self._json(200, {"summary": web_summary()})

        if url.path == "/api/report_post":                    # mijoz: xavfsizlik hisoboti
            pc_id = str(data.get("id", "")).strip()[:20]
            rep = data.get("report")
            if pc_id and isinstance(rep, dict):
                with _lock:
                    p = _pc(pc_id)
                    p["report"], p["report_time"] = rep, time.time()
            return self._json(200, {"ok": True})

        if url.path == "/api/poll":                           # mijoz: holat + buyruq olish (kerak bo'lsa kutib turadi)
            pc_id = str(data.get("id", "")).strip()[:20]
            host = str(data.get("host", "")).strip()[:40]
            if not pc_id:
                if not host:
                    return self._json(400, {"error": "id"})
                pc_id = assign_id(host)          # raqamni admin o'zi beradi
            ip = self.client_address[0]
            learn = False
            with _cv:
                p = _pc(pc_id)
                if host and p["name"].startswith("PK-"):
                    p["name"] = host
                if host:
                    p["host"] = host
                p["last"] = time.time()
                p["ip"] = ip
                if data.get("name"):
                    p["name"] = str(data["name"])[:30]
                if isinstance(data.get("status"), dict):
                    new = {k: data["status"][k] for k in ("locked", "title", "idle", "session_end") if k in data["status"]}
                    old = p["status"]
                    if (new.get("title"), new.get("locked")) != (old.get("title"), old.get("locked")):
                        _bump_wall()             # devor sarlavhani darhol yangilasin
                    p["status"] = new
                if time.time() - p["mac_t"] > 300:
                    p["mac_t"] = time.time()
                    learn = True
            if learn:
                _learn_mac(pc_id, host or p.get("host", ""), ip, str(data.get("mac", "")))

            def state():
                ws, ww = wall_params(pc_id)
                return (ws, ww, demo_member(pc_id), bool(_demo["block"]), rc_active(pc_id))

            lp = bool(data.get("wait"))
            first = state()
            with _cv:
                if lp:
                    end = time.time() + (LONGPOLL_WALL if wall_active() else LONGPOLL)
                    while True:
                        p = pcs.get(pc_id)
                        if p is None or p["queue"] or p["rc"] or p.get("moved_to") or state() != first:
                            break
                        left = end - time.time()
                        if left <= 0:
                            break
                        _cv.wait(min(1.0, left))
                        p["last"] = time.time()
                p = pcs.get(pc_id)
                cmds, rcev = [], []
                if p is not None:
                    cmds, p["queue"] = p["queue"], []
                    rcev, p["rc"] = p["rc"], []
                    if p.get("moved_to"):
                        pcs.pop(pc_id, None)
            ws, ww, dm, db, rc = state()
            return self._json(200, {"cmds": cmds, "id": pc_id, "wall": ws, "wall_w": ww, "lp": 1,
                                    "demo": int(dm), "demo_block": int(db), "rc": int(rc), "rcev": rcev,
                                    "start_locked": bool(load_config().get("start_locked"))})

        if url.path == "/api/demo":                           # admin paneli: ekranni ko'rsatishni boshlash/to'xtatish
            act = data.get("action")
            if act == "start":
                ids = demo_start(data.get("targets", "all"))
                return self._json(200, {"sent": ids, "demo": demo_status()})
            if act == "stop":
                demo_stop()
                return self._json(200, {"demo": demo_status()})
            return self._json(400, {"error": "noma'lum amal"})

        if url.path == "/api/rc":                             # admin paneli: masofadan boshqarish
            pc_id = str(data.get("id", ""))
            act = data.get("action", "ev")
            if act == "start":
                err = rc_start(pc_id)
                return self._json(403 if err else 200, {"error": err} if err else {"ok": True})
            if act == "stop":
                rc_stop(pc_id)
                return self._json(200, {"ok": True})
            n = rc_events(pc_id, data.get("events"))
            return self._json(200 if n >= 0 else 409, {"n": n})

        if url.path == "/api/wake":                           # admin paneli: o'chiq kompyuterlarni yoqish
            return self._json(200, wake(data.get("targets", "all")))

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

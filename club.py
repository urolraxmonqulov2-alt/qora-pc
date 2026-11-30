"""Kompyuterxona boshqaruvi (admin kompyuterida): ovozli/yozma buyruqlar -> club_server.
Yoqish: .env ga  CLUB_MODE=1  yozing."""
import os
import re
import time

import club_server

_started = False


def _env(name: str) -> str:
    val = os.environ.get(name)
    if val is not None:
        return val.strip()
    try:
        import paths
        with open(os.path.join(paths.app_dir(), ".env"), encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def enabled() -> bool:
    return _env("CLUB_MODE") == "1"


def start() -> str:
    global _started
    if _started:
        return ""
    token, port = club_server.start()
    _started = True
    ip = club_server.local_ip()
    print(f"[Kompyuterxona] panel: http://{ip}:{port}/   token: {token}")
    try:  # .exe da konsol yo'q: manzil va tokenni faylga ham yozamiz
        import paths
        with open(os.path.join(paths.app_dir(), "data", "club_panel.txt"), "w", encoding="utf-8") as f:
            f.write(f"Panel: http://{ip}:{port}/\nToken: {token}\nMijozlar uchun SERVER={ip}:{port}\n")
    except OSError:
        pass
    return f"Kompyuterxona serveri ishga tushdi: {ip}, {port}-port. Manzil va token data papkasidagi club_panel.txt faylida."


def info() -> str:
    cfg = club_server.load_config()
    return f"Panel: http://{club_server.local_ip()}:{cfg['port']}/ ; token: {cfg['token']}"


def _fmt(ids) -> str:
    return ", ".join(ids)


def _none(targets) -> str:
    return "Bunday ulangan kompyuter topilmadi." if targets != "all" else "Hozircha birorta kompyuter ulanmagan."


def status() -> str:
    pcs = club_server.snapshot()
    if not pcs:
        return "Hozircha birorta mijoz kompyuter ulanmagan."
    on = [p for p in pcs if p["online"]]
    locked = [p["id"] for p in on if p["locked"]]
    free = [p["id"] for p in on if not p["locked"]]
    off = [p["id"] for p in pcs if not p["online"]]
    parts = [f"Jami {len(pcs)} ta: yoniq {len(on)}"]
    if locked:
        parts.append(f"qulflangan: {_fmt(locked)}")
    if free:
        parts.append(f"ishlayotgan: {_fmt(free)}")
    if off:
        parts.append(f"o'chiq: {_fmt(off)}")
    return "; ".join(parts) + "."


def command(targets, cmd: str, args=None) -> str:
    ids = club_server.send_command(targets, cmd, args)
    if not ids:
        return _none(targets)
    label = "hammasiga" if targets in ("all", ["all"]) and len(ids) > 3 else _fmt(ids) + "-kompyuterga"
    names = {"lock": "qulflash", "unlock": "ochish", "shutdown": "o'chirish", "restart": "qayta yoqish",
             "message": "xabar", "session": "vaqt berish", "add_time": "vaqt qo'shish",
             "screenshot": "ekran surati", "close_window": "oynani yopish", "kill_process": "dasturni yopish",
             "clear_session": "vaqtni bekor qilish"}
    return f"{label} «{names.get(cmd, cmd)}» buyrug'i yuborildi."


def screenshot(pc_id: str) -> str:
    """Ekran suratini oladi va faylga saqlaydi (GUI/chatda ko'rsatish uchun yo'lni qaytaradi)."""
    pc_id = str(pc_id)
    if pc_id not in club_server.resolve_targets([pc_id]):
        return f"{pc_id}-kompyuter ulanmagan."
    since = time.time()
    club_server.send_command([pc_id], "screenshot")
    jpg = club_server.wait_for_shot(pc_id, since, 10)
    if not jpg:
        return f"{pc_id}-kompyuter ekran suratini yubormadi (o'chiq yoki band)."
    import paths
    d = os.path.join(paths.app_dir(), "data")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"club_{pc_id}.jpg")
    with open(path, "wb") as f:
        f.write(jpg)
    try:
        os.startfile(path)  # Windows: rasmni ochadi
    except Exception:
        pass
    p = next((x for x in club_server.snapshot() if x["id"] == pc_id), {})
    t = p.get("title") or "noma'lum"
    return f"{pc_id}-kompyuter ekrani ochildi. Hozir ochiq oyna: {t}."


def who_on(match: str) -> str:
    """Qaysi kompyuterda `match` (masalan YouTube) ochiq."""
    hits = [p["id"] for p in club_server.snapshot() if p["online"] and match.lower() in p["title"].lower()]
    return f"{match} ochiq turgan kompyuterlar: {_fmt(hits)}." if hits else f"{match} ochiq turgan kompyuter yo'q."


def close_everywhere(match: str) -> str:
    """Hamma kompyuterda `match` ochiq bo'lsa yopadi (faqat sarlavhasida bor kompyuterlarda)."""
    hits = [p["id"] for p in club_server.snapshot() if p["online"] and match.lower() in p["title"].lower()]
    if not hits:
        return f"{match} faol oynada ochiq turgan kompyuter yo'q."
    club_server.send_command(hits, "close_window", {"match": match})
    return f"{match} {_fmt(hits)}-kompyuterlarda yopildi."


# ---------------------------------------------------------------- matndan tushunish (router uchun)
def parse_targets(text: str):
    t = text.lower()
    nums = re.findall(r"\b(\d{1,3})\b", t)
    if nums and not re.search(r"\d\s*(soat|daqiqa|minut|min)\b", t):
        return nums
    if re.search(r"\b(hamma\w*|barcha\w*)\b", t):
        return "all"
    return nums or None


def parse_minutes(text: str):
    t = text.lower()
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(soat|daqiqa|minut|min|s\b)", t)
    if not m:
        return None
    n = float(m.group(1).replace(",", "."))
    unit = m.group(2)
    return int(n * 60) if unit.startswith(("soat", "s")) else int(n)

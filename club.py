"""Kompyuterxona boshqaruvi (admin kompyuterida): ovozli/yozma buyruqlar -> club_server.
Yoqish: .env ga  CLUB_MODE=1  yozing."""
import os
import re
import time

import club_server
import club_web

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
    """CLUB_MODE=1 (.env) yoki data\\club.json fayli bor bo'lsa yoqiladi (.env siz ham ishlaydi). CLUB_MODE=0 o'chiradi."""
    v = _env("CLUB_MODE")
    if v == "0":
        return False
    if v == "1":
        return True
    try:
        return os.path.exists(club_server.CONFIG_FILE)
    except Exception:
        return False


def start() -> str:
    global _started
    if _started:
        return ""
    token, port = club_server.start()
    _started = True
    _open_firewall(int(port))
    ip = club_server.local_ip()
    ctoken = club_server.load_config()["client_token"]
    print(f"[Kompyuterxona] panel: http://{ip}:{port}/   admin token: {token}")
    try:  # .exe da konsol yo'q: manzil va tokenni faylga ham yozamiz
        import paths
        with open(os.path.join(paths.app_dir(), "data", "club_panel.txt"), "w", encoding="utf-8") as f:
            f.write(f"Panel: http://{ip}:{port}/\nADMIN token (panel uchun, faqat sizda qolsin): {token}\n"
                    f"MIJOZ tokeni (klient.txt ga): {ctoken}\nMijozlar uchun SERVER={ip}:{port} (yozmasangiz ham topadi)\n")
    except OSError:
        pass
    msg = f"Kompyuterxona serveri ishga tushdi: {ip}, {port}-port."
    left = club_server.pair_left()
    if left:
        msg += f" Yangi kompyuterlarni ulash {left // 60} daqiqaga ochiq: mijoz dasturini ishga tushiring."
    return msg


def info() -> str:
    cfg = club_server.load_config()
    return f"Panel: http://{club_server.local_ip()}:{cfg['port']}/ ; admin token data\\club_panel.txt da."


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
             "clear_session": "vaqtni bekor qilish", "open_app": "dastur ochish", "scan": "antivirus skaneri",
             "close_all": "hamma oynalarni yopish", "report": "xavfsizlik hisoboti"}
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


def identify() -> str:
    """Har bir kompyuter ekranida o'z raqamini ko'rsatadi (stol raqamiga moslash uchun)."""
    ids = [p["id"] for p in club_server.snapshot() if p["online"]]
    if not ids:
        return "Hozircha birorta mijoz kompyuter ulanmagan."
    for i in ids:
        club_server.send_command([i], "message", {"text": f"Kompyuter raqami: {i}", "seconds": 20})
    return f"{len(ids)} ta kompyuter ekranida o'z raqami chiqdi."


def renumber(old: str, new: str) -> str:
    return club_server.renumber(old, new)


# ---------------------------------------------------------------- dastur ochish
APP_NAMES = ("telegram", "chrome", "xrom", "brauzer", "edge", "firefox", "opera", "notepad", "bloknot", "kalkulyator",
             "calc", "paint", "explorer", "provodnik", "steam", "youtube", "yutub", "google")


def open_app(targets, name: str) -> str:
    name = (name or "").strip().lower()
    ids = club_server.send_command(targets, "open_app", {"name": name})
    if not ids:
        return _none(targets)
    extra = "" if name in APP_NAMES else " (ro'yxatda yo'q: mijozda klient_apps.txt da yozilgan bo'lsa ochiladi)"
    return f"{_fmt(ids) if len(ids) <= 5 else 'hammasiga'}: «{name}» ochish buyrug'i yuborildi{extra}."


# ---------------------------------------------------------------- xavfsizlik hisoboti
def _problems(rep: dict) -> list:
    out = []
    if rep.get("av") is False:
        out.append("Defender o'chiq (yoki boshqa antivirus)")
    elif rep.get("rt") is False:
        out.append("real vaqt himoyasi o'chiq")
    sd = rep.get("sig_days", -1)
    if isinstance(sd, int) and sd >= 7:
        out.append(f"antivirus bazasi {sd} kun eski")
    sc = rep.get("scan_days", -1)
    if isinstance(sc, int) and sc >= 14:
        out.append(f"{sc} kundan beri skaner qilinmagan")
    elif sc == -1 and rep.get("av"):
        out.append("skaner hech qachon bo'lmagan")
    if rep.get("fw_off"):
        out.append("devor o'chiq: " + ", ".join(rep["fw_off"]))
    free = rep.get("disk_free_gb")
    if isinstance(free, (int, float)) and free < 10:
        out.append(f"diskda {free} GB qolgan")
    ram = rep.get("ram_used_pct")
    if isinstance(ram, int) and ram >= 90:
        out.append(f"xotira {ram}% band")
    if rep.get("error"):
        out.append("hisobot to'liq emas")
    return out


def security(targets) -> str:
    ids = club_server.resolve_targets(targets)
    ids = [i for i in ids if next((p for p in club_server.snapshot() if p["id"] == i and p["online"]), None)]
    if not ids:
        return _none(targets)
    since = time.time()
    club_server.send_command(ids, "report")
    got = club_server.wait_for_reports(ids, since, 25)
    if len(ids) == 1:
        i = ids[0]
        if i not in got:
            return f"{i}-kompyuter hisobot yubormadi."
        pr = _problems(got[i])
        r = got[i]
        info = f"disk {r.get('disk_free_gb')} GB bo'sh, xotira {r.get('ram_used_pct')}%, yoniq {r.get('uptime_h')} soat"
        return f"{i}-kompyuter: " + ("muammo yo'q. " if not pr else "muammo: " + "; ".join(pr) + ". ") + info + "."
    bad = {i: _problems(r) for i, r in got.items() if _problems(r)}
    silent = [i for i in ids if i not in got]
    parts = [f"Tekshirildi: {len(got)} ta"]
    if bad:
        parts.append("muammolilar: " + "; ".join(f"{i}: {', '.join(p[:2])}" for i, p in list(bad.items())[:6])
                     + (f" (yana {len(bad) - 6} ta)" if len(bad) > 6 else ""))
    else:
        parts.append("hammasi joyida")
    if silent:
        parts.append(f"javob bermadi: {_fmt(silent)}")
    return ". ".join(parts) + "."


# ---------------------------------------------------------------- yangi kompyuterlarni ulash
def pair_open(minutes: int = 30) -> str:
    return club_server.pair_open(minutes) + " Mijoz dasturini (QoraKlient.exe) ishga tushirsangiz, o'zi ulanadi."


def pair_close() -> str:
    return club_server.pair_close()


def forget(targets) -> str:
    if targets == "all":
        return "Hammasini chiqarib tashlash uchun har birini alohida ayting (masalan: 5 kompyuterni chiqarib tashla)."
    return " ".join(club_server.forget(t) for t in targets)


def set_start_locked(on: bool) -> str:
    club_server.set_start_locked(on)
    return ("Endi kompyuterlar yonganda qulflangan holda turadi." if on
            else "Endi kompyuterlar yonganda qulflanmaydi.")


# ---------------------------------------------------------------- tarmoq ruxsati (Windows xavfsizlik devori)
def _open_firewall(port: int) -> None:
    """Mijozlar adminni topishi/ulanishi uchun portlarni ochadi (administrator huquqi bo'lsa; bo'lmasa jim o'tadi)."""
    if os.name != "nt" or os.environ.get("QORA_CLIENT_DRY") == "1":
        return
    import subprocess
    for name, proto, p in (("QoraKlub-TCP", "TCP", port), ("QoraKlub-UDP", "UDP", club_server.DISCOVERY_PORT)):
        try:
            chk = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={name}"],
                                 capture_output=True, text=True, creationflags=0x08000000)
            if "No rules match" in (chk.stdout or "") or chk.returncode != 0:
                subprocess.run(["netsh", "advfirewall", "firewall", "add", "rule", f"name={name}", "dir=in", "action=allow",
                                f"protocol={proto}", f"localport={p}", "profile=any"], capture_output=True,
                               creationflags=0x08000000)
        except Exception:
            pass


# ---------------------------------------------------------------- saytlarni cheklash
def _tg_text(targets) -> str:
    return "hamma kompyuterlar" if targets == "all" else ", ".join(targets) + "-kompyuter"


def web_block(targets, names) -> str:
    if not names:
        return "Qaysi saytni taqiqlashni ayting (masalan: instagram, tiktok, yoki ijtimoiy tarmoqlar)."
    club_server.web_update(targets, "add_block", names)
    return f"{', '.join(names)}: {_tg_text(targets)} uchun taqiqlandi. 10-15 soniyada kuchga kiradi."


def web_unblock(targets, names) -> str:
    if not names:
        return "Qaysi saytga ruxsat berishni ayting."
    club_server.web_update(targets, "remove_block", names)
    return f"{', '.join(names)}: {_tg_text(targets)} uchun taqiq olib tashlandi."


def web_allow_only(targets, names) -> str:
    if not names:
        return "Qaysi saytlarga ruxsat berishni ayting (masalan: google.com va wikipedia.org)."
    club_server.web_update(targets, "mode", mode="allow")
    club_server.web_update(targets, "add_allow", names)
    return f"{_tg_text(targets)}: faqat {', '.join(names)} ochiladi, qolgan saytlar yopiq."


def web_off(targets="all") -> str:
    club_server.web_update(targets, "clear")
    return f"{_tg_text(targets)}: sayt cheklovi o'chirildi."


def web_list() -> str:
    return club_server.web_summary()


def wall_open() -> str:
    import webbrowser
    cfg = club_server.load_config()
    webbrowser.open(f"http://127.0.0.1:{cfg['port']}/?tab=wall#k={cfg['token']}")
    return "Ekranlar devori ochildi: barcha kompyuterlar ekrani jonli ko'rinadi."


def pack_make() -> str:
    import club_pack
    return club_pack.make_package()


def settings_export() -> str:
    import club_pack
    return club_pack.export_settings()


def demo_start(targets="all") -> str:
    """Admin ekranini hammaga (yoki tanlangan kompyuterlarga) ko'rsatadi; ularning sichqoncha/klaviaturasi o'chadi."""
    ids = club_server.demo_start(targets)
    if not ids:
        return _none(targets)
    who = "hamma ulangan kompyuterlarga" if targets in ("all", ["all"]) else _fmt(ids) + "-kompyuterga"
    return (f"Ekraningiz {who} ko'rsatilyapti ({len(ids)} ta). Ularning sichqoncha va klaviaturasi o'chirildi. "
            "To'xtatish uchun: «ko'rsatishni to'xtat».")


def demo_stop() -> str:
    return "Ekran ko'rsatish to'xtatildi." if club_server.demo_stop() else "Ekran ko'rsatish yoqilmagan edi."


def wake(targets="all") -> str:
    r = club_server.wake(targets)
    parts = []
    if r["sent"]:
        parts.append(f"{_fmt(r['sent'])}-kompyuterga yoqish signali yuborildi (1-2 daqiqada yonadi)")
    if r["online"] and targets not in ("all", ["all"]):
        parts.append(f"{_fmt(r['online'])}-kompyuter allaqachon yoniq")
    if r["no_mac"]:
        parts.append(f"{_fmt(r['no_mac'])}-kompyuterning MAC manzili hali noma'lum (kamida bir marta ulangan bo'lishi kerak)")
    return "; ".join(parts) + "." if parts else "Yoqiladigan kompyuter topilmadi."

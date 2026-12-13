"""Telefondan boshqarish: Telegramdagi "Saqlangan xabarlar" (o'zingiz bilan chat) ga yozgan buyruqni kompyuter bajaradi.

Xavfsizlik:
  - Faqat hisob egasi o'zining "Saqlangan xabarlar" chatiga yoza oladi, boshqa odam buyruq bera olmaydi;
  - sukut bo'yicha O'CHIQ. Kompyuterda "telefondan boshqarishni yoq" deb yoqiladi;
  - buyruq "qora", "q:", "!" yoki "/" bilan boshlanishi kerak (oddiy yozuvlar buyruq emas);
  - faqat quyidagi ruxsat etilgan buyruqlar; xavfli (o'chirish, yopish) har safar "ha" bilan tasdiqlanadi;
  - fayl o'chirish/ko'chirish, ekranni boshqarish, tugma bosish va xabar yuborish telefondan MUMKIN EMAS;
  - soatiga ko'pi bilan 40 buyruq.
Misollar:  qora ekran rasmini yubor | qora batareya | qora ovozni oshir | qora kompyuterni o'chir (so'raydi: ha)"""
import json
import os
import queue
import re
import threading
import time

import paths
import tools_tg
import confirm

FILE = os.path.join(paths.app_dir(), "data", "tg_remote.json")
MARK = "🖥 "
ALLOWED = {
    "battery", "system_status", "computer_info", "time_now", "get_weather", "day_brief", "volume", "brightness", "media",
    "lock_screen", "screen_describe", "read_notes", "add_note", "list_reminders", "remind", "expense_add", "expense_report",
    "expense_undo", "tg_unread", "tg_read", "speed_test", "ip_info", "wifi_info", "heavy_apps", "quick_scan", "diagnose",
    "cancel_shutdown", "calc", "translate", "open_app", "open_any_app", "youtube_play", "find_files", "dark_mode",
    "photo_edit", "memo_add", "memo_find", "memo_list", "club_status", "club_cmd", "club_who", "club_security", "club_open", "club_shot", "story_status", "remote_off",
}
NEED_OK = {"power", "close_app"}          # shu buyruqlar telefonda ham har safar tasdiq so'raydi
SHOT = {"screenshot", "screenshot_send"}
YES = {"ha", "xa", "yes", "y", "ok", "da", "ha."}
_wait = {"q": None}
_hits = []
_lock = threading.Lock()


def _load() -> dict:
    try:
        with open(FILE, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    return {"enabled": bool(d.get("enabled", False))}


def enabled() -> bool:
    return _load()["enabled"]


def set_enabled(on: bool) -> str:
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE, "w", encoding="utf-8") as f:
        json.dump({"enabled": bool(on)}, f)
    if on:
        return ("Telefondan boshqarish yoqildi. Telegramda 'Saqlangan xabarlar' chatiga masalan "
                "'qora ekran rasmini yubor' deb yozing.")
    return "Telefondan boshqarish o'chirildi."


def _parse(text: str):
    t = text.strip()
    m = re.match(r"^(?:qora\s*sha[hx]zoda|qora|q)\s*[:,\-]?\s+(.+)$", t, re.I | re.S) or \
        re.match(r"^[!/]\s*(.+)$", t, re.S) or re.match(r"^q:\s*(.+)$", t, re.I | re.S)
    return m.group(1).strip() if m else None


def _reply(text: str) -> None:
    try:
        tools_tg.send("me", MARK + str(text)[:3500])
    except Exception as e:
        print(f"[Telefon] javob yuborilmadi: {e}")


def _phone_confirm(question: str) -> bool:
    q = queue.Queue()
    _wait["q"] = q
    try:
        _reply(f"❓ {question}\n'ha' deb yozing (60 soniya ichida), aks holda bekor.")
        try:
            ans = q.get(timeout=60)
        except queue.Empty:
            return False
        return ans.strip().lower() in YES
    finally:
        _wait["q"] = None


def _rate_ok() -> bool:
    now = time.time()
    with _lock:
        _hits[:] = [t for t in _hits if now - t < 3600]
        if len(_hits) >= 40:
            return False
        _hits.append(now)
    return True


def _shot() -> None:
    try:
        from PIL import ImageGrab
        import tempfile
        p = os.path.join(tempfile.gettempdir(), f"qora_ekran_{int(time.time())}.png")
        ImageGrab.grab(all_screens=True).save(p)
        tools_tg.send_file("me", p)
        try:
            os.remove(p)
        except OSError:
            pass
    except Exception as e:
        _reply(f"Ekran suratini olib bo'lmadi: {e}")


def on_message(text: str, photo=None) -> None:
    if text.startswith(MARK.strip()):
        return                                   # o'zimizning javobimiz
    if photo:
        try:
            import tools_photo
            tools_photo.set_last(photo)
            if not text.strip() and enabled():
                _reply("Rasm qabul qilindi. Endi yozing: qora rasmni yaxshila | qora fonni olib tashla | qora fonni oq qil | "
                       "qora ramka qo'y | qora rasmga yozuv qo'y: ...")
        except Exception as e:
            print(f"[Telefon] rasm saqlanmadi: {e}")
        if not text.strip():
            return
    q = _wait["q"]
    if q is not None:                            # tasdiq kutilmoqda
        q.put(text)
        return
    cmd = _parse(text)
    if cmd is None:
        return
    if not enabled():
        _reply("Telefondan boshqarish o'chiq. Kompyuterda 'telefondan boshqarishni yoq' deng.")
        return
    if not _rate_ok():
        _reply("Soatiga buyruqlar chegarasi tugadi (40).")
        return
    import router
    routed = router.route(cmd)
    if routed is None:
        try:
            import nlu
            routed = nlu.interpret(cmd)
        except Exception:
            routed = None
    if routed is None:
        _reply("Tushunmadim. Masalan: 'qora ekran rasmini yubor', 'qora batareya'.")
        return
    tool, args = routed
    if tool in SHOT:
        _reply("Ekran suratini yuboryapman...")
        _shot()
        return
    risky = tool in NEED_OK or (tool == "club_cmd" and re.search(r"shutdown|restart|o'chir|qayta", str(args), re.I))
    if tool not in ALLOWED and tool not in NEED_OK:
        _reply(f"Bu buyruq ({tool}) xavfsizlik uchun telefondan ruxsat etilmagan.")
        return
    approved = False
    if risky:
        if not _phone_confirm(f"{cmd} ni bajaraymi?"):
            _reply("Bekor qilindi.")
            return
        approved = True
    confirm.set_thread_handler((lambda _q: True) if approved else _phone_confirm)
    try:
        import brain
        out = brain.run_tool(tool, args)
    except Exception as e:
        out = f"Bajarib bo'lmadi: {type(e).__name__}: {e}"
    finally:
        confirm.set_thread_handler(None)
    _reply(out or "Bajarildi.")
    if tool == "photo_edit":
        try:
            import tools_photo
            res = tools_photo.last_output()
            if res:
                tools_tg.send_file("me", res)
        except Exception as e:
            print(f"[Telefon] natija yuborilmadi: {e}")


def start(announce=None) -> None:
    if not os.path.exists(tools_tg.SESSION + ".session"):
        return

    def go():
        try:
            import tools_photo
            tools_tg.listen_saved(on_message, photo_dir=tools_photo.inbox())
            print("[Telefon] Telegram 'Saqlangan xabarlar' orqali boshqarish tayyor" +
                  (" (YOQILGAN)." if enabled() else " (o'chiq)."))
        except Exception as e:
            print(f"[Telefon] ishga tushmadi: {e}")

    threading.Thread(target=go, daemon=True).start()

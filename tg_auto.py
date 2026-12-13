"""Telegram'ga kelgan xabarlarni kuzatish: kim yozganini ovozda aytadi va (yoqilgan bo'lsa) o'zi javob qaytaradi.

Avtojavob suhbatlashmaydi: har bir odamga 12 soatda BIR MARTA "foydalanuvchi band, xabaringiz yetkaziladi" degan
xabar yuboradi. Matnni o'zingiz o'zgartira olasiz.

Xavfsizlik:
  - faqat shaxsiy chatlar (guruh, kanal, botlarga javob berilmaydi);
  - bitta odamga 12 soatda 1 ta javob, soatiga ko'pi bilan 20 ta;
  - siz o'sha chatda o'zingiz yozayotgan bo'lsangiz (oxirgi 1,5 daqiqada), dastur aralashmaydi.
Sozlamalar: data/tg_auto.json  ({"reply": true, "announce": true, "text": "..."}).
Buyruqlar: "telegramda avtojavobni o'chir / yoq", "telegramda xabar kelsa aytma / ayt",
           "telegramda avtojavob matni: Salom {name}! ..."  ({name} o'rniga ismi qo'yiladi)."""
import json
import os
import threading
import time

import paths
import tools_tg

FILE = os.path.join(paths.app_dir(), "data", "tg_auto.json")
REPLY_GAP = 12 * 3600  # bitta odamga javoblar orasidagi minimal soniya (dastur qayta ochilsa ham eslab qoladi)
MAX_PER_HOUR = 20
USER_ACTIVE = 90     # siz yozgandan keyin shuncha soniya aralashmaymiz

DEFAULT_TEXT = ("Assalomu alaykum, {name}! Men foydalanuvchining shaxsiy yordamchisi Qora Shahzodaman. "
                "Foydalanuvchi hozir band. Qanday muhim xabaringiz bo'lsa, hammasini yozishingiz mumkin, "
                "men unga yetkazib beraman.")

SEEN_FILE = os.path.join(paths.app_dir(), "data", "tg_auto_seen.json")


def _load_seen() -> dict:
    try:
        with open(SEEN_FILE, encoding="utf-8") as f:
            return {str(k): float(v) for k, v in json.load(f).items()}
    except (OSError, ValueError, TypeError):
        return {}


def _save_seen() -> None:
    try:
        os.makedirs(os.path.dirname(SEEN_FILE), exist_ok=True)
        with open(SEEN_FILE, "w", encoding="utf-8") as f:
            json.dump(_last_reply, f)
    except OSError:
        pass


_last_reply = _load_seen()   # chat_id -> vaqt (diskda saqlanadi)
_hour = []         # javob vaqtlari
_last = {}         # oxirgi yozgan odam: chat_id, name, text, ts
_ours = {}         # chat_id -> o'zimiz yuborgan matnlar
_lock = threading.Lock()


def _load() -> dict:
    try:
        with open(FILE, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    return {"reply": bool(d.get("reply", True)), "announce": bool(d.get("announce", True)),
            "text": (d.get("text") or DEFAULT_TEXT)}


def _save(d: dict) -> None:
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def set_reply(on: bool) -> str:
    d = _load()
    d["reply"] = on
    _save(d)
    if on:
        return "Telegram avtojavobi yoqildi. Yozganlarga bir marta 'Neo band' deb javob beraman va sizga aytaman."
    return "Telegram avtojavobi o'chirildi. Endi faqat kim yozganini aytaman."


def set_text(text: str) -> str:
    text = (text or "").strip()[:500]
    if not text:
        return "Javob matnini ham ayting, masalan: telegramda avtojavob matni: Salom {name}! Neo band."
    d = _load()
    d["text"] = text
    _save(d)
    return "Avtojavob matnini saqladim."


def set_announce(on: bool) -> str:
    d = _load()
    d["announce"] = on
    _save(d)
    return "Telegramga xabar kelganda aytaman." if on else "Telegram xabarlari haqida endi ovozda aytmayman."


def _may_reply(chat_id) -> bool:
    now = time.time()
    with _lock:
        _hour[:] = [t for t in _hour if now - t < 3600]
        key = str(chat_id)
        if len(_hour) >= MAX_PER_HOUR or now - _last_reply.get(key, 0) < REPLY_GAP:
            return False
        _last_reply[key] = now
        _hour.append(now)
        _save_seen()
    return True


def _user_is_active(history, chat_id) -> bool:
    """Oxirgi 10 daqiqada siz o'zingiz (dastur emas) shu chatda yozganmisiz."""
    ours = _ours.get(chat_id, set())
    for m in history:
        if m["out"] and m["age"] < USER_ACTIVE and m["text"] not in ours:
            return True
    return False


def _handle(announce):
    def handler(chat_id, name, text, has_text):
        _last.update(chat_id=chat_id, name=name, text=text, ts=time.time())
        cfg = _load()
        short = text if len(text) <= 150 else text[:150] + "..."
        if cfg["announce"]:
            try:
                announce(f"{name} sizga Telegramda xabar yozdi: {short}")
            except Exception:
                pass
        if not cfg["reply"] or not has_text:
            return
        try:
            history = tools_tg.context(chat_id, 6)
            if _user_is_active(history, chat_id):
                print(f"[Telegram avtojavob] {name}: o'tkazib yubordim, siz hozirgina shu chatda yozgansiz.")
                return
            if not _may_reply(chat_id):
                print(f"[Telegram avtojavob] {name}: o'tkazib yubordim, unga yaqinda javob berilgan (12 soatda 1 marta).")
                return
            first = name.split()[0] if name.split() else name
            try:
                reply = cfg["text"].format(name=first)
            except (KeyError, IndexError, ValueError):
                reply = cfg["text"]
            tools_tg.send(chat_id, reply)
            _ours.setdefault(chat_id, set()).add(reply)
            if cfg["announce"]:
                announce(f"{first} ga foydalanuvchi band deb javob berdim.")
        except Exception as e:
            print(f"[Telegram avtojavob] xato: {type(e).__name__}: {e}")

    return handler


def start(announce) -> None:
    """Kuzatuvni fonda ishga tushiradi. Telegram sozlanmagan bo'lsa, jim o'tadi."""
    if not os.path.exists(tools_tg.SESSION + ".session"):
        return

    def go():
        try:
            tools_tg.listen(_handle(announce))
            print("[Telegram] kelgan xabarlar kuzatilmoqda.")
        except Exception as e:
            print(f"[Telegram] kuzatuv yoqilmadi: {e}")

    threading.Thread(target=go, daemon=True).start()


def last() -> dict:
    """Sizga oxirgi yozgan odam (dastur ishga tushgandan beri)."""
    return dict(_last)

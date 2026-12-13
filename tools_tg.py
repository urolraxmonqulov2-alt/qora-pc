"""Telegram'ni rasmiy API (Telethon) orqali boshqarish: xabar yuborish, o'qish, fayl jo'natish.

Xavfsizlik qoidalari:
  - xabar va fayl yuborish har doim brain.py da tasdiq bilan bajariladi;
  - xabarlar o'chirilmaydi, guruh/kanal boshqaruvi yo'q;
  - kirish fayli (qora_tg.session) hisobingizga to'liq kirish beradi: uni hech kimga bermang va
    GitHub'ga yuklamang (.gitignore da *.session bor).

Bir martalik sozlash: README yoki tg_login.py ichidagi ko'rsatmaga qarang."""
import asyncio
import difflib
import os
import threading

import paths
from ears import normalize

SESSION = os.path.join(paths.app_dir(), "qora_tg")  # Telethon .session qo'shadi
SETUP_HELP = (
    "Telegram sozlanmagan. my.telegram.org dan API kalit olib, .env fayliga TG_API_ID va TG_API_HASH "
    "yozing, so'ng terminalda python tg_login.py ni ishga tushiring."
)


class TgError(Exception):
    """Foydalanuvchiga aytiladigan xato matni."""


_loop = None
_client = None
_lock = threading.Lock()


def _env(name: str):
    val = os.environ.get(name)
    if val:
        return val.strip()
    try:
        with open(os.path.join(paths.app_dir(), ".env"), encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip() == name:
                        return v.strip().strip('"').strip("'") or None
    except OSError:
        pass
    return None


def _ensure_loop():
    global _loop
    with _lock:
        if _loop is None:
            _loop = asyncio.new_event_loop()
            threading.Thread(target=_loop.run_forever, daemon=True).start()
    return _loop


def _run(coro, timeout: int = 40):
    fut = asyncio.run_coroutine_threadsafe(coro, _ensure_loop())
    try:
        return fut.result(timeout)
    except TgError:
        raise
    except Exception as e:
        name = type(e).__name__
        if name in ("FloodWaitError",):
            raise TgError("Telegram biroz kutishni so'rayapti, keyinroq urinib ko'ring.")
        if name in ("AuthKeyUnregisteredError", "SessionRevokedError", "UnauthorizedError"):
            raise TgError("Telegram kirishi bekor bo'lgan. python tg_login.py ni qayta ishga tushiring.")
        if isinstance(e, (TimeoutError, asyncio.TimeoutError)) or name == "TimeoutError":
            raise TgError("Telegram javob bermadi, internetni tekshiring.")
        if isinstance(e, (OSError, ConnectionError)):
            raise TgError("Telegram'ga ulanib bo'lmadi, internetni tekshiring.")
        print(f"[Telegram] {name}: {e}")
        if name == "OperationalError" or "locked" in str(e).lower():
            raise TgError("Telegram sessiya fayli band. Dasturning boshqa nusxasi ochiq bo'lishi mumkin: "
                          "hamma Qora Shahzoda oynalarini yoping va bittasini qayta oching.")
        raise TgError(f"Telegram xatosi: {name}")


_alock = None


async def _get_client():
    global _client, _alock
    try:
        from telethon import TelegramClient
    except ImportError:
        raise TgError("Telegram uchun telethon kutubxonasi kerak. Terminalda: pip install telethon")
    api_id, api_hash = _env("TG_API_ID"), _env("TG_API_HASH")
    if not api_id or not api_hash or not api_id.isdigit():
        raise TgError(SETUP_HELP)
    if _alock is None:
        _alock = asyncio.Lock()
    async with _alock:  # kuzatuvchi va buyruqlar bir vaqtda ulanishga urinmasin
        if _client is None:
            _client = TelegramClient(SESSION, int(api_id), api_hash)
        if not _client.is_connected():
            await _client.connect()
        if not await _client.is_user_authorized():
            raise TgError("Telegram'ga kirilmagan. Terminalda python tg_login.py ni ishga tushiring.")
        return _client


def _match(query: str, dialogs):
    """Nomi eng mos chatni topadi: [(dialog_id, nom)]."""
    q = normalize(query)
    qt = q.split()
    best, best_score = None, 0.0
    for d in dialogs:
        name = normalize(d.name or "")
        if not name:
            continue
        nt = name.split()
        if q == name:
            score = 1.0
        elif qt and all(any(w.startswith(t) for w in nt) for t in qt):
            score = 0.9
        else:
            score = difflib.SequenceMatcher(None, q, name).ratio()
            if qt and nt:
                score = max(score, difflib.SequenceMatcher(None, qt[0], nt[0]).ratio() * 0.9)
        if score > best_score:
            best, best_score = d, score
    return (best, best_score) if best is not None and best_score >= 0.6 else (None, best_score)


# ---------------------------------------------------------------- ochiq funksiyalar
def find_chat(name: str):
    """(chat_id, ko'rsatiladigan nom) qaytaradi. Topilmasa TgError."""
    n = normalize(name)
    if n in ("saqlangan", "saqlanganlar", "o'zim", "ozim", "o'zimga", "ozimga", "saved", "me"):
        _run(_get_client())
        return "me", "Saqlangan xabarlar"

    async def go():
        c = await _get_client()
        dialogs = await c.get_dialogs(limit=300)
        d, _ = _match(name, dialogs)
        return (d.id, d.name) if d else None

    res = _run(go())
    if not res:
        raise TgError(f"Telegramda '{name}' nomli chat topilmadi.")
    return res


def send(chat_id, text: str) -> str:
    async def go():
        c = await _get_client()
        await c.send_message(chat_id, text)

    _run(go())
    return "Xabar yuborildi."


def send_file(chat_id, path: str) -> str:
    async def go():
        c = await _get_client()
        await c.send_file(chat_id, path)

    _run(go(), timeout=180)
    return "Fayl yuborildi."


def unread() -> str:
    async def go():
        c = await _get_client()
        dialogs = await c.get_dialogs(limit=100)
        return [(d.name, d.unread_count) for d in dialogs if d.unread_count and not getattr(d, "archived", False)]

    items = _run(go())
    if not items:
        return "O'qilmagan xabar yo'q."
    total = sum(n for _, n in items)
    top = ", ".join(f"{name} ({n})" for name, n in items[:5])
    more = f" va yana {len(items) - 5} ta chat" if len(items) > 5 else ""
    return f"{total} ta o'qilmagan xabar bor: {top}{more}."


def read_last(chat_id, display: str, n: int = 3) -> str:
    async def go():
        c = await _get_client()
        msgs = await c.get_messages(chat_id, limit=n)
        out = []
        for m in reversed(list(msgs)):
            if m.message:
                body = m.message
            elif m.photo:
                body = "[rasm]"
            elif m.voice:
                body = "[ovozli xabar]"
            elif m.file:
                body = "[fayl]"
            else:
                body = "[boshqa]"
            out.append(("Siz" if m.out else display, body[:300]))
        return out

    items = _run(go())
    if not items:
        return f"{display} bilan yozishma yo'q."
    return "; ".join(f"{who}: {txt}" for who, txt in items) + "."


# ---------------------------------------------------------------- kelgan xabarlarni kuzatish
def listen(handler) -> None:
    """Shaxsiy chatga kelgan har bir xabar uchun handler(chat_id, nom, matn, matnli_mi)
    alohida oqimda chaqiriladi. Guruh, kanal va botlar o'tkazib yuboriladi."""

    async def go():
        from telethon import events

        c = await _get_client()

        @c.on(events.NewMessage(incoming=True))
        async def _on_new(event):
            try:
                if not event.is_private:
                    return
                sender = await event.get_sender()
                if sender is None or getattr(sender, "bot", False) or getattr(sender, "is_self", False):
                    return
                if getattr(sender, "id", 0) == 777000:  # Telegram xizmat xabarlari
                    return
                name = " ".join(x for x in (getattr(sender, "first_name", None), getattr(sender, "last_name", None)) if x)
                name = name or getattr(sender, "username", None) or "Noma'lum odam"
                if event.raw_text:
                    text, has_text = event.raw_text, True
                else:
                    text = "[rasm]" if event.photo else "[ovozli xabar]" if event.voice else "[fayl]" if event.file else "[xabar]"
                    has_text = False
                threading.Thread(target=handler, args=(event.chat_id, name, text, has_text), daemon=True).start()
            except Exception:
                pass

    _run(go(), timeout=60)


def listen_saved(handler, photo_dir=None) -> None:
    """"Saqlangan xabarlar" (o'zingiz bilan chat) ga yozilgan har bir matn/rasm uchun handler(matn, rasm_yo'li)
    alohida oqimda chaqiriladi. Telefondan shu chatga faqat hisob egasi yoza oladi."""

    async def go():
        from telethon import events

        c = await _get_client()

        @c.on(events.NewMessage(chats="me"))
        async def _on_saved(event):
            try:
                txt = event.raw_text or ""
                path = None
                if event.photo and photo_dir:
                    os.makedirs(photo_dir, exist_ok=True)
                    path = await event.download_media(file=os.path.join(photo_dir, f"tg_{event.id}.jpg"))
                if txt or path:
                    threading.Thread(target=handler, args=(txt, path), daemon=True).start()
            except Exception:
                pass

    _run(go(), timeout=60)


def context(chat_id, n: int = 6):
    """Oxirgi n xabar: [{'out': bool, 'text': str, 'age': soniya}] (eskidan yangiga)."""
    from datetime import datetime, timezone

    async def go():
        c = await _get_client()
        msgs = await c.get_messages(chat_id, limit=n)
        now = datetime.now(timezone.utc)
        out = []
        for m in reversed(list(msgs)):
            if not (m.message or m.photo or m.voice or m.file):
                continue
            out.append({"out": bool(m.out), "text": (m.message or "[rasm/fayl]")[:300],
                        "age": (now - m.date).total_seconds()})
        return out

    return _run(go())

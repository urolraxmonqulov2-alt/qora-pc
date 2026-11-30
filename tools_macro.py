"""Makroslar: tugmalar ketma-ketligini aniq vaqt bilan tez bosadi (o'yin kombolari, takrorlanadigan ishlar).

Yozilishi (bo'shliq bilan ajratiladi):
  d f 1 2            -> ketma-ket bosadi
  ctrl+s             -> birga bosadi
  w200               -> 200 millisekund kutadi
  h:d:300            -> d tugmasini 300 ms bosib ushlaydi; h:w+a:800 -> w va a ni birga ushlaydi
  x3(d f)            -> ichidagini 3 marta takrorlaydi (yig'ma qavs yo'q, oddiy qavs)
Esc bosib tursangiz makros to'xtaydi.
O'yinlar uchun tugmalar skan-kod bilan yuboriladi (oddiy usul o'yinlarda ishlamaydi).
Onlayn o'yinlarda makros ishlatish qoidabuzarlik bo'lishi mumkin, faqat yakka o'yinda sinang."""
import json
import os
import re
import sys
import time

import paths
import tools_agent
import tools_pc

IS_WIN = sys.platform == "win32"
GAP_MS = 55          # tugmalar orasidagi sukut bo'yicha pauza
HOLD_MS = 40         # tugma bosib turish vaqti
MAX_STEPS = 400
FILE = os.path.join(paths.app_dir(), "data", "macros.json")
EXTENDED = {"up", "down", "left", "right", "insert", "delete", "del", "home", "end", "pageup", "pagedown"}


def _load() -> dict:
    try:
        with open(FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def names() -> list:
    return list(_load().keys())


# ---------------------------------------------------------------- tahlil
def _norm_key(k: str) -> str:
    return tools_agent.KEY_ALIASES.get(k, k)


def parse(seq: str):
    """Matnni qadamlar ro'yxatiga aylantiradi: ('press', [keys]), ('wait', ms), ('hold', key, ms).
    Xato bo'lsa ValueError."""
    seq = seq.lower().strip()
    # x3(d f) -> takrorlash
    m = re.search(r"x(\d{1,2})\(([^()]*)\)", seq)
    while m:
        seq = seq[:m.start()] + " ".join([m.group(2)] * int(m.group(1))) + seq[m.end():]
        m = re.search(r"x(\d{1,2})\(([^()]*)\)", seq)
    steps = []
    for tok in [t for t in re.split(r"[\s,]+", seq) if t]:
        w = re.fullmatch(r"w(\d{1,5})", tok)
        h = re.fullmatch(r"h:([a-z0-9+]+):(\d{1,5})", tok)
        if w:
            steps.append(("wait", int(w.group(1))))
        elif h:
            keys = [_norm_key(k) for k in h.group(1).split("+") if k]
            for k in keys:
                if k not in tools_agent.VK:
                    raise ValueError(f"'{k}' degan tugmani bilmayman")
            if not keys:
                raise ValueError("bo'sh tugma")
            steps.append(("hold", keys, int(h.group(2))))
        else:
            keys = [_norm_key(k) for k in tok.split("+") if k]
            for k in keys:
                if k not in tools_agent.VK:
                    raise ValueError(f"'{k}' degan tugmani bilmayman")
            if not keys:
                raise ValueError("bo'sh tugma")
            steps.append(("press", keys))
        if len(steps) > MAX_STEPS:
            raise ValueError("makros juda uzun")
    if not steps:
        raise ValueError("makros bo'sh")
    return steps


# ---------------------------------------------------------------- tugma yuborish (skan-kod bilan)
def _send_scan(key: str, up: bool):
    import ctypes
    from ctypes import wintypes

    vk = tools_agent.VK[key]
    scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
    flags = 0x0008 | (0x0002 if up else 0)  # SCANCODE, KEYUP
    if key in EXTENDED:
        flags |= 0x0001

    class KI(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class MI(ctypes.Structure):  # INPUT birlashmasi kattaligi to'g'ri bo'lishi uchun
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class U(ctypes.Union):
        _fields_ = [("ki", KI), ("mi", MI)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", U)]

    inp = INPUT(type=1, u=U(ki=KI(0, scan, flags, 0, 0)))
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def _sleep(ms: int) -> bool:
    """Kutadi; Esc bosilsa False qaytaradi."""
    end = time.perf_counter() + ms / 1000
    while time.perf_counter() < end:
        if tools_agent.esc_pressed():
            return False
        time.sleep(0.004)
    return True


def _execute(steps) -> bool:
    for st in steps:
        if tools_agent.esc_pressed():
            return False
        if st[0] == "wait":
            if not _sleep(st[1]):
                return False
        elif st[0] == "hold":
            for k in st[1]:
                _send_scan(k, False)
            ok = _sleep(st[2])
            for k in reversed(st[1]):
                _send_scan(k, True)
            if not ok or not _sleep(GAP_MS):
                return False
        else:
            keys = st[1]
            for k in keys:
                _send_scan(k, False)
            if not _sleep(HOLD_MS):
                for k in reversed(keys):
                    _send_scan(k, True)
                return False
            for k in reversed(keys):
                _send_scan(k, True)
            if not _sleep(GAP_MS):
                return False
    return True


# ---------------------------------------------------------------- ochiq funksiyalar
def add(name: str, seq: str) -> str:
    name = re.sub(r"[^a-z0-9']", "", name.lower())
    if not name:
        return "Makrosga nom bering, masalan: makros qo'sh kombo1 d f 1 2"
    try:
        parse(seq)
    except ValueError as e:
        return f"Makros yozilmadi: {e}."
    data = _load()
    data[name] = seq.strip()
    _save(data)
    return f"'{name}' makrosi saqlandi. Ishga tushirish: «{name} bajar»."


def remove(name: str) -> str:
    data = _load()
    if name not in data:
        return f"'{name}' nomli makros yo'q."
    del data[name]
    _save(data)
    return f"'{name}' makrosi o'chirildi."


def listing() -> str:
    data = _load()
    if not data:
        return "Makros yo'q. Yaratish: makros qo'sh kombo1 d f 1 2"
    return "Makroslar: " + "; ".join(f"{k}: {v}" for k, v in list(data.items())[:8]) + "."


def run(name: str, delay: float = 3.0) -> str:
    """Makrosni bajaradi. delay: o'yin oynasini oldinga chiqarish uchun kutish (soniya)."""
    if not IS_WIN:
        return tools_pc._need_windows()
    seq = _load().get(name)
    if not seq:
        return f"'{name}' nomli makros yo'q."
    try:
        steps = parse(seq)
    except ValueError as e:
        return f"Makros buzilgan: {e}."
    if delay:
        if not _sleep(int(delay * 1000)):
            return "To'xtatdim."
    ok = _execute(steps)
    return "Makros bajarildi." if ok else "Makros to'xtatildi."

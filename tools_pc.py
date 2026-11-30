"""Kompyuterni boshqarish: ilovalarni ochish/yopish, yorqinlik, media, ekran surati,
fayl va papkalar, diktant (matn yozish).

Xavfsizlik qoidalari:
  - fayllar faqat shaxsiy papkalar ichida (Ish stoli, Hujjatlar, Yuklamalar, Rasmlar, Video, Musiqa);
  - o'chirish faqat Savatchaga (qaytarib olsa bo'ladi) va faqat tasdiqdan keyin;
  - papkalar o'chirilmaydi; tizim jarayonlari yopilmaydi;
  - ilova "yopish" muloyim: oynaga "yop" signali yuboriladi, saqlanmagan ishni so'raydi."""
import ctypes
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from ctypes import wintypes

from ears import normalize

IS_WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WIN else 0


# ---------------------------------------------------------------- umumiy yordamchilar
def _ps(command: str, timeout: int = 25, env=None) -> str:
    """PowerShell buyrug'ini oynasiz ishga tushiradi va natijasini matn qilib qaytaradi."""
    full = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + command
    r = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", full],
        capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW,
        encoding="utf-8", errors="replace", env=env,
    )
    return (r.stdout or "").strip()


def _need_windows() -> str:
    return "Bu buyruq faqat Windows'da ishlaydi."


# ---------------------------------------------------------------- ILOVALAR
# Aytilishi -> Windows'dagi nomi (bir nechta variant bo'lishi mumkin)
APP_ALIASES = {
    "xrom": ["chrome"], "hrom": ["chrome"], "chrome": ["chrome"],
    "fotoshop": ["photoshop"], "photoshop": ["photoshop"], "fatashop": ["photoshop"],
    "fotashop": ["photoshop"], "avtokad": ["autocad"], "avtocad": ["autocad"], "avtocard": ["autocad"],
    "autocad": ["autocad"], "avtokard": ["autocad"],
    "vord": ["word"], "word": ["word"],
    "eksel": ["excel"], "exsel": ["excel"], "excel": ["excel"],
    "paverpoynt": ["powerpoint"], "pauerpoynt": ["powerpoint"],
    "diskord": ["discord"], "zum": ["zoom"], "spotifay": ["spotify"],
    "kalkulyator": ["calculator", "kalkulyator"], "kalkulator": ["calculator", "kalkulyator"],
    "hisoblagich": ["calculator", "kalkulyator"],
    "bloknot": ["notepad", "bloknot"], "daftar": ["notepad", "bloknot"],
    "kamera": ["camera", "kamera"], "sozlamalar": ["settings", "sozlamalar", "parametrlar"],
    "parametrlar": ["settings", "parametrlar", "sozlamalar"],
    "provodnik": ["file explorer", "explorer"], "fayllar": ["file explorer", "explorer"],
    "vlc": ["vlc"], "steam": ["steam"], "skayp": ["skype"], "viber": ["viber"],
    "vatsap": ["whatsapp"], "uotsap": ["whatsapp"], "instagram": ["instagram"],
}
# Oynasi/jarayoni nomi: ilova -> jarayon nomi bo'laklari
PROC_HINTS = {
    "word": ["winword"], "excel": ["excel"], "powerpoint": ["powerpnt"],
    "calculator": ["calculator", "calculatorapp", "win32calc"], "kalkulyator": ["calculator", "calculatorapp"],
    "notepad": ["notepad"], "bloknot": ["notepad"], "chrome": ["chrome"], "telegram": ["telegram"],
    "photoshop": ["photoshop"], "autocad": ["acad"], "discord": ["discord"], "zoom": ["zoom"], "spotify": ["spotify"],
    "camera": ["windowscamera"], "settings": ["systemsettings"], "vlc": ["vlc"],
    "whatsapp": ["whatsapp"], "viber": ["viber"], "skype": ["skype"], "steam": ["steam"],
}
# Hech qachon yopilmaydigan jarayonlar
PROTECTED = {
    "explorer", "python", "pythonw", "dwm", "csrss", "winlogon", "services", "svchost",
    "system", "lsass", "smss", "wininit", "taskmgr", "searchhost", "startmenuexperiencehost",
    "shellexperiencehost", "textinputhost", "applicationframehost",
}
OWN_WINDOW_MARKS = ("qora shahzoda",)
BROWSERS = {"chrome", "msedge", "firefox", "opera", "brave", "vivaldi", "browser", "iexplore"}

_catalog = None  # {"Ilova nomi": "AppID"}


def _load_catalog() -> dict:
    """Start menyudagi barcha ilovalar (oddiy va Do'kon ilovalari)."""
    global _catalog
    if _catalog is not None:
        return _catalog
    items = {}
    if IS_WIN:
        try:
            out = _ps("Get-StartApps | ConvertTo-Json -Compress", timeout=40)
            data = json.loads(out) if out else []
            if isinstance(data, dict):
                data = [data]
            for d in data:
                if d.get("Name") and d.get("AppID"):
                    items[d["Name"]] = d["AppID"]
        except Exception as e:
            print(f"[Ilovalar] ro'yxat olinmadi: {type(e).__name__}: {e}")
    _catalog = items
    return items


def _query_variants(name: str) -> list:
    q = normalize(name)
    variants = [q]
    for word in q.split():
        for alt in APP_ALIASES.get(word, []):
            if alt not in variants:
                variants.append(alt)
    return variants


def _best_app(name: str, catalog: dict):
    """Eng mos ilova (nomi, AppID) yoki None."""
    names = {normalize(n): n for n in catalog}
    for q in _query_variants(name):
        if not q:
            continue
        if q in names:                                        # to'liq mos
            return names[q], catalog[names[q]]
    for q in _query_variants(name):
        toks = q.split()
        hits = [n for n in names if toks and all(t in n for t in toks)]  # barcha so'z ichida
        if hits:
            best = min(hits, key=len)                          # eng qisqa nom = eng aniq
            return names[best], catalog[names[best]]
    for q in _query_variants(name):
        close = difflib.get_close_matches(q, list(names), n=1, cutoff=0.62)
        if close:
            return names[close[0]], catalog[names[close[0]]]
    return None


def open_any_app(name: str) -> str:
    if not IS_WIN:
        return _need_windows()
    name = (name or "").strip()
    if not name:
        return "Qaysi ilovani ochay, xo'jayin?"
    hit = _best_app(name, _load_catalog())
    if hit:
        title, app_id = hit
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"], creationflags=NO_WINDOW)
        return f"{title} ochildi."
    exe = shutil.which(name.replace(" ", ""))
    if exe:
        subprocess.Popen([exe], creationflags=NO_WINDOW)
        return f"{name} ochildi."
    return f"'{name}' degan ilova topilmadi."


def _top_windows():
    """Ko'rinadigan oynalar: [(hwnd, pid, sarlavha, jarayon_nomi)]."""
    import psutil

    user32 = ctypes.windll.user32
    found = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n > 0:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                try:
                    pname = psutil.Process(pid.value).name()
                except Exception:
                    pname = ""
                found.append((hwnd, pid.value, buf.value, pname))
        return True

    user32.EnumWindows(proto(cb), 0)
    return found


def close_app(name: str) -> str:
    if not IS_WIN:
        return _need_windows()
    q_words = []
    for v in _query_variants(name):
        q_words.append(v)
        for w in v.split():
            q_words.extend(PROC_HINTS.get(w, []))
    q_words = [w for w in dict.fromkeys(q_words) if w]
    if not q_words:
        return "Qaysi ilovani yopay, xo'jayin?"
    me = os.getpid()
    closed, titles = 0, []
    for hwnd, pid, title, pname in _top_windows():
        stem = normalize(os.path.splitext(pname)[0])
        if pid == me or stem in PROTECTED:
            continue
        if any(m in title.lower() for m in OWN_WINDOW_MARKS):
            continue
        if stem in BROWSERS:
            # Brauzerni faqat nomi bilan yopamiz. Sarlavhasi bo'yicha emas: aks holda
            # "youtube ni yop" boshqa varaqlari bilan butun brauzer oynasini yopib yuborardi.
            hit = any(w in stem for w in q_words)
        else:
            hay = f"{stem} {normalize(title)}"
            hit = any(w in hay for w in q_words) or any(
                difflib.SequenceMatcher(None, w, stem).ratio() >= 0.8 for w in q_words
            )
        if hit:
            ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE: muloyim yopish
            closed += 1
            titles.append(title[:40])
    if not closed:
        return f"Ochiq '{name}' oynasi topilmadi."
    return f"{name} yopildi." if closed == 1 else f"{name}: {closed} ta oyna yopildi."


# ---------------------------------------------------------------- YORQINLIK, MEDIA, EKRAN
def brightness(action: str, value=None) -> str:
    if not IS_WIN:
        return _need_windows()
    try:
        cur = _ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness")
        cur = int(cur.split()[0])
    except Exception:
        return "Bu ekran yorqinligini boshqarib bo'lmadi (tashqi monitor bo'lishi mumkin)."
    if action == "info":
        return f"Yorqinlik hozir {cur} foiz."
    if action == "up":
        new = cur + 20
    elif action == "down":
        new = cur - 20
    else:
        new = int(value if value is not None else cur)
    new = max(5, min(100, new))
    try:
        _ps(f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods).WmiSetBrightness(1,{new})")
    except Exception:
        return "Yorqinlikni o'zgartirib bo'lmadi."
    return f"Yorqinlik {new} foiz qilindi."


MEDIA_KEYS = {"play_pause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2}
MEDIA_MSG = {"play_pause": "Bajarildi (pauza yoki davom).", "next": "Keyingisiga o'tdim.",
             "prev": "Oldingisiga qaytdim.", "stop": "To'xtatdim."}


def media(action: str) -> str:
    if not IS_WIN:
        return _need_windows()
    vk = MEDIA_KEYS.get(action)
    if not vk:
        return "Bunday media buyrug'i yo'q."
    u = ctypes.windll.user32
    u.keybd_event(vk, 0, 0, 0)
    u.keybd_event(vk, 0, 2, 0)
    return MEDIA_MSG[action]


def lock_screen() -> str:
    if not IS_WIN:
        return _need_windows()
    ctypes.windll.user32.LockWorkStation()
    return "Ekran qulflandi."


def screenshot() -> str:
    try:
        from PIL import ImageGrab
    except ImportError:
        return "Ekran surati uchun Pillow kutubxonasi kerak."
    folder = known_dirs().get("Pictures") or os.path.expanduser("~")
    path = os.path.join(folder, time.strftime("Qora_Shahzoda_ekran_%Y%m%d_%H%M%S.png"))
    try:
        ImageGrab.grab(all_screens=True).save(path)
    except Exception as e:
        return f"Ekran suratini olib bo'lmadi: {e}"
    return "Ekran surati Rasmlar papkasiga saqlandi."


# ---------------------------------------------------------------- FAYL VA PAPKALAR
FOLDER_GUIDS = {
    "Desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "Documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "Downloads": "{374DE290-123F-4565-9164-67FD5FB0A9AE}",
    "Pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "Videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
    "Music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
}
FOLDER_UZ = {"Desktop": "Ish stoli", "Documents": "Hujjatlar", "Downloads": "Yuklamalar",
             "Pictures": "Rasmlar", "Videos": "Video", "Music": "Musiqa"}
_dirs_cache = None


def known_dirs() -> dict:
    """Shaxsiy papkalarning haqiqiy joyi (OneDrive'ga ko'chirilgan bo'lsa ham)."""
    global _dirs_cache
    if _dirs_cache is not None:
        return _dirs_cache
    out = {}
    if IS_WIN:
        try:
            class GUID(ctypes.Structure):
                _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

            for key, guid_s in FOLDER_GUIDS.items():
                guid = GUID()
                ctypes.windll.ole32.CLSIDFromString(guid_s, ctypes.byref(guid))
                ptr = ctypes.c_wchar_p()
                if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ptr)) == 0:
                    out[key] = ptr.value
                    ctypes.windll.ole32.CoTaskMemFree(ptr)
        except Exception:
            out = {}
    home = os.path.expanduser("~")
    for key in FOLDER_GUIDS:
        out.setdefault(key, os.path.join(home, key))
    _dirs_cache = {k: v for k, v in out.items() if os.path.isdir(v)}
    return _dirs_cache


def _uz_name(path: str) -> str:
    rp = os.path.realpath(path)
    for key, d in known_dirs().items():
        if rp.startswith(os.path.realpath(d)):
            return FOLDER_UZ.get(key, key)
    return "papka"


def _is_safe_file(path: str) -> bool:
    """Faqat shaxsiy papkalar ichidagi oddiy fayl."""
    rp = os.path.realpath(path)
    if not os.path.isfile(rp):
        return False
    return any(rp.startswith(os.path.realpath(d) + os.sep) for d in known_dirs().values())


def open_folder(key: str) -> str:
    d = known_dirs().get(key)
    if not d:
        return "Bu papka topilmadi."
    if not IS_WIN:
        return _need_windows()
    os.startfile(d)  # noqa: S606
    return f"{FOLDER_UZ.get(key, key)} papkasi ochildi."


SKIP_DIRS = {".git", "node_modules", "__pycache__", "appdata", ".venv", "venv", "site-packages"}


def find_files(query: str, limit: int = 8, max_seconds: float = 4.0) -> list:
    """Nomiga ko'ra fayl qidiradi. Eng mosi birinchi: to'liq, boshlanishi, ichida."""
    toks = [t for t in normalize(query).split() if t]
    if not toks:
        return []
    q = " ".join(toks)
    start = time.time()
    scored = []
    for base in known_dirs().values():
        base_depth = base.rstrip(os.sep).count(os.sep)
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in SKIP_DIRS]
            if root.count(os.sep) - base_depth >= 4:
                dirs[:] = []
            for fn in files:
                stem = normalize(os.path.splitext(fn)[0])
                full = f"{stem} {normalize(os.path.splitext(fn)[1])}"
                if not all(t in full for t in toks):
                    continue
                score = 0 if stem == q else 1 if stem.startswith(q) else 2
                p = os.path.join(root, fn)
                try:
                    scored.append((score, -os.path.getmtime(p), p))
                except OSError:
                    pass
            if time.time() - start > max_seconds:
                break
    scored.sort()
    return [p for _, _, p in scored[:limit]]


def find_files_msg(query: str) -> str:
    res = find_files(query, limit=3)
    if not res:
        return f"'{query}' nomli fayl topilmadi."
    parts = [f"{os.path.basename(p)} ({_uz_name(p)})" for p in res]
    return "Topdim: " + ", ".join(parts) + "."


def resolve_file(query: str):
    res = [p for p in find_files(query, limit=1) if _is_safe_file(p)]
    return res[0] if res else None


def open_file(query: str) -> str:
    p = resolve_file(query)
    if not p:
        return f"'{query}' nomli fayl topilmadi."
    if not IS_WIN:
        return _need_windows()
    os.startfile(p)  # noqa: S606
    return f"{os.path.basename(p)} ochildi."


def recycle_file(path: str) -> str:
    """Faylni Savatchaga tashlaydi (qaytarib olsa bo'ladi)."""
    if not _is_safe_file(path):
        return "Bu faylni o'chirishga ruxsat yo'q."
    if not IS_WIN:
        return _need_windows()
    env = dict(os.environ, QS_PATH=path)
    _ps("Add-Type -AssemblyName Microsoft.VisualBasic; "
        "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($env:QS_PATH,"
        "'OnlyErrorDialogs','SendToRecycleBin')", env=env)
    if os.path.exists(path):
        return "Faylni o'chirib bo'lmadi."
    return f"{os.path.basename(path)} Savatchaga tashlandi."


def move_file(path: str, folder_key: str) -> str:
    dest = known_dirs().get(folder_key)
    if not dest or not _is_safe_file(path):
        return "Bu faylni ko'chirishga ruxsat yo'q."
    name = os.path.basename(path)
    target = os.path.join(dest, name)
    stem, ext = os.path.splitext(name)
    n = 2
    while os.path.exists(target):  # mavjud faylni ustidan yozmaymiz
        target = os.path.join(dest, f"{stem} ({n}){ext}")
        n += 1
    shutil.move(path, target)
    return f"{os.path.basename(target)} {FOLDER_UZ.get(folder_key, folder_key)} papkasiga ko'chirildi."


# ---------------------------------------------------------------- MATN YOZISH VA DIKTANT
_U32, _U16, _I32 = ctypes.c_uint32, ctypes.c_uint16, ctypes.c_int32  # Windows o'lchamlari (DWORD/WORD/LONG)


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", _U16), ("wScan", _U16), ("dwFlags", _U32), ("time", _U32), ("dwExtraInfo", ctypes.c_size_t)]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", _I32), ("dy", _I32), ("mouseData", _U32), ("dwFlags", _U32), ("time", _U32),
                ("dwExtraInfo", ctypes.c_size_t)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", _U32), ("wParamL", _U16), ("wParamH", _U16)]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", _U32), ("u", _INPUT_UNION)]


MAX_TYPE_CHARS = 2000
_dictation = False


def _send_key(vk=0, scan=0, flags=0):
    inp = _INPUT(type=1, u=_INPUT_UNION(ki=_KEYBDINPUT(vk, scan, flags, 0, 0)))
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def type_text(text: str) -> str:
    """Hozir ochiq turgan oynaga matn yozadi (har qanday harf, o'zbekcha ham)."""
    if not IS_WIN:
        return _need_windows()
    text = (text or "")[:MAX_TYPE_CHARS]
    if not text.strip():
        return "Nima yozay, xo'jayin?"
    for ch in text:
        if ch == "\n":
            _send_key(vk=0x0D)
            _send_key(vk=0x0D, flags=2)
            continue
        raw = ch.encode("utf-16-le")  # emoji kabi belgilar ikki bo'lakdan iborat
        for u in [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]:
            _send_key(scan=u, flags=0x0004)           # KEYEVENTF_UNICODE
            _send_key(scan=u, flags=0x0004 | 0x0002)  # + KEYUP
        time.sleep(0.004)
    return "Yozdim."


def press_enter() -> str:
    if not IS_WIN:
        return _need_windows()
    _send_key(vk=0x0D)
    _send_key(vk=0x0D, flags=2)
    return "Enter bosildi."


def dictation_active() -> bool:
    return _dictation


def dictation(action: str) -> str:
    global _dictation
    if action == "start":
        _dictation = True
        return "Diktant boshlandi. Aytganingizni ochiq oynaga yozaman. Tugatish uchun: diktantni tugat."
    _dictation = False
    return "Diktant tugadi."


_STOP_VERBS = ("tugat", "to'xta", "toxta", "tamom", "yop", "stop")


def is_dictation_stop(text: str) -> bool:
    toks = normalize(text).split()
    return any(t.startswith("diktant") for t in toks) and any(t.startswith(_STOP_VERBS) for t in toks)


_PUNCT = [
    (r"\bsavol belgisi\b", "?"), (r"\bundov belgisi\b", "!"), (r"\bikki nuqta\b", ":"),
    (r"\bnuqtali vergul\b", ";"), (r"\bnuqta\b", "."), (r"\bvergul\b", ","),
    (r"\byangi (?:qator|satr)\b", "\n"),
]


def prepare_dictation(raw: str) -> str:
    """Aytilgan tinish belgilari so'zlarini belgiga aylantiradi: 'salom vergul dunyo' -> 'salom, dunyo'."""
    text = (raw or "").strip()
    for pat, rep in _PUNCT:
        text = re.sub(pat, rep, text, flags=re.IGNORECASE)
    text = re.sub(r"\s+([.,!?:;])", r"\1", text)
    text = re.sub(r"[ \t]*\n[ \t]*", "\n", text).strip(" ")
    # gap boshi va nuqtadan/yangi qatordan keyingi harf katta bo'ladi
    text = re.sub(r"(^|[.!?]\s+|\n)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)
    return text

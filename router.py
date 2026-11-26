"""Tezkor buyruq yo'naltirgich: oddiy buyruqlarni model chaqirmasdan aniqlaydi.
Kichik model vosita tanlashda adashadi, aniq qoidalar esa tez va ishonchli.
route() mos buyruq topsa (vosita, argumentlar) qaytaradi, topmasa None (u holda model hal qiladi)."""
import re

import tools_web
from ears import normalize

# Ilova nomi -> eshitilishi mumkin bo'lgan variantlar (so'z boshi bo'yicha solishtiriladi)
APP_ALIASES = {
    "youtube": ("youtube", "yutub", "youtub"),
    "telegram": ("telegram", "telegr"),
    "chrome": ("chrome", "xrom", "hrom"),
    "google": ("google", "gugl", "gogl"),
    "daftar": ("daftar", "bloknot", "notepad"),
    "kalkulyator": ("kalkulyator", "kalkulator", "calculator", "hisoblagich"),
    "brauzer": ("brauzer", "browser"),
}

FACT_WORDS = {"kim", "qachon", "nechanchi", "qancha", "qayerda", "qaysi", "necha", "nechta"}
OPEN_PREFIXES = ("och", "oching", "ishga")
OPEN_EXACT = {"open", "start", "launch", "run"}
SEARCH_PREFIXES = ("qidir", "izla", "search")
FILLER = {
    "da", "dan", "ni", "ichida", "ga", "on", "in", "for", "the", "a",
    "menga", "iltimos", "bir", "ber", "bering", "please",
}
VOLUME_WORDS = ("ovoz", "tovush", "volume", "sound")
VOL_UP = ("ko'tar", "oshir", "kuchaytir", "baland", "louder", "increase")
VOL_DOWN = ("pasayt", "kamayt", "past", "quiet", "decrease")
VOL_MUTE = ("o'chir", "mute", "ovozsiz", "jim")
COMPUTER_WORDS = ("kompyuter", "komputer", "kompyutr", "noutbuk", "noutbug", "computer", "laptop", "pc")
BATTERY_WORDS = ("zaryad", "batareya", "battery", "akkumulyator", "charge")
STATUS_WORDS = ("protsessor", "processor", "cpu", "xotira", "disk", "yuklama", "yuklanish", "memory")
INFO_WORDS = (
    "haqida", "ma'lumot", "malumot", "xususiyat", "xarakteristika", "parametr",
    "spec", "info", "konfiguratsiya",
)
TIME_WORDS = ("soat", "vaqt", "sana", "time", "date")
TIME_TRIGGERS = ("nechi", "necha", "hozir", "bugun", "nechanchi")


# ---------- Kompyuterni boshqarish (tools_pc) uchun yordamchilar ----------
FOLDER_WORDS = {
    "Desktop": ("stol", "desktop"),
    "Documents": ("hujjat", "document"),
    "Downloads": ("yuklam", "yuklab", "download", "zagruz"),
    "Pictures": ("rasm", "surat", "picture", "foto"),
    "Videos": ("video",),
    "Music": ("musiqa", "music"),
}
FOLDER_SUFFIXES = ("ga", "ka", "qa", "da", "dagi", "dan", "ni", "ning", "lar", "larga", "larda", "lardagi",
                   "lardan", "larni", "i", "ini")
CASE_SUFFIXES = ("ning", "dagi", "ni", "ga", "ka", "qa", "da", "dan", "ini")
VERB_PREFIXES = ("och", "oching", "ishga", "o'chir", "ochir", "ko'chir", "kochir", "qidir", "izla",
                 "tashla", "jo'nat")
NOISE_WORDS = FILLER | {
    "ilova", "ilovani", "dastur", "dasturni", "programma", "oyna", "oynani", "papka", "papkani",
    "papkasini", "fayl", "faylni", "faylini", "savat", "savatchaga", "kerak", "mening",
}
CLOSE_VERBS = {"yop", "yoping", "yopib", "yopgin", "yopish"}
TYPE_VERBS = {"yoz", "yozing", "yozib", "yozgin"}


def _stem(token: str) -> str:
    """"hisobotni" -> "hisobot", "photoshopga" -> "photoshop" (qo'shimchalarni olib tashlaydi)."""
    for suf in CASE_SUFFIXES:
        if token.endswith(suf) and len(token) - len(suf) >= 3:
            return token[: -len(suf)]
    return token


def _folder_key(tokens):
    for key, prefixes in FOLDER_WORDS.items():
        if any(t.startswith(prefixes) for t in tokens):
            return key
    return None


def _is_folder_ref(token: str) -> bool:
    return bool(_folder_key([token])) and token.endswith(FOLDER_SUFFIXES)


def _name(tokens, drop_folders=False) -> str:
    """Buyruqdan fayl yoki ilova nomini ajratadi (fe'llar va ortiqcha so'zlarsiz)."""
    out = []
    for t in tokens:
        if t.startswith(VERB_PREFIXES) or t in NOISE_WORDS or t in CLOSE_VERBS:
            continue
        if t.startswith("fayl") or t.startswith("papka"):
            continue
        if drop_folders and _is_folder_ref(t):
            continue
        out.append(_stem(t))
    return " ".join(out).strip()


def _wants_open(tokens) -> bool:
    return any(t.startswith(("och", "oching", "ishga")) and not t.startswith("ochiq") for t in tokens)


def _route_pc(tokens):
    """Fayl, media, yorqinlik, ekran, diktant buyruqlari. Mos kelmasa None."""
    has_file = any(t.startswith(("fayl", "file")) for t in tokens)
    has_folder_word = any(t.startswith(("papka", "folder", "katalog")) for t in tokens)
    opening = _wants_open(tokens)

    # Diktant
    if any(t.startswith("diktant") for t in tokens):
        if any(t.startswith(("tugat", "to'xta", "toxta", "tamom", "yop", "stop")) for t in tokens):
            return "dictation", {"action": "stop"}
        return "dictation", {"action": "start"}
    if tokens[0] in TYPE_VERBS and len(tokens) > 1:
        return "type_text", {"text": " ".join(tokens[1:])}
    if tokens[0] == "enter" and len(tokens) <= 3:
        return "press_enter", {}

    # Yorqinlik
    if any(t.startswith(("yorqin", "yorug'", "yorug", "brightness")) for t in tokens):
        nums = [int(t) for t in tokens if t.isdigit()]
        if nums:
            return "brightness", {"action": "set", "value": max(5, min(100, nums[0]))}
        if any(t.startswith(("oshir", "ko'tar", "kotar", "kuchayt", "ko'proq", "ortir", "baland", "up")) for t in tokens):
            return "brightness", {"action": "up"}
        if any(t.startswith(("kamayt", "pasayt", "tushir", "past", "kamroq", "down")) for t in tokens):
            return "brightness", {"action": "down"}
        return "brightness", {"action": "info"}

    # Ekranni qulflash va ekran surati
    if any(t.startswith(("qulfla", "blokla", "lock")) for t in tokens):
        return "lock_screen", {}
    if any(t.startswith(("skrin", "screenshot")) for t in tokens) or (
        "ekran" in " ".join(tokens) and any(t.startswith(("surat", "rasm")) for t in tokens)
        and not has_folder_word
    ):
        return "screenshot", {}

    # Media: musiqa, video
    ctx = any(t.startswith(("musiqa", "qo'shiq", "qoshiq", "kuy", "video", "pleyer", "player", "trek")) for t in tokens)
    nxt = any(t.startswith(("keyingi", "navbatdagi", "next", "oldinga")) for t in tokens)
    prv = any(t.startswith(("oldingi", "avvalgi", "prev", "orqaga")) for t in tokens)
    pause = any(t.startswith(("pauza", "pause", "to'xtat", "toxtat", "davom", "play")) for t in tokens)
    if not (has_file or has_folder_word):
        if ctx or len(tokens) <= 2:
            if nxt:
                return "media", {"action": "next"}
            if prv:
                return "media", {"action": "prev"}
            if pause:
                return "media", {"action": "play_pause"}

    # Fayl va papkalar
    key = _folder_key(tokens)
    if opening and (has_folder_word or (key in ("Desktop", "Downloads", "Documents") and not has_file)):
        if key:
            return "open_folder", {"folder": key}
    if has_file:
        if any(t.startswith(("qidir", "izla")) for t in tokens):
            q = _name(tokens, drop_folders=True)
            if q:
                return "find_files", {"query": q}
        if any(t.startswith(("o'chir", "ochir", "tashla", "yo'qot")) for t in tokens):
            q = _name(tokens, drop_folders=True)
            if q:
                return "delete_file", {"query": q}
        if any(t.startswith(("ko'chir", "kochir", "jo'nat", "siljit")) for t in tokens):
            dest = [t for t in tokens if _is_folder_ref(t)]
            q = _name(tokens, drop_folders=True)
            if q and dest:
                return "move_file", {"query": q, "folder": _folder_key(dest)}
        if opening:
            q = _name(tokens, drop_folders=True)
            if q:
                return "open_file", {"query": q}
    return None


def _any(tokens, prefixes=(), exact=()):
    return any(t in exact or t.startswith(prefixes) for t in tokens) if (prefixes or exact) else False


def _find_app(tokens):
    for app, aliases in APP_ALIASES.items():
        if any(t.startswith(aliases) for t in tokens):
            return app
    return None


def _clean_tokens(text: str) -> list:
    text = normalize(text)
    text = re.sub(r"\bqora\s+sha[hx]zod\w*\s*", "", text)  # uyg'onish so'zini olib tashlaymiz
    return text.split()


def route(text: str):
    tokens = _clean_tokens(text)
    if not tokens:
        return None

    # 1) Ovoz balandligi
    if _any(tokens, VOLUME_WORDS):
        if _any(tokens, VOL_UP, {"up"}):
            action = "up"
        elif _any(tokens, VOL_DOWN, {"down"}):
            action = "down"
        elif _any(tokens, VOL_MUTE):
            action = "mute"
        else:
            action = None
        if action:
            steps = 5
            for t in tokens:
                if t.isdigit():
                    steps = max(1, min(25, int(t) // 2))  # bitta bosish ~2%
                    break
            return "volume", {"action": action, "steps": steps}

    # 1b) Noutbuk haqida ma'lumot: zaryad, yuklama, xususiyatlar, vaqt
    if _any(tokens, BATTERY_WORDS):
        return "battery", {}
    if (len(tokens) <= 4 and _any(tokens, STATUS_WORDS, {"ram"}) and not _any(tokens, ("haqida",))
            and not _any(tokens, ("papka", "fayl", "folder"))):
        return "system_status", {}
    if _any(tokens, COMPUTER_WORDS) and _any(tokens, INFO_WORDS):
        return "computer_info", {}
    if len(tokens) <= 4 and _any(tokens, TIME_WORDS) and _any(tokens, TIME_TRIGGERS, {"time", "date", "what"}):
        return "time_now", {}

    # 1c) Boshlangan o'chirishni bekor qilish ("kompyuterni o'chirishni bekor qil")
    if _any(tokens, ("bekor",)) and (
        _any(tokens, COMPUTER_WORDS) or _any(tokens, ("o'chir", "shutdown", "qayta", "restart"))
    ):
        return "cancel_shutdown", {}

    # 1d) Fayl, media, yorqinlik, ekran, diktant
    pc = _route_pc(tokens)
    if pc:
        return pc

    # 2) Kompyuterni o'chirish / qayta yoqish / uxlatish (tasdiq brain.run_tool da so'raladi)
    if _any(tokens, COMPUTER_WORDS) or _any(tokens, (), {"shutdown", "restart", "reboot"}):
        if _any(tokens, ("qayta", "restart", "reboot")):
            return "power", {"action": "restart"}
        if _any(tokens, ("uxla", "sleep")):
            return "power", {"action": "sleep"}
        if _any(tokens, ("o'chir", "shutdown", "off")):
            return "power", {"action": "shutdown"}

    # 3) Ob-havo
    if _any(tokens, ("havo", "obhavo", "weather")):
        city = "Toshkent"
        known = list(tools_web._CITY_ALIASES) + [v.lower() for v in tools_web._CITY_ALIASES.values()]
        for t in tokens:
            for key in known:
                if t.startswith(key):
                    city = key.capitalize()
                    break
            else:
                continue
            break
        return "get_weather", {"city": city}

    # Fakt savollari (masalan "telegram kim yaratgan") ilovani ochmasligi kerak
    if set(tokens) & FACT_WORDS:
        return None

    # Ilovani yopish ("photoshopni yop")
    if any(t in CLOSE_VERBS for t in tokens):
        target = _name(tokens)
        if target:
            return "close_app", {"name": target}

    app = _find_app(tokens)

    # 4) YouTube / Google'da qidirish
    if _any(tokens, SEARCH_PREFIXES) and app in ("youtube", "google"):
        words = [
            t for t in tokens
            if not t.startswith(tuple(a for al in APP_ALIASES.values() for a in al))
            and not t.startswith(SEARCH_PREFIXES)
            and t not in FILLER
        ]
        query = " ".join(words).strip()
        if query:
            tool = "search_youtube" if app == "youtube" else "search_google"
            return tool, {"query": query}

    # 5) Ilovani ochish
    if app and not _any(tokens, SEARCH_PREFIXES):
        wants_open = _any(tokens, OPEN_PREFIXES, OPEN_EXACT)
        # "youtube na aaj" kabi noto'g'ri eshitilgan qisqa gap ham ilovani ochadi
        if wants_open or len(tokens) <= 3:
            return "open_app", {"name": app}

    # 6) Kompyuterdagi istalgan ilovani nomi bilan ochish ("photoshop och")
    if _wants_open(tokens):
        target = _name(tokens)
        if target and len(target.split()) <= 3:
            return "open_any_app", {"name": target}

    return None

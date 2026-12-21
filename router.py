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
VOL_UP = ("ko'tar", "kotar", "kutar", "oshir", "kuchaytir", "baland", "louder", "increase")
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
    if any(t.startswith(("yorqin", "yoriq", "yorq", "yoruq", "yorug'", "yorug", "brightness")) for t in tokens):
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


# ---------------------------------------------------------------- tekshiruv, xavfsizlik, YouTube, sozlamalar
DIAG_WORDS = ("muammo", "diagnostika", "sekin", "qot", "qotib", "qotyap", "tormoz", "osil", "sog'lig")
SECURITY_WORDS = ("xavfsizlik", "antivirus", "virus", "himoya", "defender", "xavfli")
SCAN_WORDS = ("skaner", "scan", "tekshir", "tozala")
CLEAN_WORDS = ("keraksiz", "vaqtinchalik", "temp", "kesh", "chiqindi")
YT_NAMES = ("youtube", "yutub", "youtub", "yutyub")
PLAY_VERBS = ("qo'y", "qoy", "ijro", "pley", "play", "eshit", "ko'rs", "ko'ray", "ko'r")
SETTINGS_WORDS = ("sozlama", "settings", "parametr")
SETTINGS_KEYS = {
    "wifi": ("wifi", "wi", "vayfay"), "bluetooth": ("bluetooth", "blyutuz"),
    "ekran": ("ekran", "display", "monitor"), "tovush": ("tovush", "ovoz", "sound"),
    "yangilanish": ("yangilan", "update"), "ilovalar": ("ilova",),
    "tarmoq": ("tarmoq", "internet", "network"), "batareya": ("batareya", "zaryad"),
    "xavfsizlik": ("xavfsizlik", "defender"), "fon": ("fon", "oboy", "wallpaper"),
    "til": ("til", "language"), "vaqt": ("vaqt", "sana"), "xotira": ("xotira", "storage"),
    "avtoyonish": ("avtoyon", "startup"), "maxfiylik": ("maxfiylik", "privacy"),
    "printer": ("printer",),
}


# ---------------------------------------------------------------- Telegram, hujjatlar, eslatmalar
TG_NAMES = ("telegram", "telegr")
SEND_VERBS = ("yoz", "yubor", "jo'nat", "jonat", "ayt")
DATIVE = ("ga", "ka", "qa")
NUM_WORDS = {
    "bir": 1, "ikki": 2, "uch": 3, "to'rt": 4, "tort": 4, "besh": 5, "olti": 6, "yetti": 7, "etti": 7,
    "sakkiz": 8, "to'qqiz": 9, "toqqiz": 9, "o'n": 10, "on": 10, "yigirma": 20, "o'ttiz": 30, "ottiz": 30,
    "qirq": 40, "ellik": 50, "oltmish": 60,
}
UNITS = (("soniya", 1), ("sekund", 1), ("daqiqa", 60), ("minut", 60), ("soat", 3600))


def _strip_dative(token: str) -> str:
    for suf in DATIVE:
        if token.endswith(suf) and len(token) - len(suf) >= 2:
            return token[: -len(suf)]
    return token


def _route_telegram(tokens):
    rest = [t for t in tokens if not t.startswith(TG_NAMES)]
    if not rest:
        return None
    # O'qilmagan xabarlar
    if _any(rest, ("o'qilmagan", "oqilmagan", "yangi", "kelgan")) and _any(rest, ("xabar", "bormi", "bor", "ko'rsat", "ayt")):
        return "tg_unread", {}
    # "alisher nima yozdi"
    if _any(rest, ("yozdi", "yozibdi", "yozgan")) and _any(rest, ("nima", "qanday")):
        drop = ("nima", "yozdi", "yozibdi", "yozgan", "qanday", "oxirgi", "xabar", "da", "dan", "ning", "u")
        name = " ".join(t for t in rest if not t.startswith(drop)).strip()
        if name:
            return "tg_read", {"contact": _strip_dative(name.split()[-1]) if len(name.split()) == 1 else name}
    # Yuborish: "onamga salom deb yoz", "alisherga hisobot faylini yubor"
    verb = next((i for i in range(len(rest) - 1, -1, -1) if rest[i].startswith(SEND_VERBS)), None)
    if verb is None:
        return None
    end = next((i for i, t in enumerate(rest) if t.endswith(DATIVE) and len(t) > 3 and t not in ("menga", "senga")), None)
    if end is None or end > verb + 0 and False:
        return None
    contact_toks = rest[: end + 1]
    contact_toks[-1] = _strip_dative(contact_toks[-1])
    contact = " ".join(contact_toks)
    after = rest[end + 1:]
    fi = next((i for i, t in enumerate(after) if t.startswith("fayl")), None)
    if fi is not None:  # fayl yuborish
        q = [t for t in after[:fi] if t not in FILLER]
        if q:
            q[-1] = _stem(q[-1])
            return "tg_send_file", {"contact": contact, "query": " ".join(q)}
        return None
    if "deb" in after:
        body = after[: after.index("deb")]
    elif after and after[0].startswith(SEND_VERBS):
        body = after[1:]
    else:
        body = [t for t in after if not t.startswith(SEND_VERBS)]
    text = " ".join(body).strip()
    if not text:
        return None
    return "tg_send", {"contact": contact, "text": text[:1].upper() + text[1:]}


def _num_before(tokens, j):
    """tokens[j] (birlik) dan oldingi son: raqam yoki so'z ("yigirma besh" -> 25)."""
    vals = []
    k = j - 1
    while k >= 0 and len(vals) < 2:
        t = tokens[k]
        if t.isdigit():
            vals.insert(0, int(t))
        elif t in NUM_WORDS:
            vals.insert(0, NUM_WORDS[t])
        else:
            break
        k -= 1
    if not vals:
        return None, j
    if len(vals) == 2 and vals[0] % 10 == 0 and vals[0] >= 20 and vals[1] < 10:
        return vals[0] + vals[1], k + 1
    return vals[-1], j - 1


def _parse_remind(tokens):
    """("eslat" buyrug'idan) -> (vaqt-kalitlari dict, matn) yoki None."""
    when, used = None, set()
    for j, t in enumerate(tokens):
        for unit, mult in UNITS:
            if t.startswith(unit) and (t.startswith("soat") is False or "keyin" in tokens):
                n, start = _num_before(tokens, j)
                if n is None and j > 0 and tokens[j - 1].startswith("yarim"):
                    n, start = (0.5, j - 1)
                if n is not None and when is None:
                    when = {"seconds": int(n * mult)}
                    used.update(range(start, j + 1))
    if when is None and "soat" in tokens:
        i = tokens.index("soat")
        nums = []
        k = i + 1
        while k < len(tokens) and tokens[k].isdigit() and len(nums) < 2:
            nums.append(int(tokens[k]))
            k += 1
        if nums:
            when = {"hour": nums[0], "minute": nums[1] if len(nums) > 1 else 0,
                    "tomorrow": "ertaga" in tokens}
            used.update(range(i, k))
    if when is None:
        return None
    drop = ("eslat", "keyin", "dan", "da", "ertaga", "bugun", "iltimos", "menga", "bir", "ni")
    words = [t for i, t in enumerate(tokens) if i not in used and not t.startswith(drop) and not t.isdigit()]
    return when, " ".join(words).strip()


def _clean(tokens, drop_prefixes):
    out = []
    for i, t in enumerate(tokens):
        if t.startswith(drop_prefixes) or t in FILLER or _is_folder_ref(t):
            continue
        if t == "ish" and i + 1 < len(tokens) and tokens[i + 1].startswith("stol"):
            continue  # "ish stoliga" -> papka ko'rsatmasi
        out.append(_stem(t))
    return " ".join(out).strip()


def _route_docs(tokens):
    has_file = any(t.startswith(("fayl", "file")) for t in tokens)
    # Eslatma yozuvlari va vaqtli eslatmalar
    if any(t.startswith("eslatma") for t in tokens):
        if _any(tokens, ("yoz", "qo'sh", "qosh", "saqla")):
            text = " ".join(t for t in tokens if not t.startswith(("eslatma", "yoz", "qo'sh", "qosh", "saqla", "deb")))
            return "add_note", {"text": text}
        if _any(tokens, ("o'qi", "oqi", "ayt", "ko'rsat", "qanday")):
            return "read_notes", {}
    if any(t.startswith(("eslatuv", "reja")) for t in tokens) and _any(tokens, ("o'qi", "oqi", "ayt", "ko'rsat", "bormi", "qanday")):
        return "list_reminders", {}
    if any(t.startswith(("eslatuv", "eslatma")) for t in tokens) and _any(tokens, ("tozala", "o'chir", "ochir")):
        return "clear_reminders", {}
    if any(t.startswith("eslat") and not t.startswith("eslatma") for t in tokens):
        parsed = _parse_remind(tokens)
        if parsed:
            when, text = parsed
            return "remind", {**when, "text": text}

    # Hujjat yaratish
    if _any(tokens, ("hujjat", "word", "referat", "maqola", "insho", "hisobot", "taqdimot")) and _any(
            tokens, ("yarat", "yoz", "tayyorla", "tuz", "yasa")) and not has_file:
        drop = ("hujjat", "word", "referat", "maqola", "insho", "hisobot", "taqdimot", "yarat", "yoz", "tayyorla",
                "tuz", "yasa", "mavzu", "haqida", "bo'yicha", "boyicha", "uchun", "menga", "bitta", "yangi")
        topic = " ".join(t for t in tokens if not t.startswith(drop) and t not in FILLER)
        return "create_doc", {"topic": topic}

    # Faylni o'qib berish
    if _any(tokens, ("o'qib", "oqib", "o'qi", "oqi")) and (has_file or _any(tokens, ("hujjat", "matn"))):
        q = _clean(tokens, ("o'qi", "oqi", "o'qib", "oqib", "ber", "fayl", "hujjat", "matn", "ayt"))
        if q:
            return "read_file", {"query": q}

    # Nusxalash
    if any(t.startswith(("nusxa", "kopiya")) for t in tokens):
        dest = [t for t in tokens if _is_folder_ref(t)]
        q = _clean(tokens, ("nusxa", "kopiya", "ol", "qil", "fayl", "ko'chirib", "kochirib"))
        if q and dest:
            return "copy_file", {"query": q, "folder": _folder_key(dest)}

    # Nomini o'zgartirish: "hisobot faylining nomini yangi nom ga o'zgartir"
    if _any(tokens, ("o'zgart", "ozgart", "almashtir")) and any(t.startswith("nom") for t in tokens):
        i = next(i for i, t in enumerate(tokens) if t.startswith("nom"))
        q = _clean(tokens[:i], ("fayl", "ning"))
        new = " ".join(t for t in tokens[i + 1:] if not t.startswith(("o'zgart", "ozgart", "almashtir"))
                       and t not in ("ga", "deb", "qil", "ni"))
        if q and new:
            return "rename_file", {"query": q, "new_name": new}

    # Papka yaratish
    if any(t.startswith("papka") for t in tokens) and _any(tokens, ("yarat", "yasa", "tuz", "oching", "och")) and _any(
            tokens, ("yarat", "yasa", "tuz")):
        key = _folder_key([t for t in tokens if not t.startswith("papka")]) or "Documents"
        if any(t.startswith("nom") for t in tokens):
            i = next(i for i, t in enumerate(tokens) if t.startswith("nom"))
            name = " ".join(t for t in tokens[i + 1:] if t not in ("ga", "deb", "qil"))
        else:
            name = " ".join(t for t in tokens if not t.startswith(("papka", "yarat", "yasa", "tuz", "yangi", "bitta"))
                            and not _is_folder_ref(t) and t not in FILLER)
        name = " ".join(w[:1].upper() + w[1:] for w in name.split())
        if name:
            return "make_folder", {"folder": key, "name": name}

    # Zip qilish
    if any(t.startswith(("zip", "arxivla", "siq")) for t in tokens):
        q = _clean(tokens, ("zip", "arxivla", "siq", "qil", "papka", "fayl"))
        if q:
            return "zip_item", {"query": q}
    return None


KB_WORDS = ("klavi", "klavu", "keyboard")
KB_LANGS = (
    ("ru", ("rus", "russ")), ("en", ("ingliz", "angliy", "english")), ("uz", ("o'zbek", "ozbek", "uzbek", "lotin")),
)


def _route_keyboard(tokens):
    kb = any(t.startswith(KB_WORDS) for t in tokens)
    switch = any(t.startswith("til") for t in tokens) and any(
        t.startswith(("o'tkaz", "otkaz", "almashtir", "o'zgart", "ozgart")) for t in tokens)
    if not (kb or switch):  # "klaviatura tilini ..." yoki "tilni inglizchaga o'tkaz"
        return None
    for code, prefixes in KB_LANGS:
        if any(t.startswith(prefixes) for t in tokens) or (code == "ru" and "ru" in tokens):
            return "keyboard_layout", {"lang": code}
    if any(t.startswith(("til", "almashtir", "o'tkaz", "otkaz", "o'zgart", "ozgart")) for t in tokens):
        return "keyboard_layout", {"lang": "next"}
    return None


# ---------------------------------------------------------------- tarmoq, kurs, tarjima, hisob, ekran, oynalar, agent
import tools_macro  # noqa: E402
import tools_plus  # noqa: E402  (valyuta va til nomlari uchun)

FIX_VERBS = ("tuzat", "tuzet", "to'g'irla", "togirla", "hal qil")
KEY_TOKENS = {"ctrl", "kontrol", "control", "alt", "shift", "win", "enter", "esc", "tab", "space", "probel",
              "delete", "backspace", "home", "end"}
AGENT_APPS = ("photoshop", "fotoshop", "fatashop", "fotashop", "autocad", "avtokad", "avtocad", "avtocard",
              "avtokard", "illustrator", "premiere", "blender", "word", "excel", "powerpoint", "chrome")
TRANSLATE_DROP = ("tarjim", "qil", "so'zini", "gapni", "matnni", "buni", "ni", "ga", "ning")


def _calc_expr(tokens, text):
    """Hisoblash ifodasini ajratadi: '5 ko'paytirsa 3', '200 ning 15 foizi', '12 * 4'."""
    raw = normalize_calc(text)
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:ning|dan)\s*(\d+(?:[.,]\d+)?)\s*foiz", raw)
    if m:
        return f"{m.group(1)}*{m.group(2)}/100"
    if re.search(r"\d\s*[-+*/x×÷^]\s*\d", text) and re.search(r"[\d)]\s*$|hisobla|necha|teng", text):
        return text
    nums = re.findall(r"\d+(?:[.,]\d+)?", raw)
    if len(nums) < 2:
        return None
    words = " ".join(tokens)
    if re.search(r"ko'payt|karra|marta|ko'paytir", words):
        op = "*"
    elif re.search(r"bo'l(?!adi)|bol(?:sa|ib)|ulush", words):
        op = "/"
    elif re.search(r"ayir|minus|kamayt", words):
        op = "-"
    elif re.search(r"qo'sh|qosh|plyus|plus|ortiqcha|jam", words):
        op = "+"
    else:
        return None
    return f"{nums[0]}{op}{nums[1]}"


def normalize_calc(text):
    return text.lower().replace("’", "'").replace("ʻ", "'")


def _macro_name(token):
    """Makros nomini topadi: 'sinovni', 'gazni' kabi qo'shimchali shakllar ham mos keladi."""
    for name in tools_macro.names():
        if token == name or (token.startswith(name) and token[len(name):] in ("ni", "ga", "ni", "ning", "i")):
            return name
    return None


def _route_plus(tokens, text):
    comp = _any(tokens, COMPUTER_WORDS)
    joined = " ".join(tokens)

    # Makroslar: "makros qo'sh kombo1 d f 1 2", "kombo1 bajar", "makros ro'yxat"
    low = normalize_calc(text)
    mm = re.search(r"mak(?:ro|ros|rosl\w*|ro's\w*)\s+(.*)", low)
    if mm:
        rest = mm.group(1).strip()
        add = re.match(r"(?:qo'sh\w*|qosh\w*|yarat\w*|saqla\w*|add)\s+([\w']+)\s+(.+)", rest)
        if add:
            return "macro_add", {"name": add.group(1), "seq": add.group(2)}
        if re.match(r"(?:ro'yxat|royxat|qaysi|list|ko'rsat|korsat)", rest):
            return "macro_list", {}
        rm = re.match(r"(?:o'chir\w*|ochir\w*|delete)\s+([\w']+)", rest)
        if rm:
            return "macro_remove", {"name": rm.group(1)}
        first = rest.split()[0] if rest.split() else ""
        hit = _macro_name(first)
        if hit:
            return "macro_run", {"name": hit}
    if _any(tokens, ("bajar", "ishga", "boshla", "ishlat", "qil")):
        for t in tokens:
            hit = _macro_name(t)
            if hit:
                return "macro_run", {"name": hit}

    # Telegram avtojavobi va xabar bildirish
    mt = re.search(r"avto\w*\s*javob\w*\s+matn\w*\s*[:\-]?\s*(.+)", text, re.I | re.S)
    if mt and any(t.startswith("telegram") for t in tokens):
        return "tg_auto_text", {"text": mt.group(1).strip()}
    auto_ctx = any(t.startswith("avtojavob") for t in tokens) or (
        any(t.startswith("avto") for t in tokens) and any(t.startswith("javob") for t in tokens))
    if any(t.startswith("telegram") for t in tokens) or auto_ctx:
        off = _any(tokens, ("o'chir", "ochir", "to'xtat", "toxtat", "bekor", "yopish", "aytma", "bildirma", "o'chirib"))
        on = _any(tokens, ("yoq", "yoqing", "yoqish", "yoqib", "boshla", "ishga", "ayt", "bildir", "ber", "qil"))
        if auto_ctx and (off or on):
            return "tg_auto_reply", {"on": not off}
        if _any(tokens, ("kelsa", "bildir", "bildirma", "aytma")) and _any(tokens, ("xabar", "xabarlar", "xabarni")):
            return "tg_announce", {"on": not off}

    # Muammoni o'zi tuzatish
    if _any(tokens, FIX_VERBS) or ("qayta" in tokens and "ishga" in tokens and _any(tokens, ("explorer", "provodnik"))):
        if _any(tokens, ("internet", "wifi", "tarmoq", "vayfay")) or "wi" in tokens:
            return "fix", {"kind": "internet"}
        if _any(tokens, ("explorer", "provodnik", "vazifalar", "taskbar", "ish")) and not _any(tokens, ("sekin",)):
            return "fix", {"kind": "explorer"}
        if _any(tokens, ("tovush", "ovoz", "dinamik", "audio")):
            return "fix", {"kind": "sound"}
        if _any(tokens, ("sekin", "qot", "tormoz", "osil")):
            return "fix", {"kind": "slow"}
        if _any(tokens, ("muammo", "xato", "nosozlik")) or comp:
            return "auto_fix", {}
    if _any(tokens, ("explorer", "provodnik")) and "qayta" in tokens:
        return "fix", {"kind": "explorer"}

    # Tarmoq
    if "ip" in tokens or _any(tokens, ("ipim", "ipimiz", "ip-manzil")):
        return "ip_info", {}
    if (_any(tokens, ("tezlik", "tezligi", "tezligini", "speed", "speedtest"))
            and _any(tokens, ("internet", "wifi", "tarmoq", "speedtest", "speed"))) or "speedtest" in tokens:
        return "speed_test", {}
    if ("wifi" in tokens or "vayfay" in tokens or ("wi" in tokens and "fi" in tokens)) and not _any(tokens, SETTINGS_WORDS):
        if _any(tokens, ("atrof", "mavjud", "qaysi", "ro'yxat", "royxat", "tarmoqlar", "topil")):
            return "wifi_list", {}
        return "wifi_info", {}

    # Valyuta kursi
    codes = [(i, tools_plus.currency_code(t)) for i, t in enumerate(tokens) if tools_plus.currency_code(t)]
    if codes and _any(tokens, ("kurs", "necha", "qancha", "narx", "bo'ladi", "boladi", "teng")):
        amount = 1.0
        for t in tokens:
            if re.fullmatch(r"\d+(?:[.,]\d+)?", t):
                amount = float(t.replace(",", "."))
                break
        frm = codes[0][1]
        to = codes[1][1] if len(codes) > 1 and codes[1][1] != frm else ("UZS" if frm != "UZS" else "USD")
        return "convert", {"amount": amount, "frm": frm, "to": to}

    # Tarjima
    if _any(tokens, ("tarjim",)):
        lang = None
        rest = []
        for t in tokens:
            ln = tools_plus.lang_name(t)
            if ln and not lang:
                lang = ln
                continue
            if t.startswith(TRANSLATE_DROP) or t in ("va", "ni", "ga"):
                continue
            rest.append(t)
        if rest:
            return "translate", {"text": " ".join(rest), "lang": lang or "o'zbekcha"}

    # Hisoblash
    if _any(tokens, ("hisobla", "hisoblab")) or (
            _any(tokens, ("necha", "natija", "teng")) and re.search(r"\d", text)):
        expr = _calc_expr(tokens, text)
        if expr:
            return "calc", {"expr": expr}
    elif re.search(r"\d\s*[+*/×÷]\s*\d", text) and len(tokens) <= 6:
        return "calc", {"expr": text}

    # Ekranni ko'rib tushuntirish
    if _any(tokens, ("ekran",)) and _any(tokens, ("nima", "o'qi", "oqi", "tushuntir", "tahlil", "tavsifla", "ko'rsat")) \
            and not _any(tokens, ("surat", "rasm", "skrin", "yorqin", "yoriq", "qulfla")) and "ko'rsat" not in tokens:
        return "screen_describe", {"question": ""}
    if _any(tokens, ("ekran",)) and _any(tokens, ("qarab",)) and _any(tokens, ("ayt", "tushuntir", "ber")) \
            and not _any(tokens, ("bos", "och", "yoz")):
        return "screen_describe", {"question": ""}

    # Ekran suratini Telegramga yuborish
    if (_any(tokens, ("skrin", "screenshot")) or (_any(tokens, ("ekran",)) and _any(tokens, ("surat", "rasm")))) \
            and _any(tokens, TG_NAMES + SEND_VERBS):
        skip = ("ekran", "surat", "rasm", "skrin", "screenshot") + TG_NAMES + SEND_VERBS
        cand = [t for t in tokens if not t.startswith(skip) and t not in FILLER and t not in ("va", "ni", "ga")]
        contact = _strip_dative(cand[-1]) if cand else "saqlangan"
        return "screenshot_send", {"contact": contact}

    # Oynalar: kattalashtirish, kichraytirish, stolni ko'rsatish
    if _any(tokens, ("oyna", "oynani", "oynasi")) or _any(tokens, ("stol",)):
        if _any(tokens, ("kattalasht", "kengayt", "to'liq", "toliq", "maksimal")):
            return "window_action", {"action": "maximize"}
        if _any(tokens, ("kichray", "yig'", "yig", "minimal", "yashir")):
            return "window_action", {"action": "minimize"}
        if _any(tokens, ("chapga",)):
            return "window_action", {"action": "left"}
        if _any(tokens, ("o'ngga", "ongga")):
            return "window_action", {"action": "right"}
    if _any(tokens, ("stol", "stolni")) and _any(tokens, ("ko'rsat", "korsat", "och")) and not _any(tokens, ("papka", "fayl", "ish")) \
            and len(tokens) <= 3 and "stolni" in tokens:
        return "window_action", {"action": "desktop"}
    if "hamma" in tokens and _any(tokens, ("oyna",)) and _any(tokens, ("yig'", "yig", "kichray")):
        return "window_action", {"action": "desktop"}

    # Tugmalar kombinatsiyasi: "ctrl s bos", "f5 bos", "enter" alohida
    if _any(tokens, ("bos",)) and not _any(tokens, ("tel", "klaviatura")):
        keys = [t for t in tokens if t in KEY_TOKENS or re.fullmatch(r"f\d{1,2}", t) or (len(t) == 1 and t.isalnum())]
        if keys:
            return "press_keys", {"keys": "+".join(keys)}
    if tokens in (["saqla"], ["saqlab", "qo'y"], ["saqlab", "qoy"], ["saqlagin"]):
        return "press_keys", {"keys": "ctrl+s"}

    # Oynaga o'tish: "photoshopga o't"
    if _any(tokens, (), {"o't", "ot", "o'ting", "o'tgin", "oting", "switch"}) and not _any(tokens, ("til", "klaviatura", "tilni")):
        rest = [t for t in tokens if t not in ("o't", "ot", "o'ting", "o'tgin", "oting", "switch")
                and t not in FILLER and not t.startswith(("oyna", "ilova", "dastur"))]
        if rest and len(rest) <= 2:
            return "focus_window", {"name": " ".join(_strip_dative(t) for t in rest)}

    # Agent: ekranga qarab o'zi bajaradi
    if tokens and tokens[0].startswith(("vazifa", "topshiriq", "agent")) and len(tokens) > 2:
        return "agent", {"goal": " ".join(tokens[1:])}
    if "ekranga" in tokens and "qarab" in tokens and len(tokens) > 3:
        return "agent", {"goal": " ".join(t for t in tokens if t not in ("ekranga", "qarab"))}
    if _any(tokens, ("o'yin", "oyin")) and _any(tokens, ("o'yna", "oyna", "o'ynab")):
        return "agent", {"goal": joined}
    if _any(tokens, ("word", "hujjat")) and _any(tokens, ("yoz", "yarat", "tayyorla", "tuz")):
        return None  # Word hujjat yaratish alohida, ishonchli yo'l bilan (create_doc)
    app_loc = [t for t in tokens if t.startswith(AGENT_APPS) and t.endswith(("da", "dan", "ga"))]
    if app_loc and len(tokens) >= 3 and not _any(tokens, ("yop", "och", "oching")) or (
            app_loc and len(tokens) >= 4):
        return "agent", {"goal": joined}
    return None


def _route_pro(tokens):
    comp = _any(tokens, COMPUTER_WORDS)

    kb = _route_keyboard(tokens)
    if kb:
        return kb

    if _any(tokens, TG_NAMES):
        tg = _route_telegram(tokens)
        if tg:
            return tg
    docs = _route_docs(tokens)
    if docs:
        return docs

    # YouTube'da video qo'yish: "youtubeda Shaxzoda qo'shig'ini qo'y"
    if _any(tokens, YT_NAMES) and _any(tokens, PLAY_VERBS) and not _any(tokens, SEARCH_PREFIXES):
        drop = YT_NAMES + PLAY_VERBS
        words = [t for t in tokens if not t.startswith(drop) and t not in FILLER
                 and t not in ("video", "videoni", "videosini", "bitta", "boshla")]
        query = " ".join(words).strip()
        if query:
            return "youtube_play", {"query": query}

    # Windows sozlamalari: "bluetooth sozlamalarini och"
    if _any(tokens, SETTINGS_WORDS):
        for key, aliases in SETTINGS_KEYS.items():
            if _any(tokens, aliases):
                return "settings_page", {"key": key}

    # Qorong'i / yorug' rejim
    if _any(tokens, ("rejim", "tema", "mode", "theme")):
        if _any(tokens, ("qorong'i", "qorongi", "dark", "tungi")):
            return "dark_mode", {"on": True}
        if _any(tokens, ("yorug'", "yorug", "light", "kunduzgi")):
            return "dark_mode", {"on": False}

    # Qaysi dastur xotirani yeyapti
    if _any(tokens, ("qaysi",)) and _any(tokens, ("dastur", "ilova")) and _any(
            tokens, ("xotira", "protsessor", "yeyap", "og'ir", "sekin", "band", "yuklayap")):
        return "heavy_apps", {}

    # Keraksiz fayllarni tozalash (tasdiq brain.py da)
    if _any(tokens, CLEAN_WORDS) and _any(tokens, ("tozala", "o'chir", "ochir", "tozalab")):
        return "clean_temp", {}

    # Xavfsizlik: tekshirish va virus skanerlash
    if _any(tokens, SECURITY_WORDS):
        if _any(tokens, SCAN_WORDS) and _any(tokens, ("virus", "antivirus", "skaner", "scan")):
            return "quick_scan", {}
        return "security_check", {}

    # Kompyuterdagi muammolarni topish
    if _any(tokens, DIAG_WORDS) and (comp or _any(tokens, ("sekin", "qot", "qotib", "qotyap", "tormoz", "osil", "muammo", "diagnostika"))):
        return "diagnose", {}
    if comp and _any(tokens, ("tekshir", "tahlil", "holat")) and not _any(tokens, ("batareya", "zaryad")):
        return "diagnose", {}
    return None



# ---------------------------------------------------------------- kompyuterxona (CLUB_MODE=1 bo'lsa)
CLUB_WORDS = ("kompyuterxona", "kompyuterxonani", "kompyuterxonada", "klub", "klubni", "mijoz", "mijozlar", "pk", "pklar")


_WEB_SUFFIX = ("larni", "lari", "ning", "ni", "ga", "da", "dan", "lar")


def _web_names(tokens, text):
    """Matndan sayt/brend/to'plam nomlarini oladi: instagram, tiktok.com, ijtimoiy, vpn ..."""
    import club_web
    names = []
    for d in re.findall(r"[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.[a-z]{2,24}", text.lower()):
        names.append(d)
    plain = [x for x in tokens if not x.isdigit()]
    for x in plain:
        cands = [x] + [x[:-len(sf)] for sf in _WEB_SUFFIX if x.endswith(sf) and len(x) - len(sf) >= 2]
        for c in cands:
            c = {"instagramni": "instagram", "yutub": "youtube", "tiktokni": "tiktok", "ijtimoiy": "ijtimoiy"}.get(c, c)
            if (c in club_web.BRANDS or c in club_web.PRESETS) and c not in names:
                names.append(c)
                break
    if _any(tokens, ("anonim", "proksi", "proxy")) and "vpn" not in names:
        names.append("vpn")
    # domen bo'laklari (google, com ...) brend sifatida qo'shilib ketmasin
    return [n for n in names if not (n in ("com", "org", "net", "ru", "uz") )]


def _route_clubweb(tokens, text):
    import club
    if not club.enabled():
        return None
    t = text.lower().replace("\u2019", "'").replace("`", "'")
    has_club = any(x.startswith(("kompyuter", "klub", "mijoz", "pk")) for x in tokens)
    if _any(tokens, ("devor", "devorni", "devori", "devorini")) and _any(tokens, ("ekran", "ekranlar", "ekranlarni")) \
            or ("hamma" in tokens and _any(tokens, ("ekranlarni",)) and _any(tokens, ("ko'rsat", "korsat", "och", "ko'r"))):
        return "club_wall", {}
    if _any(tokens, ("paket", "paketini", "paketni", "o'rnatuvchi", "ornatuvchi")) and \
            _any(tokens, ("klient", "klientni", "mijoz", "mijozlar", "kompyuter", "kompyuterlarga")) and \
            _any(tokens, ("yasa", "yasab", "tayyorla", "tayyorlab", "qil", "ber", "tayyor")):
        return "club_pack", {}
    if _any(tokens, ("sozlama", "sozlamalar", "sozlamalarni")) and _any(tokens, ("eksport", "ko'chir", "kochir", "zip", "arxiv")) \
            and _any(tokens, ("maxfiy", "admin", "yangi", "boshqa", "saqla")):
        return "club_export", {}
    web_ctx = _any(tokens, ("sayt", "saytlar", "saytni", "saytlarni", "saytga", "saytlarga", "cheklov", "cheklovni", "taqiq", "taqiqla"))
    names = _web_names(tokens, t)
    if not (web_ctx or (names and _any(tokens, ("taqiqla", "taqiqlang", "bloklab", "blokla", "yopib", "ruxsat")) and has_club)):
        return None
    nums = re.findall(r"(?<![\d.])(\d{1,3})(?![\d.])", re.sub(r"[a-z0-9-]+\.[a-z]{2,}", "", t))
    targets = nums if nums and not _any(tokens, ("hamma", "hammasi", "barcha", "hammasida", "hamma")) else "all"
    if _any(tokens, ("taqiqlangan", "taqiqlanganlar")) and _any(tokens, ("ro'yxat", "royxat", "ko'rsat", "korsat", "qaysi", "nima", "nimalar")):
        return "club_web_list", {}
    if _any(tokens, ("cheklov", "cheklovni", "cheklovlarni", "taqiqni", "taqiqlarni")) and \
            _any(tokens, ("o'chir", "ochir", "olib", "bekor", "tozala", "o'chirib")):
        return "club_web_off", {"targets": targets}
    if "faqat" in tokens and names and _any(tokens, ("ruxsat", "ochiq", "och", "kirsin", "kirsa", "kirsin")):
        return "club_web_allow", {"targets": targets, "names": names}
    if _any(tokens, ("taqiqla", "taqiqlang", "taqiqlab", "taqiqlash", "blokla", "bloklang", "bloklab", "yopib")) and names:
        return "club_web_block", {"targets": targets, "names": names}
    if _any(tokens, ("ruxsat", "och", "oching", "ochib")) and names and web_ctx or \
            (_any(tokens, ("ruxsat",)) and names and has_club):
        return "club_web_unblock", {"targets": targets, "names": names}
    return None


def _route_club(tokens, text):
    import club
    if not club.enabled():
        return None
    t = text.lower().replace("\u2019", "'").replace("`", "'")
    if any(x.startswith(("ulash", "ulan", "ulang")) for x in tokens) and _any(tokens, ("ruxsat",)) and not _any(tokens, ("yop", "yopish")):
        return "club_pair", {"on": True}
    if any(x.startswith(("ulash", "ulan")) for x in tokens) and _any(tokens, ("yop", "yopish", "yopib", "to'xtat", "toxtat", "bekor")) \
            and (any(x.startswith(("kompyuter", "yangi", "klub", "mijoz")) for x in tokens) or True):
        return "club_pair", {"on": False}
    if _any(tokens, ("yonganda", "yoqilganda", "yongan", "yonsa")) and any(x.startswith("qulf") for x in tokens):
        return "club_startlock", {"on": not any(x.startswith(("qulflanma", "qulflama", "qulfsiz")) for x in tokens)}
    has_club = any(w in tokens or any(x.startswith(w) for x in tokens) for w in ("kompyuterxona", "klub", "mijoz", "pk"))
    plural = any(x.startswith("kompyuterlar") for x in tokens)
    single = any(x.startswith("kompyuter") or x.startswith("pk") or x.startswith("mijoz") for x in tokens)
    targets = club.parse_targets(t)
    # --- admin ekranini ko'rsatish / to'xtatish
    mine = any(x.startswith(("ekranim", "ekranimni", "ekranimdagi")) for x in tokens)
    if _any(tokens, ("translyatsiya", "translyatsiyani", "ko'rsatishni", "korsatishni")) or (mine and _any(tokens, ("to'xtat", "toxtat", "tugat", "bekor", "yop"))):
        if _any(tokens, ("to'xtat", "toxtat", "to'xtating", "tugat", "tugating", "bekor", "yop", "o'chir", "ochir")):
            return "club_demo_stop", {}
    if mine and _any(tokens, ("ko'rsat", "korsat", "ko'rsating", "korsating", "chiqar", "uzat")):
        tg = club.parse_targets(t)
        return "club_demo", {"targets": tg if tg else "all"}
    # --- o'chiq kompyuterni yoqish (Wake-on-LAN)
    if _any(tokens, ("yoq", "yoqing", "yoqib", "yoqsin", "uyg'ot", "uygot", "uyg'oting")) and \
            not _any(tokens, ("qayta", "qulf", "qulfni", "restart", "perezagruz", "ruxsat", "ekran", "ekranni")) and \
            any(x.startswith(("kompyuter", "pk", "mijoz", "klub")) for x in tokens):
        tg = club.parse_targets(t)
        return "club_wake", {"targets": tg if tg else "all"}
    if _any(tokens, ("raqamini", "raqamlarini", "raqam", "raqamlar")) and (has_club or plural or single):
        nums = re.findall(r"\b(\d{1,3})\b", t)
        if len(nums) >= 2 and _any(tokens, ("qil", "qilib", "o'zgartir", "ozgartir", "ber", "qo'y", "qoy")):
            return "club_renumber", {"old": nums[0], "new": nums[1]}
        if _any(tokens, ("ko'rsat", "korsat", "ko'rsatsin", "chiqar", "ayt")):
            return "club_identify", {}
    if has_club and _any(tokens, ("holat", "holati", "nechta", "ro'yxat", "royxat", "ahvol")):
        return "club_status", {}
    if _any(tokens, ("youtube", "yutub", "youtubeda", "yutubda", "youtubedagi", "yutubdagi")) and \
            _any(tokens, ("kim", "qaysi", "kimlar")):
        return "club_who", {"match": "YouTube"}
    if _any(tokens, ("tashla", "tashlang", "unut", "unutib", "chiqarib")) and _any(tokens, ("tashla", "tashlang", "unut", "unutib")) \
            and targets and (has_club or plural or single):
        return "club_forget", {"targets": targets}
    if not (has_club or plural or (single and targets)):
        return None
    if not targets:
        return None
    CLOSE_V = ("yop", "yopib", "yoping", "yopsin", "chiqar", "chiqarib", "chiqaring", "o'chir", "ochir", "o'chirib")
    if targets and _any(tokens, CLOSE_V) and not _any(tokens, ("qulfla", "qayta", "xabar", "ekran", "ekranini")):
        noise = {"hamma", "barcha", "hammasi", "hammasini", "kompyuterxona", "klub", "mijoz", "pk", "va", "dan", "da", "ga",
                 "ni", "ning", "dastur", "dasturni", "dasturlarni", "oyna", "oynani", "oynalarni", "narsani", "narsa", "yop",
                 "yopib", "yoping", "yopsin", "chiqar", "chiqarib", "chiqaring", "o'chir", "ochir", "o'chirib", "hammasidan"}
        words = []
        for x in tokens:
            if x.isdigit() or any(x.startswith(p) for p in ("kompyuter", "mijoz", "pk")) or x in noise or x in ("qilib", "qil"):
                continue
            for suf in ("dagi", "ni", "ning", "dan", "ga", "da"):
                if x.endswith(suf) and len(x) - len(suf) >= 3:
                    x = x[:-len(suf)]
                    break
            words.append(x)
        strong = _any(tokens, ("yop", "yopib", "yoping", "yopsin", "chiqar", "chiqarib", "chiqaring"))
        if not (has_club or plural or single):
            return None
        if not words and not strong:
            pass  # "hamma kompyuterlarni o'chir" -> o'chirish (pastda)
        elif not words and _any(tokens, ("narsani", "narsa", "dasturlarni", "dastur", "oynalarni", "oyna", "hamma", "barcha", "hammasi", "hammasini")):
            return "club_cmd", {"targets": targets, "cmd": "close_all", "args": {}}
        if words and (strong or True):
            return "club_cmd", {"targets": targets, "cmd": "close_window", "args": {"match": " ".join(words)}}
    m = re.search(r"(?:xabar\w*|yoz\w*|ayt\w*)\s*[:\-]\s*(.+)", text, re.I | re.S)
    if m and _any(tokens, ("xabar", "xabarni", "yoz", "yozib", "ayt", "ayting")):
        return "club_cmd", {"targets": targets, "cmd": "message", "args": {"text": m.group(1).strip()}}
    if _any(tokens, ("ekran", "ekranini", "skrin", "skrinshot", "ko'rsat", "korsat", "ko'r")) and targets != "all":
        return "club_shot", {"id": targets[0]}
    if _any(tokens, ("vaqt", "soat", "daqiqa", "minut", "seans")) or re.search(r"\d\s*(soat|daqiqa|min)", t):
        mins = club.parse_minutes(t)
        if _any(tokens, ("bekor", "tozala")):
            return "club_cmd", {"targets": targets, "cmd": "clear_session", "args": {}}
        if mins:
            nums = [n for n in (targets if targets != "all" else [])]
            if targets != "all" and len(nums) > 1:  # "3 5 ga 1 soat": oxirgi son vaqt bo'lishi mumkin
                nums = [n for n in nums if n != str(mins // 60 if "soat" in t else mins)] or nums
                targets = nums
            cmd = "add_time" if _any(tokens, ("qo'sh", "qosh", "qo'shib", "qoshib", "yana", "uzaytir")) else "session"
            return "club_cmd", {"targets": targets, "cmd": cmd, "args": {"minutes": mins}}
    if _any(tokens, ("xavfsizlik", "xavfsizligini", "antivirus", "antivirusni", "himoya", "himoyasini", "virus", "virusni")):
        if _any(tokens, ("skaner", "skanerni", "skanerlash", "skan", "boshla", "tekshirib")) and \
                _any(tokens, ("boshla", "boshlang", "ishga", "yur", "skanerla", "skanerlang")):
            return "club_cmd", {"targets": targets, "cmd": "scan", "args": {}}
        return "club_security", {"targets": targets}
    if _any(tokens, ("skaner", "skanerni", "skanerla", "skanerlang")) and _any(tokens, ("boshla", "boshlang", "ishga", "yur")):
        return "club_cmd", {"targets": targets, "cmd": "scan", "args": {}}
    if any(x.startswith("qulfni") for x in tokens) and _any(tokens, ("och", "ochib", "oching", "ochsin", "ber")):
        return "club_cmd", {"targets": targets, "cmd": "unlock", "args": {}}
    if _any(tokens, ("qulfla", "qulflab", "qulf", "qulflang", "blokla", "bloklab")):
        return "club_cmd", {"targets": targets, "cmd": "lock", "args": {}}
    if _any(tokens, ("qayta", "restart", "perezagruz")):
        return "club_cmd", {"targets": targets, "cmd": "restart", "args": {}}
    if _any(tokens, ("o'chir", "ochir", "o'chirib", "o'chiring", "shutdown", "o'chirsin")):
        return "club_cmd", {"targets": targets, "cmd": "shutdown", "args": {}}
    OPEN_V = ("och", "ochib", "oching", "ochsin", "ishga", "tushir", "tushiring")
    if _any(tokens, OPEN_V) and not _any(tokens, ("qulfni", "ruxsat")):
        skip = {"hamma", "barcha", "hammasi", "hammasini", "kompyuterxona", "klub", "mijoz", "pk", "va", "dan", "da", "ga", "ni",
                "ning", "och", "ochib", "oching", "ochsin", "ishga", "tushir", "tushiring", "dastur", "dasturni", "qilib", "qil",
                "yoq", "yoqib", "bor", "ber"}
        names = []
        for x in tokens:
            if x.isdigit() or x in skip or any(x.startswith(p) for p in ("kompyuter", "mijoz", "pk")):
                continue
            for suf in ("dagi", "ni", "ning", "dan", "ga", "da"):
                if x.endswith(suf) and len(x) - len(suf) >= 3:
                    x = x[:-len(suf)]
                    break
            names.append(x)
        if names:
            return "club_open", {"targets": targets, "name": " ".join(names)}
    if _any(tokens, ("och", "ochib", "oching", "ochsin", "yoq", "yoqib", "ruxsat", "qulfni")):
        return "club_cmd", {"targets": targets, "cmd": "unlock", "args": {}}
    return None


def _route_chess(tokens, text):
    import tools_chess
    t = text.lower().replace("\u2019", "'").replace("`", "'")
    chess_word = any(x.startswith("shaxmat") for x in tokens)
    if chess_word:
        if _any(tokens, ("tugat", "tugatish", "to'xtat", "toxtat", "yop", "bekor", "chiq")):
            return "chess_stop", {}
        if any(x.startswith(("boshla", "o'yna", "oyna", "o'yin", "ochil", "yangi")) for x in tokens) or "o'ynaymiz" in tokens:
            color = "qora" if re.search(r"\bqora\b", re.sub(r"qora\s+sha[hx]zod\w*", "", t)) else "oq"
            return "chess_start", {"color": color}
    if not tools_chess.active():
        return None
    if _any(tokens, ("qaytar", "qaytaring", "orqaga", "bekor")) and _any(tokens, ("yurish", "yurishni", "qaytar", "orqaga")):
        return "chess_undo", {}
    if _any(tokens, ("nega", "nimaga", "sababi", "tushuntir", "tushuntiring")) and len(tokens) <= 4:
        return "chess_why", {}
    if _any(tokens, ("pozitsiya", "pozitsiyani", "pozitsiyasi")):
        return "chess_pos", {}
    if _any(tokens, ("qiyinlik", "daraja", "darajasi", "darajani")) and _any(tokens, ("past", "oson", "o'rta", "orta", "yuqori", "kuchli", "qiyin")):
        lv = "past" if _any(tokens, ("past", "oson")) else "yuqori" if _any(tokens, ("yuqori", "kuchli", "qiyin")) else "o'rta"
        return "chess_level", {"level": lv}
    if tools_chess.looks_like_move(text):
        return "chess_move", {"text": text}
    return None


def _route_montaj(tokens, text):
    low = text.lower()
    if "musiqa" in low and any(w in low for w in ("olib tashla", "tozala", "o'chir", "ochir")) and "montaj" not in low:
        return "music_clear", {}
    if "montaj" in low and any(w in low for w in ("tozala", "o'chir", "ochir", "bo'shat", "boshat")):
        return "montaj_clear", {}
    if "montaj" in low and any(w in low for w in ("ro'yxat", "royxat", "ro‘yxat", "nimalar bor", "nechta")):
        return "montaj_list", {}
    vid = any(w in low for w in ("video", "klip", "reels", "shorts", "capcut", "kapkut", "montaj"))
    if not vid or any(w in low for w in ("rasm", "foto", "photoshop", "fotoshop")) and "video" not in low and "klip" not in low:
        return None
    if "holat" in low and ("montaj" in low or "reels" in low):
        return "story_status", {}
    reels = any(w in low for w in ("reels", "shorts", "vertikal", "tiktok", "9:16"))
    join = any(w in low for w in ("birlashtir", "montaj", "capcut", "kapkut", "reels", "shorts", "klip"))
    do = any(x.startswith(("yasa", "qil", "yarat", "tayyorla", "chiqar", "boshla", "birlashtir", "kes")) for x in tokens)
    if not (join and do):
        return None
    if "hikoya" in low or "multfilm" in low or "animatsiya" in low:
        return None
    text_part = text.split(":", 1)[1].strip() if ":" in text else ""
    style = "kino" if any(w in low for w in ("sokin", "kino", "tinch", "yumshoq", "dramatik")) else "energik"
    music = not any(w in low for w in ("musiqasiz", "musiqa qo'shma", "musiqa kerakmas"))
    return "montaj", {"text": text_part, "vertical": reels, "style": style, "music": music}


def _route_story(tokens, text):
    t = text.lower()
    if not any(x.startswith(("hikoya", "ertak", "multfilm", "multik", "animatsiya")) for x in tokens) and "video" not in tokens:
        if not (any(x.startswith("video") for x in tokens)):
            return None
    if _any(tokens, ("holat", "holati", "qayerga", "tayyormi", "qachon")) and "video" in " ".join(tokens):
        return "story_status", {}
    if _any(tokens, ("to'xtat", "toxtat", "bekor")) and any(x.startswith("video") for x in tokens):
        return "story_stop", {}
    if not any(x.startswith(("yasa", "qil", "yarat", "tayyorla", "chiqar", "boshla")) for x in tokens):
        return None
    story = ""
    if ":" in text:
        story = text.split(":", 1)[1].strip()
    if any(x.startswith(("animatsiya", "multfilm", "multik")) for x in tokens):
        return "story_anim", {"story": story}
    return "story_video", {"story": story}


BRIEF_PHRASES = ("ertalabki xulosa", "kunni boshla", "kun rejasi", "xayrli tong", "bugungi reja", "bugun nima ishlar",
                 "kun xulosasi", "bugungi xulosa", "ertalabki yangilik")


def _route_brief_reply(text: str):
    low = text.lower().strip()
    if any(p in low for p in BRIEF_PHRASES):
        return "day_brief", {}
    m = re.match(r"^(?:unga|ularga|oxirgi yozganga)\s+(.+?)\s+deb\s+(?:yoz|javob|yubor)\w*\s*$", text.strip(), re.I | re.S)
    if not m:
        m = re.match(r"^(?:unga\s+)?(?:javob|yoz)\w*\s*(?:ber|yoz|yubor)?\w*\s*[:\-]\s*(.+)$", text.strip(), re.I | re.S)
    if not m:
        m = re.match(r"^unga\s+(?:yoz|javob)\w*\s+(.+)$", text.strip(), re.I | re.S)
    if m:
        body = m.group(1).strip()
        if body:
            return "tg_reply", {"text": body[:1].upper() + body[1:]}
    return None


def _route_memo(text: str):
    import re as _re
    low = text.lower().replace("’", "'").replace("‘", "'")
    m = _re.search(r"\b(?:yodlab\s+qo?l|yodingda\s+tut|eslab\s+qol|xotirangga\s+yoz)\b[\s:,-]*(.*)$", text.strip(), _re.I | _re.S)
    if m:
        before = _re.sub(r"^\s*qora\s*shaxzoda[,\s]*", "", text.strip()[:m.start()], flags=_re.I).strip()
        content = (before + " " + m.group(1)).strip() if 0 < len(before.split()) <= 4 else m.group(1)
        return "memo_add", {"text": content}
    if "daftar" in low and any(w in low for w in ("ko'rsat", "royxat", "ro'yxat", "nimalar", "o'qi", "ayt")):
        return "memo_list", {}
    if "nima yodlab" in low or "nimalarni yodlab" in low:
        return "memo_list", {}
    if _re.search(r"\b(unut|o'chir|ochir)\b", low) and ("xotira" in low or "yodlab" in low):
        dg = _re.search(r"\d+", low)
        arg = dg.group() if dg else ("hammasini" if any(w in low for w in ("hammasi", "barcha", "hamma")) else _re.sub(r"\b(xotiradan|xotirani|daftardan|unut|o'chir|ochir)\w*", "", low).strip())
        return "memo_forget", {"arg": arg}
    m = _re.match(r"^\s*(?:xotiradan|yodlab\s+qolganlardan)\s+(?:qidir|top|izla)\w*[\s:,-]*(.*)$", text.strip(), _re.I | _re.S)
    if m:
        return "memo_find", {"q": m.group(1)}
    if _re.search(r"\b(yodlab\s+qolgan|eslab\s+qolgan|yodingda)\w*\b", low) or ("qayerda edi" in low or "qaerda edi" in low):
        return "memo_find", {"q": text}
    return None


def _route_life(text: str):
    low = text.lower().replace("’", "'").replace("‘", "'")
    has = lambda *w: any(x in low for x in w)
    mm = _route_memo(text)
    if mm:
        return mm
    if has("telefondan boshqar", "telefon orqali boshqar", "masofadan boshqar"):
        return ("remote_off", {}) if has("o'chir", "ochir", "to'xtat", "toxtat", "bekor") else ("remote_on", {})
    # fayllarni tartiblash
    if has("tartibla", "saralab", "tartibga sol"):
        if has("bekor", "qaytar"):
            return "organize_undo", {}
        folder = "Downloads"
        for key, words in (("Desktop", ("ish stoli", "stol")), ("Documents", ("hujjatlar",)), ("Pictures", ("rasmlar",)),
                           ("Videos", ("video",)), ("Downloads", ("yuklama", "yuklab", "download"))):
            if has(*words):
                folder = key
                break
        return "organize", {"folder": folder}
    # xarajat daftari
    spend = has("sarfladim", "sarfladik", "xarajat qildim", "to'ladim", "toladim", "ishlatdim", "xarid qildim", "sotib oldim")
    income = has("kirim bo'ldi", "kirim boldi", "daromad", "oylik tushdi", "pul tushdi", "tushdi", "topdim")
    if has("xarajat", "sarf") and has("o'chir", "ochir", "bekor") and has("oxirgi"):
        return "expense_undo", {}
    if has("qancha sarfla", "xarajatlarim", "xarajatlar xulosa", "xarajat xulosa", "xarajat hisobot", "xarajatlar hisobot",
           "qancha xarajat", "sarfim"):
        period = "oy" if has("oy") else "hafta" if has("hafta") else "bugun"
        return "expense_report", {"period": period}
    if spend or income:
        import tools_life
        amt = tools_life.parse_amount(low)
        if amt:
            note = re.sub(r"\d[\d\s.,]*\s*(ming|mln|million|so'm|som|sum)?", " ", low)
            for w in ("bugun", "kecha", "sarfladim", "sarfladik", "xarajat", "qildim", "to'ladim", "toladim", "ishlatdim",
                      "sotib", "oldim", "xarid", "kirim", "bo'ldi", "boldi", "daromad", "oylik", "tushdi", "pul", "topdim",
                      "so'm", "som", "ming", "million", "uchun", "ga", "ni", "deb", "yoz", "yozib", "qo'y",
                      "bir", "ikki", "uch", "to'rt", "besh", "olti", "yetti", "sakkiz", "to'qqiz", "o'n", "yigirma",
                      "o'ttiz", "qirq", "ellik", "oltmish", "yetmish", "sakson", "to'qson", "yuz"):
                note = re.sub(r"\b" + re.escape(w) + r"\b", " ", note)
            note = re.sub(r"[,.:;-]+", " ", note)
            note = re.sub(r"\s+", " ", note).strip()
            return "expense_add", {"amount": amt, "kind": "kirim" if income and not spend else "chiqim", "note": note}
    return None


def _route_photo(text: str):
    low = text.lower().replace("’", "'").replace("‘", "'")
    has = lambda *w: any(x in low for x in w)
    if has("kollaj"):
        return "photo_edit", {"action": "collage"}
    if has("fon") and has("olib tashla", "o'chir", "ochir", "kes", "yo'qot", "yoqot", "shaffof"):
        return "photo_edit", {"action": "cutout"}
    if re.search(r"\bfon", low) and has("qil", "almashtir", "o'zgartir", "ozgartir", "qo'y", "qoy"):
        for c in sorted(("oq", "qora", "qizil", "ko'k", "kok", "yashil", "sariq", "pushti", "kulrang", "to'q sariq",
                         "binafsha", "havorang", "jigarrang"), key=len, reverse=True):
            if re.search(r"\b" + re.escape(c), low):
                return "photo_edit", {"action": "bg", "color": c}
    if has("ramka"):
        col = ""
        for c in ("qora", "qizil", "ko'k", "yashil", "sariq", "pushti", "oq"):
            if re.search(r"\b" + c, low):
                col = c
                break
        return "photo_edit", {"action": "frame", "color": col}
    m = re.search(r"(?:rasm\w*\s+)?(?:yozuv|matn)\w*\s*(?:qo'y|qoy|yoz)\w*\s*[:\-]\s*(.+)$", text.strip(), re.I | re.S)
    if m:
        return "photo_edit", {"action": "text", "text": m.group(1).strip()}
    if has("rasm") and has("yaxshila", "retush", "tuzat", "chiroyli qil", "sifatini oshir", "montaj"):
        return "photo_edit", {"action": "enhance"}
    return None


# ---------------------------------------------------------------- gologramma (kamera + qo'l bilan boshqarish)
HOLO_RE = re.compile(r"\b[gkxh][oau]l[oau]gr[ao]m")  # gologramma, galagramma, golagramma, xologramma...
HOLO_CLOSE = ("yop", "yoping", "o'chir", "ochir", "tugat", "to'xtat", "toxtat", "yashir")
HOLO_OPEN = ("och", "oching", "yoq", "ishga", "boshla", "chiqar", "ko'rsat", "korsat", "yarat", "kerak", "ko'ray",
             "koray", "tayyorla", "ber", "qil")
HOLO_SHOW = ("ko'rsat", "korsat", "qo'y", "qoy", "och", "oching", "chiqar", "ber", "almashtir", "o'zgartir",
             "ozgartir", "yarat", "ko'ray", "koray")


HOLO_DROP = ("ishchi", "stol", "rasm", "surat", "foto", "kartin", "gologr", "xologr", "hologr", "golagr", "aylantir",
             "yasa", "qil", "och", "ko'rsat", "korsat", "chiqar", "oxirgi", "mening", "menga", "tashla", "ber", "yoq", "bo'l", "bol")
HOLO_DROP_EXACT = {"bu", "shu", "men", "va", "ni", "ga", "uchun", "bilan", "ham", "endi"}


def _holo_image_name(tokens):
    """'ishchi stoldagi mashina rasmini gologramma qil' -> 'mashina'; nom aytilmasa bo'sh (oxirgi rasm)."""
    out = []
    for t in tokens:
        if t in HOLO_DROP_EXACT or t.startswith(HOLO_DROP) or HOLO_RE.search(t):
            continue
        for suf in ("ning", "dagi", "ni", "ga", "da", "dan"):
            if t.endswith(suf) and len(t) > len(suf) + 2:
                t = t[: -len(suf)]
                break
        out.append(t)
    return " ".join(out)


def _route_holo(tokens, text):
    import tools_holo
    low = text.lower().replace("\u2019", "'").replace("`", "'")
    has = bool(HOLO_RE.search(low))
    live = tools_holo.active()
    pyr = _any(tokens, ("piramid", "pyramid"))
    pro = _any(tokens, ("proyek", "proek", "projek", "proyok"))
    if not has and not live and not pyr:
        return None
    model = tools_holo.find_model(low)
    close_w = _any(tokens, HOLO_CLOSE)

    def opts():
        o = {}
        if model:
            o["model"] = model
        if pro:
            o["projector"] = True
        if pyr:
            o["pyramid"] = True
        return o

    if pyr and not has:                       # "piramida rejimini yoq / o'chir"
        off = close_w or _any(tokens, ("bekor", "qaytar"))
        if live:
            if pro and not off:
                return "holo_open", opts()
            return "holo_cmd", {"cmd": "pyramid_off" if off else "pyramid_on"}
        if off:
            return None
        if _any(tokens, HOLO_OPEN) or len(tokens) <= 3:
            return "holo_open", opts()
        return None
    if has:
        if close_w:
            return "holo_close", {}
        if _any(tokens, ("haqida", "nima", "nega", "nimaga", "qanday", "qanaqa", "kim", "nimani")):
            return None  # bu savol, buyruq emas
        if _any(tokens, ("rasm", "surat", "foto", "kartin")):
            return "holo_image", {"query": _holo_image_name(tokens)}
        if _any(tokens, HOLO_OPEN + ("o'tkaz", "utkaz", "tashla")) or pro or len(tokens) <= 4:
            return "holo_open", opts()
        return None
    # gologramma oynasi ochiq: qisqa buyruqlar ("keyingisi", "kattalashtir", "samolyotni ko'rsat"...)
    if pro:
        if close_w:
            return "holo_cmd", {"cmd": "projector_off"}
        return "holo_open", opts()
    if _any(tokens, ("kamera",)):
        if _any(tokens, ("yashir",)):
            return "holo_cmd", {"cmd": "camera_off"}
        if close_w:
            return "holo_close", {}
        if _any(tokens, ("ko'rsat", "korsat", "och", "oching", "yoq")):
            return "holo_cmd", {"cmd": "camera_on"}
    if _any(tokens, ("keyingi", "navbatdagi", "keyingisi", "boshqasi")):
        return "holo_cmd", {"cmd": "next"}
    if _any(tokens, ("oldingi", "avvalgi", "oldingisi", "avvalgisi")):
        return "holo_cmd", {"cmd": "prev"}
    if _any(tokens, ("kattalashtir", "kattaroq", "kattalash", "kattaytir", "kengaytir")):
        return "holo_cmd", {"cmd": "bigger"}
    if _any(tokens, ("kichiklashtir", "kichraytir", "kichikroq", "kichiklash")):
        return "holo_cmd", {"cmd": "smaller"}
    if _any(tokens, ("tikla", "asl")) or (_any(tokens, ("qaytar",)) and _any(tokens, ("boshiga", "asl"))):
        return "holo_cmd", {"cmd": "reset"}
    if _any(tokens, ("aylan", "aylantir")):
        off = _any(tokens, ("to'xta", "toxta", "tuxta", "bas", "to'xtat", "toxtat"))
        return "holo_cmd", {"cmd": "spin_off" if off else "spin_on"}
    if model and _any(tokens, HOLO_SHOW):
        return "holo_cmd", {"cmd": "model", "value": model}
    return None


def route(text: str):
    tokens = _clean_tokens(text)
    if not tokens:
        return None

    chess_hit = _route_chess(tokens, text)
    if chess_hit:
        return chess_hit

    holo_hit = _route_holo(tokens, text)
    if holo_hit:
        return holo_hit

    br = _route_brief_reply(text)
    if br:
        return br
    lf = _route_life(text)
    if lf:
        return lf
    ph = _route_photo(text)
    if ph:
        return ph
    mt_hit = _route_montaj(tokens, text)
    if mt_hit:
        return mt_hit

    story_hit = _route_story(tokens, text)
    if story_hit:
        return story_hit

    cw_hit = _route_clubweb(tokens, text)
    if cw_hit:
        return cw_hit

    club_hit = _route_club(tokens, text)
    if club_hit:
        return club_hit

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

    # 1a0) Tarmoq, kurs, tarjima, hisob, ekran, oynalar, agent
    plus = _route_plus(tokens, text)
    if plus:
        return plus

    # 1a) Tekshiruv, xavfsizlik, YouTube'da video, sozlamalar
    pro = _route_pro(tokens)
    if pro:
        return pro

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

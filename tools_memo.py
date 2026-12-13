"""Qora Shahzoda: ovozli xotira daftari. "yodlab qol: ..." -> saqlaydi; "... qayerda edi" -> topadi.
Fayl: data\\xotira.json. Parol va maxfiy kalitlarni saqlamang (oddiy matn faylda turadi)."""
import os, re, json, time
import paths

SECRET_HINT = re.compile(r"(parol|password|token|pin\s*kod|karta\s*raqam|cvv)", re.I)


def _file():
    d = os.path.join(paths.app_dir(), "data")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "xotira.json")


def _load():
    try:
        with open(_file(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def _save(items):
    with open(_file(), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)


def add(text):
    text = (text or "").strip(" .:-")
    if len(text) < 3:
        return "Nimani yodlab qolay? Masalan: yodlab qol: kalitlar tortmada."
    items = _load()
    items.append({"id": (items[-1]["id"] + 1) if items else 1, "text": text, "t": time.strftime("%Y-%m-%d %H:%M")})
    _save(items)
    warn = " Eslatma: parol va kalitlarni bu daftarga yozmang, u oddiy fayl." if SECRET_HINT.search(text) else ""
    return f"Yodlab qoldim ({len(items)}-yozuv): {text}.{warn}"


def _stem(w):
    return w[:5] if len(w) > 5 else w


_STOP = {"qayerda", "qaerda", "edi", "nima", "nimaydi", "qachon", "kim", "men", "mening", "bor", "bormi", "qanday", "haqida",
         "ayt", "ayting", "topib", "top", "esla", "eslab", "yodlab", "qol", "ni", "ga", "da", "dan", "bilan", "uchun"}


def find(query):
    items = _load()
    if not items:
        return "Xotiramda hali hech narsa yo'q. \"yodlab qol: ...\" deb o'rgating."
    words = [_stem(w) for w in re.findall(r"[\w']+", (query or "").lower()) if w not in _STOP and len(w) > 2]
    if not words:
        return list_(5)
    scored = []
    for it in items:
        low = it["text"].lower()
        sc = sum(1 for w in words if w in low)
        if sc:
            scored.append((sc, it["id"], it))
    if not scored:
        return "Bunday yozuv topolmadim. \"xotira ro'yxati\" desangiz hammasini aytaman."
    scored.sort(key=lambda x: (-x[0], -x[1]))
    top = [s[2] for s in scored[:3]]
    return " | ".join(f"{i['text']} ({i['t'][:10]})" for i in top)


def list_(n=8):
    items = _load()
    if not items:
        return "Xotira daftari bo'sh."
    last = items[-n:]
    return f"Jami {len(items)} ta yozuv. Oxirgilari: " + " | ".join(f"{i['id']}) {i['text']}" for i in last)


def forget(arg=""):
    items = _load()
    arg = (arg or "").strip().lower()
    if not items:
        return "Daftar allaqachon bo'sh."
    if arg in ("hammasini", "hammasi", "barchasini", "hamma"):
        _save([]); return f"Daftar tozalandi ({len(items)} ta yozuv o'chirildi)."
    m = re.search(r"\d+", arg)
    if m:
        n = int(m.group())
        new = [i for i in items if i["id"] != n]
        if len(new) == len(items):
            return f"{n}-yozuv topilmadi."
        _save(new); return f"{n}-yozuv o'chirildi."
    if arg in ("oxirgisini", "oxirgi", ""):
        gone = items.pop(); _save(items); return f"Oxirgi yozuv o'chirildi: {gone['text']}."
    q = [_stem(w) for w in re.findall(r"[\w']+", arg) if len(w) > 2 and w not in _STOP]
    new = [i for i in items if not (q and all(w in i["text"].lower() for w in q))]
    if len(new) == len(items):
        return "Bunday yozuv topilmadi."
    _save(new); return f"{len(items) - len(new)} ta yozuv o'chirildi."

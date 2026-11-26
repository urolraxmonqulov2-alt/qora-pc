"""Internetdan ma'lumot qidirish (DuckDuckGo) va aniq ob-havo (Open-Meteo).
Ikkalasi ham API kalit talab qilmaydi."""
import json
import re
import ssl
import urllib.parse
import urllib.request

MAX_CHARS = 1000  # kichik model xotirasiga sig'ishi uchun natijani qisqartiramiz

# O'zbekcha shahar nomi -> geokoder tushunadigan nom
_CITY_ALIASES = {
    "toshkent": "Tashkent", "samarqand": "Samarkand", "buxoro": "Bukhara",
    "andijon": "Andijan", "farg'ona": "Fergana", "fargona": "Fergana",
    "namangan": "Namangan", "nukus": "Nukus", "qarshi": "Karshi",
    "xiva": "Khiva", "urganch": "Urgench", "jizzax": "Jizzakh",
    "termiz": "Termez", "navoiy": "Navoi", "guliston": "Gulistan",
}


def _fetch_json(url: str) -> dict:
    # Windows sertifikatlar ombori buzilgan bo'lishi mumkin, shuning uchun certifi ishlatamiz
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers={"User-Agent": "QoraShahzoda/1.0"})
    with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _describe_weather(code) -> str:
    if code is None:
        return ""
    code = int(code)
    if code == 0:
        return "havo ochiq"
    if code in (1, 2):
        return "asosan ochiq"
    if code == 3:
        return "bulutli"
    if code in (45, 48):
        return "tuman"
    if 51 <= code <= 57:
        return "mayda yomg'ir"
    if code in (66, 67):
        return "muzli yomg'ir"
    if 61 <= code <= 65:
        return "yomg'ir"
    if 71 <= code <= 77 or code in (85, 86):
        return "qor"
    if 80 <= code <= 82:
        return "jala"
    if code >= 95:
        return "momaqaldiroq"
    return ""


def get_weather(city: str = "Toshkent") -> str:
    """Shahar uchun hozirgi va bugungi ob-havoni qisqa o'zbekcha gap qilib qaytaradi."""
    name = (city or "").strip() or "Toshkent"
    query = _CITY_ALIASES.get(name.lower(), name)
    try:
        geo = _fetch_json(
            "https://geocoding-api.open-meteo.com/v1/search?"
            + urllib.parse.urlencode({"name": query, "count": 1, "language": "en"})
        )
        places = geo.get("results") or []
        if not places:
            return f"'{name}' shahrini topa olmadim."
        place = places[0]
        data = _fetch_json(
            "https://api.open-meteo.com/v1/forecast?"
            + urllib.parse.urlencode({
                "latitude": place["latitude"],
                "longitude": place["longitude"],
                "current": "temperature_2m,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "timezone": "auto",
                "forecast_days": 1,
            })
        )
    except Exception as e:
        print(f"[Ob-havo xatosi] {e}")
        return "Ob-havoni olib bo'lmadi, internetni tekshiring."

    cur = data.get("current", {})
    daily = data.get("daily", {})
    parts = []

    temp = cur.get("temperature_2m")
    desc = _describe_weather(cur.get("weather_code"))
    if temp is not None:
        now = f"{name}: hozir {round(temp)} daraja"
        parts.append(now + (f", {desc}." if desc else "."))

    tmin = (daily.get("temperature_2m_min") or [None])[0]
    tmax = (daily.get("temperature_2m_max") or [None])[0]
    if tmin is not None and tmax is not None:
        parts.append(f"Bugun {round(tmin)} dan {round(tmax)} darajagacha.")

    rain = (daily.get("precipitation_probability_max") or [None])[0]
    if rain is not None:
        parts.append(f"Yog'ingarchilik ehtimoli {round(rain)} foiz.")

    wind = cur.get("wind_speed_10m")
    if wind is not None:
        parts.append(f"Shamol soatiga {round(wind)} kilometr.")

    return " ".join(parts) or "Ob-havo ma'lumotini ololmadim."


# Qidiruvga xalaqit beradigan savol so'zlari (nom va sanalar qoladi)
_QUESTION_WORDS = {
    "kim", "kimdir", "qachon", "nechanchi", "necha", "nechta", "qancha",
    "qayerda", "qayerga", "qayerdan", "qaysi", "yil", "nima",
}


def _clean_query(query: str) -> str:
    """'Bobur nechanchi yil tug'ilgan' -> 'Bobur tug'ilgan' (qidiruv aniqroq bo'ladi)."""
    query = re.sub(r"(?i)qora\s*sha[hx]zoda\W*", "", query)
    words = [w for w in query.split() if w.lower().strip("?,.!") not in _QUESTION_WORDS]
    return " ".join(words).strip(" ?!.,") or query.strip()


def _get_ddgs():
    try:
        from ddgs import DDGS
        return DDGS
    except ImportError:
        pass
    try:
        from duckduckgo_search import DDGS  # eski nomi
        return DDGS
    except ImportError:
        return None


def _ddg_search(query: str, max_results: int) -> list:
    DDGS = _get_ddgs()
    if DDGS is None:
        return []
    with DDGS() as ddgs:
        return list(ddgs.text(query, max_results=max_results))


def _wiki_search(query: str, lang: str) -> str:
    """Vikipediyadan maqolalarning kirish qismini oladi (sana, nom kabi faktlar uchun yaxshi)."""
    url = f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": query, "gsrlimit": 2, "prop": "extracts",
        "exintro": 1, "explaintext": 1, "exchars": 450, "redirects": 1,
    })
    data = _fetch_json(url)
    pages = (data.get("query") or {}).get("pages") or {}
    lines = []
    for page in sorted(pages.values(), key=lambda p: p.get("index.html", 0)):
        extract = (page.get("extract") or "").strip().replace("\n", " ")
        if extract:
            lines.append(f"- {page.get('title', '')}: {extract}")
    return "\n".join(lines)


# Vikipediyada ism qidirganda xalaqit beradigan fe'llar
_VERB_WORDS = {
    "tug'ilgan", "tugilgan", "vafot", "etgan", "bo'lgan", "haqida", "ayt",
    "ayting", "ber", "menga", "gapirib", "kashf", "etilgan", "ochilgan",
    "qurilgan", "yaratilgan", "asos", "solingan",
}


def _apostrophe_variants(text: str) -> list:
    """Vikipediyada o'zbekcha apostrof boshqacha yoziladi (oʻ, g‘ ...), hammasini sinaymiz."""
    variants = [text]
    if "'" in text:
        for ch in ("ʻ", "‘", "’", ""):
            variants.append(text.replace("'", ch))
    return variants


def _wiki_lookup(query: str):
    """(matn, xato) qaytaradi. Avval o'zbekcha Vikipediya, keyin inglizcha."""
    name_only = " ".join(
        w for w in query.split() if w.lower().strip("?,.!") not in _VERB_WORDS
    ) or query
    plan = [("uz", v) for v in _apostrophe_variants(name_only)]
    if name_only != query:
        plan.append(("uz", query))
    plan.append(("en", name_only))

    for lang, q in plan:
        try:
            text = _wiki_search(q, lang)
        except Exception as e:
            # Tarmoq xatosi: qolgan urinishlarni qilib vaqt yo'qotmaymiz
            return "", e
        if text:
            return text, None
    return "", None


def web_search(query: str, max_results: int = 4) -> str:
    """Avval DuckDuckGo, topilmasa Vikipediya (uz, keyin en). Natijani oddiy matn qilib qaytaradi."""
    cleaned = _clean_query(query)
    attempts = [query] if cleaned == query else [query, cleaned]
    last_error = None

    for q in attempts:
        try:
            results = _ddg_search(q, max_results)
        except Exception as e:  # masalan "No results found" yoki tarmoq xatosi
            last_error = e
            continue
        if results:
            lines = []
            for r in results:
                title = (r.get("title") or "").strip()
                body = (r.get("body") or "").strip()
                lines.append(f"- {title}: {body}")
            return "\n".join(lines)[:MAX_CHARS]

    text, wiki_error = _wiki_lookup(cleaned or query)
    if text:
        return text[:MAX_CHARS]
    if wiki_error is not None:
        last_error = wiki_error

    if _get_ddgs() is None:
        return "Qidiruv kutubxonasi o'rnatilmagan. Terminalda: pip install ddgs"
    if last_error is not None and "No results" not in str(last_error):
        # Uzun texnik xato ovozda o'qilmasin: konsolga yozamiz, qisqa gap qaytaramiz
        print(f"[Qidiruv xatosi] {last_error}")
        return "Internetdan qidirib bo'lmadi, internetni tekshiring."
    return "Hech narsa topilmadi."


if __name__ == "__main__":
    # Alohida sinash: python tools_web.py
    print(get_weather("Toshkent"))
    print()
    print(web_search("O'zbekiston poytaxti"))

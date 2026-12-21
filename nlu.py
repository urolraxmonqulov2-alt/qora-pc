"""Aqlli tushunish: qoidalar (router.py) tushunmagan gapni bulutli model buyruqqa aylantiradi.

Nutq tanish xatolari, sinonimlar, erkin gaplar ("ovozni biroz balandroq qil", "kompyuterni dam ol") shu yerda
tushuniladi. Model faqat quyidagi ro'yxatdagi buyruqlardan birini tanlay oladi, xavfli buyruqlar
(o'chirish, ko'chirish, quvvat) baribir brain.py da tasdiq so'raydi.

Model buyruq emas, oddiy suhbat deb topsa, None qaytaradi va suhbat odatdagidek davom etadi."""
import json
import re
import urllib.error
import urllib.request

import cloud
import config

# buyruq nomi -> (majburiy argumentlar, tavsif). Argumentlar nomi brain.run_tool bilan bir xil bo'lishi shart.
TOOLS = {
    "open_any_app": (("name",), "ilova yoki dasturni ochish. name: dastur nomi (chrome, word, photoshop, kalkulyator...)"),
    "close_app": (("name",), "ilovani yopish. name: dastur nomi"),
    "focus_window": (("name",), "ochiq oynaga o'tish. name: dastur nomi"),
    "youtube_play": (("query",), "YouTube'da videoni topib darrov qo'yish. query: video yoki qo'shiq nomi"),
    "search_youtube": (("query",), "YouTube'da qidirish natijalarini ochish. query"),
    "search_google": (("query",), "Google'da qidirish. query"),
    "get_weather": ((), "ob-havo. city (ixtiyoriy, masalan Toshkent)"),
    "time_now": ((), "hozirgi vaqt va sana"),
    "battery": ((), "zaryad holati"),
    "system_status": ((), "protsessor, xotira va disk holati"),
    "computer_info": ((), "kompyuter xususiyatlari"),
    "brightness": (("action",), "ekran yorqinligi. action: up | down | set | info; set bo'lsa value: 5-100"),
    "volume": (("action",), "ovoz balandligi. action: up | down | mute; ixtiyoriy steps: 1-25 (har biri ~2%)"),
    "media": (("action",), "musiqa/video. action: play_pause | next | prev"),
    "lock_screen": ((), "ekranni qulflash"),
    "screenshot": ((), "ekran suratini olib saqlash"),
    "screen_describe": ((), "ekranda nima borligini ko'rib aytib berish. ixtiyoriy question"),
    "open_folder": (("folder",), "papka ochish. folder: Desktop | Documents | Downloads | Pictures | Videos | Music"),
    "find_files": (("query",), "fayl qidirish. query: fayl nomi"),
    "open_file": (("query",), "faylni ochish. query: fayl nomi"),
    "read_file": (("query",), "faylni ovozda o'qib berish. query: fayl nomi"),
    "delete_file": (("query",), "faylni Savatchaga tashlash (tasdiq so'raladi). query: fayl nomi"),
    "move_file": (("query", "folder"), "faylni boshqa papkaga ko'chirish. query, folder (yuqoridagi nomlardan)"),
    "copy_file": (("query", "folder"), "faylni nusxalash. query, folder"),
    "rename_file": (("query", "new_name"), "fayl nomini o'zgartirish. query, new_name"),
    "make_folder": (("folder", "name"), "yangi papka yaratish. folder: qayerda (Desktop...), name: papka nomi"),
    "zip_item": (("query",), "fayl yoki papkani zip qilish. query"),
    "create_doc": (("topic",), "Word hujjat yozib yaratish. topic: mavzu"),
    "add_note": (("text",), "yozuv daftariga qayd qo'shish. text"),
    "read_notes": ((), "yozuvlarni o'qib berish"),
    "remind": (("text",), "eslatma. yoki seconds (necha soniyadan keyin), yoki hour+minute (+tomorrow:true). text: nima haqida"),
    "list_reminders": ((), "eslatmalar ro'yxati"),
    "type_text": (("text",), "ochiq oynaga matn yozish. text"),
    "press_enter": ((), "Enter tugmasini bosish"),
    "press_keys": (("keys",), "tugmalar kombinatsiyasi, masalan ctrl+s, alt+tab, f5, esc. keys"),
    "dictation": (("action",), "diktant rejimi. action: start | stop"),
    "window_action": (("action",), "joriy oyna. action: maximize | minimize | desktop | left | right"),
    "keyboard_layout": (("lang",), "klaviatura tili. lang: ru | en | uz | next"),
    "dark_mode": (("on",), "qorong'i rejim. on: true yoki false"),
    "settings_page": (("key",), "Windows sozlamalari. key: wifi | bluetooth | ekran | tovush | yangilanish | ilovalar | tarmoq | batareya | xavfsizlik | fon | til | vaqt | xotira | avtoyonish | maxfiylik | printer"),
    "diagnose": ((), "kompyuterda muammo bormi tekshirish"),
    "auto_fix": ((), "muammolarni topib tuzatish"),
    "fix": (("kind",), "muammoni tuzatish. kind: internet | explorer | sound | slow"),
    "heavy_apps": ((), "qaysi dastur xotira/protsessorni ko'p yeyapti"),
    "security_check": ((), "xavfsizlik holati (antivirus, firewall)"),
    "quick_scan": ((), "tezkor virus skaneri"),
    "clean_temp": ((), "keraksiz vaqtinchalik fayllarni tozalash"),
    "wifi_info": ((), "qaysi Wi-Fi'ga ulangan"),
    "wifi_list": ((), "atrofdagi Wi-Fi tarmoqlar"),
    "ip_info": ((), "IP manzil"),
    "speed_test": ((), "internet tezligini o'lchash"),
    "convert": (("amount", "frm", "to"), "valyuta. amount: son, frm va to: USD | EUR | RUB | UZS | GBP | KZT | CNY | TRY"),
    "translate": (("text", "lang"), "tarjima. text: tarjima qilinadigan matn, lang: inglizcha | ruscha | o'zbekcha | turkcha..."),
    "calc": (("expr",), "hisob-kitob. expr: faqat raqam va + - * / ( ) , masalan 12*4"),
    "tg_send": (("contact", "text"), "Telegramda xabar yuborish (tasdiq so'raladi). contact: odam nomi (yoki saqlanganlar), text"),
    "tg_unread": ((), "Telegramda o'qilmagan xabarlar"),
    "tg_read": (("contact",), "Telegramda shu odamning oxirgi xabarlarini o'qish. contact"),
    "screenshot_send": (("contact",), "ekran suratini Telegramga yuborish. contact"),
    "macro_run": (("name",), "oldindan yozilgan makrosni bajarish. name"),
    "agent": (("goal",), "ekranga qarab ilovani o'zi boshqarish (faqat boshqa buyruq mos kelmaganda va foydalanuvchi aniq ilova ichida ish qilishni so'raganda). goal"),
    "holo_open": ((), "qo'l bilan boshqariladigan gologramma oynasini ochish (kompyuter kamerasi yoqiladi). ixtiyoriy: model (mashina | samolyot | yer | atom | dnk | kristall), projector (true: proyektor/ikkinchi ekranda), pyramid (true: piramida rejimi)"),
    "holo_image": ((), "rasmni gologrammaga aylantirish. ixtiyoriy query: rasm nomi (ish stolidagi fayl); bo'sh bo'lsa oxirgi tashlangan rasm"),
    "holo_close": ((), "gologramma oynasini yopish"),
    "holo_cmd": (("cmd",), "ochiq gologramma oynasi uchun. cmd: next | prev | bigger | smaller | reset | spin_on | spin_off | pyramid_on | pyramid_off | projector_on | projector_off | model; model bo'lsa value: mashina | samolyot | yer | atom | dnk | kristall"),
    "power": (("action",), "kompyuterni o'chirish. action: shutdown | restart | sleep (tasdiq so'raladi)"),
    "cancel_shutdown": ((), "o'chirishni bekor qilish"),
}

_CATALOG = "\n".join(f"- {name}: {desc}" for name, (_, desc) in TOOLS.items())

SYSTEM = f"""Sen "Qora Shahzoda" ovozli yordamchisining buyruq tahlilchisisan. Foydalanuvchi o'zbek tilida (ba'zan ruscha so'z aralash) kompyuterga gapiradi. Matn nutq tanish orqali kelgani uchun so'zlar xato bo'lishi mumkin (masalan "yarad" = "yarat", "fotoshop" = Photoshop, "kotar" = ko'tar, "avtokad" = AutoCAD). Ma'noni o'zing tushun.

Vazifang: gap kompyuterda biror ishni bajarishni so'rasa, quyidagi buyruqlardan ENG MOSINI tanla va JSON qaytar.

Buyruqlar:
{_CATALOG}

Javob formati (faqat bitta JSON, boshqa matn yo'q):
  buyruq bo'lsa:     {{"tool": "volume", "args": {{"action": "up", "steps": 8}}}}
  buyruq bo'lmasa:   {{"tool": "chat"}}

Qoidalar:
- Savol, suhbat, bilim so'rash, salomlashish, fikr so'rash: {{"tool":"chat"}}.
- Faqat ro'yxatdagi nomlarni ishlat. Argument nomlari aynan yuqoridagidek bo'lsin.
- "biroz/ozgina" ovoz o'zgarishi: steps 3-5; "ancha/ko'proq": 10-15.
- Ilova nomlarini lotinda yoz (Photoshop, AutoCAD, Word, Excel, Chrome...).
- Dastur ichida ish qilish ("photoshopda yangi fayl och") faqat boshqa buyruq bo'lmasa: agent.
- Pul, parol, to'lov bilan bog'liq ishlar uchun buyruq tanlama: {{"tool":"chat"}}.
- Shubhang bo'lsa: {{"tool":"chat"}}. Hech qachon o'ylab topilgan buyruq nomi ishlatma."""

_FEWSHOT = [
    ("ovozni biroz balandroq qilsang", '{"tool":"volume","args":{"action":"up","steps":4}}'),
    ("kompyuterim qotib qoldi nima qilsam", '{"tool":"fix","args":{"kind":"slow"}}'),
    ("dadamga telegramdan yoz ertaga kelaman", '{"tool":"tg_send","args":{"contact":"dadam","text":"Ertaga kelaman"}}'),
    ("fotoshopni oching", '{"tool":"open_any_app","args":{"name":"Photoshop"}}'),
    ("o'zbekistonning poytaxti qaysi shahar", '{"tool":"chat"}'),
    ("ertalab oltida meni uyg'ot", '{"tool":"remind","args":{"hour":6,"minute":0,"tomorrow":true,"text":"Uyg\'onish vaqti"}}'),
]


def _call(user_text: str):
    """Modeldan xom javobni oladi yoki None."""
    key = cloud._load_key()
    if not key:
        return None
    messages = [{"role": "system", "content": SYSTEM}]
    for q, a in _FEWSHOT:
        messages += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    messages.append({"role": "user", "content": user_text})
    payload = {"model": config.CLOUD_MODEL, "messages": messages, "temperature": 0, "max_completion_tokens": 400}
    if config.CLOUD_MODEL.startswith("openai/gpt-oss"):
        payload["reasoning_effort"] = "low"
    req = urllib.request.Request(
        config.CLOUD_BASE_URL.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "User-Agent": "QoraShahzoda/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12, context=cloud._ssl_context()) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return (data["choices"][0]["message"].get("content") or "").strip()
    except urllib.error.HTTPError as e:
        print(f"[Tushunish] HTTP {e.code}")
    except Exception as e:
        print(f"[Tushunish] {type(e).__name__}: {e}")
    return None


def _validate(obj):
    """Model javobini tekshiradi: ruxsat etilgan buyruq va majburiy argumentlar bo'lsa (tool, args)."""
    if not isinstance(obj, dict):
        return None
    tool = obj.get("tool")
    if tool not in TOOLS:
        return None
    args = obj.get("args") or {}
    if not isinstance(args, dict):
        return None
    required, _ = TOOLS[tool]
    if any(args.get(r) in (None, "") for r in required):
        return None
    if tool == "remind" and not (args.get("seconds") or ("hour" in args and "minute" in args)):
        return None
    args = {k: v for k, v in args.items() if isinstance(k, str)}
    if tool == "volume":
        args["steps"] = max(1, min(int(args.get("steps", 5) or 5), 25))
    if tool == "brightness":
        if args.get("action") not in ("up", "down", "set", "info"):
            return None
        if args["action"] == "set":
            try:
                args["value"] = max(5, min(100, int(args.get("value"))))
            except (TypeError, ValueError):
                return None
    if tool == "dark_mode":
        args["on"] = args["on"] in (True, "true", "True", 1)
    if tool == "convert":
        try:
            args["amount"] = float(args["amount"])
        except (TypeError, ValueError):
            return None
    return tool, args


def interpret(user_text: str):
    """Gapni (tool, args) ga aylantiradi. Buyruq bo'lmasa yoki model javob bermasa None."""
    text = (user_text or "").strip()
    if not text or len(text) > 300 or not getattr(config, "NLU_ENABLED", True):
        return None
    raw = _call(text)
    if not raw:
        return None
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except ValueError:
        return None
    res = _validate(obj)
    if res:
        print(f"[Tushunish] {text!r} -> {res[0]} {res[1]}")
    return res

"""Ilovalarni boshqarish: oynaga o'tish, tugmalar kombinatsiyasi, sichqoncha va
"ekranni ko'rib ishlaydigan" agent (Photoshop, AutoCAD, Telegram, brauzer, sodda o'yinlar).

Agent ekran suratini vision modelga ko'rsatadi, model keyingi harakatni tanlaydi
(bosish, yozish, tugma), dastur uni bajaradi va yana ekranga qaraydi.

Xavfsizlik:
  - agent faqat tasdiqdan keyin ishga tushadi (brain.py da);
  - Esc tugmasini bosib turing: agent darrov to'xtaydi;
  - ko'pi bilan MAX_STEPS qadam;
  - parol, to'lov va bank amallari taqiqlangan (model "fail" qaytaradi)."""
import base64
import io
import json
import re
import sys
import time
import urllib.error
import urllib.request

import cloud
import config
import tools_pc

IS_WIN = sys.platform == "win32"
MAX_STEPS = 15
VISION_MODELS = ("qwen/qwen3.8-27b", "meta-models/muse-spark-open")

_dpi_set = False


def _dpi():
    """Ekran piksellari bilan sichqoncha koordinatalari mos tushishi uchun."""
    global _dpi_set
    if IS_WIN and not _dpi_set:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
        _dpi_set = True


# ---------------------------------------------------------------- ekran va vision
def grab_screen(max_width: int = 1280):
    """(jpeg baytlar, kengaytirish koeffitsienti, asl o'lcham). Ekran olinmasa (None, 1, None)."""
    try:
        from PIL import ImageGrab
    except ImportError:
        return None, 1.0, None
    _dpi()
    try:
        img = ImageGrab.grab().convert("RGB")
    except Exception:
        return None, 1.0, None
    full = img.size
    scale = 1.0
    if img.width > max_width:
        scale = img.width / max_width
        img = img.resize((max_width, int(img.height / scale)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return buf.getvalue(), scale, full


def _retry_seconds(detail: str):
    """Groq xabaridan 'try again in 1m3.5s' yoki '800ms' ni soniyaga aylantiradi."""
    m = re.search(r"try again in\s*([0-9.ms]+)", detail)
    if not m:
        return None
    t = m.group(1).rstrip(".")
    ms = re.fullmatch(r"(\d+(?:\.\d+)?)ms", t)
    if ms:
        return float(ms.group(1)) / 1000
    mm = re.fullmatch(r"(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", t)
    if not mm or not (mm.group(1) or mm.group(2)):
        return None
    return int(mm.group(1) or 0) * 60 + float(mm.group(2) or 0)


last_error = ""  # oxirgi vision xatosi (foydalanuvchiga ko'rsatish uchun)


def _fail(msg: str) -> None:
    global last_error
    last_error = msg
    print(f"[Vision] {msg}")


def vision(prompt: str, jpeg: bytes, system: str = "", max_tokens: int = 700):
    """Rasm + savolni vision modelga yuboradi. Matn yoki None qaytaradi (sababi konsolga yoziladi)."""
    global last_error
    last_error = ""
    key = cloud._load_key()
    if not key:
        _fail("kalit topilmadi (.env da GROQ_API_KEY)")
        return None
    b64 = base64.b64encode(jpeg).decode()
    models = (getattr(config, "VISION_MODEL", None),) + VISION_MODELS
    rate_waits = 0
    for model in [m for m in dict.fromkeys(models) if m]:
      retry_same = True
      while retry_same:
        retry_same = False
        base = {
            "model": model,
            "messages": ([{"role": "system", "content": system}] if system else []) + [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                ],
            }],
            "temperature": 0.1,
            "max_completion_tokens": max(max_tokens, 1500),  # fikrlash tokenlari ham shu limitdan ketadi
        }
        # avval fikrlashni o'chirib ko'ramiz, model bu parametrni tanimasa, usiz qaytaramiz
        for extra in ({"reasoning_effort": "none"}, {}):
            req = urllib.request.Request(
                config.CLOUD_BASE_URL.rstrip("/") + "/chat/completions",
                data=json.dumps({**base, **extra}).encode("utf-8"),
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                         "User-Agent": "QoraShahzoda/1.0"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=60, context=cloud._ssl_context()) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                choice = data["choices"][0]
                text = (choice["message"].get("content") or "").strip()
                text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
                if text:
                    return text
                _fail(f"{model}: bo'sh javob ({choice.get('finish_reason')})")
                break
            except urllib.error.HTTPError as e:
                try:
                    detail = e.read().decode("utf-8", "replace")[:1500]
                except Exception:
                    detail = ""
                _fail(f"{model}: HTTP {e.code} {detail}")
                if e.code == 400 and extra:
                    continue  # parametrsiz qayta urinamiz
                if e.code == 429:
                    wait = _retry_seconds(detail)
                    if wait is not None and wait <= 40 and rate_waits < 3:
                        rate_waits += 1
                        print(f"[Vision] limit, {wait:.0f} soniya kutaman...")
                        time.sleep(wait + 1)
                        retry_same = True
                        break
                    return None
                if e.code in (401, 403):
                    return None
                break
            except Exception as e:
                _fail(f"{model}: {type(e).__name__}: {e}")
                break
    return None


def describe_screen(question: str = "") -> str:
    jpeg, _, _ = grab_screen()
    if jpeg is None:
        return "Ekranni olib bo'lmadi."
    q = question.strip() or "Ekranda nima bor? Qisqa tushuntir."
    text = vision(
        f"{q}\nO'zbek tilida (lotin), 2-3 qisqa gapda javob ber. Markdown ishlatma.",
        jpeg, max_tokens=500)
    if not text:
        return f"Ekranni tahlil qila olmadim. Sabab: {last_error[:200] or 'noma`lum'}"
    return cloud._tidy(text)


# ---------------------------------------------------------------- oyna, tugma, sichqoncha
VK = {
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "windows": 0x5B,
    "enter": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20, "probel": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "insert": 0x2D, "printscreen": 0x2C,
}
for _i in range(1, 13):
    VK[f"f{_i}"] = 0x6F + _i
for _c in "abcdefghijklmnopqrstuvwxyz0123456789":
    VK[_c] = ord(_c.upper())

# Ovozda aytilgan nomlar
KEY_ALIASES = {
    "return": "enter", "ret": "enter", "arrowup": "up", "arrowdown": "down", "arrowleft": "left",
    "arrowright": "right", "spacebar": "space", "capslock": "tab", "cmd": "win", "super": "win",
    "pgup": "pageup", "pgdn": "pagedown", "pgdown": "pagedown", "prtsc": "printscreen",
    "kontrol": "ctrl", "kontrl": "ctrl", "control": "ctrl", "ktrl": "ctrl",
    "olt": "alt", "shift": "shift", "shifit": "shift", "vin": "win", "uindous": "win",
    "entr": "enter", "yesk": "esc", "eskeyp": "esc", "tabulyatsiya": "tab",
    "ef": "f", "pastga": "down", "yuqoriga": "up", "chapga": "left", "ongga": "right", "o'ngga": "right",
}
SAFE_COMBOS_BLOCK = {("alt", "f4")}  # butun oynani tasodifan yopmaslik uchun alohida buyruq bor


def _key_event(vk: int, up: bool = False):
    import ctypes
    ctypes.windll.user32.keybd_event(vk, 0, 2 if up else 0, 0)


def press_keys(combo: str) -> str:
    """'ctrl+s', 'ctrl shift n', 'f5', 'enter' kabi tugmalarni bosadi."""
    if not IS_WIN:
        return tools_pc._need_windows()
    parts = [p for p in re.split(r"[+\s,]+", combo.lower().strip()) if p]
    parts = [KEY_ALIASES.get(p, p) for p in parts]
    codes = []
    for p in parts:
        if p not in VK:
            return f"'{p}' degan tugmani bilmayman."
        codes.append(VK[p])
    if not codes:
        return "Qaysi tugmani bosay, xo'jayin?"
    if tuple(parts) in SAFE_COMBOS_BLOCK:
        return "Bu kombinatsiya xavfli, oynani yopish uchun 'yop' deng."
    for c in codes:
        _key_event(c)
        time.sleep(0.02)
    for c in reversed(codes):
        _key_event(c, up=True)
        time.sleep(0.02)
    return f"{'+'.join(parts)} bosildi."


def focus_window(name: str) -> str:
    """Nomi bo'yicha ochiq oynani oldinga chiqaradi."""
    if not IS_WIN:
        return tools_pc._need_windows()
    import ctypes
    from ears import normalize
    words = []
    for v in tools_pc._query_variants(name):
        words.append(v)
        for w in v.split():
            words.extend(tools_pc.PROC_HINTS.get(w, []))
    words = [w for w in dict.fromkeys(words) if w]
    if not words:
        return "Qaysi oynaga o'tay, xo'jayin?"
    user32 = ctypes.windll.user32
    for hwnd, pid, title, pname in tools_pc._top_windows():
        hay = f"{normalize(pname)} {normalize(title)}"
        if any(w in hay for w in words):
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.keybd_event(0x12, 0, 0, 0)  # Alt: Windows oldinga chiqarishga ruxsat berishi uchun
            user32.SetForegroundWindow(hwnd)
            user32.keybd_event(0x12, 0, 2, 0)
            return f"{name} oynasiga o'tdim."
    return f"Ochiq '{name}' oynasi topilmadi."


def window_action(action: str) -> str:
    """Joriy oyna: kattalashtirish, kichraytirish, stolni ko'rsatish."""
    combos = {"maximize": "win+up", "minimize": "win+down", "desktop": "win+d",
              "left": "win+left", "right": "win+right", "switch": "alt+tab",
              "taskview": "win+tab", "restore": "win+down"}
    if action not in combos:
        return "Bunday oyna amali yo'q."
    res = press_keys(combos[action])
    return res if "bosil" not in res else "Bajarildi."


def _cursor(x: int, y: int):
    import ctypes
    ctypes.windll.user32.SetCursorPos(int(x), int(y))


def click(x: int, y: int, button: str = "left", double: bool = False) -> None:
    import ctypes
    u = ctypes.windll.user32
    _cursor(x, y)
    time.sleep(0.08)
    down, up = (0x0002, 0x0004) if button == "left" else (0x0008, 0x0010)
    for _ in range(2 if double else 1):
        u.mouse_event(down, 0, 0, 0, 0)
        u.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.06)


def scroll(amount: int) -> None:
    """amount > 0: yuqoriga, < 0: pastga (har biri bitta 'tishcha')."""
    import ctypes
    ctypes.windll.user32.mouse_event(0x0800, 0, 0, int(amount * 120), 0)


def esc_pressed() -> bool:
    if not IS_WIN:
        return False
    import ctypes
    return bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)


# ---------------------------------------------------------------- agent
AGENT_SYSTEM = (
    "Sen Windows kompyuterini ekran surati orqali boshqaradigan agentsan. "
    "Har safar faqat BITTA keyingi harakatni JSON ko'rinishida qaytar, boshqa matn yozma.\n"
    'Format: {"action": "...", "x": 0, "y": 0, "text": "", "keys": "", "amount": 0, "note": ""}\n'
    "action qiymatlari: click, double_click, right_click (x,y: 0 dan 1000 gacha o'lchovda; chap-yuqori burchak 0,0, o'ng-past burchak 1000,1000), "
    "type (text), key (keys: faqat shu nomlar: enter, esc, tab, space, backspace, delete, up, down, left, right, f1-f12, harf/raqam; ctrl+s, alt+tab kabi birgalikda ham mumkin), scroll (amount: musbat yuqoriga, manfiy pastga), "
    "wait (animatsiya kutish), done (vazifa bajarildi), fail (bajarib bo'lmaydi).\n"
    "note: o'zbek tilida 3-6 so'z, nima qilayotganing.\n"
    "Qoidalar: parol, karta raqami, to'lov, bank va shaxsiy ma'lumot kiritma, buning o'rniga fail qaytar. "
    "Faqat foydalanuvchi so'ragan ishni qil. Vazifa bajarilganini ekranda ko'rsang done qaytar. "
    "Bir xil harakatni takrorlab, natija bo'lmasa fail qaytar."
)


def _parse_action(text: str):
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except Exception:
        return None
    return data if isinstance(data, dict) and data.get("action") else None


def run_agent(goal: str, say=None, max_steps: int = MAX_STEPS) -> str:
    """Vazifani ekranga qarab qadamma-qadam bajaradi. say(matn): jarayonni ovozda/yozuvda aytish."""
    if not IS_WIN:
        return tools_pc._need_windows()
    if not cloud._load_key():
        return "Bu uchun Groq kaliti kerak, .env faylini tekshiring."
    history = []
    last_sig, repeats = None, 0
    for step in range(1, max_steps + 1):
        if esc_pressed():
            return "To'xtatdim."
        jpeg, scale, full = grab_screen()
        if jpeg is None:
            return "Ekranni olib bo'lmadi."
        past = "; ".join(history[-6:]) or "yo'q"
        prompt = (f"Vazifa: {goal}\nOldingi harakatlar: {past}\nQadam {step}/{max_steps}. "
                  "Ekranga qarab keyingi harakatni JSON qilib ber.")
        text = vision(prompt, jpeg, system=AGENT_SYSTEM, max_tokens=300)
        act = _parse_action(text)
        if act is None:
            why = last_error or f"model javobi tushunarsiz: {str(text)[:120]}"
            print(f"[Agent] {why}")
            return f"Ekranni tushuna olmadim. Sabab: {why[:200]}"
        a = str(act.get("action", "")).lower()
        note = str(act.get("note", ""))[:60]
        if a == "done":
            return "Tayyor." + (f" {note}" if note else "")
        if a == "fail":
            return "Bajara olmadim." + (f" {note}" if note else "")
        sig = json.dumps(act, sort_keys=True)
        repeats = repeats + 1 if sig == last_sig else 0
        last_sig = sig
        if repeats >= 2:
            return "Natija chiqmadi, to'xtatdim."
        try:
            if a in ("click", "double_click", "right_click"):
                fx, fy = float(act.get("x", 0)), float(act.get("y", 0))
                if full and 0 <= fx <= 1000 and 0 <= fy <= 1000:
                    x, y = int(fx / 1000 * full[0]), int(fy / 1000 * full[1])   # 0-1000 o'lchov
                else:
                    x, y = int(fx * scale), int(fy * scale)                     # piksel (zaxira)
                if full and not (0 <= x < full[0] and 0 <= y < full[1]):
                    print(f"[Agent] koordinata ekrandan tashqarida: {fx},{fy}")
                    return "Noto'g'ri joyni tanladim, to'xtatdim."
                click(x, y, "right" if a == "right_click" else "left", a == "double_click")
            elif a == "type":
                tools_pc.type_text(str(act.get("text", ""))[:500])
            elif a == "key":
                r = press_keys(str(act.get("keys", "")))
                if "bilmayman" in r or "xavfli" in r:
                    return r
            elif a == "scroll":
                scroll(int(act.get("amount", -3)))
            elif a == "wait":
                time.sleep(1.5)
            else:
                return "Noma'lum harakat, to'xtatdim."
        except Exception as e:
            return f"Xatolik: {e}"
        history.append(f"{a} {note}".strip())
        if say and note:
            try:
                say(note)
            except Exception:
                pass
        time.sleep(1.5)
    return f"{max_steps} qadamda tugata olmadim. Vazifani soddaroq qilib ayting."

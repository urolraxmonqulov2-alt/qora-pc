"""Qo'shimcha imkoniyatlar: tarmoq (Wi-Fi, IP, tezlik), valyuta kursi, tarjima, hisob-kitob,
ekran surati va muammolarni o'zi tuzatish."""
import ast
import json
import operator
import re
import socket
import subprocess
import sys
import time
import urllib.request

import cloud
import tools_pc

IS_WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WIN else 0


def _run(cmd, timeout=25) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW,
                       encoding="utf-8", errors="replace")
    return (r.stdout or "") + (r.stderr or "")


def _get(url: str, timeout: int = 8, raw: bool = False):
    req = urllib.request.Request(url, headers={"User-Agent": "QoraShahzoda/1.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=cloud._ssl_context()) as resp:
        data = resp.read()
    return data if raw else json.loads(data.decode("utf-8"))


# ---------------------------------------------------------------- TARMOQ
def wifi_info() -> str:
    if not IS_WIN:
        return tools_pc._need_windows()
    out = _run(["netsh", "wlan", "show", "interfaces"])
    ssid = re.search(r"^\s*SSID\s*:\s*(.+)$", out, re.M)
    signal = re.search(r"^\s*(?:Signal|Signal darajasi)\s*:\s*(\d+)%", out, re.M)
    if not ssid:
        return "Wi-Fi'ga ulanmagansiz (yoki Wi-Fi adapteri yo'q)."
    msg = f"Wi-Fi: {ssid.group(1).strip()}"
    if signal:
        msg += f", signal {signal.group(1)} foiz"
    return msg + "."


def wifi_list() -> str:
    if not IS_WIN:
        return tools_pc._need_windows()
    out = _run(["netsh", "wlan", "show", "networks"])
    names = []
    for m in re.finditer(r"^\s*SSID \d+\s*:\s*(.*)$", out, re.M):
        n = m.group(1).strip()
        if n and n not in names:
            names.append(n)
    if not names:
        return "Atrofda Wi-Fi tarmoq topilmadi."
    return f"Atrofda {len(names)} ta tarmoq: " + ", ".join(names[:8]) + "."


def _local_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


def ip_info() -> str:
    local = _local_ip()
    try:
        pub = _get("https://api.ipify.org?format=json").get("ip", "")
    except Exception:
        pub = ""
    if not local and not pub:
        return "IP manzilni aniqlab bo'lmadi, internetni tekshiring."
    parts = []
    if local:
        parts.append(f"ichki IP {local}")
    if pub:
        parts.append(f"tashqi IP {pub}")
    return "Sizning " + ", ".join(parts) + "."


def _ping_ms() -> float:
    t = time.perf_counter()
    s = socket.create_connection(("1.1.1.1", 443), timeout=4)
    s.close()
    return (time.perf_counter() - t) * 1000


def speed_test() -> str:
    try:
        ping = _ping_ms()
    except OSError:
        return "Internet yo'q yoki juda sekin, ulanib bo'lmadi."
    size = 15_000_000
    t = time.perf_counter()
    try:
        got = len(_get(f"https://speed.cloudflare.com/__down?bytes={size}", timeout=25, raw=True))
    except Exception:
        return f"Ping {ping:.0f} millisekund, lekin tezlikni o'lchab bo'lmadi."
    dt = max(time.perf_counter() - t, 0.01)
    mbit = got * 8 / dt / 1e6
    return f"Yuklab olish tezligi taxminan {mbit:.0f} megabit sekundiga, ping {ping:.0f} millisekund."


# ---------------------------------------------------------------- VALYUTA, TARJIMA, HISOB
CURRENCY_ALIASES = {
    "dollar": "USD", "dollr": "USD", "usd": "USD", "yevro": "EUR", "evro": "EUR", "euro": "EUR",
    "eur": "EUR", "rubl": "RUB", "rub": "RUB", "so'm": "UZS", "som": "UZS", "uzs": "UZS",
    "funt": "GBP", "gbp": "GBP", "tenge": "KZT", "kzt": "KZT", "yuan": "CNY", "yen": "JPY",
    "lira": "TRY", "try": "TRY", "won": "KRW", "dirham": "AED", "aed": "AED",
}
CURRENCY_UZ = {"USD": "dollar", "EUR": "yevro", "RUB": "rubl", "UZS": "so'm", "GBP": "funt",
               "KZT": "tenge", "CNY": "yuan", "JPY": "yen", "TRY": "lira", "KRW": "von", "AED": "dirham"}


def currency_code(token: str):
    for key, code in CURRENCY_ALIASES.items():
        if token.startswith(key):
            return code
    return None


def _fmt(num: float) -> str:
    if num >= 100:
        return f"{num:,.0f}".replace(",", " ")
    return f"{num:,.2f}".replace(",", " ")


def convert(amount: float, frm: str, to: str) -> str:
    try:
        data = _get(f"https://open.er-api.com/v6/latest/{frm}")
        rate = data["rates"][to]
    except Exception:
        return "Kursni olib bo'lmadi, internetni tekshiring."
    res = amount * rate
    a = _fmt(amount) if amount != int(amount) else f"{int(amount)}"
    return f"{a} {CURRENCY_UZ.get(frm, frm)} taxminan {_fmt(res)} {CURRENCY_UZ.get(to, to)}."


LANGS = {
    "ingliz": "inglizcha", "rus": "ruscha", "o'zbek": "o'zbekcha", "ozbek": "o'zbekcha",
    "turk": "turkcha", "arab": "arabcha", "koreys": "koreyscha", "nemis": "nemischa",
    "fransuz": "fransuzcha", "xitoy": "xitoycha", "yapon": "yaponcha", "ispan": "ispancha",
    "italyan": "italyancha", "tojik": "tojikcha", "qozoq": "qozoqcha",
}


def lang_name(token: str):
    for key, name in LANGS.items():
        if token.startswith(key):
            return name
    return None


def translate(text: str, lang: str) -> str:
    text = (text or "").strip()
    if not text:
        return "Nimani tarjima qilay, xo'jayin?"
    out = cloud.generate(
        f"Quyidagi matnni {lang} tarjima qil. Faqat tarjimaning o'zini yoz, izoh yozma.\n\n{text}",
        system="Sen aniq tarjimonsan.", max_tokens=600)
    if not out:
        return "Tarjima qila olmadim, Groq kalitini va internetni tekshiring."
    return cloud._tidy(out) if len(out) < 400 else out[:400]


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow, ast.USub: operator.neg,
        ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        a, b = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(b) > 100:
            raise ValueError("katta daraja")
        return _OPS[type(node.op)](a, b)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    raise ValueError("bu ifoda mumkin emas")


def calc(expr: str) -> str:
    e = expr.lower().replace(",", ".").replace("×", "*").replace("÷", "/").replace("^", "**")
    e = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*(?:dan|ning)?\s*(\d+(?:\.\d+)?)", r"(\2*\1/100)", e)
    e = re.sub(r"[^0-9+\-*/().% ]", "", e).strip()
    if not e or not re.search(r"\d", e):
        return "Hisoblash uchun ifodani tushunmadim."
    try:
        val = _eval(ast.parse(e, mode="eval"))
    except ZeroDivisionError:
        return "Nolga bo'lib bo'lmaydi."
    except Exception:
        return "Bu ifodani hisoblay olmadim."
    if isinstance(val, float):
        val = round(val, 6)
        if val == int(val):
            val = int(val)
    return f"Javob: {_fmt(val) if isinstance(val, (int, float)) and abs(val) >= 1000 else val}."


# ---------------------------------------------------------------- EKRAN SURATI
def screenshot_file():
    """Ekran suratini Rasmlar papkasiga saqlab, yo'lini qaytaradi (xato bo'lsa None)."""
    import os
    try:
        from PIL import ImageGrab
    except ImportError:
        return None
    folder = tools_pc.known_dirs().get("Pictures") or os.path.expanduser("~")
    path = os.path.join(folder, time.strftime("Qora_Shahzoda_ekran_%Y%m%d_%H%M%S.png"))
    try:
        ImageGrab.grab(all_screens=True).save(path)
    except Exception:
        return None
    return path


# ---------------------------------------------------------------- MUAMMOLARNI TUZATISH
def fix_internet() -> str:
    """DNS keshini tozalab, internetni qayta tekshiradi (administrator talab qilinmaydi)."""
    if not IS_WIN:
        return tools_pc._need_windows()
    _run(["ipconfig", "/flushdns"])
    try:
        _ping_ms()
        return "DNS keshini tozaladim, internet ishlayapti."
    except OSError:
        pass
    if wifi_info().startswith("Wi-Fi:"):
        return ("DNS keshini tozaladim, lekin internet hali yo'q. Wi-Fi ulangan, ehtimol "
                "router yoki provayderda muammo. Routerni 30 soniyaga o'chirib yoqing.")
    return "Internet yo'q: Wi-Fi ulanmagan. Wi-Fi tarmoqni tanlab ulaning."


def restart_explorer() -> str:
    if not IS_WIN:
        return tools_pc._need_windows()
    _run(["taskkill", "/f", "/im", "explorer.exe"])
    subprocess.Popen(["explorer.exe"], creationflags=NO_WINDOW)
    return "Ish stoli va vazifalar panelini qayta ishga tushirdim."


def fix_sound() -> str:
    if not IS_WIN:
        return tools_pc._need_windows()
    out = tools_pc._ps("try { Restart-Service audiosrv -Force -ErrorAction Stop; 'OK' } catch { 'XATO' }", timeout=30)
    if "OK" in out:
        return "Tovush xizmatini qayta ishga tushirdim."
    return "Tovush xizmatini qayta ishga tushirish uchun dasturni administrator sifatida ishga tushiring."


def fix_slow() -> str:
    """Sekin ishlash: nima yeyayotganini aytadi va eng yaxshi yechimni tavsiya qiladi."""
    import tools_pro
    heavy = tools_pro.heavy_apps()
    mb = tools_pro.temp_size() / (1024 ** 2)
    tips = []
    if mb >= 300:
        tips.append(f"vaqtinchalik fayllar {mb:.0f} megabayt, 'keraksiz fayllarni tozala' deng")
    tips.append("kerak bo'lmagan og'ir ilovani 'ilovani yop' bilan yoping")
    return heavy + " Tavsiya: " + "; ".join(tips) + "."


FIXES = {
    "internet": fix_internet,
    "explorer": restart_explorer,
    "sound": fix_sound,
    "slow": fix_slow,
}


def fix(kind: str) -> str:
    fn = FIXES.get(kind)
    return fn() if fn else "Bunday muammoni tuzata olmayman."


def auto_fix() -> str:
    """Umumiy tashxis, so'ng internet muammosi bo'lsa tuzatadi."""
    import tools_pro
    report = tools_pro.diagnose()
    low = report.lower()
    if "internet" in low and ("yo'q" in low or "ulanmag" in low):
        return report + " " + fix_internet()
    return report

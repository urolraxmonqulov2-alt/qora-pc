"""Kundalik yordamchilar: xarajat daftari va fayllarni tartiblash."""
import csv
import json
import os
import re
import shutil
import time
from datetime import datetime, timedelta

import paths


def _data(name):
    d = os.path.join(paths.app_dir(), "data")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, name)


# ======================= xarajat daftari =======================
UNITS = {"bir": 1, "ikki": 2, "uch": 3, "to'rt": 4, "tort": 4, "besh": 5, "olti": 6, "yetti": 7, "sakkiz": 8,
         "to'qqiz": 9, "toqqiz": 9}
TENS = {"o'n": 10, "on": 10, "yigirma": 20, "o'ttiz": 30, "ottiz": 30, "qirq": 40, "ellik": 50, "oltmish": 60,
        "yetmish": 70, "sakson": 80, "to'qson": 90, "toqson": 90}


def parse_amount(text: str):
    """'50 ming', '1.5 mln', 'ellik ming', '120000 so'm' -> so'mdagi son. Topilmasa None."""
    t = text.lower().replace("’", "'").replace("`", "'").replace("‘", "'")
    t = re.sub(r"(?<=\d)[ ,](?=\d{3}\b)", "", t)   # 120 000 -> 120000
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(ming|mln|million|milliard|mlrd|k)?", t)
    if m:
        v = float(m.group(1).replace(",", "."))
        mult = {"ming": 1000, "k": 1000, "mln": 10 ** 6, "million": 10 ** 6, "milliard": 10 ** 9, "mlrd": 10 ** 9}.get(m.group(2) or "", 1)
        return int(round(v * mult))
    # so'z bilan
    toks = re.findall(r"[a-zo'g']+", t)
    total, cur, found = 0, 0, False
    for w in toks:
        if w in UNITS:
            cur += UNITS[w]
            found = True
        elif w in TENS:
            cur += TENS[w]
            found = True
        elif w == "yuz":
            cur = (cur or 1) * 100
            found = True
        elif w == "ming":
            total += (cur or 1) * 1000
            cur = 0
            found = True
        elif w in ("million", "mln"):
            total += (cur or 1) * 10 ** 6
            cur = 0
            found = True
    return total + cur if found and total + cur > 0 else None


def fmt_money(v: int) -> str:
    v = int(v)
    if v >= 1_000_000 and v % 1000 == 0:
        mln = v / 1_000_000
        return (f"{mln:.2f}".rstrip("0").rstrip(".")) + " million so'm"
    if v >= 1000 and v % 1000 == 0:
        return f"{v // 1000} ming so'm"
    return f"{v} so'm"


_FILE = lambda: _data("xarajat.csv")


def _rows():
    try:
        with open(_FILE(), encoding="utf-8", newline="") as f:
            return [r for r in csv.reader(f) if len(r) >= 4]
    except OSError:
        return []


def add_expense(amount: int, kind: str = "chiqim", note: str = "") -> str:
    if not amount or amount <= 0:
        return "Summani tushunmadim. Masalan: bugun 50 ming sarfladim, tushlik."
    with open(_FILE(), "a", encoding="utf-8", newline="") as f:
        csv.writer(f).writerow([datetime.now().strftime("%Y-%m-%d %H:%M"), int(amount), kind, note.strip()])
    word = "kirimga" if kind == "kirim" else "xarajatga"
    extra = f" ({note.strip()})" if note.strip() else ""
    return f"{fmt_money(amount)} {word} yozdim{extra}."


def undo_expense() -> str:
    rows = _rows()
    if not rows:
        return "Daftarda yozuv yo'q."
    last = rows.pop()
    with open(_FILE(), "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(rows)
    return f"Oxirgi yozuvni o'chirdim: {fmt_money(int(last[1]))} {last[3]}".strip() + "."


def report(period: str = "bugun") -> str:
    now = datetime.now()
    if period == "oy":
        start, label = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0), "Shu oy"
    elif period == "hafta":
        start, label = (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0), "Oxirgi 7 kunda"
    else:
        start, label = now.replace(hour=0, minute=0, second=0, microsecond=0), "Bugun"
    out = inc = 0
    cats = {}
    for d, a, k, n in _rows():
        try:
            if datetime.strptime(d, "%Y-%m-%d %H:%M") < start:
                continue
            a = int(a)
        except ValueError:
            continue
        if k == "kirim":
            inc += a
        else:
            out += a
            key = (n.strip().lower() or "boshqa")
            cats[key] = cats.get(key, 0) + a
    if not out and not inc:
        return f"{label} yozuv yo'q."
    parts = [f"{label} {fmt_money(out)} sarfladingiz"]
    if inc:
        parts.append(f"{fmt_money(inc)} kirim bo'ldi")
    top = sorted(cats.items(), key=lambda x: -x[1])[:3]
    if top and out:
        parts.append("eng ko'pi: " + ", ".join(f"{k} {fmt_money(v)}" for k, v in top))
    if inc and out:
        parts.append(f"qoldiq {fmt_money(abs(inc - out))}" + (" minus" if out > inc else ""))
    return ", ".join(parts) + "."


# ======================= fayllarni tartiblash =======================
KINDS = {
    "Rasmlar": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".svg"},
    "Hujjatlar": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".csv", ".odt"},
    "Video": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm"},
    "Musiqa": {".mp3", ".wav", ".m4a", ".flac", ".ogg"},
    "Arxivlar": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Dasturlar": {".exe", ".msi"},
}
TEMP_EXT = {".crdownload", ".part", ".tmp", ".download", ".opdownload"}
ROOT = "Tartiblangan"
_LOG = lambda: _data("tartib_log.json")


def _kind(name):
    ext = os.path.splitext(name)[1].lower()
    for k, exts in KINDS.items():
        if ext in exts:
            return k
    return None


def plan_organize(folder: str, min_age: int = 120):
    """[(manba, nishon_papka_nomi)] - faqat papkaning o'zidagi (ichki papkalarsiz), tugab bo'lgan fayllar."""
    moves = []
    now = time.time()
    try:
        names = os.listdir(folder)
    except OSError:
        return moves
    for n in names:
        p = os.path.join(folder, n)
        if not os.path.isfile(p) or n.startswith((".", "~$")):
            continue
        if os.path.splitext(n)[1].lower() in TEMP_EXT:
            continue
        try:
            if now - os.path.getmtime(p) < min_age:
                continue
        except OSError:
            continue
        k = _kind(n)
        if k:
            moves.append((p, k))
    return moves


def _unique(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 2
    while os.path.exists(f"{base} ({i}){ext}"):
        i += 1
    return f"{base} ({i}){ext}"


def organize(folder: str, label: str, confirm) -> str:
    moves = plan_organize(folder)
    if not moves:
        return f"{label} papkasida tartiblanadigan fayl topilmadi."
    cnt = {}
    for _, k in moves:
        cnt[k] = cnt.get(k, 0) + 1
    summ = ", ".join(f"{k} {n} ta" for k, n in sorted(cnt.items(), key=lambda x: -x[1]))
    if not confirm(f"{label} papkasidagi {len(moves)} ta faylni «{ROOT}» ichidagi papkalarga ajrataymi? {summ}. "
                   f"Hech narsa o'chirilmaydi, keyin qaytarish mumkin."):
        return "Bekor qilindi."
    done = []
    for src, k in moves:
        dst_dir = os.path.join(folder, ROOT, k)
        try:
            os.makedirs(dst_dir, exist_ok=True)
            dst = _unique(os.path.join(dst_dir, os.path.basename(src)))
            shutil.move(src, dst)
            done.append([src, dst])
        except OSError:
            continue
    with open(_LOG(), "w", encoding="utf-8") as f:
        json.dump({"time": time.time(), "moves": done}, f, ensure_ascii=False)
    return f"{len(done)} ta faylni tartibladim: {summ}. Qaytarish uchun: tartiblashni bekor qil."


def undo_organize() -> str:
    try:
        with open(_LOG(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return "Qaytariladigan tartiblash yo'q."
    back = 0
    for src, dst in data.get("moves", []):
        if os.path.exists(dst):
            try:
                shutil.move(dst, _unique(src))
                back += 1
            except OSError:
                pass
    try:
        os.remove(_LOG())
    except OSError:
        pass
    return f"{back} ta fayl joyiga qaytarildi."

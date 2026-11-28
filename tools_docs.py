"""Hujjatlar, fayl amallari, eslatmalar va rejalar.

Xavfsizlik qoidalari:
  - fayllar bilan ishlash faqat shaxsiy papkalar ichida (Ish stoli, Hujjatlar, Yuklamalar, ...);
  - hech qachon mavjud faylning ustidan yozilmaydi (nom band bo'lsa (2), (3) qo'shiladi);
  - nusxalash va nomini o'zgartirish brain.py da tasdiq bilan bajariladi;
  - hech narsa o'chirilmaydi (eslatmalarni tozalashdan tashqari, u ham tasdiq bilan)."""
import json
import os
import re
import shutil
import sys
import threading
import time
from datetime import datetime, timedelta

import cloud
import paths
import tools_pc
from ears import normalize

IS_WIN = sys.platform == "win32"
INVALID = '<>:"/\\|?*'


# ---------------------------------------------------------------- umumiy
def _docs_dir() -> str:
    d = tools_pc.known_dirs()
    return d.get("Documents") or d.get("Desktop") or os.path.expanduser("~")


def _data_dir() -> str:
    p = os.path.join(paths.app_dir(), "data")
    os.makedirs(p, exist_ok=True)
    return p


def _safe_name(name: str, default: str = "Yangi") -> str:
    name = "".join(c for c in (name or "") if c not in INVALID and ord(c) >= 32).strip(" .")
    return name[:80] or default


def _unique(path: str) -> str:
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(path):
        path = f"{base} ({n}){ext}"
        n += 1
    return path


def _open(path: str) -> None:
    if IS_WIN:
        os.startfile(path)  # noqa: S606  # type: ignore[attr-defined]


def _inside_safe(path: str) -> bool:
    rp = os.path.realpath(path)
    return any(rp.startswith(os.path.realpath(d) + os.sep) for d in tools_pc.known_dirs().values())


# ---------------------------------------------------------------- hujjat yaratish
DOC_SYSTEM = (
    "Sen hujjat yozuvchisan. O'zbek tilida (lotin yozuvida) aniq, tartibli hujjat yoz. "
    "Birinchi qatorda '# ' bilan sarlavha, bo'limlar sarlavhasi '## ' bilan, ro'yxat bandlari '- ' bilan, "
    "qolgani oddiy abzaclar. Boshqa markdown (qalin, jadval, kod) ishlatma. Kirish yoki izoh yozma, faqat hujjat."
)


def _write_docx(path: str, text: str) -> None:
    from docx import Document

    doc = Document()
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if line.startswith("# "):
            doc.add_heading(line[2:].strip(), level=0)
        elif line.startswith("## "):
            doc.add_heading(line[3:].strip(), level=1)
        elif line.startswith("### "):
            doc.add_heading(line[4:].strip(), level=2)
        elif re.match(r"^\s*[-*•]\s+", line):
            doc.add_paragraph(re.sub(r"^\s*[-*•]\s+", "", line), style="List Bullet")
        else:
            doc.add_paragraph(line.strip())
    doc.save(path)


def create_doc(topic: str) -> str:
    topic = (topic or "").strip()
    if not topic:
        return "Qaysi mavzuda hujjat yozay?"
    text = cloud.generate(
        f"Mavzu: {topic}\nShu mavzuda taxminan 300-500 so'zli hujjat yoz.", DOC_SYSTEM, max_tokens=3500)
    if not text:
        reasons = {"nokey": "Groq kaliti topilmadi", "key": "Groq kaliti noto'g'ri", "limit": "Groq limiti tugadi",
                   "network": "internet yo'q"}
        return f"Hujjatni yoza olmadim: {reasons.get(cloud.last_error, 'bulutli model javob bermadi')}."
    title = _safe_name(topic[:50], "Hujjat")
    stamp = datetime.now().strftime("%Y-%m-%d")
    folder = _docs_dir()
    try:
        path = _unique(os.path.join(folder, f"{title} {stamp}.docx"))
        _write_docx(path, text)
        note = ""
    except ImportError:
        path = _unique(os.path.join(folder, f"{title} {stamp}.txt"))
        with open(path, "w", encoding="utf-8") as f:
            f.write(re.sub(r"^#+\s*", "", text, flags=re.M))
        note = " Word uchun terminalda pip install python-docx kerak, hozircha oddiy matn qildim."
    except Exception as e:
        return f"Hujjatni saqlay olmadim: {e}"
    try:
        _open(path)
    except Exception:
        pass
    return f"Hujjat tayyor: {os.path.basename(path)}, Hujjatlar papkasida. Ochdim.{note}"


# ---------------------------------------------------------------- faylni o'qib berish
TEXT_EXT = {".txt", ".md", ".csv", ".log", ".json", ".py", ".ini", ".xml", ".html", ".rtf"}


def _read_any(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in TEXT_EXT:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(20000)
    if ext == ".docx":
        from docx import Document

        return "\n".join(p.text for p in Document(path).paragraphs)
    if ext == ".pdf":
        from pypdf import PdfReader  # ixtiyoriy kutubxona

        r = PdfReader(path)
        return "\n".join((pg.extract_text() or "") for pg in r.pages[:5])
    raise ValueError("format")


def read_file(query: str) -> str:
    path = tools_pc.resolve_file(query)
    if not path:
        return f"'{query}' nomli fayl topilmadi."
    try:
        text = _read_any(path)
    except ValueError:
        return f"{os.path.basename(path)} turini o'qiy olmayman (matn, Word va PDF'ni o'qiyman)."
    except ImportError:
        return "Bu fayl turini o'qish uchun qo'shimcha kutubxona kerak (Word uchun python-docx, PDF uchun pypdf)."
    except Exception as e:
        return f"Faylni o'qiy olmadim: {e}"
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return f"{os.path.basename(path)} bo'sh."
    more = " ... Davomi bor." if len(text) > 700 else ""
    return f"{os.path.basename(path)}: {text[:700]}{more}"


# ---------------------------------------------------------------- nusxalash, nomini o'zgartirish, papka, zip
def copy_file(path: str, folder_key: str) -> str:
    dest = tools_pc.known_dirs().get(folder_key)
    if not dest or not tools_pc._is_safe_file(path):
        return "Bu faylni nusxalashga ruxsat yo'q."
    target = _unique(os.path.join(dest, os.path.basename(path)))
    shutil.copy2(path, target)
    return f"{os.path.basename(path)} nusxasi {tools_pc.FOLDER_UZ.get(folder_key, folder_key)} papkasiga qo'yildi."


def rename_file(path: str, new_name: str) -> str:
    if not tools_pc._is_safe_file(path):
        return "Bu faylning nomini o'zgartirishga ruxsat yo'q."
    new_name = _safe_name(new_name, "")
    if not new_name:
        return "Yangi nom noto'g'ri."
    ext = os.path.splitext(path)[1]
    if not os.path.splitext(new_name)[1]:
        new_name += ext  # kengaytma saqlanadi
    target = _unique(os.path.join(os.path.dirname(path), new_name))
    os.rename(path, target)
    return f"Fayl nomi {os.path.basename(target)} bo'ldi."


def make_folder(folder_key: str, name: str) -> str:
    base = tools_pc.known_dirs().get(folder_key)
    name = _safe_name(name, "")
    if not base or not name:
        return "Papka nomini tushunmadim."
    target = os.path.join(base, name)
    if os.path.exists(target):
        return f"{name} papkasi allaqachon bor."
    os.makedirs(target)
    try:
        _open(target)
    except Exception:
        pass
    return f"{name} papkasi {tools_pc.FOLDER_UZ.get(folder_key, folder_key)} ichida yaratildi."


def find_dir(query: str, max_seconds: float = 4.0):
    """Shaxsiy papkalar ichida nomi mos keladigan papkani topadi (3 qavatgacha)."""
    toks = [t for t in normalize(query).split() if t]
    if not toks:
        return None
    start = time.time()
    best = None
    for base in tools_pc.known_dirs().values():
        depth0 = base.rstrip(os.sep).count(os.sep)
        for root, dirs, _files in os.walk(base):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in tools_pc.SKIP_DIRS]
            if root.count(os.sep) - depth0 >= 3:
                dirs[:] = []
            for d in dirs:
                nd = normalize(d)
                if all(t in nd for t in toks):
                    score = 0 if nd == " ".join(toks) else 1
                    if best is None or score < best[0]:
                        best = (score, os.path.join(root, d))
            if time.time() - start > max_seconds:
                break
    return best[1] if best else None


def _tree_size(path: str, limit: int) -> int:
    total = 0
    for root, _d, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
            if total > limit:
                return total
    return total


def zip_item(query: str) -> str:
    folder = find_dir(query)
    if folder and _inside_safe(folder):
        if _tree_size(folder, 2 * 1024 ** 3) > 2 * 1024 ** 3:
            return "Papka 2 gigabayt'dan katta, uni zip qilmayman."
        out = _unique(folder + ".zip")
        shutil.make_archive(out[:-4], "zip", root_dir=folder)
        return f"{os.path.basename(folder)} papkasi zip qilindi: {os.path.basename(out)}."
    path = tools_pc.resolve_file(query)
    if path:
        out = _unique(os.path.splitext(path)[0] + ".zip")
        import zipfile

        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(path, os.path.basename(path))
        return f"{os.path.basename(path)} zip qilindi: {os.path.basename(out)}."
    return f"'{query}' nomli papka yoki fayl topilmadi."


# ---------------------------------------------------------------- eslatma yozuvlari (daftar)
def _notes_path() -> str:
    return os.path.join(_data_dir(), "notes.txt")


def add_note(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return "Nimani yozib qo'yay?"
    with open(_notes_path(), "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M} | {text}\n")
    return "Yozib qo'ydim."


def read_notes(limit: int = 5) -> str:
    try:
        with open(_notes_path(), encoding="utf-8") as f:
            lines = [ln.strip() for ln in f if ln.strip()]
    except OSError:
        return "Hali yozuvlar yo'q."
    if not lines:
        return "Hali yozuvlar yo'q."
    last = [ln.split(" | ", 1)[-1] for ln in lines[-limit:]]
    return f"Oxirgi {len(last)} ta yozuv: " + "; ".join(last) + "."


# ---------------------------------------------------------------- vaqtli eslatmalar
_lock = threading.Lock()
_announce = None
_thread = None


def _rem_path() -> str:
    return os.path.join(_data_dir(), "reminders.json")


def _load() -> list:
    try:
        with open(_rem_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(items: list) -> None:
    with open(_rem_path(), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)


def _when_txt(ts: float) -> str:
    dt = datetime.fromtimestamp(ts)
    day = "bugun" if dt.date() == datetime.now().date() else "ertaga" if dt.date() == (
        datetime.now() + timedelta(days=1)).date() else dt.strftime("%d.%m")
    return f"{day} soat {dt:%H:%M}"


def _add(due: float, text: str) -> str:
    with _lock:
        items = _load()
        items.append({"due": due, "text": text})
        _save(items)
    return f"Eslataman: {text}, {_when_txt(due)}."


def remind_in(seconds: int, text: str) -> str:
    seconds = max(5, int(seconds))
    return _add(time.time() + seconds, (text or "").strip() or "vaqt bo'ldi")


def remind_at(hour: int, minute: int, text: str, tomorrow: bool = False) -> str:
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return "Vaqtni tushunmadim."
    now = datetime.now()
    dt = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if tomorrow or dt <= now:
        dt += timedelta(days=1)
    return _add(dt.timestamp(), (text or "").strip() or "vaqt bo'ldi")


def list_reminders() -> str:
    with _lock:
        items = sorted(_load(), key=lambda x: x.get("due", 0))
    if not items:
        return "Rejalashtirilgan eslatma yo'q."
    parts = [f"{it['text']} ({_when_txt(it['due'])})" for it in items[:5]]
    more = f" Yana {len(items) - 5} ta bor." if len(items) > 5 else ""
    return f"{len(items)} ta eslatma bor: " + "; ".join(parts) + "." + more


def clear_reminders() -> str:
    with _lock:
        n = len(_load())
        _save([])
    return f"{n} ta eslatma o'chirildi."


def _check_due() -> None:
    now = time.time()
    fire = []
    with _lock:
        items = _load()
        keep = []
        for it in items:
            (fire if it.get("due", 0) <= now else keep).append(it)
        if fire:
            _save(keep)
    for it in fire:
        late = now - it.get("due", now)
        prefix = "Eslatma" if late < 120 else "Siz yo'q payt eslatma bor edi"
        try:
            if _announce:
                _announce(f"{prefix}: {it.get('text', '')}")
        except Exception as e:
            print(f"[Eslatma xatosi] {e}")


def _loop() -> None:
    while True:
        try:
            _check_due()
        except Exception as e:
            print(f"[Eslatma xatosi] {e}")
        time.sleep(5)


def start_reminders(announce) -> None:
    """Fon oqimini ishga tushiradi. announce(matn) eslatma vaqti kelganda chaqiriladi."""
    global _announce, _thread
    _announce = announce
    if _thread is None:
        _thread = threading.Thread(target=_loop, daemon=True)
        _thread.start()

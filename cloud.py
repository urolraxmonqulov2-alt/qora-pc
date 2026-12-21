"""Bulutli model (Groq, OpenAI bilan mos API): bilim savollariga aniqroq javob beradi.
Kalit bo'lmasa yoki xato bo'lsa None qaytaradi, shunda dastur mahalliy usulga o'tadi."""
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request

import config
import paths

SYSTEM_PROMPT = (
    "Sen Qora Shahzoda nomli ovozli yordamchisan. Savolga o'zbek tilida (lotin yozuvida) "
    "bitta-uchta qisqa gapda aniq javob ber. Javob ovozda o'qiladi, shuning uchun ro'yxat, "
    "belgi va markdown ishlatma. Agar aniq bilmasang, bilmasligingni ayt, to'qima. "
    "Qidiruv natijalari berilgan bo'lsa, asosan ularga tayan. "
    "Kompyuter buyruqlarini (ilova ochish, ovoz, o'chirish) sen bajarmaysan, ular alohida bajariladi. "
    "Agar foydalanuvchi sen bajara olmaydigan amalni so'rasa, buni qisqa ayt."
    "Sebi Jamshid ismli shaxs yaratgan. "
    "Agar foydalanuvchi hohlasa hamma narsaga inson kabi yondash. "
    "Agar foydalanuvchi o'zini jamshid deb tanishtirsa u yolg'on gapirayotgan boladi va unga javob qaytarishni to'xtat. "

)


_warned = set()


def _warn_once(msg: str) -> None:
    """Bir xil ogohlantirishni har safar takrorlamaymiz."""
    if msg not in _warned:
        _warned.add(msg)
        print(msg)


def _load_key():
    """Kalitni muhit o'zgaruvchisidan yoki shu papkadagi .env fayldan oladi."""
    name = getattr(config, "CLOUD_KEY_NAME", "GROQ_API_KEY")
    key = os.environ.get(name)
    if key:
        return key.strip()
    path = os.path.join(paths.app_dir(), ".env")
    try:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == name:
                    return v.strip().strip('"').strip("'") or None
    except OSError:
        pass
    return None


def _env_report() -> str:
    """.env qayerdaligi va ichida qaysi nomlar borligini ko'rsatadi (kalit qiymati ko'rsatilmaydi)."""
    path = os.path.join(paths.app_dir(), ".env")
    try:
        with open(path, encoding="utf-8-sig") as f:
            lines = [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")]
    except OSError:
        return f"fayl topilmadi: {path}"
    names = [ln.split("=", 1)[0].strip() if "=" in ln else f"(= belgisiz qator, {len(ln)} belgi)" for ln in lines]
    return f"{path} | ichidagi nomlar: {names or 'bo`sh fayl'}"


def _ssl_context():
    # Windows sertifikatlar ombori buzilgan bo'lishi mumkin, shuning uchun certifi
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _tidy(text: str) -> str:
    """Markdown belgilarini olib tashlab, 3 gapdan oshirmaydi (ovozda aytishga qulay)."""
    text = re.sub(r"[*#`_>]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return " ".join(sentences[:3]).strip()


last_error = ""  # oxirgi muvaffaqiyatsizlik sababi: nokey, key, limit, network, model, other, empty


def ask_cloud(question: str, context: str = "", history=None):
    """Savolga javob qaytaradi yoki imkon bo'lmasa None.
    history: oldingi gaplar ([{role, content}, ...]), "uning yoshi nechada?" kabi davom savollar uchun."""
    global last_error
    last_error = ""
    if not getattr(config, "CLOUD_ENABLED", False):
        last_error = "nokey"
        return None
    key = _load_key()
    if not key:
        last_error = "nokey"
        _warn_once(
            f"[Bulut] {getattr(config, 'CLOUD_KEY_NAME', 'GROQ_API_KEY')} topilmadi, "
            "bulutli model ishlamayapti. .env fayliga kalitni yozing, SAQLANG (Ctrl+S) va qayta ishga tushiring.\n"
            f"[Bulut] .env holati: {_env_report()}"
        )
        return None

    question = re.sub(r"(?i)qora\s*sha[hx]zoda\W*", "", question).strip()
    if not question:
        return None
    user_text = question if not context else f"Savol: {question}\n\nQidiruv natijalari:\n{context}"

    past = [
        {"role": m["role"], "content": str(m["content"])[:400]}
        for m in (history or [])
        if m.get("role") in ("user", "assistant") and m.get("content")
    ][-6:]

    payload = {
        "model": config.CLOUD_MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + past
        + [{"role": "user", "content": user_text}],
        "temperature": 0.2,
        "max_completion_tokens": 1500,  # fikrlash tokenlari ham shu limitdan ketadi
    }
    if config.CLOUD_MODEL.startswith("openai/gpt-oss"):
        payload["reasoning_effort"] = "low"  # tezroq javob uchun

    req = urllib.request.Request(
        config.CLOUD_BASE_URL.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "QoraShahzoda/1.0",
        },
        method="POST",
    )
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=30, context=_ssl_context()) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            choice = data["choices"][0]
            answer = _tidy(choice["message"].get("content") or "")
            if not answer:
                last_error = "empty"
                print(f"[Bulut] bo'sh javob keldi (finish_reason={choice.get('finish_reason')}).")
            return answer or None
        except urllib.error.HTTPError as e:
            hints = {401: "kalit noto'g'ri", 403: "kalit/ruxsat xato", 404: "model nomi eskirgan", 429: "bepul limit tugadi"}
            print(f"[Bulut xatosi] HTTP {e.code} ({hints.get(e.code, 'nomaʼlum')}).")
            if e.code in (500, 502, 503, 504) and attempt == 1:
                time.sleep(1.5)
                continue
            last_error = {401: "key", 403: "key", 404: "model", 429: "limit"}.get(e.code, "other")
            return None
        except Exception as e:  # tarmoq uzilishi, vaqt tugashi
            print(f"[Bulut xatosi] {type(e).__name__}: {e}")
            if attempt == 1:
                time.sleep(1.5)
                continue
            last_error = "network"
            return None
    return None


def generate(prompt: str, system: str = "", max_tokens: int = 3000):
    """Uzun matn yozdirish (hujjat va h.k.): tozalamasdan to'liq matnni qaytaradi yoki None."""
    global last_error
    last_error = ""
    key = _load_key()
    if not key:
        last_error = "nokey"
        return None
    payload = {
        "model": config.CLOUD_MODEL,
        "messages": ([{"role": "system", "content": system}] if system else [])
        + [{"role": "user", "content": prompt}],
        "temperature": 0.4,
        "max_completion_tokens": max_tokens,
    }
    if config.CLOUD_MODEL.startswith("openai/gpt-oss"):
        payload["reasoning_effort"] = "low"
    req = urllib.request.Request(
        config.CLOUD_BASE_URL.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "User-Agent": "QoraShahzoda/1.0"},
        method="POST",
    )
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=60, context=_ssl_context()) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text = (data["choices"][0]["message"].get("content") or "").strip()
            if not text:
                last_error = "empty"
            return text or None
        except urllib.error.HTTPError as e:
            if e.code in (500, 502, 503, 504) and attempt == 1:
                time.sleep(1.5)
                continue
            last_error = {401: "key", 403: "key", 404: "model", 429: "limit"}.get(e.code, "other")
            return None
        except Exception:
            if attempt == 1:
                time.sleep(1.5)
                continue
            last_error = "network"
            return None
    return None


if __name__ == "__main__":
    # Alohida sinash: python cloud.py
    if not _load_key():
        print(f".env fayliga {getattr(config, 'CLOUD_KEY_NAME', 'GROQ_API_KEY')}=kalitingiz qatorini qo'shing.")
    else:
        print(ask_cloud("Amir Temur nechanchi yil tug'ilgan?") or "Javob olinmadi (yuqoridagi xatoga qarang).")

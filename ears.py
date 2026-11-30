"""Qora Shahzoda qulog'i: mikrofondan eshitadi, o'zbekcha matnga aylantiradi
va "Qora shahzoda" uyg'onish so'zini topadi (faster-whisper)."""
import collections
import difflib
import re
import time

# ---- Sozlamalar ----
MODEL_SIZE = "small"        # aniqroq eshitadi. RAM yetmasa yoki sekin bo'lsa "base" qiling
LANGUAGE = "uz"
SAMPLE_RATE = 16000
BLOCK_SECONDS = 0.1
SILENCE_SECONDS = 1.2       # shuncha jim tursangiz, gapni tugadi deb hisoblaydi
STAY_RATIO = 0.7            # gap o'rtasida past ovozli so'zlar kesilib qolmasligi uchun
TAIL_KEEP_BLOCKS = 4        # gap oxiridagi jimlikdan shuncha blok qoldiramiz (qolgani kesiladi)
PRE_ROLL_BLOCKS = 5         # gap boshi kesilib qolmasligi uchun avvalgi bloklar
TARGET_PEAK = 0.9           # ovoz shu darajaga ko'tariladi
MAX_GAIN = 15.0             # mikrofon juda past bo'lsa ham shundan ortiq kuchaytirilmaydi
MIC_DEVICE = None           # mikrofon tanlash: None - sukut bo'yicha, yoki raqam/nom (python -m sounddevice)
MAX_RECORD_SECONDS = 15
MIN_THRESHOLD = 0.004       # eng past ovoz darajasi (shovqin o'lchangach avtomatik ko'tariladi)
NOISE_MULTIPLIER = 2.2
DEBUG = True                # terminalda: ovoz eshitildimi, darajasi qancha, matn nima chiqdi
# ---- Bulutli tanish (Groq Whisper): aniqroq, kompyuter xotirasini yemaydi ----
# DIQQAT: yoqilgan bo'lsa, gapirgan ovozingiz Groq serveriga yuboriladi.
# O'chirish uchun False qiling, shunda hammasi faqat kompyuteringizda qoladi.
USE_CLOUD_STT = True
CLOUD_STT_MODEL = "whisper-large-v3"
CLOUD_MAX_PER_MINUTE = 18   # bepul limit (daqiqasiga ~20) dan oshmaslik uchun
# Whisper'ni lotin yozuviga moslash uchun. Qisqa tursin: uzun bo'lsa shovqinda
# o'sha gapni o'zi takrorlab yuboradi.
PROMPT = "Qora shahzoda."

def _env_value(name: str):
    """os.environ yoki .env faylidan qiymat o'qiydi (mikrofonni kodni o'zgartirmasdan tanlash uchun)."""
    import os
    val = os.environ.get(name)
    if val:
        return val.strip()
    try:
        import paths
        with open(os.path.join(paths.app_dir(), ".env"), encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip() == name:
                        return v.strip().strip('"').strip("'") or None
    except Exception:
        pass
    return None


GOOD_MIC_WORDS = ("headset", "гарнитур", "наушник", "headphone", "usb", "earphone")
BAD_MIC_WORDS = ("hands-free", "handsfree", "stereo", "mix", "mapper", "primary", "loopback", "bthhfenum")


def pick_best_mic(devices, hostapis):
    """Mikrofonli naushnik yoki USB mikrofon bo'lsa, shuni tanlaydi (indeks); bo'lmasa None (sukut bo'yicha).
    Bluetooth 'Hands-Free' va 'Stereo Mix' kabi sifatsiz kirishlar o'tkazib yuboriladi."""
    best, best_score = None, 0
    for idx, d in enumerate(devices):
        if d.get("max_input_channels", 0) < 1:
            continue
        api = hostapis[d["hostapi"]]["name"] if d.get("hostapi") is not None and d["hostapi"] < len(hostapis) else ""
        if "WDM-KS" in api or "WASAPI" in api:  # eng barqaror MME / DirectSound
            continue
        name = d["name"].lower()
        if any(w in name for w in BAD_MIC_WORDS):
            continue
        score = sum(2 for w in GOOD_MIC_WORDS if w in name)
        if score > best_score:
            best, best_score = idx, score
    return best


# ---- Matn yordamchilari (mikrofonsiz ham ishlaydi) ----
_CYR = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "j", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "x", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "'", "ы": "i", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "ў": "o'", "қ": "q", "ғ": "g'", "ҳ": "h",
}


# Whisper o'zbekchani ba'zan turkcha imlo bilan yozadi: ç, ş, ğ, ı, ö, ü
_TR = {"ç": "ch", "ş": "sh", "ğ": "g'", "ı": "i", "ö": "o'", "ü": "u", "â": "a", "î": "i", "û": "u"}


def latinize(text: str) -> str:
    """Kirill harflarini lotinga o'giradi, katta-kichik harf va tinish belgilarini saqlaydi (diktant uchun)."""
    out = []
    for ch in text:
        low = ch.lower()
        if low in _TR:
            rep = _TR[low]
            out.append(rep.capitalize() if ch != low else rep)
        elif low in _CYR:
            rep = _CYR[low]
            out.append(rep.capitalize() if ch != low else rep)
        else:
            out.append(ch)
    return re.sub(r"[ʻʼ’‘`´]", "'", "".join(out))


def normalize(text: str) -> str:
    """Kirill bo'lsa lotinga o'giradi, kichik harf qiladi, tinish belgilarini olib tashlaydi."""
    text = text.lower()
    text = "".join(_TR.get(ch, _CYR.get(ch, ch)) for ch in text)
    text = re.sub(r"[ʻʼ’‘`´]", "'", text)
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


# Buyruqlarda tez-tez noto'g'ri eshitiladigan so'zlar (faqat aniq moslik bo'yicha almashtiriladi)
HEARD_FIX = {
    "yutub": "youtube", "yutubda": "youtubeda", "yutubni": "youtubeni", "yutuyb": "youtube",
    "fotoshop": "photoshop", "fotashop": "photoshop", "fatashop": "photoshop",
    "avtokad": "autocad", "avtocad": "autocad", "avtokard": "autocad",
    "eksel": "excel", "ekzel": "excel", "exzel": "excel", "vord": "word", "uord": "word",
    "telegrm": "telegram", "telegramm": "telegram", "tilgram": "telegram",
    "kalkulator": "kalkulyator", "bloknod": "bloknot", "skrinshod": "skrinshot",
    # oxiri "t" o'rniga "d" bo'lib eshitiladigan buyruq fe'llari
    "ach": "och", "aach": "och", "ochh": "och", "yapi": "yop", "kapat": "yop",
    "yarad": "yarat", "yaratt": "yarat", "tayyorlad": "tayyorla", "yozd": "yoz", "ochd": "och",
    "kotard": "kotar", "pasaytird": "pasaytir", "tuzad": "tuzat", "bajard": "bajar",
}
APP_SUFFIX = re.compile(r"\b(word|excel|exel|photoshop|autocad|chrome|telegram|youtube)\s+(da|ga|dan|ni|ning)\b")
# Faqat buyruq so'zlari (uzun va o'ziga xos), shunda oddiy gaplar buzilmaydi
VOCAB = (
    "youtube telegram photoshop autocad kalkulyator bloknot skrinshot kattalashtir kichraytir "
    "yorqinlikni musiqani ovozni tuzat tushirish ishga qayta o'chir klaviatura tilini "
    "makros bajar eslatma eslat hisobla tarjima internet dasturni ilovani oynani"
).split()
PHANTOMS = ("obuna bo'ling", "obuna bo'lishni unutmang", "tomosha qilganingiz uchun", "subtitr", "amara org",
            "thanks for watching", "subscribe", "ko'rishguncha", "sizga rahmat")


def fix_heard(text: str) -> str:
    """Normallashgan buyruq matnidagi aniq xatolarni to'g'rilaydi."""
    out = []
    text = APP_SUFFIX.sub(r"\1\2", text)   # "word da" -> "wordda"
    for w in text.split():
        if w in HEARD_FIX:
            out.append(HEARD_FIX[w])
        elif len(w) >= 6 and w not in VOCAB:
            m = difflib.get_close_matches(w, VOCAB, n=1, cutoff=0.88)
            out.append(m[0] if m else w)
        else:
            out.append(w)
    return " ".join(out)


def _sim(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


GREETINGS = {"salom", "salam", "assalomu", "assalom", "alaykum", "hey", "hoy", "ey", "ha", "xo'sh", "hello", "hi"}


def _skel(word: str) -> str:
    """Undoshlar skeleti: 'qaro' va 'qora' -> 'qr', 'shakhzode' va 'shahzoda' -> 'Shzd'.
    Nutq tanish unlilarni va 'x/kh/h' ni tez-tez aralashtiradi."""
    w = word.lower().replace("kh", "h").replace("x", "h").replace("'", "").replace("`", "")
    w = w.replace("sh", "S").replace("ch", "C").replace("gh", "G").replace("q", "k")
    return "".join(ch for ch in w if ch not in "aeiouy")


def _is_shahzoda(word: str) -> bool:
    return _skel(word) == "Shzd" or _sim(word, "shahzoda") >= 0.78


def _is_qora(word: str) -> bool:
    return _skel(word) in ("kr", "krs") and len(word) <= 5 or _sim(word, "qora") >= 0.75


def find_wake_word(text: str):
    """(uyg'ondimi, buyruq) qaytaradi. "Qora shahzoda youtube och" -> (True, "youtube och").
    "Shahzoda, youtube och" va "Salom, qaro shakhzode, ovozni ko'tar" ham uyg'otadi.
    Uyg'onish so'zi gapning boshida (salomlashishdan keyin ham) bo'lishi kerak."""
    words = normalize(text).split()
    start = 0
    while start < len(words) and words[start] in GREETINGS and start < 2:
        start += 1
    head = words[start:start + 3]
    for i, word in enumerate(head):
        pos = start + i
        if len(word) >= 9 and _sim(word, "qorashahzoda") >= 0.8:   # "qorashahzoda" bitta so'z bo'lib eshitilsa
            return True, " ".join(words[pos + 1:])
        if _is_qora(word) and pos + 1 < len(words) and _is_shahzoda(words[pos + 1]):
            return True, " ".join(words[pos + 2:])
        if i == 0 and _is_shahzoda(word):
            return True, " ".join(words[pos + 1:])
    return False, ""


# ---- Quloq ----
class Ears:
    def __init__(self):
        import numpy as np
        import sounddevice as sd

        self.np = np
        self.sd = sd
        self.model = None
        self._stamps = collections.deque()   # oxirgi bulut so'rovlari vaqti
        self._cloud_off_until = 0.0
        self.cloud_on = False
        if USE_CLOUD_STT:
            try:
                import cloud
                self.cloud_on = bool(cloud._load_key())
            except Exception:
                self.cloud_on = False
        if self.cloud_on:
            print(f"[Quloq] Bulutli Whisper ({CLOUD_STT_MODEL}) ishlatiladi. Mahalliy model faqat zaxira.")
        else:
            if USE_CLOUD_STT:
                print("[Quloq] Groq kaliti topilmadi, mahalliy model ishlatiladi.")
            self._ensure_local()
        self.threshold = MIN_THRESHOLD
        self.noise = 0.0
        dev = _env_value("MIC_DEVICE") or MIC_DEVICE
        if dev in (None, "", "auto"):
            try:
                dev = pick_best_mic(sd.query_devices(), sd.query_hostapis())
            except Exception:
                dev = None
        if dev not in (None, ""):
            try:
                dev = int(dev) if str(dev).isdigit() else dev
                sd.default.device = (dev, None)
            except Exception as e:
                print(f"[Quloq] Mikrofon tanlanmadi: {e}")
        try:
            print(f"[Quloq] Mikrofon: {sd.query_devices(kind='input')['name']}")
        except Exception:
            pass
        self._calibrate()

    def _ensure_local(self):
        if self.model is None:
            from faster_whisper import WhisperModel
            print(f"[Quloq] '{MODEL_SIZE}' modeli yuklanmoqda (birinchi marta internetdan yuklab oladi)...")
            self.model = WhisperModel(MODEL_SIZE, device="cpu", compute_type="int8")

    def _rms(self, data) -> float:
        return float(self.np.sqrt(self.np.mean(data ** 2)))

    def _calibrate(self):
        print("[Quloq] Shovqin o'lchanmoqda, 1 soniya jim turing...")
        audio = self.sd.rec(int(SAMPLE_RATE * 1.0), samplerate=SAMPLE_RATE,
                            channels=1, dtype="float32")
        self.sd.wait()
        noise = self._rms(audio)
        self.noise = noise
        self.threshold = max(MIN_THRESHOLD, noise * NOISE_MULTIPLIER)
        if noise > 0.05:
            print("[Quloq] Atrofingiz juda shovqinli, eshitish yomonlashishi mumkin.")
        print(f"[Quloq] Tayyor. (shovqin={noise:.4f}, chegara={self.threshold:.4f})")

    def _record(self, wait_seconds=None):
        """Gap boshlanishini kutadi, gap tugaguncha yozadi. Hech narsa bo'lmasa None.
        Shovqin darajasi o'zi yangilanib turadi; gap oxiridagi jimlik kesiladi."""
        np = self.np
        block = int(SAMPLE_RATE * BLOCK_SECONDS)
        pre = collections.deque(maxlen=PRE_ROLL_BLOCKS)  # gap boshi kesilib qolmasligi uchun
        chunks = []
        last_loud = 0
        started = False
        silent = 0
        waited = 0
        silence_limit = int(SILENCE_SECONDS / BLOCK_SECONDS)
        max_blocks = int(MAX_RECORD_SECONDS / BLOCK_SECONDS)
        wait_blocks = None if wait_seconds is None else int(wait_seconds / BLOCK_SECONDS)

        with self.sd.InputStream(samplerate=SAMPLE_RATE, channels=1,
                                 dtype="float32", blocksize=block) as stream:
            while True:
                data, _ = stream.read(block)
                data = data[:, 0].copy()
                level = self._rms(data)
                if not started:
                    pre.append(data)
                    if level > self.threshold:
                        started = True
                        if DEBUG:
                            print(f"[Quloq] ovoz eshitildi (daraja {level:.3f}, chegara {self.threshold:.3f})")
                        chunks = list(pre)
                        last_loud = len(chunks) - 1
                    else:
                        # jim paytda shovqin darajasini sekin yangilab boramiz
                        self.noise = 0.97 * self.noise + 0.03 * level
                        self.threshold = max(MIN_THRESHOLD, self.noise * NOISE_MULTIPLIER)
                        waited += 1
                        if wait_blocks is not None and waited >= wait_blocks:
                            return None
                else:
                    chunks.append(data)
                    if level > self.threshold * STAY_RATIO:
                        silent = 0
                        last_loud = len(chunks) - 1
                    else:
                        silent += 1
                    if silent >= silence_limit or len(chunks) >= max_blocks:
                        break

        chunks = chunks[:last_loud + 1 + TAIL_KEEP_BLOCKS]   # oxiridagi uzun jimlikni kesamiz
        audio = np.concatenate(chunks)
        if len(audio) < int(SAMPLE_RATE * 0.5):  # juda qisqa shovqin
            return None
        return self._clean(audio)

    def _clean(self, audio):
        """Past shovqinni (gurillash) kesadi va ovozni me'yoriga ko'taradi."""
        np = self.np
        try:
            n = 100  # taxminan 70 Gs dan pastini kesadi
            low = np.convolve(audio, np.ones(n, dtype=np.float32) / n, mode="same")
            audio = audio - low
            peak = float(np.max(np.abs(audio)))
            if peak < 0.004:
                return audio
            gain = min(TARGET_PEAK / peak, MAX_GAIN)
            if peak < 0.05 and not getattr(self, "_warned_quiet", False):
                self._warned_quiet = True
                print("[Quloq] Mikrofon ovozi juda past. Windows'da mikrofon balandligini oshiring.")
            return np.clip(audio * gain, -1.0, 1.0).astype(np.float32)
        except Exception:
            return audio

    def _wav_bytes(self, audio) -> bytes:
        import io
        import wave
        pcm = (self.np.clip(audio, -1.0, 1.0) * 32767).astype(self.np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(pcm.tobytes())
        return buf.getvalue()

    def _transcribe_cloud(self, audio) -> str:
        import json
        import urllib.request
        import uuid

        import cloud
        import config

        key = cloud._load_key()
        if not key:
            raise RuntimeError("Groq kaliti yo'q")
        boundary = uuid.uuid4().hex
        # prompt yubormaymiz: bulutli Whisper uni gapga qo'shib yuborib, "Qora shahzoda" deb adashadi
        fields = {"model": CLOUD_STT_MODEL, "language": LANGUAGE,
                  "temperature": "0", "response_format": "verbose_json"}
        body = b""
        for k, v in fields.items():
            body += (f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n').encode()
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
                 f'Content-Type: audio/wav\r\n\r\n').encode() + self._wav_bytes(audio)
        body += f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            config.CLOUD_BASE_URL.rstrip("/") + "/audio/transcriptions", data=body,
            headers={"Authorization": f"Bearer {key}",
                     "Content-Type": f"multipart/form-data; boundary={boundary}",
                     "User-Agent": "QoraShahzoda/1.0"})
        with urllib.request.urlopen(req, timeout=25, context=cloud._ssl_context()) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        segs = data.get("segments")
        if segs:
            parts = []
            for x in segs:
                ok = x.get("no_speech_prob", 0) < 0.75 and x.get("avg_logprob", 0) > -1.5
                if DEBUG and not ok:
                    print(f"[Quloq] tashlandi: {x.get('text', '')!r} (jimlik ehtimoli {x.get('no_speech_prob', 0):.2f}, "
                          f"ishonch {x.get('avg_logprob', 0):.2f})")
                if ok:
                    parts.append(x.get("text", ""))
            return " ".join(parts).strip()
        return (data.get("text") or "").strip()

    def _transcribe_local(self, audio) -> str:
        self._ensure_local()
        segments, _ = self.model.transcribe(
            audio,
            language=LANGUAGE,
            beam_size=5,
            initial_prompt=PROMPT,
            condition_on_previous_text=False,
        )
        parts = [
            s.text for s in segments
            if s.no_speech_prob < 0.75 and s.avg_logprob > -1.5
        ]
        return " ".join(parts).strip()

    def _transcribe(self, audio) -> str:
        text = None
        now = time.time()
        if self.cloud_on and now >= self._cloud_off_until:
            while self._stamps and now - self._stamps[0] > 60:
                self._stamps.popleft()
            if len(self._stamps) < CLOUD_MAX_PER_MINUTE:
                self._stamps.append(now)
                try:
                    text = self._transcribe_cloud(audio)
                except Exception as e:
                    code = getattr(e, "code", None)
                    if code == 429:
                        self._cloud_off_until = now + 60
                        print("[Quloq] Groq limiti tugadi, 1 daqiqa mahalliy model ishlaydi.")
                    elif code in (401, 403):
                        self.cloud_on = False
                        print("[Quloq] Groq kaliti qabul qilinmadi, mahalliy modelga o'tildi.")
                    else:
                        self._cloud_off_until = now + 10
                        print(f"[Quloq] Bulutga ulanib bo'lmadi ({type(e).__name__}), mahalliy model ishlatiladi.")
            else:
                print("[Quloq] Daqiqalik limit yaqin, bu gap mahalliy modelda tinglanadi.")
        if text is None:
            try:
                text = self._transcribe_local(audio)
            except Exception as e:
                print(f"[Quloq] Mahalliy model ham ishlamadi: {type(e).__name__}: {e}")
                return ""
        # Shovqinda Whisper "prompt"ni o'zini takrorlashi mumkin, uni tashlab yuboramiz
        if normalize(text) == normalize(PROMPT):
            return ""
        # Jimlikda Whisper o'ylab topadigan keraksiz gaplar ("obuna bo'ling" va h.k.)
        low = normalize(text)
        if len(low.split()) <= 6 and any(p in low for p in PHANTOMS):
            return ""
        return text

    def listen(self, wait_seconds=None, raw=False) -> str:
        """Eshitadi va matn qaytaradi. Hech narsa eshitilmasa bo'sh satr.
        raw=True: katta harf va tinish belgilari saqlanadi (diktant uchun)."""
        audio = self._record(wait_seconds)
        if audio is None:
            return ""
        text = self._transcribe(audio)
        if DEBUG:
            print(f"[Quloq] matn: {text!r}" if text else "[Quloq] ovoz bor edi, lekin matn chiqmadi (juda past yoki tushunarsiz).")
        return latinize(text).strip() if raw else fix_heard(normalize(text))


if __name__ == "__main__":
    import sys

    if "--scan" in sys.argv:
        # Hamma mikrofonni navbat bilan sinaydi: gapirib turing, qaysi biri eng baland chiqsa, o'shani tanlaymiz.
        import numpy as np
        import sounddevice as sd

        skip = ("hands-free", "stereo", "mapper", "primary", "stereo mix", "stereo input")
        apis = {i: a["name"] for i, a in enumerate(sd.query_hostapis())}
        rows = []
        print("Har bir mikrofon 2 soniyadan sinaladi. HAMMA VAQT TO'XTAMASDAN GAPIRING (masalan, sanab turing: 1, 2, 3...)\n")
        for idx, d in enumerate(sd.query_devices()):
            name, api = d["name"], apis.get(d["hostapi"], "")
            if d["max_input_channels"] < 1 or "WDM-KS" in api or any(w in name.lower() for w in skip):
                continue
            try:
                rec = sd.rec(int(SAMPLE_RATE * 2), samplerate=SAMPLE_RATE, channels=1, dtype="float32", device=idx)
                sd.wait()
                peak = float(np.max(np.abs(rec)))
                level = float(np.sqrt(np.mean(rec ** 2)))
            except Exception as e:
                print(f"{idx:3d}  (ochilmadi)  {name} [{api}]")
                continue
            rows.append((level, idx, name, api))
            print(f"{idx:3d}  daraja {level:.4f}  cho'qqi {peak:.3f}  {name} [{api}]")
        if rows:
            rows.sort(reverse=True)
            best = rows[0]
            print(f"\nENG BALAND: {best[1]} raqamli qurilma ({best[2]}, daraja {best[0]:.4f}).")
            print(f".env fayliga shu qatorni qo'shing:  MIC_DEVICE={best[1]}")
        raise SystemExit

    if "--level" in sys.argv:
        # Mikrofon ishlayaptimi: 10 soniya jonli daraja ko'rsatadi. Gapiring, chiziq o'sishi kerak.
        import numpy as np
        import sounddevice as sd

        print("Mikrofon:", sd.query_devices(kind="input")["name"])
        print("10 soniya gapiring va jim turing. Chiziq gapirganda o'sishi kerak:\n")
        block = int(SAMPLE_RATE * 0.2)
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=block) as st:
            for _ in range(50):
                d, _ = st.read(block)
                lv = float(np.sqrt(np.mean(d ** 2)))
                print(f"{lv:.4f} " + "#" * min(60, int(lv * 600)))
        raise SystemExit
    # Alohida sinash: python ears.py
    ears = Ears()
    print("Gapiring (5 marta sinaymiz). Masalan: 'Qora shahzoda, youtube och'\n")
    for _ in range(5):
        heard = ears.listen()
        woke, command = find_wake_word(heard)
        print(f"Eshitildi: {heard!r} | uyg'ondi: {woke} | buyruq: {command!r}")

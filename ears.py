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
SILENCE_SECONDS = 1.0       # shuncha jim tursangiz, gapni tugadi deb hisoblaydi
MAX_RECORD_SECONDS = 15
MIN_THRESHOLD = 0.01        # eng past ovoz darajasi (shovqin o'lchangach avtomatik ko'tariladi)
NOISE_MULTIPLIER = 3.0
# ---- Bulutli tanish (Groq Whisper): aniqroq, kompyuter xotirasini yemaydi ----
# DIQQAT: yoqilgan bo'lsa, gapirgan ovozingiz Groq serveriga yuboriladi.
# O'chirish uchun False qiling, shunda hammasi faqat kompyuteringizda qoladi.
USE_CLOUD_STT = True
CLOUD_STT_MODEL = "whisper-large-v3"
CLOUD_MAX_PER_MINUTE = 18   # bepul limit (daqiqasiga ~20) dan oshmaslik uchun
# Whisper'ni lotin yozuviga moslash uchun. Qisqa tursin: uzun bo'lsa shovqinda
# o'sha gapni o'zi takrorlab yuboradi.
PROMPT = "Qora shahzoda."

# ---- Matn yordamchilari (mikrofonsiz ham ishlaydi) ----
_CYR = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "j", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "x", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "'", "ы": "i", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "ў": "o'", "қ": "q", "ғ": "g'", "ҳ": "h",
}


def latinize(text: str) -> str:
    """Kirill harflarini lotinga o'giradi, katta-kichik harf va tinish belgilarini saqlaydi (diktant uchun)."""
    out = []
    for ch in text:
        low = ch.lower()
        if low in _CYR:
            rep = _CYR[low]
            out.append(rep.capitalize() if ch != low else rep)
        else:
            out.append(ch)
    return re.sub(r"[ʻʼ’‘`´]", "'", "".join(out))


def normalize(text: str) -> str:
    """Kirill bo'lsa lotinga o'giradi, kichik harf qiladi, tinish belgilarini olib tashlaydi."""
    text = text.lower()
    text = "".join(_CYR.get(ch, ch) for ch in text)
    text = re.sub(r"[ʻʼ’‘`´]", "'", text)
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _sim(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def find_wake_word(text: str):
    """(uyg'ondimi, buyruq) qaytaradi. "Qora shahzoda youtube och" -> (True, "youtube och")."""
    words = normalize(text).split()
    # Uyg'onish so'zi gapning BOSHIDA bo'lishi kerak: o'rtada tasodifan tilga olinsa, e'tiborsiz
    for i, word in enumerate(words[:3]):
        if _sim(word, "qorashahzoda") >= 0.8:
            return True, " ".join(words[i + 1:])
        if _sim(word, "qora") >= 0.75 and i + 1 < len(words):
            if _sim(words[i + 1], "shahzoda") >= 0.7:
                return True, " ".join(words[i + 2:])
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
        self.threshold = max(MIN_THRESHOLD, noise * NOISE_MULTIPLIER)
        print(f"[Quloq] Tayyor. (shovqin={noise:.4f}, chegara={self.threshold:.4f})")

    def _record(self, wait_seconds=None):
        """Gap boshlanishini kutadi, gap tugaguncha yozadi. Hech narsa bo'lmasa None."""
        np = self.np
        block = int(SAMPLE_RATE * BLOCK_SECONDS)
        pre = collections.deque(maxlen=3)  # gap boshi kesilib qolmasligi uchun
        chunks = []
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
                loud = self._rms(data) > self.threshold
                if not started:
                    pre.append(data)
                    if loud:
                        started = True
                        chunks = list(pre)
                    else:
                        waited += 1
                        if wait_blocks is not None and waited >= wait_blocks:
                            return None
                else:
                    chunks.append(data)
                    silent = 0 if loud else silent + 1
                    if silent >= silence_limit or len(chunks) >= max_blocks:
                        break

        audio = np.concatenate(chunks)
        if len(audio) < int(SAMPLE_RATE * 0.5):  # juda qisqa shovqin
            return None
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
            parts = [x.get("text", "") for x in segs
                     if x.get("no_speech_prob", 0) < 0.6 and x.get("avg_logprob", 0) > -1.0]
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
            if s.no_speech_prob < 0.6 and s.avg_logprob > -1.0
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
        return text

    def listen(self, wait_seconds=None, raw=False) -> str:
        """Eshitadi va matn qaytaradi. Hech narsa eshitilmasa bo'sh satr.
        raw=True: katta harf va tinish belgilari saqlanadi (diktant uchun)."""
        audio = self._record(wait_seconds)
        if audio is None:
            return ""
        text = self._transcribe(audio)
        return latinize(text).strip() if raw else normalize(text)


if __name__ == "__main__":
    # Alohida sinash: python ears.py
    ears = Ears()
    print("Gapiring (5 marta sinaymiz). Masalan: 'Qora shahzoda, youtube och'\n")
    for _ in range(5):
        heard = ears.listen()
        woke, command = find_wake_word(heard)
        print(f"Eshitildi: {heard!r} | uyg'ondi: {woke} | buyruq: {command!r}")

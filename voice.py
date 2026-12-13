"""Qora Shahzoda ovozi: matnni o'zbekcha, past va vazmin ovozda aytadi (edge-tts)."""
import asyncio
import ctypes
import os
import ssl
import tempfile
import threading

# Ovoz chiqayotgan paytda True. Oyna shunga qarab personajni "gapirtiradi".
_speaking = threading.Event()


def is_speaking() -> bool:
    return _speaking.is_set()


def _patch_broken_windows_certs() -> None:
    """Windows sertifikatlar omborida buzilgan sertifikat bo'lsa, ssl modulini
    yiqitmasdan o'tkazib yuboradi (ssl.SSLError: ASN1 NOT_ENOUGH_DATA xatosi uchun)."""
    original = getattr(ssl.SSLContext, "_load_windows_store_certs", None)
    if original is None:
        return

    def safe(self, storename, purpose):
        try:
            original(self, storename, purpose)
        except ssl.SSLError:
            pass

    ssl.SSLContext._load_windows_store_certs = safe


# Bu aiohttp / edge_tts import qilinishidan OLDIN bajarilishi shart
_patch_broken_windows_certs()

import edge_tts  # noqa: E402

# ---- Ovoz sozlamalari (o'zingizga moslab o'zgartiring) ----
VOICE_ENABLED = True
VOICE_NAME = "uz-UZ-SardorNeural"  # erkak ovozi. Ayol ovozi: "uz-UZ-MadinaNeural"
VOICE_RATE = "-10%"    # sekinroq = vazminroq. Tezroq uchun "+0%"
VOICE_PITCH = "-30Hz"  # past = qo'rqinchliroq. Juda g'alati chiqsa "-15Hz" qiling
VOICE_VOLUME = "+0%"


async def _synthesize(text: str, path: str) -> None:
    communicate = edge_tts.Communicate(
        text,
        VOICE_NAME,
        rate=VOICE_RATE,
        pitch=VOICE_PITCH,
        volume=VOICE_VOLUME,
    )
    await communicate.save(path)


def _play_mp3(path: str) -> None:
    """Windows'ning o'z pleyeri (MCI) orqali mp3 ijro etadi. Qo'shimcha kutubxona kerak emas."""
    winmm = ctypes.windll.winmm
    alias = "qora_shahzoda"
    winmm.mciSendStringW(f'open "{path}" type mpegvideo alias {alias}', None, 0, 0)
    try:
        winmm.mciSendStringW(f"play {alias} wait", None, 0, 0)
    finally:
        winmm.mciSendStringW(f"close {alias}", None, 0, 0)


SPEECH_HOOK = None   # oyna (webui) shu funksiyani o'rnatadi: lab harakati ma'lumotini oladi


def _lip(path: str) -> None:
    hook = SPEECH_HOOK
    if not hook:
        return
    try:
        import lipsync
        import tools_story
        ff = tools_story.find_ffmpeg()
        data = lipsync.analyze(ff, path) if ff else None
        if data:
            hook(data)
    except Exception as e:
        print(f"[Lab] {e}")


def speak(text: str) -> bool:
    """Matnni ovoz bilan aytadi. Muvaffaqiyatli bo'lsa True qaytaradi."""
    text = (text or "").strip()
    if not VOICE_ENABLED or not text:
        return False

    fd, path = tempfile.mkstemp(suffix=".mp3")
    os.close(fd)
    try:
        asyncio.run(_synthesize(text, path))
        _lip(path)
        _speaking.set()
        try:
            _play_mp3(path)
        finally:
            _speaking.clear()
        return True
    except Exception as e:
        # Internet yo'q yoki ovoz xizmati ishlamasa, dastur qulamasin
        print(f"[Ovoz xatosi] {e}")
        return False
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


if __name__ == "__main__":
    # Alohida sinash: python voice.py
    speak("Men tayyorman, xo'jayin. Buyruq bering.")

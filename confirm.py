"""Xavfli buyruqlarni tasdiqlash qatlami.
Mikrofon rejimida main.py ovozli tasdiq (ha / yo'q deyish) ulaydi."""

import threading

_handler = None
_local = threading.local()


def set_thread_handler(fn) -> None:
    """Faqat shu oqim uchun tasdiq usuli (masalan, telefondan kelgan buyruq). None bo'lsa o'chadi."""
    _local.handler = fn


def set_handler(fn) -> None:
    """fn(question) -> bool. None bo'lsa, klaviatura orqali so'raydi."""
    global _handler
    _handler = fn


def ask_confirmation(question: str) -> bool:
    h = getattr(_local, "handler", None) or _handler
    if h is not None:
        try:
            return bool(h(question))
        except Exception as e:
            print(f"[Tasdiq xatosi] {e}")
            return False  # shubhada bajarmaymiz

    try:
        answer = input(f"\n[TASDIQLASH] {question} (ha/yo'q): ").strip().lower()
    except (EOFError, RuntimeError, OSError):
        # Fon rejimida klaviatura yo'q: tasdiqlanmasa, xavfli buyruq bajarilmaydi
        return False
    return answer in {"ha", "h", "yes", "y", "da"}

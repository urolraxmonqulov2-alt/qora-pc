"""Xavfli buyruqlarni tasdiqlash qatlami.
Mikrofon rejimida main.py ovozli tasdiq (ha / yo'q deyish) ulaydi."""

_handler = None


def set_handler(fn) -> None:
    """fn(question) -> bool. None bo'lsa, klaviatura orqali so'raydi."""
    global _handler
    _handler = fn


def ask_confirmation(question: str) -> bool:
    if _handler is not None:
        try:
            return bool(_handler(question))
        except Exception as e:
            print(f"[Tasdiq xatosi] {e}")
            return False  # shubhada bajarmaymiz

    try:
        answer = input(f"\n[TASDIQLASH] {question} (ha/yo'q): ").strip().lower()
    except (EOFError, RuntimeError, OSError):
        # Fon rejimida klaviatura yo'q: tasdiqlanmasa, xavfli buyruq bajarilmaydi
        return False
    return answer in {"ha", "h", "yes", "y", "da"}

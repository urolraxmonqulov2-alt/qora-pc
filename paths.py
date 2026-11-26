"""Fayl yo'llari: oddiy Python va PyInstaller (.exe) rejimida bir xil ishlashi uchun."""
import os
import sys

FROZEN = bool(getattr(sys, "frozen", False))


def app_dir() -> str:
    """Foydalanuvchi fayllari (.env, log) turadigan papka: .exe yonida yoki loyiha papkasida."""
    if FROZEN:
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def res_dir() -> str:
    """Dastur ichiga qo'shilgan resurslar (assets/) papkasi."""
    if FROZEN:
        return getattr(sys, "_MEIPASS", app_dir())
    return os.path.dirname(os.path.abspath(__file__))

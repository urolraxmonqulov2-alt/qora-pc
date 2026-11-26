"""Windows yonganda Qora Shahzodani o'zi ishga tushirish (HKCU Run kaliti, admin huquqi kerak emas)."""
import os
import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "QoraShahzoda"


def _command() -> str:
    if getattr(sys, "frozen", False):  # .exe rejimi
        return f'"{sys.executable}" --background'
    exe = sys.executable
    # pythonw.exe oyna (qora konsol) ochmaydi
    pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pythonw):
        exe = pythonw
    script = os.path.abspath(os.path.join(os.path.dirname(__file__), "main.py"))
    return f'"{exe}" "{script}" --background'


def is_enabled() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, APP_NAME)
        return True
    except Exception:
        return False


def enable() -> str:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, _command())
    return "Endi kompyuter yonganda Qora shahzoda o'zi ishga tushadi."


def disable() -> str:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, APP_NAME)
    except FileNotFoundError:
        return "Avtomatik ishga tushish allaqachon o'chiq."
    return "Avtomatik ishga tushish o'chirildi."


if __name__ == "__main__":
    print("Buyruq:", _command())
    print("Hozir:", "yoqilgan" if is_enabled() else "o'chiq")

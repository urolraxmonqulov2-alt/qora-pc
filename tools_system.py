
"""Tizim buyruqlari: ovoz, o'chirish, qayta yoqish, uxlatish (Windows)."""
import ctypes
import subprocess

# Windows media tugmalari kodlari
_VK = {"up": 0xAF, "down": 0xAE, "mute": 0xAD}
_KEYEVENTF_KEYUP = 0x0002

_VOLUME_MESSAGES = {
    "up": "Ovoz ko'tarildi.",
    "down": "Ovoz pasaytirildi.",
    "mute": "Ovoz o'zgartirildi.",
}


def volume(action: str, steps: int = 5) -> str:
    if action not in _VK:
        return "Ovoz buyrug'i noto'g'ri."
    key = _VK[action]
    # Bitta bosish ovozni taxminan 2% ga o'zgartiradi
    repeat = 1 if action == "mute" else max(1, min(int(steps), 25))
    for _ in range(repeat):
        ctypes.windll.user32.keybd_event(key, 0, 0, 0)
        ctypes.windll.user32.keybd_event(key, 0, _KEYEVENTF_KEYUP, 0)
    return _VOLUME_MESSAGES[action]


def power(action: str) -> str:
    if action == "shutdown":
        subprocess.run(["shutdown", "/s", "/t", "5"], check=False)
        return "Kompyuter 5 soniyadan keyin o'chadi."
    if action == "restart":
        subprocess.run(["shutdown", "/r", "/t", "5"], check=False)
        return "Kompyuter 5 soniyadan keyin qayta yonadi."
    if action == "sleep":
        subprocess.run(
            ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], check=False
        )
        return "Kompyuter uxlamoqda."
    return "Noma'lum quvvat buyrug'i."


def cancel_shutdown() -> str:
    subprocess.run(["shutdown", "/a"], check=False)
    return "O'chirish bekor qilindi."
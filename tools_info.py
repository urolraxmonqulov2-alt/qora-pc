"""Noutbuk haqida ma'lumot: zaryad, yuklama, xususiyatlar, vaqt."""
import os
import platform
import shutil
import time
from datetime import datetime

MISSING = "psutil kutubxonasi o'rnatilmagan. Terminalda: pip install psutil"

_MONTHS = [
    "yanvar", "fevral", "mart", "aprel", "may", "iyun",
    "iyul", "avgust", "sentyabr", "oktyabr", "noyabr", "dekabr",
]
_WEEKDAYS = [
    "dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba",
]


def _psutil():
    try:
        import psutil
        return psutil
    except ImportError:
        return None


def _gb(num_bytes: float) -> str:
    """Ovozda aytishga qulay: 7,8 kabi (nuqta o'rniga vergul)."""
    return f"{num_bytes / (1024 ** 3):.1f}".replace(".", ",")


def _duration(seconds: int) -> str:
    seconds = int(seconds)
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    parts = []
    if days:
        parts.append(f"{days} kun")
    if hours:
        parts.append(f"{hours} soat")
    if minutes or not parts:
        parts.append(f"{minutes} daqiqa")
    return " ".join(parts)


def battery() -> str:
    psutil = _psutil()
    if psutil is None:
        return MISSING
    info = psutil.sensors_battery()
    if info is None:
        return "Bu kompyuterda batareya topilmadi."

    pct = round(info.percent)
    if info.power_plugged:
        state = "quvvatga ulangan, to'lgan" if pct >= 100 else "quvvatga ulangan, zaryad olmoqda"
        return f"Zaryad {pct} foiz, {state}."

    text = f"Zaryad {pct} foiz, quvvatga ulanmagan."
    left = info.secsleft
    if isinstance(left, (int, float)) and left > 0:
        text += f" Taxminan {_duration(left)} yetadi."
    if pct <= 20:
        text += " Zaryad kam, quvvatga ulang."
    return text


def system_status() -> str:
    psutil = _psutil()
    if psutil is None:
        return MISSING
    cpu = psutil.cpu_percent(interval=0.5)
    mem = psutil.virtual_memory()
    disk = shutil.disk_usage(os.path.abspath(os.sep))
    return (
        f"Protsessor {round(cpu)} foiz yuklangan. "
        f"Xotira {_gb(mem.used)} gigabayt band, jami {_gb(mem.total)} gigabayt, {round(mem.percent)} foiz. "
        f"Diskda {_gb(disk.free)} gigabayt bo'sh joy bor."
    )


def _cpu_name() -> str:
    """Windows'da protsessorning to'liq nomini reyestrdan oladi."""
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        )
        name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
        return " ".join(str(name).split())
    except Exception:
        return platform.processor() or "noma'lum"


def computer_info() -> str:
    psutil = _psutil()
    if psutil is None:
        return MISSING
    cores = psutil.cpu_count(logical=False) or psutil.cpu_count()
    threads = psutil.cpu_count()
    total = psutil.virtual_memory().total
    uptime = _duration(time.time() - psutil.boot_time())
    text = (
        f"Kompyuter nomi {platform.node()}. "
        f"Operatsion tizim {platform.system()} {platform.release()}. "
        f"Protsessor {_cpu_name()}, {cores} yadro, {threads} oqim. "
        f"Xotira {_gb(total)} gigabayt. "
        f"Kompyuter {uptime}dan beri yoniq."
    )
    if psutil.sensors_battery() is not None:
        text += " " + battery()
    return text


def time_now() -> str:
    now = datetime.now()
    return (
        f"Hozir soat {now.hour}:{now.minute:02d}. "
        f"Bugun {now.day}-{_MONTHS[now.month - 1]}, {_WEEKDAYS[now.weekday()]}."
    )


if __name__ == "__main__":
    # Alohida sinash: python tools_info.py
    for fn in (time_now, battery, system_status, computer_info):
        print(f"{fn.__name__}: {fn()}\n")

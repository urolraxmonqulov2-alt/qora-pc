"""Kompyuter holatini tekshirish, xavfsizlik, YouTube'da video qo'yish, sozlamalar, tozalash.

Xavfsizlik qoidalari:
  - tekshiruvlar faqat o'qiydi, hech narsani o'zgartirmaydi;
  - tozalash faqat vaqtinchalik (Temp) papkadagi 1 kundan eski fayllarni o'chiradi va tasdiq so'raydi;
  - virus skanerlash tasdiqdan keyin boshlanadi, tizim sozlamalari o'zgartirilmaydi (faqat oyna ochiladi);
  - qorong'i rejim -- yagona o'zgartiriladigan sozlama (Windows'ning o'z kaliti, qaytarib bo'ladi)."""
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time
import urllib.parse
import urllib.request

import tools_pc

IS_WIN = sys.platform == "win32"


def _psutil():
    try:
        import psutil
        return psutil
    except ImportError:
        return None


def _gb(n: float) -> str:
    return f"{n / (1024 ** 3):.1f}".replace(".", ",")


def _pretty(name: str) -> str:
    n = re.sub(r"\.exe$", "", name or "", flags=re.I)
    return n[:1].upper() + n[1:] if n else "?"


# ---------------------------------------------------------------- tizim holati
def top_processes(limit: int = 3):
    """Xotirani eng ko'p ishlatayotgan dasturlar: [(nom, bayt)] (bir nomdagilar qo'shiladi)."""
    psutil = _psutil()
    if psutil is None:
        return []
    mem = {}
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            name = (p.info["name"] or "").lower()
            rss = p.info["memory_info"].rss if p.info["memory_info"] else 0
            if name in ("", "system idle process", "memory compression", "registry"):
                continue
            mem[name] = mem.get(name, 0) + rss
        except Exception:
            continue
    return sorted(mem.items(), key=lambda kv: kv[1], reverse=True)[:limit]


def heavy_apps() -> str:
    top = top_processes(4)
    if not top:
        return "Dasturlar ro'yxatini ola olmadim (psutil kerak)."
    parts = [f"{_pretty(n)} ({_gb(b)} gigabayt)" for n, b in top]
    return "Xotirani eng ko'p ishlatayotganlar: " + ", ".join(parts) + "."


def _internet_ok() -> bool:
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=2).close()
        return True
    except OSError:
        return False


_SEC_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$d=Get-MpComputerStatus
$f=@(Get-NetFirewallProfile | ForEach-Object { [bool]$_.Enabled })
$p=@(Get-PhysicalDisk | ForEach-Object { [string]$_.HealthStatus })
$t=@(Get-MpThreatDetection).Count
$u=(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System').EnableLUA
[pscustomobject]@{av=$d.AntivirusEnabled; rt=$d.RealTimeProtectionEnabled; sig=$d.AntivirusSignatureAge; fw=$f; disk=$p; threats=$t; uac=$u} | ConvertTo-Json -Compress
"""


def _security_data() -> dict:
    if not IS_WIN:
        return {}
    try:
        out = tools_pc._ps(_SEC_PS, timeout=30)
        return json.loads(out) if out.startswith("{") else {}
    except Exception:
        return {}


def _security_problems(d: dict):
    """[(muammo, yechim)] -- Windows xavfsizlik holatidan."""
    res = []
    if not d:
        return res
    if d.get("av") is False or d.get("rt") is False:
        res.append(("Windows Defender himoyasi o'chiq",
                    "Windows Xavfsizlik oynasidan «Real vaqt himoyasi»ni yoqing"))
    sig = d.get("sig")
    if isinstance(sig, int) and 0 <= sig < 10000 and sig > 7:
        res.append((f"virus bazasi {sig} kun yangilanmagan",
                    "Windows Update orqali yangilang"))
    fw = d.get("fw") or []
    if isinstance(fw, bool):
        fw = [fw]
    if fw and not all(fw):
        res.append(("xavfsizlik devori (firewall) o'chiq", "Windows Xavfsizlik, Tarmoq himoyasida yoqing"))
    if d.get("uac") == 0:
        res.append(("foydalanuvchi hisobini nazorat qilish (UAC) o'chirilgan", "Uni yoqib qo'ying"))
    thr = d.get("threats")
    if isinstance(thr, int) and thr > 0:
        res.append((f"oxirgi paytlarda {thr} ta xavf aniqlangan", "Windows Xavfsizlikda tarixni ko'rib, tozalang"))
    bad = [x for x in (d.get("disk") or []) if str(x).lower() not in ("healthy", "")]
    if bad:
        res.append(("diskning holati yomonlashgan", "Muhim fayllarning nusxasini darhol saqlab qo'ying"))
    return res


def security_check() -> str:
    if not IS_WIN:
        return tools_pc._need_windows()
    d = _security_data()
    if not d:
        return "Xavfsizlik holatini ola olmadim. Boshqa antivirus o'rnatilgan bo'lishi mumkin."
    problems = _security_problems(d)
    if not problems:
        return "Xavfsizlik yaxshi: himoya yoqilgan, firewall ishlayapti, xavf topilmadi."
    items = "; ".join(f"{p}. Yechim: {s}" for p, s in problems[:3])
    return f"Xavfsizlikda {len(problems)} ta muammo bor. {items}."


def quick_scan() -> str:
    """Tezkor virus skanerlashni fonda boshlaydi (tasdiq brain.py da so'raladi)."""
    if not IS_WIN:
        return tools_pc._need_windows()
    try:
        subprocess.Popen(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command",
             "Start-MpScan -ScanType QuickScan"],
            creationflags=tools_pc.NO_WINDOW,
        )
    except Exception as e:
        return f"Skanerlashni boshlay olmadim: {e}"
    return "Tezkor skanerlash boshlandi, bir necha daqiqa oladi. Tugagach «xavfsizlik» deb so'rang."


def diagnose() -> str:
    """Kompyuterdagi muammolarni topadi va har biriga yechim aytadi."""
    psutil = _psutil()
    if psutil is None:
        return "Tekshirish uchun psutil kutubxonasi kerak."
    problems = []  # (muammo, yechim)

    cpu = psutil.cpu_percent(interval=1.0)
    vm = psutil.virtual_memory()
    heavy = top_processes(2)
    heavy_txt = ", ".join(f"{_pretty(n)} ({_gb(b)} GB)" for n, b in heavy)

    if cpu > 85:
        problems.append((f"protsessor juda band ({cpu:.0f} foiz)",
                         "keraksiz dasturlarni yoping" + (f", ayniqsa {heavy_txt}" if heavy_txt else "")))
    if vm.percent > 85:
        problems.append((f"xotira to'lib qolgan ({vm.percent:.0f} foiz)",
                         "og'ir dasturlarni yoping" + (f": {heavy_txt}" if heavy_txt else "") + ", yoki kompyuterni qayta yoqing"))

    free_txt = []
    try:
        for part in psutil.disk_partitions(all=False):
            if "cdrom" in part.opts or not part.fstype:
                continue
            u = psutil.disk_usage(part.mountpoint)
            letter = part.mountpoint.rstrip("\\/").rstrip(":") or part.mountpoint
            free_txt.append(f"{letter} diskda {_gb(u.free)} GB bo'sh")
            if u.free < 10 * 1024 ** 3 or u.percent > 92:
                problems.append((f"{letter} diskda joy kam ({_gb(u.free)} GB qolgan)",
                                 "keraksiz fayllarni tozalang, men «keraksiz fayllarni tozala» buyrug'ini bajara olaman"))
    except Exception:
        pass

    try:
        up_days = (time.time() - psutil.boot_time()) / 86400
        if up_days > 7:
            problems.append((f"kompyuter {int(up_days)} kundan beri o'chirilmagan",
                             "uni qayta yoqing, bu ko'p narsani tezlashtiradi"))
    except Exception:
        pass

    try:
        b = psutil.sensors_battery()
        if b is not None and not b.power_plugged and b.percent < 20:
            problems.append((f"zaryad kam ({round(b.percent)} foiz)", "quvvatga ulang"))
    except Exception:
        pass

    if not _internet_ok():
        problems.append(("internet yo'q", "Wi-Fi yoki kabelni tekshiring, kerak bo'lsa routerni qayta yoqing"))

    problems.extend(_security_problems(_security_data()))

    if not problems:
        return (f"Kompyuter yaxshi ishlayapti. Protsessor {cpu:.0f} foiz, xotira {vm.percent:.0f} foiz"
                + (f", {free_txt[0]}" if free_txt else "") + ". Muammo topilmadi.")
    items = "; ".join(f"{i}) {p}. Yechim: {s}" for i, (p, s) in enumerate(problems[:4], 1))
    more = f" Yana {len(problems) - 4} ta muammo bor." if len(problems) > 4 else ""
    return f"{len(problems)} ta muammo topdim. {items}.{more}"


# ---------------------------------------------------------------- tozalash
def _temp_dirs():
    dirs = []
    for key in ("TEMP", "TMP"):
        p = os.environ.get(key)
        if p and os.path.isdir(p) and p not in dirs:
            dirs.append(p)
    return dirs


def _old_temp_files(max_age_days: float = 1.0, limit_seconds: float = 8.0):
    cutoff = time.time() - max_age_days * 86400
    start = time.time()
    for top in _temp_dirs():
        for root, _dirs, files in os.walk(top):
            for fn in files:
                if time.time() - start > limit_seconds:
                    return
                path = os.path.join(root, fn)
                try:
                    st = os.stat(path)
                    if st.st_mtime < cutoff:
                        yield path, st.st_size
                except OSError:
                    continue


def temp_size() -> int:
    return sum(sz for _p, sz in _old_temp_files())


def clean_temp() -> str:
    """Temp papkadagi 1 kundan eski fayllarni o'chiradi (band fayllar o'tkazib yuboriladi)."""
    freed = 0
    count = 0
    roots = [os.path.realpath(d) for d in _temp_dirs()]
    for path, size in list(_old_temp_files()):
        real = os.path.realpath(path)
        if not any(real.startswith(r + os.sep) for r in roots):
            continue  # Temp'dan tashqaridagi hech narsaga tegmaymiz
        try:
            os.remove(path)
            freed += size
            count += 1
        except OSError:
            continue
    return f"{count} ta vaqtinchalik fayl o'chirildi, {freed / (1024 ** 2):.0f} megabayt joy bo'shadi."


# ---------------------------------------------------------------- YouTube
def parse_video_id(html: str):
    """Qidiruv sahifasidagi birinchi video identifikatori yoki None."""
    for vid in re.findall(r'"videoId":"([\w-]{11})"', html or ""):
        return vid
    return None


def _ssl_ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def youtube_play(query: str) -> str:
    query = (query or "").strip()
    if not query:
        return "Nimani qo'yay? Masalan: youtubeda Shaxzoda qo'shig'ini qo'y."
    search = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
    vid = None
    try:
        req = urllib.request.Request(
            search + "&sp=EgIQAQ%253D%253D",  # faqat videolar (kanal va playlistlarsiz)
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                              "(KHTML, like Gecko) Chrome/126.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
                "Cookie": "CONSENT=YES+1; SOCS=CAI",
            },
        )
        with urllib.request.urlopen(req, timeout=10, context=_ssl_ctx()) as r:
            vid = parse_video_id(r.read().decode("utf-8", errors="replace"))
    except Exception:
        vid = None
    import webbrowser
    if vid:
        webbrowser.open(f"https://www.youtube.com/watch?v={vid}")
        return f"{query} — YouTube'da qo'ydim."
    webbrowser.open(search)
    return f"Aniq videoni topa olmadim, {query} bo'yicha natijalarni ochdim."


# ---------------------------------------------------------------- Windows sozlamalari
SETTINGS_PAGES = {
    "wifi": ("ms-settings:network-wifi", "Wi-Fi"),
    "bluetooth": ("ms-settings:bluetooth", "Bluetooth"),
    "ekran": ("ms-settings:display", "Ekran"),
    "tovush": ("ms-settings:sound", "Tovush"),
    "yangilanish": ("ms-settings:windowsupdate", "Windows yangilanishi"),
    "ilovalar": ("ms-settings:appsfeatures", "Ilovalar"),
    "tarmoq": ("ms-settings:network", "Tarmoq"),
    "batareya": ("ms-settings:batterysaver", "Batareya"),
    "xavfsizlik": ("windowsdefender:", "Windows xavfsizlik"),
    "fon": ("ms-settings:personalization-background", "Fon rasmi"),
    "til": ("ms-settings:regionlanguage", "Til"),
    "vaqt": ("ms-settings:dateandtime", "Sana va vaqt"),
    "xotira": ("ms-settings:storagesense", "Xotira"),
    "avtoyonish": ("ms-settings:startupapps", "Avtomatik ishga tushish"),
    "maxfiylik": ("ms-settings:privacy", "Maxfiylik"),
    "printer": ("ms-settings:printers", "Printerlar"),
}


def settings_page(key: str) -> str:
    if not IS_WIN:
        return tools_pc._need_windows()
    uri, title = SETTINGS_PAGES.get(key, ("ms-settings:", "Sozlamalar"))
    try:
        os.startfile(uri)  # type: ignore[attr-defined]
    except Exception as e:
        return f"Sozlamalarni ocha olmadim: {e}"
    return f"{title} sozlamalarini ochdim."


def dark_mode(on: bool) -> str:
    if not IS_WIN:
        return tools_pc._need_windows()
    try:
        import ctypes
        import winreg
        val = 0 if on else 1
        key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, val)
            winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, val)
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 2, 2000, None)
    except Exception as e:
        return f"Rejimni o'zgartira olmadim: {e}"
    return "Qorong'i rejim yoqildi." if on else "Yorug' rejim yoqildi."


# ---------------------------------------------------------------- klaviatura tili
_LANG_IDS = {"ru": (0x0419,), "en": (0x0409, 0x0809), "uz": (0x0443, 0x0843)}
_LANG_UZ = {"ru": "rus", "en": "ingliz", "uz": "o'zbek"}


def keyboard_layout(lang: str) -> str:
    """Faol oynadagi klaviatura tilini almashtiradi (ru / en / uz / next)."""
    if not IS_WIN:
        return tools_pc._need_windows()
    try:
        import ctypes
        from ctypes import wintypes

        u = ctypes.windll.user32
        u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.GetForegroundWindow.restype = wintypes.HWND
        hwnd = u.GetForegroundWindow()
        WM_INPUTLANGCHANGEREQUEST = 0x0050
        if lang == "next":
            u.PostMessageW(hwnd, WM_INPUTLANGCHANGEREQUEST, 2, 1)  # keyingi til
            return "Klaviatura tilini almashtirdim."
        n = u.GetKeyboardLayoutList(0, None)
        arr = (ctypes.c_void_p * n)()
        u.GetKeyboardLayoutList(n, arr)
        wanted = _LANG_IDS.get(lang, ())
        for h in arr:
            hv = h or 0
            if (hv & 0xFFFF) in wanted:
                u.PostMessageW(hwnd, WM_INPUTLANGCHANGEREQUEST, 0, hv)
                return f"Klaviatura {_LANG_UZ.get(lang, lang)} tiliga o'tdi."
        return (f"Klaviaturada {_LANG_UZ.get(lang, lang)} tili o'rnatilmagan. "
                "Windows sozlamalarida Til bo'limidan qo'shing.")
    except Exception as e:
        return f"Klaviatura tilini almashtira olmadim: {e}"

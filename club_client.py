"""Kompyuterxona MIJOZ dasturi: har bir mijoz kompyuterida fonda ishlaydi.

Sozlama: shu dastur (yoki .exe) yonidagi  klient.txt  fayli (hamma kompyuterda BIR XIL):
    TOKEN=...                     <- admin kompyuteridagi data/club.json dagi token
    START_LOCKED=1                <- (ixtiyoriy) Windows yonganda qulflangan holda boshlash
Admin kompyuterini (SERVER) va kompyuter raqamini (ID) mijoz o'zi aniqlaydi: admin raqamni o'zi beradi.
Istasangiz qo'lda ham yozish mumkin:  SERVER=192.168.1.10:8765   ID=5

Ishga tushirish:        python club_client.py
Avto-yuklash:           python club_client.py --install-autostart      (o'chirish: --remove-autostart)

Imkoniyatlari: qulflash/ochish, vaqtli seans, xabar, ekran surati, dastur/oynani yopish, o'chirish, qayta yoqish.
Eslatma: bu to'liq "kiosk" emas: mijoz uchun oddiy (admin bo'lmagan) Windows hisobi tavsiya etiladi."""
import io
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import club_web

IS_WIN = sys.platform == "win32"
DRY = os.environ.get("QORA_CLIENT_DRY") == "1"   # sinov rejimi: hech narsa bajarilmaydi, faqat yoziladi
POLL_SECONDS = 2.0
WARN_AT = (300, 60)                               # seans tugashidan oldin ogohlantirish (soniya)
BROWSERS = ("chrome", "msedge", "firefox", "opera", "brave", "yandex", "vivaldi")


def base_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def state_path(cfg=None) -> str:
    """Juftlash kaliti va holat saqlanadigan fayl (klient.txt dan alohida; foydalanuvchi yozmaydi)."""
    d = (cfg or {}).get("STATE_DIR") or os.environ.get("QORA_STATE_DIR")
    if not d:
        d = os.path.join(os.environ.get("ProgramData", base_dir()), "QoraKlient") if IS_WIN else base_dir()
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        d = base_dir()
    return os.path.join(d, "holat.json")


def load_state(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(path: str, st: dict) -> None:
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(st, f)
    except OSError:
        pass


def load_settings() -> dict:
    cfg = {}
    try:
        with open(os.path.join(base_dir(), "klient.txt"), encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    cfg[k.strip().upper()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    for k in ("SERVER", "TOKEN", "ID", "NAME", "START_LOCKED"):
        if os.environ.get("QORA_" + k):
            cfg[k] = os.environ["QORA_" + k]
    return cfg


# ---------------------------------------------------------------- serverni avtomatik topish
DISCOVERY_PORT = 8766
SERVER_PORT = 8765


def _local_ip() -> str:
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


def _is_qora(ip: str, port: int, timeout: float = 0.8) -> bool:
    try:
        with urllib.request.urlopen(f"http://{ip}:{port}/api/hello", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")).get("qora") == 1
    except Exception:
        return False


def discover(port: int = SERVER_PORT) -> str:
    """Adminni topadi: shu kompyuter, keng ko'lamli so'rov (UDP), oxirida /24 tarmoqni skanerlash. 'ip:port' yoki ''."""
    import socket
    from concurrent.futures import ThreadPoolExecutor
    if _is_qora("127.0.0.1", port, 0.4):
        return f"127.0.0.1:{port}"
    try:  # 1) UDP broadcast: server o'zi javob beradi
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(1.2)
        targets = ["255.255.255.255"]
        me = _local_ip()
        if me.count(".") == 3:
            targets.append(me.rsplit(".", 1)[0] + ".255")
        for t in targets:
            try:
                sock.sendto(b"QORA?", (t, DISCOVERY_PORT))
            except OSError:
                pass
        try:
            data, addr = sock.recvfrom(256)
            info = json.loads(data.decode("utf-8"))
            if info.get("qora") == 1 and _is_qora(addr[0], int(info.get("port", port))):
                return f"{addr[0]}:{int(info.get('port', port))}"
        except (OSError, ValueError):
            pass
        finally:
            sock.close()
    except OSError:
        pass
    me = _local_ip()  # 2) zaxira: /24 tarmoqni skanerlash
    if me.count(".") == 3:
        base = me.rsplit(".", 1)[0]
        ips = [f"{base}.{i}" for i in range(1, 255) if f"{base}.{i}" != me]

        def probe(ip):
            s = socket.socket()
            s.settimeout(0.35)
            try:
                if s.connect_ex((ip, port)) == 0 and _is_qora(ip, port):
                    return ip
            except OSError:
                pass
            finally:
                s.close()
            return None

        with ThreadPoolExecutor(64) as ex:
            for ip in ex.map(probe, ips):
                if ip:
                    return f"{ip}:{port}"
    return ""


# ---------------------------------------------------------------- Windows yordamchilari
if IS_WIN:
    import ctypes
    from ctypes import wintypes

    _u32 = ctypes.windll.user32
    _k32 = ctypes.windll.kernel32
    _u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _k32.OpenProcess.restype = wintypes.HANDLE

    class _LII(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def _title(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    _u32.GetWindowTextW(hwnd, buf, 256)
    return buf.value


def foreground_title() -> str:
    if not IS_WIN or DRY:
        return ""
    try:
        return _title(_u32.GetForegroundWindow())[:120]
    except Exception:
        return ""


def idle_seconds() -> int:
    if not IS_WIN or DRY:
        return 0
    try:
        info = _LII(ctypes.sizeof(_LII), 0)
        _u32.GetLastInputInfo(ctypes.byref(info))
        return max(0, int((_k32.GetTickCount() - info.dwTime) / 1000))
    except Exception:
        return 0


def _proc_name(hwnd) -> str:
    pid = wintypes.DWORD()
    _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = _k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(520)
        if _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        _k32.CloseHandle(h)
    return ""


def close_windows(match: str) -> int:
    """Sarlavhasida `match` bor oynalarni yopadi. Brauzerda faqat faol yorliqni (Ctrl+W), qolganida oynani."""
    if not IS_WIN or DRY:
        print(f"[DRY] close_window {match!r}")
        return 0
    found = []
    cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if _u32.IsWindowVisible(hwnd):
            t = _title(hwnd)
            if t and match.lower() in t.lower() and not t.startswith("QoraKlient"):
                found.append(hwnd)
        return True

    _u32.EnumWindows(cb_type(cb), 0)
    for hwnd in found:
        name = _proc_name(hwnd)
        if any(b in name for b in BROWSERS):
            _u32.keybd_event(0x12, 0, 0, 0)            # Alt: oldinga chiqarishga ruxsat
            _u32.SetForegroundWindow(hwnd)
            _u32.keybd_event(0x12, 0, 2, 0)
            time.sleep(0.25)
            _u32.keybd_event(0x11, 0, 0, 0)            # Ctrl+W: faol yorliqni yopish
            _u32.keybd_event(0x57, 0, 0, 0)
            _u32.keybd_event(0x57, 0, 2, 0)
            _u32.keybd_event(0x11, 0, 2, 0)
        else:
            _u32.PostMessageW(hwnd, 0x0010, 0, 0)      # WM_CLOSE
    return len(found)


ALIASES = {  # nom -> (oyna sarlavhasida qidiriladigan so'z, jarayon nomlari)
    "brauzer": ("", ["chrome", "msedge", "firefox", "opera", "brave", "yandex", "vivaldi"]),
    "xrom": ("Chrome", ["chrome"]), "chrome": ("Chrome", ["chrome"]),
    "yutub": ("YouTube", []), "youtube": ("YouTube", []),
    "telegram": ("Telegram", ["telegram"]), "tg": ("Telegram", ["telegram"]),
    "oyin": ("", []),
}
KEEP_TITLES = ("program manager", "qoraklient", "task switching", "windows input experience", "settings")


def close_all() -> int:
    """Hamma ochiq oynalarni yopadi (qulf ekrani va tizim oynalaridan tashqari)."""
    if not IS_WIN or DRY:
        print("[DRY] close_all")
        return 0
    found = []
    cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if _u32.IsWindowVisible(hwnd):
            t = _title(hwnd)
            if t and not any(k in t.lower() for k in KEEP_TITLES):
                found.append(hwnd)
        return True

    _u32.EnumWindows(cb_type(cb), 0)
    for hwnd in found:
        _u32.PostMessageW(hwnd, 0x0010, 0, 0)
    return len(found)


def close_by_name(name: str) -> int:
    """Nom bo'yicha yopadi: avval oyna sarlavhasi, topilmasa jarayon nomi."""
    key = (name or "").strip().lower()
    title, procs = ALIASES.get(key, (name.strip(), [key] if key else []))
    n = 0
    if title:
        n = close_windows(title)
    if not n:
        for p in procs:
            if kill_process(p):
                n += 1
    return n


def kill_process(name: str) -> bool:
    name = re.sub(r"[^A-Za-z0-9._-]", "", name or "")
    if not name or not IS_WIN or DRY:
        print(f"[DRY] kill_process {name!r}")
        return False
    if not name.lower().endswith(".exe"):
        name += ".exe"
    r = subprocess.run(["taskkill", "/f", "/im", name], capture_output=True, creationflags=0x08000000)
    return r.returncode == 0


# ---------------------------------------------------------------- dastur ochish (faqat ro'yxatdan)
APPS = {  # nom -> nima ochiladi (os.startfile)
    "telegram": "tg://", "chrome": "chrome", "xrom": "chrome", "brauzer": "msedge", "edge": "msedge",
    "firefox": "firefox", "opera": "opera", "notepad": "notepad", "bloknot": "notepad",
    "kalkulyator": "calc", "calc": "calc", "paint": "mspaint", "explorer": "explorer", "provodnik": "explorer",
    "steam": "steam://open/main", "youtube": "https://www.youtube.com", "yutub": "https://www.youtube.com",
    "google": "https://www.google.com",
}


def _custom_apps() -> dict:
    """klient_apps.txt:  nom=C:\\yo'l\\dastur.exe  (har bir mijozda egasi o'zi yozadi; admin yo'l yubora olmaydi)."""
    out = {}
    try:
        with open(os.path.join(base_dir(), "klient_apps.txt"), encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip().lower()] = v.strip().strip('"')
    except OSError:
        pass
    return out


def open_app(name: str) -> bool:
    key = (name or "").strip().lower()[:40]
    target = {**APPS, **_custom_apps()}.get(key)
    if not target:
        print(f"[Mijoz] '{key}' ro'yxatda yo'q")
        return False
    if not IS_WIN or DRY:
        print(f"[DRY] open_app {key} -> {target}")
        return True
    try:
        os.startfile(target)
        return True
    except OSError:
        try:
            subprocess.Popen(["cmd", "/c", "start", "", target], creationflags=0x08000000)
            return True
        except OSError:
            return False


# ---------------------------------------------------------------- xavfsizlik hisoboti va skaner
_PS_REPORT = r"""
$m = Get-MpComputerStatus -ErrorAction SilentlyContinue
$f = Get-NetFirewallProfile -ErrorAction SilentlyContinue
$o = [ordered]@{
  av = [bool]($m -and $m.AntivirusEnabled)
  rt = [bool]($m -and $m.RealTimeProtectionEnabled)
  sig_days = $(if ($m -and $m.AntivirusSignatureLastUpdated) { [int]((Get-Date) - $m.AntivirusSignatureLastUpdated).TotalDays } else { -1 })
  scan_days = $(if ($m -and $m.QuickScanEndTime) { [int]((Get-Date) - $m.QuickScanEndTime).TotalDays } else { -1 })
  fw_off = @($f | Where-Object { $_.Enabled -eq $false } | ForEach-Object { [string]$_.Name })
}
$o | ConvertTo-Json -Compress
"""


def collect_report() -> dict:
    rep = {"av": None, "rt": None, "sig_days": -1, "scan_days": -1, "fw_off": [],
           "disk_free_gb": None, "disk_total_gb": None, "ram_used_pct": None, "uptime_h": None}
    if DRY or not IS_WIN:
        rep.update(av=True, rt=True, sig_days=1, scan_days=2, disk_free_gb=120.5, disk_total_gb=476.0,
                   ram_used_pct=41, uptime_h=5.2)
        return rep
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-Command", _PS_REPORT], capture_output=True, text=True, timeout=40,
                           creationflags=0x08000000)
        rep.update(json.loads(r.stdout.strip().splitlines()[-1]))
    except Exception as e:
        rep["error"] = f"{type(e).__name__}"
    try:
        import shutil
        du = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
        rep["disk_free_gb"], rep["disk_total_gb"] = round(du.free / 1e9, 1), round(du.total / 1e9, 1)

        class MS(ctypes.Structure):
            _fields_ = [("l", wintypes.DWORD), ("load", wintypes.DWORD), ("a", ctypes.c_ulonglong),
                        ("b", ctypes.c_ulonglong), ("c", ctypes.c_ulonglong), ("d", ctypes.c_ulonglong),
                        ("e", ctypes.c_ulonglong), ("f", ctypes.c_ulonglong), ("g", ctypes.c_ulonglong)]
        ms = MS()
        ms.l = ctypes.sizeof(MS)
        _k32.GlobalMemoryStatusEx(ctypes.byref(ms))
        rep["ram_used_pct"] = int(ms.load)
        _k32.GetTickCount64.restype = ctypes.c_ulonglong
        rep["uptime_h"] = round(_k32.GetTickCount64() / 3.6e6, 1)
    except Exception:
        pass
    return rep


def start_scan() -> bool:
    """Defender tezkor skanerini fonda boshlaydi (Windows'da administrator huquqi talab qilinadi)."""
    if DRY or not IS_WIN:
        print("[DRY] scan")
        return True
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                          "Start-MpScan -ScanType QuickScan"], creationflags=0x08000000)
        return True
    except OSError:
        return False


def screenshot_jpeg(maxw: int = 960, quality: int = 55):
    if DRY:
        return b"\xff\xd8dry\xff\xd9"
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(all_screens=False).convert("RGB")
        if img.width > maxw:
            img = img.resize((maxw, int(img.height * maxw / img.width)))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        return buf.getvalue()
    except Exception:
        return None


def power(action: str) -> None:
    if DRY or not IS_WIN:
        print(f"[DRY] power {action}")
        return
    flag = "/s" if action == "shutdown" else "/r"
    subprocess.run(["shutdown", flag, "/t", "10", "/c", "Administrator buyrug'i bilan"],
                   creationflags=0x08000000)


# ---------------------------------------------------------------- oyna (qulf ekrani, xabarlar)
class UI(threading.Thread):
    """Tkinter alohida oqimda ishlaydi. Qulf ekrani butun ekranni qoplaydi va doim ustida turadi."""

    def __init__(self):
        super().__init__(daemon=True)
        self.q = queue.Queue()
        self.ok = True
        self.start()

    def lock(self):
        self.q.put(("lock",))

    def unlock(self):
        self.q.put(("unlock",))

    def message(self, text: str, seconds: int = 15):
        self.q.put(("msg", text, seconds))

    def run(self):
        if DRY:
            while True:
                op = self.q.get()
                print(f"[DRY][UI] {op}")
        try:
            import tkinter as tk
        except Exception:
            self.ok = False
            return
        root = tk.Tk()
        root.withdraw()
        root.title("QoraKlient")
        state = {"lock": None, "msgs": []}

        def make_lock():
            w = tk.Toplevel(root)
            w.title("QoraKlient")
            w.configure(bg="#05080d")
            w.attributes("-fullscreen", True)
            w.attributes("-topmost", True)
            w.overrideredirect(True)
            w.protocol("WM_DELETE_WINDOW", lambda: None)
            tk.Label(w, text="Kompyuter qulflangan", fg="#e6eef8", bg="#05080d",
                     font=("Segoe UI", 44, "bold")).pack(expand=True, pady=(0, 6))
            tk.Label(w, text="Ishlash uchun administratorga murojaat qiling.", fg="#8fa3bd", bg="#05080d",
                     font=("Segoe UI", 20)).pack(expand=True, pady=(0, 200))
            w.focus_force()
            return w

        def show_msg(text, seconds):
            w = tk.Toplevel(root)
            w.title("QoraKlient")
            w.overrideredirect(True)
            w.attributes("-topmost", True)
            w.configure(bg="#162233", highlightbackground="#35b6ff", highlightthickness=2)
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            lbl = tk.Label(w, text=text, fg="#e6eef8", bg="#162233", font=("Segoe UI", 22),
                           wraplength=int(sw * 0.5), padx=36, pady=26, justify="center")
            lbl.pack()
            w.update_idletasks()
            w.geometry(f"+{(sw - w.winfo_width()) // 2}+{int(sh * 0.12)}")
            w.bind("<Button-1>", lambda e: w.destroy())
            w.after(max(3, int(seconds)) * 1000, lambda: w.winfo_exists() and w.destroy())

        def tick():
            try:
                while True:
                    op = self.q.get_nowait()
                    if op[0] == "lock" and state["lock"] is None:
                        state["lock"] = make_lock()
                    elif op[0] == "unlock" and state["lock"] is not None:
                        state["lock"].destroy()
                        state["lock"] = None
                    elif op[0] == "msg":
                        show_msg(op[1], op[2])
            except queue.Empty:
                pass
            lk = state["lock"]
            if lk is not None:
                try:
                    lk.attributes("-topmost", True)
                    lk.lift()
                    lk.focus_force()
                except Exception:
                    pass
            root.after(300, tick)

        tick()
        root.mainloop()


# ---------------------------------------------------------------- mijoz mantiqi
class Client:
    def __init__(self, cfg: dict, ui):
        import socket
        self.fixed = bool(cfg.get("SERVER"))
        self.server = ""
        self.set_server(cfg.get("SERVER", ""))
        self.state_file = state_path(cfg)
        self.state = load_state(self.state_file)
        self.manual_token = cfg.get("TOKEN", "")         # ixtiyoriy: klient.txt da qo'lda yozilgan bo'lsa
        self.token = self.manual_token or self.state.get("secret", "")
        self.id = str(cfg.get("ID", "")).strip()         # bo'sh bo'lsa, admin raqamni o'zi beradi
        self.host = socket.gethostname()
        self.name = cfg.get("NAME", "") or self.host
        self.fails = 0
        self.ui = ui
        self.locked = False
        self.session_end = 0.0
        self._warned = set()
        self.wall_s = 0
        self.wall_w = 420
        if str(cfg.get("START_LOCKED", "0")) == "1" or self.state.get("start_locked"):
            self.do_lock()

    # --- tarmoq
    def set_server(self, addr: str) -> None:
        self.server = ("http://" + addr) if addr and not addr.startswith("http") else addr

    def find_server(self) -> bool:
        addr = discover()
        if addr:
            self.set_server(addr)
            self.fails = 0
            print(f"[Mijoz] admin topildi: {addr}")
            return True
        return False

    def pair(self) -> bool:
        """Adminga "meni ulang" deydi. Faqat admin ulash oynasini ochgan bo'lsa kalit beriladi."""
        req = urllib.request.Request(self.server + "/api/pair", data=json.dumps({"host": self.host}).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                secret = json.loads(resp.read().decode("utf-8")).get("secret")
        except urllib.error.HTTPError:
            return False                                  # 403: admin hali ruxsat bermagan
        if not secret:
            return False
        self.token = secret
        self.state["secret"] = secret
        save_state(self.state_file, self.state)
        print("[Mijoz] admin bilan ulandi")
        self.ui.message("Kompyuter administrator bilan ulandi.", 5)
        if not self.state.get("autostart") and getattr(sys, "frozen", False) and not DRY:
            self.state["autostart"] = True
            print(install_autostart())
            save_state(self.state_file, self.state)
        return True

    def _req(self, path: str, data=None, raw=False):
        body = data if raw else (json.dumps(data).encode("utf-8") if data is not None else None)
        req = urllib.request.Request(
            self.server + path, data=body, method="POST" if body is not None else "GET",
            headers={"X-Token": self.token, "Content-Type": "image/jpeg" if raw else "application/json"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")

    def poll(self):
        status = {"locked": self.locked, "title": "" if self.locked else foreground_title(),
                  "idle": idle_seconds(), "session_end": self.session_end or 0}
        resp = self._req("/api/poll", {"id": self.id, "host": self.host, "name": self.name, "status": status})
        if resp.get("id") and resp["id"] != self.id:
            self.id = str(resp["id"])
        sl = bool(resp.get("start_locked"))
        if sl != bool(self.state.get("start_locked")):
            self.state["start_locked"] = sl
            save_state(self.state_file, self.state)
        self.wall_s = float(resp.get("wall") or 0)
        self.wall_w = int(resp.get("wall_w") or 420)
        self.fails = 0
        return resp.get("cmds", [])

    # --- harakatlar
    def do_lock(self):
        self.locked = True
        self.session_end = 0.0
        self._warned.clear()
        self.ui.lock()

    def do_unlock(self):
        self.locked = False
        self.ui.unlock()

    def start_session(self, minutes: float):
        self.session_end = time.time() + max(1, float(minutes)) * 60
        self._warned.clear()
        self.do_unlock()
        self.ui.message(f"Seans boshlandi: {int(float(minutes))} daqiqa", 6)

    def execute(self, c: dict) -> None:
        cmd, a = c.get("cmd"), c.get("args") or {}
        if cmd == "set_id":
            self.id = str(a.get("id", self.id))
        elif cmd == "lock":
            self.do_lock()
        elif cmd == "unlock":
            self.session_end = 0.0
            self.do_unlock()
        elif cmd == "session":
            self.start_session(a.get("minutes", 60))
        elif cmd == "add_time":
            add = float(a.get("minutes", 15)) * 60
            self.session_end = (self.session_end if self.session_end > time.time() else time.time()) + add
            self._warned.clear()
            self.ui.message(f"Vaqt qo'shildi: {int(add / 60)} daqiqa", 6)
        elif cmd == "clear_session":
            self.session_end = 0.0
        elif cmd == "message":
            self.ui.message(str(a.get("text", ""))[:300], int(a.get("seconds", 15)))
        elif cmd == "screenshot":
            jpg = screenshot_jpeg()
            if jpg:
                self._req(f"/api/shot?id={self.id}", jpg, raw=True)
        elif cmd == "close_window":
            n = close_by_name(str(a.get("match", ""))[:60])
            if n:
                self.ui.message("Administrator dasturni yopdi.", 5)
        elif cmd == "close_all":
            if close_all():
                self.ui.message("Administrator hamma oynalarni yopdi.", 5)
        elif cmd == "open_app":
            open_app(str(a.get("name", "")))
        elif cmd == "report":
            rep = collect_report()
            self._req("/api/report_post", {"id": self.id, "report": rep})
        elif cmd == "scan":
            start_scan()
        elif cmd == "kill_process":
            kill_process(str(a.get("name", "")))
        elif cmd in ("shutdown", "restart"):
            self.ui.message("Kompyuter 10 soniyadan keyin o'chadi." if cmd == "shutdown"
                            else "Kompyuter qayta yoqiladi.", 8)
            power(cmd)

    def tick_session(self):
        if not self.session_end:
            return
        left = self.session_end - time.time()
        if left <= 0:
            self.do_lock()
            return
        for w in WARN_AT:
            if left <= w and w not in self._warned:
                self._warned.add(w)
                self.ui.message(f"Vaqt tugayapti: {int(left // 60) or 1} daqiqa qoldi.", 10)

    def _wall_loop(self):
        """Admin panelida 'Ekranlar devori' ochiq bo'lsa, kichik ekran suratini yuborib turadi."""
        while True:
            time.sleep(max(.5, self.wall_s) if self.wall_s else 1.0)
            if not self.wall_s or not self.token or not self.server:
                continue
            try:
                jpg = screenshot_jpeg(self.wall_w, 45 if self.wall_w <= 500 else 55)
                if jpg:
                    self._req(f"/api/thumb?id={self.id}", jpg, raw=True)
            except Exception:
                pass

    def run(self):
        print(f"[Mijoz] {self.host}, server: {self.server or 'qidirilmoqda...'}")
        threading.Thread(target=self._wall_loop, daemon=True).start()
        last_log = 0.0
        while True:
            try:
                if not self.server and not self.find_server():
                    raise OSError("admin topilmadi (admin kompyuter yoniqmi, bitta tarmoqdami?)")
                if not self.token:
                    if not self.pair():
                        raise OSError("admin hali ulashga ruxsat bermagan (admin: «ulashga ruxsat ber»)")
                for c in self.poll():
                    self.execute(c)
            except (urllib.error.URLError, OSError, ValueError) as e:
                self.fails += 1
                if isinstance(e, urllib.error.HTTPError) and e.code == 401:
                    if not self.manual_token and self.state.get("secret"):
                        self.state.pop("secret", None)   # admin bu kompyuterni chiqarib tashlagan: qayta ulanish kerak
                        save_state(self.state_file, self.state)
                        self.token = ""
                elif self.fails >= 5 and not self.fixed:
                    self.server = ""                   # admin IP si o'zgargan bo'lishi mumkin: qaytadan qidiramiz
                    self.fails = 0
                if not self.token:
                    time.sleep(3)                        # ruxsat kutilmoqda: tez-tez so'raymiz
                if time.time() - last_log > 30:
                    print(f"[Mijoz] serverga ulanib bo'lmadi: {e}")
                    last_log = time.time()
            except Exception as e:  # bitta buyruq xatosi dasturni to'xtatmasin
                print(f"[Mijoz] xato: {type(e).__name__}: {e}")
            self.tick_session()
            time.sleep(POLL_SECONDS)


# ---------------------------------------------------------------- avto-yuklash
def _run_key_cmd(exe_path: str = "") -> str:
    if exe_path:
        return f'"{exe_path}"'
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    py = sys.executable
    if py.lower().endswith("python.exe"):
        py = py[:-10] + "pythonw.exe"
    return f'"{py}" "{os.path.abspath(__file__)}"'


def install_autostart(exe_path: str = "") -> str:
    if not IS_WIN:
        return "Avto-yuklash faqat Windows'da."
    import winreg
    path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    for hive, who in ((winreg.HKEY_LOCAL_MACHINE, "hamma foydalanuvchilar uchun"),
                      (winreg.HKEY_CURRENT_USER, "shu foydalanuvchi uchun")):
        try:  # administrator huquqi bo'lsa hamma hisoblar uchun, bo'lmasa shu hisob uchun
            with winreg.OpenKey(hive, path, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "QoraKlient", 0, winreg.REG_SZ, _run_key_cmd(exe_path))
            return f"Avto-yuklash yoqildi ({who}): kompyuter yonganda mijoz dasturi o'zi ishga tushadi."
        except OSError:
            continue
    return "Avto-yuklashni yoqib bo'lmadi."


def remove_autostart() -> str:
    if not IS_WIN:
        return "Avto-yuklash faqat Windows'da."
    import winreg
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                                winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, "QoraKlient")
        except OSError:
            pass
    return "Avto-yuklash o'chirildi."



# ---------------------------------------------------------------- AGENT (administrator huquqi bilan: sayt cheklovi)
class Agent:
    """Windows ishga tushganda SYSTEM huquqi bilan fonda ishlaydi: adminning sayt siyosatini oladi va qo'llaydi.
    Foydalanuvchi bu jarayonni to'xtata olmaydi (oddiy hisobda)."""

    def __init__(self, cfg: dict):
        import socket
        self.cfg = cfg
        self.fixed = bool(cfg.get("SERVER"))
        self.server = ""
        self.set_server(cfg.get("SERVER", ""))
        self.state = load_state(state_path(cfg))
        self.manual_token = cfg.get("TOKEN", "")
        self.host = socket.gethostname()
        self.policy = {"mode": "off"}
        self.ver = None
        self.last_apply = 0.0
        self.fails = 0

    def set_server(self, addr: str) -> None:
        self.server = ("http://" + addr) if addr and not addr.startswith("http") else addr

    def token(self) -> str:
        if self.manual_token:
            return self.manual_token
        self.state = load_state(state_path(self.cfg))      # UI mijoz juftlashganda kalit shu faylga yoziladi
        return self.state.get("secret", "")

    def _call(self, path: str, data=None):
        body = json.dumps(data).encode("utf-8") if data is not None else None
        req = urllib.request.Request(self.server + path, data=body, method="POST" if body is not None else "GET",
                                     headers={"X-Token": self.token(), "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")

    def apply(self, pol: dict) -> None:
        err = ""
        try:
            msg = club_web.apply_all(pol)
            print(f"[Agent] {pol.get('mode')} -> {msg}")
        except Exception as e:
            err = f"{type(e).__name__}: {e}"[:120]
            print(f"[Agent] xato: {err}")
        self.policy, self.ver, self.last_apply = pol, pol.get("ver"), time.time()
        try:
            self._call("/api/agent_post", {"host": self.host, "ver": self.ver or "", "admin": club_web.is_admin() or DRY,
                                           "ok": not err, "err": err})
        except Exception:
            pass

    def run(self):
        print(f"[Agent] {self.host}, administrator: {club_web.is_admin()}")
        last_fetch = 0.0
        while True:
            try:
                if not self.server:
                    addr = discover()
                    if addr:
                        self.set_server(addr)
                    else:
                        raise OSError("admin topilmadi")
                if self.token() and time.time() - last_fetch >= 9:
                    last_fetch = time.time()
                    pol = self._call("/api/policy?host=" + urllib.parse.quote(self.host)).get("web") or {"mode": "off"}
                    # siyosat o'zgargan yoki har 5 daqiqada qayta yoziladi (qo'lda buzilsa tiklash uchun)
                    if pol.get("ver") != self.ver or time.time() - self.last_apply > 300:
                        self.apply(pol)
                    self.fails = 0
            except (urllib.error.URLError, OSError, ValueError):
                self.fails += 1
                if self.fails >= 5 and not self.fixed:
                    self.server, self.fails = "", 0
            except Exception as e:
                print(f"[Agent] xato: {type(e).__name__}: {e}")
            try:
                killed = club_web.kill_unwanted(self.policy)
                if killed:
                    print(f"[Agent] yopildi: {killed}")
            except Exception:
                pass
            time.sleep(3)


# ---------------------------------------------------------------- o'rnatish / o'chirish (bir marta, administrator)
INSTALL_NAME = "QoraKlient"


def install_dir() -> str:
    return os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), INSTALL_NAME)


def _box(text: str, title: str = "Qora Klient") -> None:
    """Konsolsiz .exe da ham natija ko'rinishi uchun oynacha."""
    print(text)
    if IS_WIN and not DRY:
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, text, title, 0x40)
        except Exception:
            pass


def _relaunch_as_admin(arg: str) -> bool:
    try:
        import ctypes
        exe = sys.executable
        params = arg if getattr(sys, "frozen", False) else f'"{os.path.abspath(__file__)}" {arg}'
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
        return rc > 32
    except Exception:
        return False


def install() -> None:
    if not IS_WIN:
        print("O'rnatish faqat Windows'da.")
        return
    if not club_web.is_admin():
        if not _relaunch_as_admin("--install"):
            _box("Administrator ruxsati berilmadi. O'rnatish bekor qilindi.")
        return
    log = []
    src_exe = sys.executable if getattr(sys, "frozen", False) else ""
    if not src_exe:
        _box("O'rnatish faqat tayyor QoraKlient.exe bilan ishlaydi.")
        return
    dst = install_dir()
    os.makedirs(dst, exist_ok=True)
    dst_exe = os.path.join(dst, "QoraKlient.exe")
    # eski nusxani to'xtatamiz (o'zimizni emas)
    subprocess.run(["taskkill", "/F", "/FI", f"PID ne {os.getpid()}", "/IM", "QoraKlient.exe"], capture_output=True,
                   creationflags=0x08000000)
    time.sleep(1.2)
    import shutil
    if os.path.abspath(src_exe).lower() != os.path.abspath(dst_exe).lower():
        shutil.copy2(src_exe, dst_exe)
    kt = os.path.join(base_dir(), "klient.txt")
    if os.path.isfile(kt) and os.path.abspath(kt).lower() != os.path.abspath(os.path.join(dst, "klient.txt")).lower():
        shutil.copy2(kt, os.path.join(dst, "klient.txt"))
    log.append("Fayllar nusxalandi: " + dst)
    # 1) agent: kompyuter yonganda SYSTEM huquqi bilan
    r = subprocess.run(["schtasks", "/Create", "/F", "/TN", "QoraKlientAgent", "/TR", f'"{dst_exe}" --agent',
                        "/SC", "ONSTART", "/RU", "SYSTEM", "/RL", "HIGHEST"], capture_output=True, text=True,
                       creationflags=0x08000000)
    log.append("Agent vazifasi: " + ("yaratildi" if r.returncode == 0 else "XATO " + (r.stderr or r.stdout)[:100]))
    subprocess.run(["schtasks", "/Run", "/TN", "QoraKlientAgent"], capture_output=True, creationflags=0x08000000)
    # 2) mijoz oynasi: har foydalanuvchi kirganda
    log.append(install_autostart(dst_exe))
    subprocess.Popen([dst_exe], cwd=dst, creationflags=0x08000000 | 0x00000008, close_fds=True)
    log.append("Mijoz dasturi ishga tushirildi.")
    _box("QoraKlient o'rnatildi.\n\n" + "\n".join(log) +
         "\n\nEndi kompyuter qayta yonsa ham dastur o'zi ishlaydi. Admin kompyuteridan boshqarishingiz mumkin.")


def uninstall() -> None:
    if not IS_WIN:
        return
    if not club_web.is_admin():
        if not _relaunch_as_admin("--uninstall"):
            _box("Administrator ruxsati berilmadi.")
        return
    subprocess.run(["schtasks", "/Delete", "/F", "/TN", "QoraKlientAgent"], capture_output=True, creationflags=0x08000000)
    subprocess.run(["taskkill", "/F", "/FI", f"PID ne {os.getpid()}", "/IM", "QoraKlient.exe"], capture_output=True,
                   creationflags=0x08000000)
    club_web.clear_all()
    remove_autostart()
    _box("QoraKlient o'chirildi: vazifalar, avto-yuklash va sayt cheklovlari olib tashlandi.\n"
         "(Fayllar C:\\Program Files\\QoraKlient papkasida qoldi, xohlasangiz o'chirib tashlang.)")


def main() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    if "--install" in sys.argv:
        install()
        return
    if "--uninstall" in sys.argv:
        uninstall()
        return
    if "--agent" in sys.argv:
        Agent(load_settings()).run()
        return
    if "--install-autostart" in sys.argv:
        print(install_autostart())
        return
    if "--remove-autostart" in sys.argv:
        print(remove_autostart())
        return
    cfg = load_settings()
    Client(cfg, UI()).run()


if __name__ == "__main__":
    main()

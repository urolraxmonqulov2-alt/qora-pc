"""Kompyuterxona MIJOZ dasturi: har bir mijoz kompyuterida fonda ishlaydi va admin serveriga ulanadi.

Sozlama: shu dastur (yoki .exe) yonidagi  klient.txt  fayli:
    SERVER=192.168.1.10:8765      <- admin kompyuterining IP manzili va porti
    TOKEN=...                     <- data/club.json dagi token (admin kompyuterida)
    ID=5                          <- shu kompyuterning raqami (har birida har xil)
    START_LOCKED=1                <- (ixtiyoriy) Windows yonganda qulflangan holda boshlash

Ishga tushirish:        python club_client.py
Avto-yuklash:           python club_client.py --install-autostart      (o'chirish: --remove-autostart)

Mijoz imkoniyatlari: qulflash/ochish, vaqtli seans (tugaganda o'zi qulflaydi), xabar chiqarish,
ekran surati, oynani yopish (masalan YouTube), dasturni majburan yopish, o'chirish, qayta yoqish.
Eslatma: bu to'liq "kiosk" emas: Ctrl+Alt+Del va Task Manager'ni cheklash uchun Windows'da mijoz uchun
oddiy (admin bo'lmagan) hisob va kerak bo'lsa Task Manager'ni siyosat bilan o'chirish tavsiya etiladi."""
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
import urllib.request

IS_WIN = sys.platform == "win32"
DRY = os.environ.get("QORA_CLIENT_DRY") == "1"   # sinov rejimi: hech narsa bajarilmaydi, faqat yoziladi
POLL_SECONDS = 2.0
WARN_AT = (300, 60)                               # seans tugashidan oldin ogohlantirish (soniya)
BROWSERS = ("chrome", "msedge", "firefox", "opera", "brave", "yandex", "vivaldi")


def base_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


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


def screenshot_jpeg():
    if DRY:
        return b"\xff\xd8dry\xff\xd9"
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(all_screens=False).convert("RGB")
        if img.width > 960:
            img = img.resize((960, int(img.height * 960 / img.width)))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=55)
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
        self.server = cfg.get("SERVER", "")
        if self.server and not self.server.startswith("http"):
            self.server = "http://" + self.server
        self.token = cfg.get("TOKEN", "")
        self.id = str(cfg.get("ID", "")).strip()
        self.name = cfg.get("NAME", "")
        self.ui = ui
        self.locked = False
        self.session_end = 0.0
        self._warned = set()
        if str(cfg.get("START_LOCKED", "0")) == "1":
            self.do_lock()

    # --- tarmoq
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
        return self._req("/api/poll", {"id": self.id, "name": self.name, "status": status}).get("cmds", [])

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
        if cmd == "lock":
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

    def run(self):
        print(f"[Mijoz] {self.id}-kompyuter, server: {self.server}")
        last_log = 0.0
        while True:
            try:
                for c in self.poll():
                    self.execute(c)
            except (urllib.error.URLError, OSError, ValueError) as e:
                if time.time() - last_log > 30:
                    print(f"[Mijoz] serverga ulanib bo'lmadi: {e}")
                    last_log = time.time()
            except Exception as e:  # bitta buyruq xatosi dasturni to'xtatmasin
                print(f"[Mijoz] xato: {type(e).__name__}: {e}")
            self.tick_session()
            time.sleep(POLL_SECONDS)


# ---------------------------------------------------------------- avto-yuklash
def _run_key_cmd() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    py = sys.executable
    if py.lower().endswith("python.exe"):
        py = py[:-10] + "pythonw.exe"
    return f'"{py}" "{os.path.abspath(__file__)}"'


def install_autostart() -> str:
    if not IS_WIN:
        return "Avto-yuklash faqat Windows'da."
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                        winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "QoraKlient", 0, winreg.REG_SZ, _run_key_cmd())
    return "Avto-yuklash yoqildi: kompyuter yonganda mijoz dasturi o'zi ishga tushadi."


def remove_autostart() -> str:
    if not IS_WIN:
        return "Avto-yuklash faqat Windows'da."
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                            winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, "QoraKlient")
    except OSError:
        pass
    return "Avto-yuklash o'chirildi."


def main() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    if "--install-autostart" in sys.argv:
        print(install_autostart())
        return
    if "--remove-autostart" in sys.argv:
        print(remove_autostart())
        return
    cfg = load_settings()
    missing = [k for k in ("SERVER", "TOKEN", "ID") if not cfg.get(k)]
    if missing:
        print("klient.txt da yetishmayapti:", ", ".join(missing))
        print("Misol:\nSERVER=192.168.1.10:8765\nTOKEN=...\nID=5")
        if IS_WIN and not DRY:
            try:
                ctypes.windll.user32.MessageBoxW(0, "klient.txt da SERVER, TOKEN va ID yozilmagan.", "Qora klient", 0x10)
            except Exception:
                pass
        sys.exit(1)
    Client(cfg, UI()).run()


if __name__ == "__main__":
    main()

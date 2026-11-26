"""Qora Shahzoda oynasi (CustomTkinter): suhbat, yozish, mikrofon va ovoz tugmalari.

Mantiq (Bridge) oynadan ajratilgan: oyna faqat ko'rsatadi, hamma ish orqa oqimlarda bajariladi,
shuning uchun Ollama yoki internet sekin bo'lsa ham oyna qotib qolmaydi."""
import os
import queue
import threading

import confirm
import voice

try:
    import customtkinter as ctk
    from tkinter import messagebox
except ImportError:  # oynasiz sinash uchun
    ctk = None
    messagebox = None

EXIT_WORDS = {"chiqish", "xayr", "exit", "quit"}

BG = "#0b0b0f"
PANEL = "#15151c"
TEXT = "#e8e8ee"
MUTED = "#8b90a3"
ACCENT = "#c1121f"
ACCENT_HOVER = "#e01e2d"


class Bridge:
    """Oyna va miya orasidagi ko'prik: xabarlar navbati, yozib yuborish, mikrofon oqimi."""

    def __init__(self, brain, core):
        self.brain = brain
        self.core = core  # main moduli: reply_to, voice_loop, ui_hook
        self.events = queue.Queue()  # oynaga boradigan (tur, matn) juftliklari
        self.stop = threading.Event()
        self.state = {"listening": True}
        self.ears_ready = False
        core.ui_hook = self._hook

    def _hook(self, role: str, text: str) -> None:
        self.events.put((role, text))

    def status(self, text: str) -> None:
        self.events.put(("status", text))

    def send_text(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        if text.lower() in EXIT_WORDS:
            self.events.put(("quit", ""))
            return
        threading.Thread(target=self.core.reply_to, args=(self.brain, text), daemon=True).start()

    def set_listening(self, on: bool) -> None:
        self.state["listening"] = bool(on)
        if self.ears_ready:
            self.status("Tinglayapti" if on else "Mikrofon o'chiq")

    def start(self) -> None:
        threading.Thread(target=self._ears_worker, daemon=True).start()

    def _greet(self) -> None:
        voice.speak("Men tayyorman, xo'jayin.")

    def _ears_worker(self) -> None:
        try:
            from ears import Ears, find_wake_word
        except ImportError as e:
            print(f"[Mikrofon] kutubxona topilmadi: {e}")
            self.status("Mikrofon kutubxonasi yo'q, faqat yozib ishlaydi")
            self._greet()
            return
        try:
            self.status("Quloq yuklanmoqda...")
            ears = Ears()
        except Exception as e:
            print(f"[Mikrofon] ishga tushmadi: {e}")
            self.status("Mikrofon topilmadi, faqat yozib ishlaydi")
            self._greet()
            return

        self.ears_ready = True
        self.status("Tinglayapti" if self.state["listening"] else "Mikrofon o'chiq")
        self._greet()
        try:
            self.core.voice_loop(
                self.brain, ears, find_wake_word, self.stop, self.state,
                on_exit=lambda: self.events.put(("quit", "")),
            )
        except Exception as e:
            print(f"[Mikrofon] to'xtadi: {e}")
            self.status("Mikrofon to'xtadi")


if ctk is not None:

    class App(ctk.CTk):
        def __init__(self, bridge: Bridge):
            ctk.set_appearance_mode("dark")
            super().__init__()
            self.bridge = bridge
            self.closing = False

            self.title("Qora Shahzoda")
            self.geometry("1060x700")
            self.minsize(900, 600)
            self.configure(fg_color=BG)
            self.grid_columnconfigure(0, weight=0)
            self.grid_columnconfigure(1, weight=1)
            self.grid_rowconfigure(1, weight=1)

            # --- chap panel: tojli personaj ---
            self._frame_index = 0
            self._was_speaking = False
            self._build_avatar_panel()

            # --- tepa qator ---
            header = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0)
            header.grid(row=0, column=1, sticky="ew")
            ctk.CTkLabel(
                header, text="Suhbat", text_color=MUTED,
                font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"),
            ).pack(side="left", padx=16, pady=14)
            self.status_label = ctk.CTkLabel(header, text="Yuklanmoqda...", text_color=MUTED)
            self.status_label.pack(side="right", padx=16)

            # --- suhbat ---
            self.chat = ctk.CTkTextbox(
                self, fg_color=BG, text_color=TEXT, wrap="word", border_width=0,
                font=ctk.CTkFont(family="Segoe UI", size=15),
            )
            self.chat.grid(row=1, column=1, sticky="nsew", padx=12, pady=(10, 6))
            self.chat.tag_config("user_name", foreground=MUTED)
            self.chat.tag_config("user_text", foreground=MUTED)
            self.chat.tag_config("bot_name", foreground=ACCENT)
            self.chat.tag_config("bot_text", foreground=TEXT)
            self.chat.configure(state="disabled")

            # --- yozish qatori ---
            row = ctk.CTkFrame(self, fg_color="transparent")
            row.grid(row=2, column=1, sticky="ew", padx=12, pady=(0, 6))
            row.grid_columnconfigure(0, weight=1)
            self.entry = ctk.CTkEntry(
                row, height=40, fg_color=PANEL, border_color=PANEL, text_color=TEXT,
                placeholder_text="Buyruq yozing yoki 'Qora shahzoda' deb ayting...",
            )
            self.entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
            self.entry.bind("<Return>", lambda _e: self._send())
            ctk.CTkButton(
                row, text="Yuborish", width=110, height=40,
                fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._send,
            ).grid(row=0, column=1)

            # --- tugmalar ---
            opts = ctk.CTkFrame(self, fg_color="transparent")
            opts.grid(row=3, column=1, sticky="ew", padx=12, pady=(0, 12))
            self.mic_switch = ctk.CTkSwitch(
                opts, text="Mikrofon", progress_color=ACCENT, text_color=MUTED,
                command=lambda: self.bridge.set_listening(self.mic_switch.get() == 1),
            )
            self.mic_switch.select()
            self.mic_switch.pack(side="left", padx=(4, 24))
            self.voice_switch = ctk.CTkSwitch(
                opts, text="Ovozli javoblar", progress_color=ACCENT, text_color=MUTED,
                command=lambda: setattr(voice, "VOICE_ENABLED", self.voice_switch.get() == 1),
            )
            if voice.VOICE_ENABLED:
                self.voice_switch.select()
            self.voice_switch.pack(side="left")

            self._append("bot", "Salom, xo'jayin. Yozing yoki 'Qora shahzoda' deb chaqiring.")
            self.protocol("WM_DELETE_WINDOW", self.close)
            self.after(100, self._poll)
            self.after(110, self._animate)
            self.entry.focus()

        # ---- personaj ----
        def _load_frames(self):
            """assets/ papkasidan personaj kadrlarini yuklaydi. Rasm yo'q bo'lsa None."""
            from PIL import Image

            folder = os.path.join(__import__("paths").res_dir(), "assets")

            def load(name):
                img = Image.open(os.path.join(folder, name)).convert("RGB")
                return ctk.CTkImage(light_image=img, dark_image=img, size=img.size)

            try:
                idle = load("avatar_idle.png")
                speak = []
                for k in range(12):
                    path = os.path.join(folder, f"avatar_speak_{k}.png")
                    if not os.path.exists(path):
                        break
                    speak.append(load(f"avatar_speak_{k}.png"))
                return {"idle": idle, "speak": speak or [idle]}
            except Exception as e:
                print(f"[Oyna] personaj rasmlari topilmadi (assets papkasi): {e}")
                return None

        def _build_avatar_panel(self) -> None:
            panel = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0, width=400)
            panel.grid(row=0, column=0, rowspan=4, sticky="ns")
            panel.grid_propagate(False)
            self.frames = self._load_frames()
            self.avatar = None
            if self.frames:
                self.avatar = ctk.CTkLabel(panel, text="", image=self.frames["idle"])
                self.avatar.pack(padx=20, pady=(24, 10))
            ctk.CTkLabel(
                panel, text="QORA SHAHZODA", text_color=ACCENT,
                font=ctk.CTkFont(family="Segoe UI", size=22, weight="bold"),
            ).pack(pady=(6, 0))
            ctk.CTkLabel(panel, text="Xizmatingizga tayyorman, xo'jayin", text_color=MUTED).pack()

        def _animate(self) -> None:
            """Gapirayotganda niqobdagi ovoz chiziqlari tebranadi, jim paytda tinch kadr."""
            if self.closing:
                return
            if self.avatar is not None:
                if voice.is_speaking():
                    self._frame_index = (self._frame_index + 1) % len(self.frames["speak"])
                    self.avatar.configure(image=self.frames["speak"][self._frame_index])
                    self._was_speaking = True
                elif self._was_speaking:
                    self.avatar.configure(image=self.frames["idle"])
                    self._was_speaking = False
            self.after(110, self._animate)

        # ---- oyna ichidagi amallar ----
        def _send(self) -> None:
            text = self.entry.get()
            self.entry.delete(0, "end")
            self.bridge.send_text(text)

        def _append(self, role: str, text: str) -> None:
            name, tag = ("Siz: ", "user") if role == "user" else ("Qora Shahzoda: ", "bot")
            self.chat.configure(state="normal")
            self.chat.insert("end", name, f"{tag}_name")
            self.chat.insert("end", text.strip() + "\n\n", f"{tag}_text")
            self.chat.configure(state="disabled")
            self.chat.see("end")

        def _poll(self) -> None:
            if self.closing:
                return
            try:
                while True:
                    kind, text = self.bridge.events.get_nowait()
                    if kind in ("user", "bot"):
                        self._append(kind, text)
                    elif kind == "status":
                        self.status_label.configure(text=text)
                    elif kind == "quit":
                        self.close()
                        return
            except queue.Empty:
                pass
            self.after(100, self._poll)

        def confirm(self, question: str) -> bool:
            """Xavfli buyruq (o'chirish va h.k.) uchun dialog. Orqa oqimdan chaqiriladi."""
            box = {}
            done = threading.Event()

            def show():
                try:
                    box["answer"] = messagebox.askyesno("Tasdiqlash", question, parent=self)
                finally:
                    done.set()

            self.after(0, show)
            done.wait(120)
            return bool(box.get("answer", False))  # javob bo'lmasa: bajarilmaydi

        def close(self) -> None:
            if self.closing:
                return
            self.closing = True
            self.bridge.stop.set()
            self.destroy()


def run(brain, core) -> None:
    if ctk is None:
        raise ImportError("customtkinter o'rnatilmagan")
    if core.single_instance() is None:
        print("Qora shahzoda allaqachon ishlayapti, ikkinchi nusxa yopildi.")
        return
    bridge = Bridge(brain, core)
    app = App(bridge)
    confirm.set_handler(app.confirm)
    bridge.start()
    app.mainloop()
    os._exit(0)  # mikrofonda kutib turgan oqimlarni ham to'xtatadi

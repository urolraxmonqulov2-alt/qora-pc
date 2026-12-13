"""Qora Shahzoda: yozib, mikrofon bilan yoki fonda (tray) ishlaydi.

  python main.py                      - rejim so'raydi
  python main.py --background         - oynasiz fonda, soat yonida belgi bilan
  python main.py --install-autostart  - Windows yonganda o'zi ishga tushsin
  python main.py --remove-autostart   - avtoyonishni o'chirish
"""
import argparse
import ctypes
import os
import socket
import sys
import threading
import time

import paths

BASE_DIR = paths.app_dir()
os.chdir(BASE_DIR)
if sys.stdout is None or sys.stderr is None:  # .exe oynasiz rejimida print() qulamasin
    _log = open(os.path.join(BASE_DIR, "qora_shahzoda.log"), "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = _log
    if sys.stderr is None:
        sys.stderr = _log  # avtoyonishda joriy papka boshqa bo'ladi

import config  # noqa: E402
import confirm  # noqa: E402
import router
import tools_docs  # noqa: E402
import tools_pc  # noqa: E402
import voice  # noqa: E402
from brain import Brain  # noqa: E402

EXIT_WORDS = {"chiqish", "xayr", "exit", "quit"}
YES_WORDS = {"ha", "xa", "xop", "mayli", "tasdiqlayman", "yes"}
NO_WORDS = {"yo'q", "yoq", "bekor", "no", "emas", "to'xta", "toxta"}
LOG_FILE = os.path.join(BASE_DIR, "qora_shahzoda.log")


# ---------- umumiy yordamchilar ----------
ui_hook = None  # oyna (gui.py) shuni o'rnatadi: ui_hook("user" | "bot", matn)
_reply_lock = threading.Lock()  # yozib va ovozli buyruqlar bir vaqtda gaplashib ketmasin


def reply_to(brain: Brain, text: str) -> None:
    with _reply_lock:
        if ui_hook:
            ui_hook("user", text)
        try:
            reply = brain.ask(text)
        except Exception as e:
            print(f"[Xatolik] Ollama ishlayaptimi? {e}\n")
            if ui_hook:
                ui_hook("bot", "Xatolik yuz berdi, konsolga qarang.")
            return
        print(f"{config.ASSISTANT_NAME}: {reply}\n")
        if ui_hook:
            ui_hook("bot", reply)
        voice.speak(reply)


def make_voice_confirm(ears):
    """Xavfli buyruqlar uchun ovozli tasdiq: savol beradi, 'ha' yoki 'yo'q' ni eshitadi."""

    def handler(question: str) -> bool:
        voice.speak(f"{question} Ha yoki yo'q deng.")
        heard = ears.listen(wait_seconds=8)
        print(f"[Tasdiq] eshitildi: {heard!r}")
        words = set(heard.split())
        if words & NO_WORDS:
            return False
        return bool(words & YES_WORDS)  # sukut yoki tushunarsiz bo'lsa: bajarilmaydi

    return handler


def wait_for_network(timeout: int = 60) -> bool:
    """Windows yongan paytda internet birdaniga bo'lmaydi, ovoz xizmati uchun biroz kutamiz."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            socket.create_connection(("1.1.1.1", 53), 3).close()
            return True
        except OSError:
            time.sleep(2)
    return False


def single_instance():
    """Ikkinchi nusxa ishga tushmasligi uchun (ikkalasi mikrofonni talashmasin)."""
    try:
        handle = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\QoraShahzodaMutex")
        if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return handle
    except Exception:
        return True  # Windows emas yoki tekshirib bo'lmadi: to'xtatmaymiz


def redirect_output_to_log() -> None:
    """Faqat pythonw'da (konsol yo'q) yozuvni faylga yo'naltiradi. Konsolda ishlasa, hammasi ko'rinib turadi."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    sys.stdout = log
    sys.stderr = log
    print(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} ishga tushdi =====")


def log_crash() -> None:
    """Kutilmagan xatoni konsolga ham, log faylga ham yozadi."""
    import traceback

    text = traceback.format_exc()
    print(text)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} XATO =====\n{text}")
    except OSError:
        pass


# ---------- ovozli suhbat tsikli ----------
FOLLOWUP_SECONDS = 25  # buyruqdan keyin shuncha vaqt "Qora shahzoda" demasdan buyruq berish mumkin


def voice_loop(brain, ears, find_wake_word, stop, state, on_exit=None) -> None:
    awake_until = 0.0
    while not stop.is_set():
        try:
            if not state.get("listening", True):
                time.sleep(0.5)
                continue
            if tools_pc.dictation_active():  # diktant: aytganingiz ochiq oynaga yoziladi, uyg'otish so'zi kerak emas
                said = ears.listen(raw=True)
                if not said or not state.get("listening", True):
                    continue
                if tools_pc.is_dictation_stop(said):
                    voice.speak(tools_pc.dictation("stop"))
                    continue
                print(f"[Diktant] {said}")
                tools_pc.type_text(tools_pc.prepare_dictation(said) + " ")
                continue
            heard = ears.listen()
            if not heard or not state.get("listening", True):
                continue
            print(f"[Eshitildi] {heard}")
            woke, command = find_wake_word(heard)
            if not woke:
                # Suhbat oynasi: oxirgi buyruqdan keyin FOLLOWUP_SECONDS davomida uyg'otish so'zi shart emas,
                # lekin faqat tanilgan buyruqlar bajariladi (tasodifiy gap-so'zlar e'tiborsiz qoladi)
                if time.time() < awake_until and router.route(heard):
                    print("[Suhbat oynasi] uyg'otish so'zisiz qabul qilindi")
                    command = heard
                else:
                    continue

            if not command:
                voice.speak("Eshitaman, xo'jayin.")
                command = ears.listen(wait_seconds=8)
                if not command:
                    voice.speak("Hech narsa eshitmadim.")
                    continue
                print(f"[Buyruq] {command}")

            if len(command.replace(" ", "")) < 3:  # "n" kabi shovqin, buyruq emas
                print(f"[E'tiborsiz] juda qisqa: {command!r}")
                voice.speak("Tushunmadim, xo'jayin.")
                continue

            if set(command.split()) & EXIT_WORDS:
                print("Xayr, xo'jayin.")
                voice.speak("Xayr, xo'jayin.")
                if on_exit:
                    on_exit()
                return
            reply_to(brain, command)
            awake_until = time.time() + FOLLOWUP_SECONDS
        except KeyboardInterrupt:
            raise
        except Exception as e:  # fonda bitta xato butun dasturni o'chirmasin
            print(f"[Xatolik] {e}")
            time.sleep(1)


# ---------- rejimlar ----------
def text_mode(brain: Brain) -> None:
    print("Yozish rejimi. Chiqish uchun 'chiqish' deb yozing.\n")
    voice.speak("Men tayyorman, xo'jayin.")
    while True:
        try:
            text = input("Siz: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text.lower() in EXIT_WORDS:
            print("Xayr, xo'jayin.")
            voice.speak("Xayr, xo'jayin.")
            break
        reply_to(brain, text)


def voice_mode(brain: Brain) -> None:
    try:
        from ears import Ears, find_wake_word
    except ImportError as e:
        print(f"[Xatolik] Mikrofon kutubxonasi topilmadi: {e}")
        print("O'rnating: pip install faster-whisper sounddevice")
        return

    ears = Ears()
    confirm.set_handler(make_voice_confirm(ears))
    print("\nOvozli rejim. 'Qora shahzoda' deb chaqiring. To'xtatish: Ctrl+C\n")
    voice.speak("Men tayyorman, xo'jayin. Meni Qora shahzoda deb chaqiring.")
    try:
        voice_loop(brain, ears, find_wake_word, threading.Event(), {"listening": True})
    except KeyboardInterrupt:
        print("\nTo'xtatildi.")


def background_mode(brain: Brain) -> None:
    """Oynasiz: soat yonida belgi turadi, mikrofon doim tinglaydi."""
    redirect_output_to_log()
    if single_instance() is None:
        print("Qora shahzoda allaqachon ishlayapti, ikkinchi nusxa yopildi.")
        return

    try:
        import tray

        stop = threading.Event()
        state = {"listening": True}
        icon = tray.create_icon(state, on_quit=stop.set)
    except ImportError as e:
        log_crash()
        print(f"[Xatolik] Kutubxona topilmadi: {e}")
        print("Terminalda shuni yozing: pip install pystray Pillow")
        return
    except Exception:
        log_crash()
        return

    def worker():
        try:
            tray.set_status(icon, "internet kutilmoqda...")
            wait_for_network(60)
            tray.set_status(icon, "quloq yuklanmoqda...")
            from ears import Ears, find_wake_word

            ears = Ears()
            confirm.set_handler(make_voice_confirm(ears))
            tray.set_status(icon, "tinglayapti")
            voice.speak("Men tayyorman, xo'jayin.")
            voice_loop(brain, ears, find_wake_word, stop, state, on_exit=icon.stop)
        except Exception as e:
            log_crash()
            tray.set_status(icon, f"xato: {e}")

    threading.Thread(target=worker, daemon=True).start()
    try:
        icon.run()  # asosiy oqimni band qiladi, "Chiqish" bosilguncha
    except Exception:
        log_crash()
    os._exit(0)  # mikrofonda kutib turgan oqimlarni ham to'xtatadi


def gui_mode(brain: Brain) -> None:
    try:
        import webui

        webui.run(brain, sys.modules[__name__])
    except ImportError as e:
        print(f"[Xatolik] Oyna kutubxonasi topilmadi: {e}")
        print("Terminalda shuni yozing: pip install customtkinter")


def main() -> None:
    parser = argparse.ArgumentParser(description="Qora Shahzoda")
    parser.add_argument("--gui", action="store_true", help="Jarvis uslubidagi oyna bilan")
    parser.add_argument("--background", action="store_true", help="oynasiz fonda, tray bilan")
    parser.add_argument("--install-autostart", action="store_true")
    parser.add_argument("--remove-autostart", action="store_true")
    args = parser.parse_args()

    if args.install_autostart or args.remove_autostart:
        import autostart

        print(autostart.enable() if args.install_autostart else autostart.disable())
        return

    brain = Brain()

    def _announce(text: str) -> None:  # eslatma vaqti kelganda aytadi
        with _reply_lock:
            print(f"{config.ASSISTANT_NAME}: {text}\n")
            if ui_hook:
                ui_hook("bot", text)
            voice.speak(text)

    tools_docs.start_reminders(_announce)
    try:
        import tools_story
        tools_story.set_announce(_announce)
    except Exception:
        pass
    try:
        import tools_montaj
        tools_montaj.set_announce(_announce)
    except Exception as _e:
        print('[montaj]', _e)
    try:
        import tg_auto
        tg_auto.start(_announce)  # Telegram'ga kelgan xabarlarni kuzatish
        import tg_remote
        tg_remote.start(_announce)  # telefondan boshqarish (sukut bo'yicha o'chiq)
    except Exception as e:
        print(f"[Telegram] kuzatuv ishlamadi: {e}")
    try:
        import club
        if club.enabled():
            _announce(club.start())
    except Exception as e:
        print(f"[Kompyuterxona] ishga tushmadi: {e}")
    if args.gui:
        gui_mode(brain)
        return
    if args.background:
        background_mode(brain)
        return

    if paths.FROZEN:  # .exe da konsol yo'q: menyusiz, to'g'ridan-to'g'ri oyna
        gui_mode(brain)
        return

    print(f"{config.ASSISTANT_NAME} ishga tushdi.")
    choice = input("Rejim: 1 - yozib, 2 - mikrofon bilan, 3 - fonda (tray), 4 - oyna [1/2/3/4]: ").strip()
    if choice == "4":
        gui_mode(brain)
    elif choice == "3":
        background_mode(brain)
    elif choice == "2":
        voice_mode(brain)
    else:
        text_mode(brain)


if __name__ == "__main__":
    main()

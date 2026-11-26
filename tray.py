"""Soat yonidagi (tray) belgi va menyu: tinglashni to'xtatish, ovoz, avtoyonish, chiqish."""
import autostart
import voice


def _make_image():
    from PIL import Image, ImageDraw

    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=(18, 18, 22, 255), outline=(170, 20, 35, 255), width=3)
    # toj
    d.polygon([(14, 42), (14, 22), (24, 33), (32, 17), (40, 33), (50, 22), (50, 42)], fill=(205, 30, 48, 255))
    d.rectangle((14, 44, 50, 48), fill=(205, 30, 48, 255))
    return img


def set_status(icon, text: str) -> None:
    try:
        icon.title = f"Qora Shahzoda: {text}"[:127]  # Windows tooltip chegarasi
    except Exception:
        pass


def create_icon(state: dict, on_quit):
    """state['listening'] - tinglash yoqilganmi. on_quit() - chiqishdan oldin chaqiriladi."""
    import pystray

    def toggle_listen(icon, item):
        state["listening"] = not state.get("listening", True)
        set_status(icon, "tinglayapti" if state["listening"] else "pauza")

    def toggle_voice(icon, item):
        voice.VOICE_ENABLED = not voice.VOICE_ENABLED

    def toggle_autostart(icon, item):
        try:
            if autostart.is_enabled():
                autostart.disable()
            else:
                autostart.enable()
        except Exception as e:
            print(f"[Avtoyonish xatosi] {e}")
        icon.update_menu()

    def quit_(icon, item):
        try:
            on_quit()
        finally:
            icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("Tinglash", toggle_listen, checked=lambda item: state.get("listening", True)),
        pystray.MenuItem("Ovozli javoblar", toggle_voice, checked=lambda item: voice.VOICE_ENABLED),
        pystray.MenuItem(
            "Kompyuter yonganda ishga tushish", toggle_autostart,
            checked=lambda item: autostart.is_enabled(),
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Chiqish", quit_),
    )
    return pystray.Icon("QoraShahzoda", _make_image(), "Qora Shahzoda: yuklanmoqda...", menu)

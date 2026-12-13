"""Mijoz paketi: boshqa kompyuterlarga bir bosishda o'rnatish uchun tayyor papka yasaydi.
Paket ichida: QoraKlient.exe, klient.txt (faqat MIJOZ tokeni), ORNATISH.bat, OCHIRISH.bat.
Admin tokeni va .env HECH QACHON mijoz paketiga tushmaydi."""
import os
import shutil
import zipfile

import club_server
import paths

ORNATISH = """@echo off
chcp 65001 >nul
title Qora Klient - o'rnatish
cd /d "%~dp0"
echo.
echo  Qora Klient o'rnatilmoqda... Administrator ruxsati so'ralsa "Ha" ni bosing.
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -LiteralPath '%~dp0' -Recurse -File | Unblock-File" >nul 2>&1
start "" "%~dp0QoraKlient.exe" --install
exit /b 0
"""

OCHIRISH = """@echo off
chcp 65001 >nul
title Qora Klient - o'chirish
cd /d "%~dp0"
start "" "%~dp0QoraKlient.exe" --uninstall
exit /b 0
"""

OQING = """QORA KLIENT - kompyuterga o'rnatish
===================================
1) Shu papkani fleshkaga (yoki tarmoq orqali) kompyuterga nusxalang.
2) ORNATISH.bat ustiga ikki marta bosing. Administrator oynasi chiqsa "Ha".
3) "QoraKlient o'rnatildi" degan oyna chiqadi. Tamom: kompyuter qayta yonsa ham o'zi ishlaydi.

Dasturni olib tashlash: OCHIRISH.bat.
Windows "noma'lum dastur" desa: "Qo'shimcha ma'lumot" -> "Baribir ishga tushirish".
"""


def _find_exe():
    app = paths.app_dir()
    home = os.path.expanduser("~")
    for d in (app, os.path.join(app, "dist"), os.path.join(app, "klient"), os.path.dirname(app),
              os.path.join(home, "Downloads"), os.path.join(home, "Desktop")):
        p = os.path.join(d, "QoraKlient.exe")
        if os.path.isfile(p):
            return p
    return ""


def out_dir() -> str:
    d = os.path.join(paths.app_dir(), "data", "paket")
    os.makedirs(d, exist_ok=True)
    return d


def make_package() -> str:
    """Paket papkasi va zip yasaydi. Matn qaytaradi (qayerda ekani yoki nima yetishmasligi)."""
    exe = _find_exe()
    if not exe:
        return ("QoraKlient.exe topilmadi. Uni Qora Shahzoda exe si turgan papkaga (yoki Yuklamalar papkasiga) qo'ying: "
                "GitHub Actions natijasida 'QoraKlient.exe' ham chiqadi.")
    token = club_server.load_config()["client_token"]
    root = os.path.join(out_dir(), "QoraKlient_paket")
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root)
    shutil.copy2(exe, os.path.join(root, "QoraKlient.exe"))
    # SERVER yozilmaydi: admin kompyuteri manzili o'zgarsa ham mijoz uni o'zi topadi
    with open(os.path.join(root, "klient.txt"), "w", encoding="utf-8") as f:
        f.write("# Qora Klient sozlamasi (mijoz tokeni; admin tokeni emas)\nTOKEN=" + token + "\n")
    with open(os.path.join(root, "ORNATISH.bat"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(ORNATISH)
    with open(os.path.join(root, "OCHIRISH.bat"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(OCHIRISH)
    with open(os.path.join(root, "OQING.txt"), "w", encoding="utf-8") as f:
        f.write(OQING)
    zpath = os.path.join(out_dir(), "QoraKlient_paket.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for name in os.listdir(root):
            z.write(os.path.join(root, name), os.path.join("QoraKlient_paket", name))
    try:
        os.startfile(root)  # type: ignore[attr-defined]
    except Exception:
        pass
    return f"Mijoz paketi tayyor: {root} (zip: {zpath}). Fleshkaga ko'chirib, har bir kompyuterda ORNATISH.bat ni bosing."


def export_settings() -> str:
    """Boshqa admin kompyuteriga ko'chirish uchun: .env + data\\club.json. MAXFIY: Telegram sessiyasi qo'shilmaydi."""
    app = paths.app_dir()
    items = [(os.path.join(app, ".env"), ".env"), (club_server.CONFIG_FILE, "data/club.json")]
    zpath = os.path.join(out_dir(), "Qora_sozlamalar_MAXFIY.zip")
    n = 0
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for src, arc in items:
            if os.path.isfile(src):
                z.write(src, arc)
                n += 1
        z.writestr("OQING.txt", "MAXFIY! Ichida kalitlar va admin tokeni bor. Hech kimga bermang, GitHub'ga yuklamang.\n"
                                "Yangi admin kompyuterida: .env ni exe yoniga, club.json ni data papkasiga qo'ying.\n")
    return f"Sozlamalar zip (MAXFIY) tayyor: {zpath} ({n} fayl). Faqat o'zingizning kompyuteringizga ko'chiring." if n else \
        "Saqlanadigan sozlama topilmadi."

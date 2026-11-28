"""Telegram'ga BIR MARTA kirish (Qora Shahzoda uchun).

Tayyorlash:
  1) https://my.telegram.org ga kiring, telefon raqamingiz bilan tasdiqlang.
  2) "API development tools" -> ilova nomi: QoraShahzoda -> api_id va api_hash chiqadi.
  3) JarvisAI papkasidagi .env fayliga ikki qator qo'shing:
         TG_API_ID=1234567
         TG_API_HASH=abcdef0123456789abcdef0123456789
  4) PyCharm terminalida:  python tg_login.py
     Telefon raqam (+998...), Telegram'dan kelgan kod va (agar bor bo'lsa) 2 bosqichli parolni kiriting.
  5) Shu papkada qora_tg.session fayli paydo bo'ladi. .exe ishlatsangiz, uni .exe yoniga ko'chiring.

DIQQAT: qora_tg.session hisobingizga to'liq kirish beradi. Hech kimga bermang, GitHub'ga yuklamang."""
import sys

import tools_tg


def main() -> None:
    try:
        from telethon.sync import TelegramClient
    except ImportError:
        print("Avval o'rnating: pip install telethon")
        sys.exit(1)
    api_id, api_hash = tools_tg._env("TG_API_ID"), tools_tg._env("TG_API_HASH")
    if not api_id or not api_hash or not api_id.isdigit():
        print(tools_tg.SETUP_HELP)
        sys.exit(1)
    with TelegramClient(tools_tg.SESSION, int(api_id), api_hash) as client:
        me = client.get_me()
        print(f"Tayyor! Kirildi: {me.first_name}. Fayl: {tools_tg.SESSION}.session")


if __name__ == "__main__":
    main()

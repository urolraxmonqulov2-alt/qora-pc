
"""Ilovalarni ochish va qidirish."""
import subprocess
import webbrowser
from urllib.parse import quote_plus

# Nom -> ochiladigan manzil yoki dastur. O'zingiznikini qo'shing.
APPS = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "telegram": "tg://",  # Telegram Desktop o'rnatilgan bo'lsa ochiladi
    "daftar": "notepad.exe",
    "notepad": "notepad.exe",
    "kalkulyator": "calc.exe",
    "calculator": "calc.exe",
    "chrome": "chrome",
    "brauzer": "https://www.google.com",
}


def open_app(name: str) -> str:
    key = name.strip().lower()
    target = APPS.get(key)
    if target is None:
        known = ", ".join(sorted(APPS))
        return f"'{name}' ilovasini bilmayman. Bilganlarim: {known}."
    if target.startswith(("http://", "https://")):
        webbrowser.open(target)
    else:
        subprocess.Popen(["cmd", "/c", "start", "", target], shell=False)
    return f"{name} ochildi."


def search_youtube(query: str) -> str:
    url = "https://www.youtube.com/results?search_query=" + quote_plus(query)
    webbrowser.open(url)
    return f"YouTube'da '{query}' qidirildi."


def search_google(query: str) -> str:
    url = "https://www.google.com/search?q=" + quote_plus(query)
    webbrowser.open(url)
    return f"Google'da '{query}' qidirildi."
"""Kompyuterxona: saytlarni cheklash (mijoz kompyuterida administrator huquqi bilan ishlaydi).

Qatlamlar:
 1) Brauzer qoidalari (registr): Edge, Chrome, Brave, Yandex - URLBlocklist / URLAllowlist.
 2) hosts fayli: taqiqlangan domenlar 0.0.0.0 ga yo'naltiriladi.
 3) Begona brauzerlar va VPN dasturlari ochilsa yopiladi.
Sinov rejimi (QORA_CLIENT_DRY=1) yoki Windows bo'lmasa: faqat nima qilinishini chop etadi."""
import os
import re
import subprocess
import sys

IS_WIN = sys.platform == "win32"
DRY = os.environ.get("QORA_CLIENT_DRY") == "1"

MARK_BEGIN = "# QORA-BEGIN (qo'lda o'zgartirmang)"
MARK_END = "# QORA-END"

# brauzer qoidalari joylashgan registr yo'llari (HKLM)
BROWSER_POLICY_KEYS = {
    "Edge": r"SOFTWARE\Policies\Microsoft\Edge",
    "Chrome": r"SOFTWARE\Policies\Google\Chrome",
    "Brave": r"SOFTWARE\Policies\BraveSoftware\Brave",
    "Yandex": r"SOFTWARE\Policies\YandexBrowser",
}
# DoH hosts faylini aylanib o'tmasligi uchun o'chiriladi (Edge/Chrome/Brave)
DOH_BROWSERS = ("Edge", "Chrome", "Brave")

OTHER_BROWSERS = ["firefox", "opera", "opera_gx", "operagx", "vivaldi", "tor", "waterfox", "palemoon", "librewolf",
                  "maxthon", "ucbrowser", "torbrowser", "seamonkey", "slimjet", "comodo_dragon"]
VPN_APPS = ["openvpn", "openvpn-gui", "protonvpn", "nordvpn", "windscribe", "psiphon3", "hotspotshield", "tunnelbear",
            "expressvpn", "cyberghost", "hola", "ultrasurf", "surfshark", "freegate", "lantern", "hidemyass"]

BRANDS = {
    "instagram": ["instagram.com", "cdninstagram.com"], "insta": ["instagram.com"],
    "facebook": ["facebook.com", "fb.com", "fbcdn.net"], "fb": ["facebook.com", "fb.com"],
    "tiktok": ["tiktok.com", "tiktokv.com", "tiktokcdn.com"],
    "telegram": ["telegram.org", "web.telegram.org", "t.me", "telegram.me"],
    "youtube": ["youtube.com", "youtu.be", "ytimg.com", "googlevideo.com"],
    "twitter": ["twitter.com", "x.com", "t.co"], "x": ["x.com", "twitter.com"],
    "vk": ["vk.com", "vk.ru", "vkontakte.ru"], "vkontakte": ["vk.com", "vk.ru"],
    "ok": ["ok.ru"], "odnoklassniki": ["ok.ru"],
    "snapchat": ["snapchat.com"], "twitch": ["twitch.tv"], "netflix": ["netflix.com"],
    "whatsapp": ["whatsapp.com", "web.whatsapp.com"], "discord": ["discord.com", "discordapp.com", "discord.gg"],
    "pinterest": ["pinterest.com"], "reddit": ["reddit.com"], "linkedin": ["linkedin.com"],
    "viber": ["viber.com"], "likee": ["likee.video"],
}
PRESETS = {
    "ijtimoiy": ["instagram", "facebook", "tiktok", "telegram", "twitter", "vk", "ok", "snapchat", "whatsapp", "discord", "pinterest", "reddit"],
    "video": ["youtube", "twitch", "netflix", "tiktok"],
    "vpn": ["nordvpn.com", "protonvpn.com", "windscribe.com", "psiphon3.com", "hotspotshield.com", "tunnelbear.com",
            "expressvpn.com", "surfshark.com", "cyberghost.com", "hide.me", "vpnbook.com"],
}

_DOMAIN = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")


def normalize_domain(x: str) -> str:
    x = (x or "").strip().lower()
    x = re.sub(r"^[a-z]+://", "", x)
    x = x.split("/")[0].split("?")[0].split(":")[0].strip(".")
    if x.startswith("www."):
        x = x[4:]
    return x if _DOMAIN.match(x) else ""


def expand(names) -> list:
    """['instagram','youtube.com', 'ijtimoiy'] -> domenlar ro'yxati (takrorsiz, tartibli)."""
    out = []
    for n in names or []:
        n = str(n).strip().lower()
        if not n:
            continue
        if n in PRESETS:
            items = expand(PRESETS[n])
        elif n in BRANDS:
            items = BRANDS[n]
        else:
            d = normalize_domain(n)
            items = [d] if d else []
        for d in items:
            if d not in out:
                out.append(d)
    return out


def is_admin() -> bool:
    if not IS_WIN:
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def hosts_path() -> str:
    root = os.environ.get("SystemRoot", r"C:\Windows")
    return os.path.join(root, "System32", "drivers", "etc", "hosts")


def build_hosts(text: str, domains) -> str:
    """hosts matnidagi QORA bo'limini almashtiradi. domains bo'sh bo'lsa, bo'lim olib tashlanadi."""
    lines = text.splitlines()
    out, skip = [], False
    for ln in lines:
        if ln.strip() == MARK_BEGIN.strip():
            skip = True
            continue
        if ln.strip() == MARK_END.strip():
            skip = False
            continue
        if not skip:
            out.append(ln)
    while out and not out[-1].strip():
        out.pop()
    if domains:
        out.append("")
        out.append(MARK_BEGIN)
        for d in domains:
            out.append(f"0.0.0.0 {d}")
            out.append(f"0.0.0.0 www.{d}")
        out.append(MARK_END)
    return "\n".join(out) + "\n"


def apply_hosts(domains) -> str:
    domains = list(domains or [])
    if DRY or not IS_WIN:
        return f"[DRY] hosts: {len(domains)} ta domen"
    path = hosts_path()
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            old = f.read()
        new = build_hosts(old, domains)
        if new.strip() != old.strip():
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(new)
            subprocess.run(["ipconfig", "/flushdns"], capture_output=True, creationflags=0x08000000)
        return f"hosts: {len(domains)} ta domen"
    except OSError as e:
        return f"hosts xato: {e}"


def _set_list(winreg, base, name, values):
    """base\\name kalitini qayta yozadi: '1','2',... qiymatlar. values bo'sh bo'lsa kalit o'chiriladi."""
    full = base + "\\" + name
    try:
        winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE, full)
    except OSError:
        pass
    if not values:
        return
    key = winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, full, 0, winreg.KEY_SET_VALUE)
    try:
        for i, v in enumerate(values, 1):
            winreg.SetValueEx(key, str(i), 0, winreg.REG_SZ, v)
    finally:
        winreg.CloseKey(key)


def _set_str(winreg, base, name, value):
    key = winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, base, 0, winreg.KEY_SET_VALUE)
    try:
        if value is None:
            try:
                winreg.DeleteValue(key, name)
            except OSError:
                pass
        else:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    finally:
        winreg.CloseKey(key)


def browser_lists(policy):
    """policy -> (blocklist, allowlist) brauzer qoidalari uchun."""
    mode = policy.get("mode", "off")
    block = expand(policy.get("block"))
    allow = expand(policy.get("allow"))
    if mode == "allow":
        return ["*"], allow + ["about:blank", "edge://*", "chrome://*", "browser://*"]
    if mode == "block":
        return block, []
    return [], []


def apply_browsers(policy, winreg=None) -> str:
    bl, al = browser_lists(policy)
    on = policy.get("mode", "off") != "off"
    if DRY or not IS_WIN:
        return f"[DRY] brauzer qoidalari: bloklangan {len(bl)}, ruxsat {len(al)}"
    if winreg is None:
        import winreg  # noqa
    done = []
    for name, base in BROWSER_POLICY_KEYS.items():
        try:
            _set_list(winreg, base, "URLBlocklist", bl)
            _set_list(winreg, base, "URLAllowlist", al)
            if name in DOH_BROWSERS:
                _set_str(winreg, base, "DnsOverHttpsMode", "off" if on else None)
            if name in ("Edge", "Chrome", "Brave"):
                _set_list(winreg, base, "ExtensionInstallBlocklist", ["*"] if (on and policy.get("no_extensions", True)) else [])
            done.append(name)
        except OSError:
            continue
    return "brauzer qoidalari: " + ", ".join(done)


def running_processes() -> set:
    if DRY or not IS_WIN:
        return set()
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                             creationflags=0x08000000).stdout
    except Exception:
        return set()
    names = set()
    for ln in out.splitlines():
        m = re.match(r'"([^"]+)"', ln)
        if m:
            names.add(m.group(1).lower())
    return names


def kill_unwanted(policy) -> list:
    """Begona brauzer va VPN dasturlari ishlayotgan bo'lsa yopadi. Yopilganlar ro'yxatini qaytaradi."""
    if policy.get("mode", "off") == "off":
        return []
    targets = []
    if policy.get("kill_browsers", True):
        targets += OTHER_BROWSERS
    if policy.get("kill_vpn", True):
        targets += VPN_APPS
    if not targets:
        return []
    if DRY or not IS_WIN:
        return []
    run = running_processes()
    killed = []
    for n in targets:
        exe = n.lower() + ".exe"
        if exe in run:
            subprocess.run(["taskkill", "/F", "/IM", exe, "/T"], capture_output=True, creationflags=0x08000000)
            killed.append(n)
    return killed


def apply_all(policy) -> str:
    """Siyosatni to'liq qo'llaydi (yoki o'chiq bo'lsa hammasini tozalaydi)."""
    parts = []
    mode = policy.get("mode", "off")
    domains = expand(policy.get("block")) if mode == "block" else []
    parts.append(apply_hosts(domains))
    parts.append(apply_browsers(policy))
    return "; ".join(parts)


def clear_all() -> str:
    return apply_all({"mode": "off"})

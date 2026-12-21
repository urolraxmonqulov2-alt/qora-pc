"""Gologramma fayllarini Qora Shahzoda loyihasiga O'ZI to'g'ri joyga o'rnatadi va tekshiradi.

Ishlatish:
  ORNATISH_GOLOGRAMMA.bat ni ikki marta bosing  (yoki:  python ornatish_gologramma.py  ["loyiha papkasi yo'li"])
Eski fayllar _zaxira_gologramma papkasiga nusxalanadi, hech narsa yo'qolmaydi.
"""
import os
import shutil
import sys
import time

SRC = os.path.dirname(os.path.abspath(__file__))
MARK = ("main.py", "router.py", "brain.py", "tools_pc.py")          # haqiqiy loyiha belgisi
FILES = ["tools_holo.py", "router.py", "brain.py", "nlu.py", "webui.py", "OQING_GOLOGRAMMA_QOL.txt", "GOLOGRAMMA.bat",
         "tools_img3d.py", "img3d_worker.py", "3D_ORNATISH.bat"]


def is_project(d):
    return all(os.path.isfile(os.path.join(d, m)) for m in MARK)


def candidates():
    found, seen = [], set()
    home = os.path.expanduser("~")
    roots = [os.path.dirname(SRC), os.getcwd(), os.path.join(home, "PycharmProjects"), os.path.join(home, "Desktop"),
             os.path.join(home, "Documents"), os.path.join(home, "Downloads"), home, "C:\\", "D:\\"]
    for r in roots:
        if not os.path.isdir(r):
            continue
        for d in [r] + [os.path.join(r, n) for n in _ls(r)]:
            ad = os.path.abspath(d)
            if ad in seen or ad == SRC or not os.path.isdir(ad):
                continue
            seen.add(ad)
            if is_project(ad):
                found.append(ad)
        # bir pog'ona chuqurroq (masalan PycharmProjects\JarvisAI)
    found.sort(key=lambda d: os.path.getmtime(os.path.join(d, "main.py")), reverse=True)
    return found


def _ls(d):
    try:
        return [n for n in os.listdir(d) if not n.startswith(".") and n.lower() not in ("windows", "program files", "program files (x86)", "$recycle.bin")]
    except OSError:
        return []


def stray_copies():
    """Oldin noto'g'ri joyga (ichma-ich) nusxalangan gologramma fayllari."""
    out = []
    for c in candidates():
        n = os.path.join(c, "JarvisAI")
        if os.path.isfile(os.path.join(n, "tools_holo.py")):
            out.append(n)
    return out


def main():
    print("=== Qora Shahzoda: gologramma o'rnatish ===\n")
    if not os.path.isfile(os.path.join(SRC, "tools_holo.py")):
        print("XATO: bu fayl zip ichidagi papka ichida turishi kerak (tools_holo.py yonida).")
        return 1
    target = sys.argv[1].strip('"') if len(sys.argv) > 1 else None
    if target:
        target = os.path.abspath(target)
        if not is_project(target):
            print(f"XATO: '{target}' Qora Shahzoda loyihasiga o'xshamaydi (main.py, router.py, brain.py, tools_pc.py topilmadi).")
            return 1
    else:
        cands = candidates()
        if not cands:
            print("Loyiha papkasini avtomatik topa olmadim.")
            print("Loyiha papkasini (main.py turgan joyni) shu oynaga sudrab tashlang va Enter bosing:")
            target = os.path.abspath(input("> ").strip().strip('"'))
            if not is_project(target):
                print("XATO: bu papkada main.py, router.py, brain.py topilmadi.")
                return 1
        elif len(cands) == 1:
            target = cands[0]
        else:
            print("Bir nechta loyiha topildi:")
            for i, c in enumerate(cands, 1):
                print(f"  {i}) {c}")
            print("Qaysi biri Qora Shahzoda ishlayotgan papka? Raqamini yozing (eng yangisi 1):")
            try:
                target = cands[int(input("> ").strip() or "1") - 1]
            except (ValueError, IndexError):
                print("Noto'g'ri tanlov.")
                return 1
    print(f"Loyiha papkasi: {target}\n")

    backup = os.path.join(target, "_zaxira_gologramma", time.strftime("%Y%m%d_%H%M%S"))
    for fn in FILES:
        p = os.path.join(target, fn)
        if os.path.isfile(p):
            os.makedirs(backup, exist_ok=True)
            shutil.copy2(p, os.path.join(backup, fn))
    wf = os.path.join(target, ".github", "workflows", "build-exe.yml")
    if os.path.isfile(wf):
        os.makedirs(backup, exist_ok=True)
        shutil.copy2(wf, os.path.join(backup, "build-exe.yml"))
    if os.path.isdir(backup):
        print(f"Eski fayllar zaxiraga olindi: {backup}")

    for fn in FILES:
        shutil.copy2(os.path.join(SRC, fn), os.path.join(target, fn))
        print("  nusxalandi:", fn)
    shutil.copytree(os.path.join(SRC, "assets", "holo"), os.path.join(target, "assets", "holo"), dirs_exist_ok=True)
    print("  nusxalandi: assets\\holo (sahifa va kutubxonalar)")
    if os.path.isdir(os.path.dirname(wf)):
        shutil.copy2(os.path.join(SRC, ".github", "workflows", "build-exe.yml"), wf)
        print("  nusxalandi: .github\\workflows\\build-exe.yml")

    # ---- tekshiruv
    print("\nTekshiruv:")
    ok = True

    def check(title, cond):
        nonlocal ok
        print(("  [OK]   " if cond else "  [XATO] ") + title)
        ok = ok and cond

    def has(fn, text):
        try:
            with open(os.path.join(target, fn), encoding="utf-8") as f:
                return text in f.read()
        except OSError:
            return False

    check("router.py: gologramma buyruqlari bor", has("router.py", "_route_holo"))
    check("brain.py: gologramma vositalari bor", has("brain.py", "holo_image"))
    check("nlu.py: gologramma bor", has("nlu.py", "holo_open"))
    check("webui.py: rasm tashlash ulangan", has("webui.py", "tools_holo"))
    for rel in ("tools_holo.py", os.path.join("assets", "holo", "holo.html"),
                os.path.join("assets", "holo", "lib", "three.module.js"),
                os.path.join("assets", "holo", "lib", "hands", "hands.js"),
                os.path.join("assets", "holo", "lib", "hands", "hand_landmark_full.tflite"),
                os.path.join("assets", "holo", "lib", "earth.json"),
                os.path.join("assets", "holo", "lib", "jsm", "libs", "draco", "gltf", "draco_decoder.wasm")):
        check(rel, os.path.isfile(os.path.join(target, rel)))
    for fn in ("router.py", "brain.py", "nlu.py", "webui.py", "tools_holo.py", "tools_img3d.py", "img3d_worker.py"):
        try:
            with open(os.path.join(target, fn), encoding="utf-8") as f:
                compile(f.read(), fn, "exec")
            check(f"{fn}: xatosiz", True)
        except Exception as e:
            check(f"{fn}: XATO {e}", False)

    exe = os.path.join(target, "dist", "QoraShahzoda", "QoraShahzoda.exe")
    if os.path.isfile(exe):
        print("\nDIQQAT: dist\\QoraShahzoda\\QoraShahzoda.exe topildi. Agar Qora Shahzodani shu .exe orqali ishga tushirsangiz,"
              "\nyangilik unga kirmaydi (exe eski nusxa). PyCharm'dagi main.py orqali ishga tushiring.")
    for s in stray_copies():
        print(f"\nESLATMA: oldin noto'g'ri joyga nusxalangan papka bor: {s}\n         Uni o'chirib tashlasangiz bo'ladi (kerak emas).")

    print("\n" + ("HAMMASI TAYYOR." if ok else "BIR NECHTA XATO BOR (yuqoridagi [XATO] qatorlarga qarang)."))
    if ok:
        print("Endi Qora Shahzodani TO'LIQ yoping va main.py dan qayta ishga tushiring.")
        print("Keyin yozing: gologrammani och    (yoki ikki marta bosing: GOLOGRAMMA.bat)")
        print("Rasmdagi buyumning HAQIQIY 3D modeli uchun (ixtiyoriy, bir marta): 3D_ORNATISH.bat ni ikki marta bosing.")
    return 0 if ok else 1


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except Exception as e:
        print("XATO:", e)
    if os.name == "nt" and sys.stdin and sys.stdin.isatty():
        input("\nEnter bosing...")
    sys.exit(code)

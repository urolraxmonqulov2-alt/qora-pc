"""Rasmdan to'liq 3D buyum yasash (TripoSR, kompyuterda, oflayn).

Bir marta o'rnatiladi:   python tools_img3d.py --setup      (yoki 3D_ORNATISH.bat)
Keyin gologramma rasm olganda o'zi ishlatadi. Hamma narsa tools/img3d papkasida turadi (o'chirsangiz, hammasi ketadi):
  TripoSR (kod), venv (alohida Python + torch), hf (model og'irliklari ~1.7 GB).
Qora Shahzodaning asosiy Python muhitiga hech narsa o'rnatilmaydi.
"""
import os
import re
import shutil
import subprocess
import sys
import json
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile

try:
    import paths
    _APP = paths.app_dir()
except Exception:                                  # mustaqil ishga tushirishda
    _APP = os.path.dirname(os.path.abspath(__file__))

REPO_ZIP = "https://github.com/VAST-AI-Research/TripoSR/archive/refs/heads/main.zip"
WIN = os.name == "nt"
_NOWIN = 0x08000000 if WIN else 0                  # CREATE_NO_WINDOW


def _ptr() -> str:
    return os.path.join(_APP, "img3d_dir.txt")


def root() -> str:
    """3D fayllari papkasi. Boshqa diskka ko'chirish: python tools_img3d.py --setup --dir D:\\Qora3D"""
    d = os.environ.get("QORA_IMG3D_DIR", "").strip()
    if not d:
        try:
            with open(_ptr(), encoding="utf-8") as f:
                d = f.read().strip()
        except OSError:
            d = ""
    return d or os.path.join(_APP, "tools", "img3d")


def _venv_py() -> str:
    return os.path.join(root(), "venv", "Scripts" if WIN else "bin", "python.exe" if WIN else "python")


def _flag() -> str:
    return os.path.join(root(), "ready.txt")


# ---------------------------------------------------------------- internet (API) orqali
TRIPO_BASE = "https://openapi.tripo3d.com/v3"
TRIPO_MODEL = "v3.1-20260211"
FAL_URL = "https://fal.run/fal-ai/triposr"          # fal.ai: TripoSR, bitta so'rovda (sinxron)
_UA = {"User-Agent": "QoraShahzoda/1.0"}


def _dotenv() -> dict:
    vals = {}
    try:
        with open(os.path.join(_APP, ".env"), encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return vals


def api_key(name: str) -> str:
    return (os.environ.get(name) or _dotenv().get(name) or "").strip()


def provider():
    """Qaysi usul ishlaydi: 'tripo' | 'fal' | 'local' | None. Kalit .env faylida:
    TRIPO_API_KEY=...   yoki   FAL_KEY=...   (ikkalasi bo'lsa, Tripo)."""
    if api_key("TRIPO_API_KEY"):
        return "tripo"
    if api_key("FAL_KEY"):
        return "fal"
    if ready() and not local_block_reason():
        return "local"
    return None


def available() -> bool:
    return provider() is not None


def _multipart(field: str, filename: str, data: bytes, ctype: str):
    b = uuid.uuid4().hex
    head = (f"--{b}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {ctype}\r\n\r\n").encode()
    return head + data + f"\r\n--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"


def _http(url, data=None, headers=None, method=None, timeout=120, tries=3):
    """Tarmoq uzilsa (SSL EOF, reset) 3 martagacha qayta urinadi."""
    last = None
    for i in range(tries):
        req = urllib.request.Request(url, data=data, headers={**_UA, **(headers or {})}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read(), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers.get("Content-Type", "")
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError("internetga ulanib bo'lmadi: " + str(getattr(last, "reason", last))[:140])


def _err_text(code, body: bytes) -> str:
    try:
        j = json.loads(body.decode("utf-8", "replace"))
        msg = j.get("message") or j.get("detail") or j.get("error") or j.get("errors") or j.get("name") or j
        if isinstance(j.get("data"), dict) and j["data"].get("error_message"):
            msg = j["data"]["error_message"]
        msg = str(msg)
    except Exception:
        msg = body[:160].decode("utf-8", "replace")
    if code in (401, 403):
        return f"kalit noto'g'ri yoki ruxsat yo'q ({code}): {msg[:120]}"
    if code == 402 or "credit" in msg.lower() or "balance" in msg.lower():
        return f"hisobda kredit yetmaydi: {msg[:120]}"
    return f"{code}: {msg[:140]}"


def _prepare_image(path: str):
    """Yuborish uchun kichik rasm: 1024 pikselgacha, shaffofligi yo'q bo'lsa JPEG (~100-300 KB), bo'lsa PNG.
    (bayt, nom, tur). Pillow bo'lmasa JPG/PNG fayl o'zi yuboriladi."""
    try:
        from PIL import Image, ImageOps
        import io
        im = ImageOps.exif_transpose(Image.open(path))
        im.load()
        if max(im.size) > 1024:
            im.thumbnail((1024, 1024))
        has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
        buf = io.BytesIO()
        if has_alpha:
            im.convert("RGBA").save(buf, "PNG", optimize=True)
            return buf.getvalue(), "image.png", "image/png"
        im.convert("RGB").save(buf, "JPEG", quality=92)
        return buf.getvalue(), "image.jpg", "image/jpeg"
    except Exception:
        with open(path, "rb") as f:
            data = f.read()
        ext = os.path.splitext(path)[1].lower()
        if ext in (".jpg", ".jpeg"):
            return data, "image.jpg", "image/jpeg"
        if ext == ".png":
            return data, "image.png", "image/png"
        raise RuntimeError("rasmni JPEG/PNG ga o'tkazib bo'lmadi (Pillow kerak yoki PNG/JPG rasm bering)")


def _save(out_path: str, data: bytes):
    if len(data) < 1000 or data[:4] != b"glTF":
        raise RuntimeError("xizmat .glb o'rniga boshqa narsa qaytardi")
    tmp = out_path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, out_path)


def _gen_tripo(image_path, out_path, progress, timeout=600):
    key = api_key("TRIPO_API_KEY")
    auth = {"Authorization": "Bearer " + key}
    data, fn, ct = _prepare_image(image_path)
    progress and progress(5, "Rasm Tripo'ga yuklanmoqda")
    body, mt = _multipart("file", fn, data, ct)
    code, resp, _ = _http(TRIPO_BASE + "/files", body, {**auth, "Content-Type": mt}, "POST")
    j = _json(resp)
    if code != 200 or j.get("code") != 0:
        return False, "Tripo yuklash xatosi: " + _err_text(code, resp)
    token = j["data"]["file_token"]
    progress and progress(15, "3D vazifa yaratilmoqda")
    # faqat shakl kerak (gologrammada rang ishlatilmaydi): tekstura o'chiriladi, bu tezroq va arzonroq
    payload = {"input": token, "model": TRIPO_MODEL, "texture": False, "pbr": False, "face_limit": 40000}
    code, resp, _ = _http(TRIPO_BASE + "/generation/image-to-model", json.dumps(payload).encode(),
                          {**auth, "Content-Type": "application/json"}, "POST")
    j = _json(resp)
    if code != 200 or j.get("code") != 0:
        return False, "Tripo vazifa xatosi: " + _err_text(code, resp)
    tid = j["data"]["task_id"]
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(2)
        code, resp, _ = _http(TRIPO_BASE + "/tasks/" + tid, None, auth, "GET", 60)
        j = _json(resp)
        if code != 200 or j.get("code") != 0:
            return False, "Tripo holat xatosi: " + _err_text(code, resp)
        d = j.get("data") or {}
        st = d.get("status")
        if progress:
            progress(20 + int(d.get("progress") or 0) * 7 // 10, "Tripo 3D hisoblayapti")
        if st == "success":
            url = (d.get("output") or {}).get("model_url")
            if not url:
                return False, "Tripo natija havolasini bermadi"
            progress and progress(92, "Model yuklab olinmoqda")
            code, glb, _ = _http(url, None, None, "GET", 180)
            if code != 200:
                return False, f"Modelni yuklab bo'lmadi ({code})"
            _save(out_path, glb)
            return True, "ok"
        if st in ("failed", "cancelled", "banned", "expired"):
            return False, "Tripo: " + (d.get("error_message") or st)
    return False, "Tripo javobi juda cho'zildi (10 daqiqa)"


def _gen_fal(image_path, out_path, progress):
    import base64
    key = api_key("FAL_KEY")
    data, fn, ct = _prepare_image(image_path)
    progress and progress(15, "Rasm fal.ai ga yuborildi")
    payload = {"image_url": f"data:{ct};base64," + base64.b64encode(data).decode(), "output_format": "glb",
               "do_remove_background": True, "foreground_ratio": 0.85, "mc_resolution": 128}
    code, resp, _ = _http(FAL_URL, json.dumps(payload).encode(),
                          {"Authorization": "Key " + key, "Content-Type": "application/json"}, "POST", 400)
    if code != 200:
        return False, "fal.ai xatosi: " + _err_text(code, resp)
    j = _json(resp)
    url = ((j.get("model_mesh") or {}).get("url"))
    if not url:
        return False, "fal.ai natija havolasini bermadi"
    progress and progress(88, "Model yuklab olinmoqda")
    code, glb, _ = _http(url, None, None, "GET", 180)
    if code != 200:
        return False, f"Modelni yuklab bo'lmadi ({code})"
    _save(out_path, glb)
    return True, "ok"


def _json(b: bytes) -> dict:
    try:
        v = json.loads(b.decode("utf-8", "replace"))
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def ready() -> bool:
    return os.path.isfile(_flag()) and os.path.isfile(_venv_py())


def worker_path() -> str:
    for d in (os.path.dirname(os.path.abspath(__file__)), _APP):
        p = os.path.join(d, "img3d_worker.py")
        if os.path.isfile(p):
            return p
    return os.path.join(_APP, "img3d_worker.py")


def _cpu_flag() -> str:
    return os.path.join(root(), "cpu_only.txt")


def _env() -> dict:
    e = dict(os.environ)
    if os.path.isfile(_cpu_flag()):                 # video karta drayveri eski/mos emas: faqat protsessor
        e["CUDA_VISIBLE_DEVICES"] = "-1"
    e["TRIPOSR_DIR"] = os.path.join(root(), "TripoSR")
    e["HF_HOME"] = os.path.join(root(), "hf")
    e["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    e["HF_HUB_DISABLE_TELEMETRY"] = "1"
    e["PYTHONIOENCODING"] = "utf-8"
    e["PYTHONUTF8"] = "1"
    e["U2NET_HOME"] = os.path.join(root(), "u2net")
    e["PIP_CACHE_DIR"] = os.path.join(root(), "pipcache")       # yuklangan paketlar keshi ham shu diskda
    tmp = os.path.join(root(), "tmp")
    os.makedirs(tmp, exist_ok=True)
    e["TMP"] = e["TEMP"] = e["TMPDIR"] = tmp                      # vaqtinchalik fayllar ham shu diskda
    return e


def _system_python():
    if not getattr(sys, "frozen", False):
        return [sys.executable]
    for c in (["py", "-3"], ["python"], ["python3"]):
        try:
            r = subprocess.run(c + ["-c", "import venv,sys;print(sys.version_info[:2]>=(3,9))"],
                               capture_output=True, text=True, timeout=20, creationflags=_NOWIN)
            if r.returncode == 0 and "True" in r.stdout:
                return c
        except Exception:
            continue
    return None


MIN_RAM_GB = 11.5       # Windows 12 GB ni shunday ko'rsatadi; 16 GB li kompyuter o'tadi, 8 GB li o'tmaydi
MIN_VRAM_MB = 6000      # video karta bilan ishlashi uchun kamida shuncha video xotira


def ram_gb():
    """(jami, bo'sh) GB yoki (None, None)."""
    try:
        if WIN:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(m)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullTotalPhys / 2**30, m.ullAvailPhys / 2**30
        d = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                d[k] = int(v.split()[0])
        return d["MemTotal"] / 2**20, d["MemAvailable"] / 2**20
    except Exception:
        return None, None


def nvidia_info():
    """Eng katta video xotirali NVIDIA karta: {'name', 'vram_mb', 'cuda': (12, 4)} yoki None."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=20, creationflags=_NOWIN)
        best = None
        for line in r.stdout.strip().splitlines():
            name, mem = [x.strip() for x in line.rsplit(",", 1)]
            if best is None or int(float(mem)) > best["vram_mb"]:
                best = {"name": name, "vram_mb": int(float(mem))}
        if not best:
            return None
        h = subprocess.run([exe], capture_output=True, text=True, timeout=20, creationflags=_NOWIN).stdout
        m = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", h)
        best["cuda"] = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        return best
    except Exception:
        return None


def gpu_plan():
    """PyTorch qaysi turi mos: 'cu124' | 'cu118' | None (protsessor). Video xotira yetarli bo'lmasa None."""
    g = nvidia_info()
    if not g or g["vram_mb"] < MIN_VRAM_MB:
        return None
    if g["cuda"] >= (12, 4):
        return "cu124"
    if g["cuda"] >= (11, 8):
        return "cu118"
    return None


def local_block_reason() -> str:
    """Oflayn 3D bu kompyuterda ishlamasligi sababi (bo'sh: ishlaydi). Kuchsiz kompyuterni qulatmaslik uchun."""
    total, avail = ram_gb()
    if total is not None and total < MIN_RAM_GB:
        return f"bu kompyuterda xotira yetmaydi (RAM {total:.1f} GB, kamida 12 GB kerak, 16 GB tavsiya)"
    if avail is not None and avail < 3.0:
        return f"hozir bo'sh xotira juda kam ({avail:.1f} GB): boshqa dasturlarni yoping"
    return ""


def _run(cmd, log, env=None):
    log("> " + " ".join(cmd))
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                         errors="replace", env=env or _env(), creationflags=_NOWIN if log is not print else 0)
    for line in p.stdout:
        line = line.rstrip()
        if line and not line.startswith("PROGRESS"):
            log(line)
    p.wait()
    if p.returncode != 0:
        raise RuntimeError(f"buyruq xato bilan tugadi ({p.returncode}): {' '.join(cmd[:4])} ...")


def setup(log=print) -> bool:
    """To'liq o'rnatish: kod, alohida Python muhiti, torch, kutubxonalar, model og'irliklari."""
    os.makedirs(root(), exist_ok=True)
    why = local_block_reason()
    if why and "--force" not in sys.argv:
        log(f"O'rnatish to'xtatildi: {why}.")
        log("Bu kompyuterda oflayn 3D ishlamaydi (ishlatsangiz, tizim qotib qolishi mumkin). Internet xizmati (TRIPO_API_KEY) "
            "yoki kuchliroq kompyuter ishlating. Baribir o'rnatish uchun: --force")
        return False
    try:
        if os.path.isfile(_flag()):
            os.remove(_flag())
        # 1) TripoSR kodi
        tdir = os.path.join(root(), "TripoSR")
        if not os.path.isfile(os.path.join(tdir, "tsr", "system.py")):
            log("1/5 TripoSR kodi yuklanmoqda (GitHub)...")
            zp = os.path.join(root(), "triposr.zip")
            urllib.request.urlretrieve(REPO_ZIP, zp)
            tmp = os.path.join(root(), "_x")
            shutil.rmtree(tmp, ignore_errors=True)
            with zipfile.ZipFile(zp) as z:
                z.extractall(tmp)
            inner = [os.path.join(tmp, n) for n in os.listdir(tmp)][0]
            shutil.rmtree(tdir, ignore_errors=True)
            shutil.move(inner, tdir)
            shutil.rmtree(tmp, ignore_errors=True)
            os.remove(zp)
        else:
            log("1/5 TripoSR kodi bor.")
        # 2) alohida Python muhiti
        py = _venv_py()
        if not os.path.isfile(py):
            log("2/5 Alohida Python muhiti yaratilmoqda...")
            sp = _system_python()
            if not sp:
                log("XATO: tizimda Python topilmadi (3.9 yoki yangiroq kerak).")
                return False
            _run(sp + ["-m", "venv", os.path.join(root(), "venv")], log)
        else:
            log("2/5 Python muhiti bor.")
        pip = [py, "-m", "pip", "install", "--disable-pip-version-check"]
        _run([py, "-m", "pip", "install", "--disable-pip-version-check", "-U", "pip"], log)
        # 3) torch
        plan = gpu_plan()
        g = nvidia_info()
        if g:
            log(f"Video karta: {g['name']}, {g['vram_mb']} MB, CUDA {g['cuda'][0]}.{g['cuda'][1]}")
        log("3/5 PyTorch o'rnatilmoqda (%s). Bu bir necha daqiqa oladi..." % (
            f"video karta rejimi {plan}" if plan else "protsessor rejimi: video karta yo'q, kuchsiz yoki drayveri eski"))
        if plan:
            _run(pip + ["torch", "--index-url", "https://download.pytorch.org/whl/" + plan], log)
        elif WIN:
            _run(pip + ["torch"], log)                  # Windows'da PyPI'dagi torch protsessor uchun
        else:
            _run(pip + ["torch", "--index-url", "https://download.pytorch.org/whl/cpu"], log)
        # 4) kutubxonalar
        log("4/5 Kutubxonalar o'rnatilmoqda...")
        _run(pip + ["numpy<2", "omegaconf==2.3.0", "einops", "transformers>=4.38,<4.50", "Pillow>=10.1",
                    "trimesh", "scikit-image", "huggingface-hub", "rembg[cpu]", "fast-simplification"], log)
        # 5) model og'irliklari + tekshiruv
        log("5/5 Model yuklab olinmoqda (~2 GB) va tekshirilmoqda...")
        try:
            _run([py, worker_path(), "--warmup"], log)
        except RuntimeError:
            if os.path.isfile(_cpu_flag()):
                raise
            log("Video karta bilan tekshiruv o'tmadi (drayver eski bo'lishi mumkin). Protsessor rejimida qayta urinaman...")
            with open(_cpu_flag(), "w", encoding="utf-8") as f:
                f.write("cpu\n")
            _run([py, worker_path(), "--warmup"], log)
            log("ESLATMA: 3D protsessorda ishlaydi (1-4 daqiqa). NVIDIA drayverini yangilab, shu faylni o'chirsangiz: "
                + _cpu_flag() + " , video karta bilan 10-30 soniyada ishlaydi.")
        with open(_flag(), "w", encoding="utf-8") as f:
            f.write("ok\n")
        log("TAYYOR. Endi gologramma oynasiga rasm tashlasangiz, rasmdagi buyumning haqiqiy 3D modeli yasaladi.")
        return True
    except Exception as e:
        log(f"XATO: {e}")
        log("Internet va bo'sh joyni (~6 GB) tekshiring, so'ng yana urinib ko'ring: u joyidan davom etadi.")
        return False


def generate(image_path: str, out_path: str, progress=None, res: int = 0, timeout: int = 1800, fake: bool = False):
    """Rasmdan .glb yasaydi. (ok, xabar) qaytaradi. progress(pct, matn) chaqiriladi."""
    if not fake:
        prov = provider()
        if prov in ("tripo", "fal"):
            try:
                ok, msg = (_gen_tripo if prov == "tripo" else _gen_fal)(image_path, out_path, progress)
            except Exception as e:
                ok, msg = False, f"{prov}: {type(e).__name__}: {str(e)[:140]}"
            if ok or not ready():
                return ok, msg
            print(f"[3D] {prov} ishlamadi ({msg}); oflayn usulga o'tilmoqda", flush=True)
            progress and progress(8, "Internet xizmati ishlamadi, oflayn usul")
    if not fake:
        why = local_block_reason()
        if why:
            return False, "oflayn 3D ishlamaydi: " + why
    cmd = [_venv_py() if not fake else sys.executable, worker_path(), image_path, out_path]
    if res:
        cmd += ["--res", str(res)]
    if fake:
        cmd += ["--fake"]
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                             errors="replace", env=_env(), creationflags=_NOWIN)
    except OSError as e:
        return False, f"3D jarayon ishga tushmadi: {e}"
    timer = threading.Timer(timeout, lambda: p.kill())
    timer.start()
    last_err, tail = "", []
    try:
        for line in p.stdout:
            line = line.rstrip()
            m = re.match(r"PROGRESS (\d+) (.*)", line)
            if m and progress:
                progress(int(m.group(1)), m.group(2))
            elif line.startswith("ERROR "):
                last_err = line[6:]
            elif line:
                tail.append(line)
                tail = tail[-12:]
        p.wait()
    finally:
        timer.cancel()
    if p.returncode == 0 and os.path.isfile(out_path):
        return True, "ok"
    if last_err:
        return False, last_err
    print("[3D] worker chiqishi:\n  " + "\n  ".join(tail), flush=True)
    return False, "3D model yasab bo'lmadi (batafsil: terminalga qarang)"


if __name__ == "__main__":
    if "--cpu" in sys.argv:                          # video kartani o'chirib, protsessorda ishlatish
        os.makedirs(root(), exist_ok=True)
        with open(_cpu_flag(), "w", encoding="utf-8") as f:
            f.write("cpu\n")
        print("Protsessor rejimi yoqildi:", _cpu_flag())
    if "--dir" in sys.argv:
        try:
            d = os.path.abspath(sys.argv[sys.argv.index("--dir") + 1].strip('"'))
            os.makedirs(d, exist_ok=True)
            with open(_ptr(), "w", encoding="utf-8") as f:
                f.write(d)
            print("3D papkasi:", d)
        except (IndexError, OSError) as e:
            print("XATO: papkani yaratib bo'lmadi (disk harfini tekshiring):", e)
            sys.exit(1)
    if "--setup" in sys.argv:
        print("O'rnatish papkasi:", root())
        sys.exit(0 if setup() else 1)
    if "--test" in sys.argv:                         # oflayn 3D ni ko'rinadigan holda sinash (xato matni to'liq chiqadi)
        try:
            img = sys.argv[sys.argv.index("--test") + 1].strip('"')
        except IndexError:
            print("Ishlatish:  python tools_img3d.py --test rasm.png")
            sys.exit(1)
        why = local_block_reason()
        if why and "--force" not in sys.argv:
            print("To'xtatildi:", why, "\n(Baribir ishlatish: --force, lekin kompyuter qotib qolishi mumkin.)")
            sys.exit(2)
        out = os.path.join(root(), "test_out.glb")
        t_, a_ = ram_gb()
        print("Oflayn tayyor:", ready(), "| papka:", root(), "| protsessor rejimi:", os.path.isfile(_cpu_flag()), "| RAM:", t_ and round(t_, 1), "GB, bo'sh:", a_ and round(a_, 1))
        t0 = time.time()
        rc = subprocess.call([_venv_py(), worker_path(), os.path.abspath(img), out], env=_env())
        print(f"\nNatija kodi: {rc}, vaqt: {time.time() - t0:.0f} s, fayl: {os.path.isfile(out)}")
        sys.exit(rc)
    if "--hw" in sys.argv:                           # kompyuter oflayn 3D uchun yetadimi
        t_, a_ = ram_gb()
        g = nvidia_info()
        print(f"RAM: {t_ and round(t_, 1)} GB (bo'sh {a_ and round(a_, 1)}); NVIDIA: {g}")
        print("Video karta rejimi:", gpu_plan() or "yo'q (protsessor)")
        print("Oflayn 3D:", local_block_reason() or "ishlaydi")
        sys.exit(0)
    if "--net" in sys.argv:                          # 3D xizmatlariga ulanishni tekshirish
        for name, url in (("Tripo", "https://openapi.tripo3d.com/v3/tasks/x"), ("fal.ai", "https://fal.run/"),
                          ("GitHub", "https://github.com/")):
            try:
                code, body, _ = _http(url, tries=2, timeout=20)
                print(f"{name:7s} OK  (javob kodi {code})")
            except Exception as e:
                print(f"{name:7s} XATO: {e}")
        sys.exit(0)
    if "--status" in sys.argv:
        print("tayyor" if ready() else "o'rnatilmagan")
        sys.exit(0)
    print("Ishlatish:  python tools_img3d.py --setup")

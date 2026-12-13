"""Rasm montaji: Photoshop'ni o'zi ochib ishlatadi (skript orqali), Photoshop bo'lmasa oddiy tahrirlar qiladi.

Rasm yo'li:
  - Telegram "Saqlangan xabarlar" ga rasm tashlang (tg_remote qabul qiladi), yoki
  - rasmni  data\\montaj  papkasiga qo'ying. "Oxirgi rasm" = eng yangisi.
Buyruqlar: rasmni yaxshila | fonni olib tashla | fonni oq qil | ramka qo'y | rasmga yozuv qo'y: ... | kollaj qil
Natija shu papkada saqlanadi va ochiladi (Photoshop'da ham)."""
import os
import re
import time

import paths

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")
COLORS = {"oq": (255, 255, 255), "qora": (10, 10, 10), "qizil": (220, 40, 40), "ko'k": (40, 90, 220),
          "kok": (40, 90, 220), "yashil": (40, 170, 80), "sariq": (250, 210, 40), "pushti": (245, 130, 180),
          "kulrang": (150, 150, 150), "to'q sariq": (245, 140, 30), "binafsha": (140, 70, 200),
          "havorang": (110, 190, 240), "jigarrang": (120, 80, 50)}
_state = {"out": None, "last": None}


def inbox() -> str:
    d = os.path.join(paths.app_dir(), "data", "montaj")
    os.makedirs(d, exist_ok=True)
    return d


def last_output():
    p = _state["out"]
    return p if p and os.path.exists(p) else None


def set_last(path: str) -> None:
    _state["last"] = path


def _images(folder):
    try:
        names = [os.path.join(folder, n) for n in os.listdir(folder) if n.lower().endswith(IMG_EXT)]
    except OSError:
        return []
    return sorted(names, key=os.path.getmtime, reverse=True)


def last_image():
    p = _state["last"]
    if p and os.path.exists(p):
        return p
    own = [x for x in _images(inbox()) if not os.path.basename(x).startswith("natija_")]
    return own[0] if own else None


def _out_path(action: str, ext: str) -> str:
    p = os.path.join(inbox(), time.strftime(f"natija_{action}_%Y%m%d_%H%M%S") + ext)
    _state["out"] = p
    return p


def _open_result(path: str) -> None:
    try:
        if os.name == "nt":
            os.startfile(path)  # noqa: S606
    except Exception:
        pass


# ------------------------------------------------------------------ Photoshop
def photoshop():
    """Photoshop COM ob'ekti (kerak bo'lsa o'zi ochadi) yoki None."""
    if os.name != "nt":
        return None
    try:
        import pythoncom
        import win32com.client
        try:
            pythoncom.CoInitialize()
        except Exception:
            pass
        app = win32com.client.Dispatch("Photoshop.Application")
        try:
            app.Visible = True
        except Exception:
            pass
        return app
    except Exception:
        return None


def _js_path(p: str) -> str:
    return os.path.abspath(p).replace("\\", "/").replace('"', '\\"')


JSX_ENHANCE = '''
var doc = app.open(new File("%IN%"));
try { if (doc.mode != DocumentMode.RGB) doc.changeMode(ChangeMode.RGB); } catch (e) {}
try { doc.activeLayer.autoLevels(); } catch (e) {}
try { doc.activeLayer.autoContrast(); } catch (e) {}
try { doc.activeLayer.adjustBrightnessContrast(4, 8); } catch (e) {}
try { doc.activeLayer.applyUnSharpMask(60, 1.0, 2); } catch (e) {}
var o = new File("%OUT%"); var opt = new JPEGSaveOptions(); opt.quality = 12;
doc.saveAs(o, opt, true, Extension.LOWERCASE);
app.bringToFront();
"OK";
'''

JSX_CUTOUT = '''
var doc = app.open(new File("%IN%"));
try { if (doc.mode != DocumentMode.RGB) doc.changeMode(ChangeMode.RGB); } catch (e) {}
var lay = doc.activeLayer;
try { if (lay.isBackgroundLayer) lay.isBackgroundLayer = false; } catch (e) {}
var d = new ActionDescriptor();
d.putBoolean(stringIDToTypeID("sampleAllLayers"), false);
executeAction(stringIDToTypeID("autoCutout"), d, DialogModes.NO);
doc.selection.invert();
doc.selection.clear();
doc.selection.deselect();
var p = new PNGSaveOptions();
doc.saveAs(new File("%OUT%"), p, true, Extension.LOWERCASE);
app.bringToFront();
"OK";
'''


def _ps_run(app, jsx: str, src: str, out: str):
    code = jsx.replace("%IN%", _js_path(src)).replace("%OUT%", _js_path(out))
    res = app.DoJavaScript(code)
    return str(res)


# ------------------------------------------------------------------ Pillow tahrirlari
def _pil():
    from PIL import Image
    return Image


def enhance_pil(src: str, out: str) -> None:
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    im = Image.open(src).convert("RGB")
    im = ImageOps.autocontrast(im, cutoff=1)
    im = ImageEnhance.Color(im).enhance(1.12)
    im = ImageEnhance.Brightness(im).enhance(1.04)
    im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=70, threshold=3))
    im.save(out, quality=95)


def cutout_fallback(src: str, out: str):
    """rembg o'rnatilgan bo'lsa ishlatadi."""
    try:
        from rembg import remove
        from PIL import Image
        Image.open(src).convert("RGBA")
        res = remove(Image.open(src))
        res.save(out)
        return True
    except Exception:
        return False


def replace_bg(cut_png: str, color, out: str) -> None:
    from PIL import Image
    fg = Image.open(cut_png).convert("RGBA")
    bg = Image.new("RGBA", fg.size, tuple(color) + (255,))
    bg.alpha_composite(fg)
    bg.convert("RGB").save(out, quality=95)


def add_frame(src: str, out: str, color=(255, 255, 255)) -> None:
    from PIL import Image, ImageOps
    im = Image.open(src).convert("RGB")
    w = max(12, int(min(im.size) * 0.045))
    im = ImageOps.expand(im, border=w, fill=tuple(color))
    im = ImageOps.expand(im, border=max(2, w // 6), fill=tuple(max(0, c - 70) for c in color))
    im.save(out, quality=95)


def _font(size):
    from PIL import ImageFont
    for f in ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def add_text(src: str, text: str, out: str) -> None:
    from PIL import Image, ImageDraw
    im = Image.open(src).convert("RGB")
    d = ImageDraw.Draw(im)
    size = max(18, im.size[0] // 10)
    f = _font(size)
    while size > 14 and d.textlength(text, font=f) > im.size[0] * 0.9:
        size -= 4
        f = _font(size)
    x = (im.size[0] - d.textlength(text, font=f)) / 2
    y = im.size[1] - size * 1.8
    d.text((x, y), text, font=f, fill=(255, 255, 255), stroke_width=max(2, size // 12), stroke_fill=(0, 0, 0))
    im.save(out, quality=95)


def collage(paths_: list, out: str) -> None:
    from PIL import Image
    ims = [Image.open(p).convert("RGB") for p in paths_]
    n = len(ims)
    cols = 1 if n == 1 else 2 if n <= 4 else 3
    rows = (n + cols - 1) // cols
    cell_w, cell_h, gap = 800, 600, 16
    sheet = Image.new("RGB", (cols * cell_w + (cols + 1) * gap, rows * cell_h + (rows + 1) * gap), (255, 255, 255))
    for i, im in enumerate(ims):
        im.thumbnail((cell_w, cell_h))
        c, r = i % cols, i // cols
        x = gap + c * (cell_w + gap) + (cell_w - im.size[0]) // 2
        y = gap + r * (cell_h + gap) + (cell_h - im.size[1]) // 2
        sheet.paste(im, (x, y))
    sheet.save(out, quality=95)


# ------------------------------------------------------------------ asosiy kirish
def _edit(action: str, color: str = "", text: str = "") -> str:
    src = last_image()
    if action == "collage":
        imgs = [x for x in _images(inbox()) if not os.path.basename(x).startswith("natija_")][:9]
        if len(imgs) < 2:
            return "Kollaj uchun kamida 2 ta rasm kerak. Rasmlarni data\\montaj papkasiga tashlang yoki Telegramdan yuboring."
        out = _out_path("kollaj", ".jpg")
        collage(imgs, out)
        _open_result(out)
        return f"{len(imgs)} ta rasmdan kollaj yasadim."
    if not src:
        return "Rasm topilmadi. Telegramda 'Saqlangan xabarlar'ga rasm yuboring yoki rasmni data\\montaj papkasiga qo'ying."
    if action == "enhance":
        out = _out_path("yaxshi", ".jpg")
        app = photoshop()
        if app is not None:
            try:
                r = _ps_run(app, JSX_ENHANCE, src, out)
                if os.path.exists(out):
                    return "Rasmni Photoshop'da yaxshiladim (ton, kontrast, ravshanlik). Natija Photoshop'da ochiq turibdi."
                return f"Photoshop javob bermadi: {r}"
            except Exception as e:
                print(f"[Rasm] Photoshop xatosi: {e}")
        enhance_pil(src, out)
        _open_result(out)
        return "Rasmni yaxshiladim (Photoshop topilmadi, dasturning o'zida ishladim)."
    if action in ("cutout", "bg"):
        cut = _out_path("fonsiz", ".png")
        done = False
        app = photoshop()
        if app is not None:
            try:
                _ps_run(app, JSX_CUTOUT, src, cut)
                done = os.path.exists(cut)
            except Exception as e:
                print(f"[Rasm] Photoshop xatosi: {str(e)[:200]}")
        if not done:
            done = cutout_fallback(src, cut)
        if not done:
            return ("Fonni olib tashlay olmadim. Photoshop 2020 yoki yangiroq va 'pip install pywin32' kerak "
                    "(yoki 'pip install rembg').")
        if action == "cutout":
            return "Fonni olib tashladim. Natija shaffof PNG."
        rgb = COLORS.get(color.strip().lower(), (255, 255, 255))
        out = _out_path("fon", ".jpg")
        replace_bg(cut, rgb, out)
        _open_result(out)
        return f"Fonni {color or 'oq'} rangga almashtirdim."
    if action == "frame":
        out = _out_path("ramka", ".jpg")
        add_frame(src, out, COLORS.get(color.strip().lower(), (255, 255, 255)))
        _open_result(out)
        return "Ramka qo'ydim."
    if action == "text":
        if not text:
            return "Yozuvni ayting: rasmga yozuv qo'y: Tug'ilgan kun bilan"
        out = _out_path("yozuv", ".jpg")
        add_text(src, text, out)
        _open_result(out)
        return "Yozuvni qo'ydim."
    return "Bu amalni tushunmadim."


def edit(action: str, color: str = "", text: str = "") -> str:
    """Tahrir qiladi. Keyingi buyruq natijaning ustidan davom etadi (yaxshila -> ramka qo'y)."""
    before = _state["out"]
    msg = _edit(action, color, text)
    out = last_output()
    if out and out != before and action != "collage":
        set_last(out)
    return msg

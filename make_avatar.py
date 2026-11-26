"""Qora Shahzoda personajini yasaydi: rasmga toj va niqob chizadi, gapirish kadrlarini chiqaradi.

Ishlatish:  python make_avatar.py manba_rasm.jpg
Natija:     assets/avatar_idle.png va assets/avatar_speak_0..5.png

Koordinatalar shu rasm uchun (1254x1254) aniqlangan. Boshqa rasm bo'lsa, FACE bo'limini moslang."""
import math
import os
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter

# ---------- rasmga bog'liq koordinatalar (asl rasm pikselida) ----------
BERET_BOX = (540, 150, 770, 295)        # beret turgan joy (qoraytirish uchun qidiriladi)
CROWN_CENTER = (648, 250)               # toj asosining markazi
CROWN_TILT = 14                         # bosh qiyaligi (soat strelkasi bo'yicha, daraja)
CROWN_WIDTH = 200                       # toj kengligi (piksel)
MASK_POLY = [
    (556, 322), (580, 308), (600, 312), (640, 301), (690, 298),
    (692, 345), (674, 393), (642, 416), (600, 411), (570, 396), (555, 365),
]
EAR_STRAP = [(690, 302), (708, 318)]    # niqob ipi quloqqa
WAVE_CENTER = (622, 360)                # niqobdagi ovoz chiziqlari markazi
CROP = (430, 70, 870, 620)              # yakuniy kadr (440x550)
OUT_SIZE = (360, 450)

SS = 4  # tojni silliq chizish uchun kattalashtirish


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


BERET_POLY = [
    (562, 229), (563, 205), (571, 187), (590, 174), (615, 169), (640, 169), (665, 176),
    (695, 190), (720, 212), (740, 240), (737, 266), (726, 277), (710, 263), (675, 248),
    (640, 233), (605, 227), (570, 232),
]


def chaikin(points, iterations=2):
    """Qirrali ko'pburchakni yumaloq qiladi (yopiq kontur)."""
    pts = list(points)
    for _ in range(iterations):
        new = []
        for i in range(len(pts)):
            p, q = pts[i], pts[(i + 1) % len(pts)]
            new.append((0.75 * p[0] + 0.25 * q[0], 0.75 * p[1] + 0.25 * q[1]))
            new.append((0.25 * p[0] + 0.75 * q[0], 0.25 * p[1] + 0.75 * q[1]))
        pts = new
    return pts


def darken_beret(im: Image.Image) -> Image.Image:
    """Beretni (faqat o'z konturi ichida) qoraytiradi, shunda toj ustiga toza o'tiradi."""
    poly = Image.new("L", im.size, 0)
    ImageDraw.Draw(poly).polygon(chaikin(BERET_POLY, 2), fill=255)
    poly = poly.filter(ImageFilter.GaussianBlur(1.6))

    gray = im.convert("L").point(lambda p: int(p * 0.36))
    dark = Image.merge("RGB", (gray, gray, gray.point(lambda p: min(255, int(p * 1.08)))))
    return Image.composite(dark, im.convert("RGB"), poly)


def draw_crown(width_px: int) -> Image.Image:
    """Tojni alohida RGBA rasm qilib chizadi. Asos markazi pastki o'rtada."""
    W, H = 200, 132
    img = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def P(pts):
        return [(x * SS, y * SS) for x, y in pts]

    tips = [(8, 46), (54, 22), (100, 0), (146, 22), (192, 46)]
    valleys = [(31, 82), (77, 68), (123, 68), (169, 82)]
    outline = [(0, 100), tips[0], valleys[0], tips[1], valleys[1], tips[2], valleys[2],
               tips[3], valleys[3], tips[4], (200, 100), (200, 132), (0, 132)]

    # oltin gradient: maska orqali
    grad = Image.new("RGBA", img.size)
    gd = ImageDraw.Draw(grad)
    for y in range(img.size[1]):
        t = y / img.size[1]
        col = lerp((238, 208, 122), (126, 80, 12), t ** 0.8)
        gd.line([(0, y), (img.size[0], y)], fill=col + (255,))
    shape = Image.new("L", img.size, 0)
    ImageDraw.Draw(shape).polygon(P(outline), fill=255)
    img.paste(grad, (0, 0), shape)

    # qirralar bo'yicha yorug'lik chizig'i va qorong'i kontur
    d.line(P(outline[:-3]), fill=(70, 38, 4, 255), width=int(2.6 * SS), joint="curve")
    d.line(P([(2, 100), tips[0], valleys[0], tips[1], valleys[1], tips[2]]), fill=(255, 245, 190, 150), width=int(1.2 * SS), joint="curve")

    # pastki tasma
    d.rectangle(P([(0, 100), (200, 132)])[0] + P([(0, 100), (200, 132)])[1], fill=None)
    band = Image.new("RGBA", img.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(band)
    bd.rounded_rectangle([0, 100 * SS, 200 * SS, 132 * SS], radius=4 * SS, fill=(196, 140, 30, 255), outline=(70, 38, 4, 255), width=int(2.6 * SS))
    bd.rectangle([4 * SS, 104 * SS, 196 * SS, 108 * SS], fill=(255, 226, 130, 200))
    img.alpha_composite(band)

    d = ImageDraw.Draw(img)
    # qizil gavharlar (tasmada) va marvaridlar (uchlarida)
    for cx in (30, 65, 100, 135, 170):
        r = 8 if cx == 100 else 6
        cy = 118
        d.ellipse([(cx - r) * SS, (cy - r) * SS, (cx + r) * SS, (cy + r) * SS], fill=(190, 16, 38, 255), outline=(70, 10, 10, 255), width=int(1.6 * SS))
        d.ellipse([(cx - r * 0.55) * SS, (cy - r * 0.6) * SS, (cx - r * 0.1) * SS, (cy - r * 0.1) * SS], fill=(255, 190, 190, 230))
    for tx, ty in tips:
        r = 5
        d.ellipse([(tx - r) * SS, (ty - r - 2) * SS, (tx + r) * SS, (ty + r - 2) * SS], fill=(240, 240, 245, 255), outline=(90, 90, 100, 255), width=int(1.2 * SS))
        d.ellipse([(tx - 2.5) * SS, (ty - r - 0.5) * SS, (tx - 0.5) * SS, (ty - r + 1.8) * SS], fill=(255, 255, 255, 255))

    scale = width_px / W
    out = img.resize((int(W * scale), int(H * scale)), Image.LANCZOS)
    return out.filter(ImageFilter.GaussianBlur(0.7))  # rasm yumshoqligiga moslash


def add_crown(im: Image.Image) -> Image.Image:
    crown = draw_crown(CROWN_WIDTH)
    cw, ch = crown.size
    # asos markazi canvas markazida bo'lsin, keyin shu nuqta atrofida buramiz
    side = 700
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(crown, (side // 2 - cw // 2, side // 2 - ch), crown)
    canvas = canvas.rotate(-CROWN_TILT, resample=Image.BICUBIC, center=(side // 2, side // 2))

    px, py = CROWN_CENTER[0] - side // 2, CROWN_CENTER[1] - side // 2
    base = im.convert("RGBA")

    # yumshoq soya va oltin yorug'lik
    alpha = canvas.split()[3]
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    shadow.putalpha(alpha.filter(ImageFilter.GaussianBlur(7)).point(lambda p: int(p * 0.65)))
    base.alpha_composite(shadow, (px + 4, py + 8))
    glow = Image.new("RGBA", canvas.size, (255, 190, 60, 0))
    glow.putalpha(alpha.filter(ImageFilter.GaussianBlur(16)).point(lambda p: int(p * 0.35)))
    base.alpha_composite(glow, (px, py))
    base.alpha_composite(canvas, (px, py))
    return base


def mask_layer(size, wave=None) -> Image.Image:
    """Qora mato niqob. wave: ovoz chiziqlari balandliklari (0..1) yoki None (tinch holat)."""
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    # ip quloqqa
    d.line(EAR_STRAP, fill=(10, 10, 12, 255), width=4)
    d.line([(556, 340), (540, 330)], fill=(10, 10, 12, 255), width=3)

    # asosiy mato (yumaloq kontur: yuz shakliga mos)
    shape = chaikin(MASK_POLY, 2)
    d.polygon(shape, fill=(15, 15, 19, 255))
    # yorug'lik chapdan tushadi, o'ng tomon soyada
    sh = Image.new("L", size, 0)
    sd = ImageDraw.Draw(sh)
    sd.polygon([(560, 328), (592, 316), (610, 336), (600, 396), (572, 388)], fill=85)
    sh = sh.filter(ImageFilter.GaussianBlur(11))
    layer.paste(Image.new("RGBA", size, (96, 100, 118, 255)), (0, 0), ImageChops.multiply(sh, layer.split()[3]))
    d = ImageDraw.Draw(layer)
    # mato burmalari (yengil egri chiziqlar)
    for pts in ([(566, 342), (600, 352), (640, 349), (680, 338)], [(566, 374), (604, 387), (646, 382), (676, 366)]):
        d.line(pts, fill=(38, 39, 47, 255), width=2, joint="curve")
    # yuqori qirrada nozik qizil tikuv
    d.line(chaikin(MASK_POLY[1:5], 0), fill=(150, 18, 32, 255), width=2, joint="curve")

    # ovoz chiziqlari: gapirganda qizil tebranadi, tinch holatda yupqa xira chiziq
    n = 9
    gap = 7
    x0 = WAVE_CENTER[0] - (n - 1) * gap // 2
    for i in range(n):
        shape = 0.45 + 0.55 * math.sin(math.pi * (i + 0.5) / n)  # o'rtasi balandroq
        h = 1.5 if wave is None else 2 + 22 * wave[i] * shape
        col = (120, 22, 34, 255) if wave is None else (235, 36, 52, 255)
        x = x0 + i * gap
        y = WAVE_CENTER[1] + (i - n / 2) * 0.9  # yuz qiyaligiga mos
        d.rounded_rectangle([x - 2, y - h, x + 2, y + h], radius=2, fill=col)
    return layer.filter(ImageFilter.GaussianBlur(0.6))


def finish(frame: Image.Image, glow: float) -> Image.Image:
    """Kesib, qorong'i vinyetka va qizil yorug'lik (glow 0..1) qo'shadi."""
    img = frame.crop(CROP).convert("RGB").resize(OUT_SIZE, Image.LANCZOS)
    w, h = img.size
    vign = Image.new("L", (w, h), 0)
    vd = ImageDraw.Draw(vign)
    vd.ellipse([-w * 0.15, -h * 0.05, w * 1.15, h * 1.0], fill=255)
    vign = vign.filter(ImageFilter.GaussianBlur(60))
    img = Image.composite(img, Image.new("RGB", (w, h), (8, 8, 11)), vign)
    # chetdan qizil nur
    red = Image.new("RGB", (w, h), (193, 18, 31))
    edge = ImageChops.invert(vign).point(lambda p: int(p * (0.10 + 0.32 * glow)))
    img = Image.composite(red, img, edge)
    # yengil kino donadorligi: chizilgan qismlar rasm bilan bir butun ko'rinadi
    noise = Image.effect_noise((w, h), 9).convert("RGB")
    img = ImageChops.add(img, noise, scale=1, offset=-128)
    # ramka
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(int(90 + 110 * glow), 14, 24), width=2)
    return img


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else "assets/source.jpg"
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
    os.makedirs(out_dir, exist_ok=True)

    base = darken_beret(Image.open(src).convert("RGB"))
    base = add_crown(base)

    # tinch kadr
    idle = base.copy()
    idle.alpha_composite(mask_layer(base.size, None))
    finish(idle, 0.0).save(os.path.join(out_dir, "avatar_idle.png"))

    # gapirish kadrlari
    frames = 6
    for k in range(frames):
        wave = [0.5 + 0.5 * math.sin(k * 1.1 + i * 0.9) for i in range(9)]
        f = base.copy()
        f.alpha_composite(mask_layer(base.size, wave))
        glow = 0.55 + 0.45 * math.sin(k * math.pi / (frames / 2))
        finish(f, glow).save(os.path.join(out_dir, f"avatar_speak_{k}.png"))
    print("Tayyor:", out_dir)


if __name__ == "__main__":
    main()

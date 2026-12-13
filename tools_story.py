"""Hikoyadan video: inglizcha hikoya -> sahnalar -> rasm + ayol ovozi + subtitr -> mp4 (16:9)."""
import asyncio
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request

import paths

VOICE = "en-US-AriaNeural"      # ayol ovozi. Boshqa: en-US-JennyNeural, en-GB-SoniaNeural
W, H, FPS = 1280, 720, 25
STYLE = ("flat 2D cartoon cel-animation illustration, bold clean outlines, bright saturated colors, "
         "cheerful kid-friendly look, vivid well-lit scene, sharp focus, detailed painted background")
SHOTS = 2                        # har sahnaga nechta rasm (2 = ikki xil poza, silliq almashadi)
IMG_W, IMG_H = 1920, 1080        # tiniqlik uchun katta rasm so'raladi
MUSIC = True                     # yumshoq fon musiqasi
MAX_STORY = 20000                 # belgi (juda uzun hikoya soatlab render bo'ladi)

_announce = lambda msg: print(msg)
_state = {"title": "", "busy": False, "msg": "Hozir video yasalmayapti.", "out": "", "stop": False}


def set_announce(fn):
    global _announce
    _announce = fn


def status() -> str:
    return _state["msg"]


def stop() -> str:
    if _state["busy"]:
        _state["stop"] = True
        return "Video yasash to'xtatilmoqda."
    return "Hozir video yasalmayapti."


def out_dir() -> str:
    d = os.path.join(paths.app_dir(), "videolar")
    os.makedirs(d, exist_ok=True)
    return d


def _set(msg):
    _state["msg"] = msg
    print("[video]", msg)


def find_ffmpeg():
    p = shutil.which("ffmpeg")
    if p:
        return p
    local = os.path.join(paths.app_dir(), "ffmpeg.exe")
    if os.path.exists(local):
        return local
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "")[-400:])
    return r.stderr


def duration(ff, path) -> float:
    r = subprocess.run([ff, "-i", path], capture_output=True, text=True, errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", r.stderr or "")
    if not m:
        return 0.0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


# ---------------- sahnalarga bo'lish ----------------
def _simple_split(story):
    sents = re.split(r"(?<=[.!?])\s+", story.strip())
    scenes, cur = [], ""
    for s in sents:
        if cur and len(cur) + len(s) > 150:
            scenes.append(cur)
            cur = s
        else:
            cur = (cur + " " + s).strip()
    if cur:
        scenes.append(cur)
    return [{"text": t, "image": t[:300]} for t in scenes]


def _llm_prompts(scenes):
    """Matnni o'zgartirmaymiz; LLM faqat har sahna uchun rasm tavsifi, sarlavha va uslub beradi."""
    try:
        import cloud
    except Exception:
        return None
    system = ("You are a storyboard artist for a children's animated film. You get numbered story scenes. "
              "Return ONLY JSON: {\"title\": str, \"characters\": str, \"prompts\": [str, ...], \"prompts2\": [str, ...], \"effects\": [str, ...]}. "
              "'characters': one detailed look description of the main recurring characters (age, hair, clothes, colors), "
              "reused for consistency. 'prompts': exactly one vivid English image prompt per scene, in the same order, "
              "describing the characters, action, setting, mood, camera angle. No text or letters in the image. "
              "Describe the WHOLE scene with its environment as a wide or medium shot (characters small-to-medium in frame, detailed background). Never a face close-up or portrait. "
              "Write every prompt as a COLORFUL CARTOON ILLUSTRATION: vivid saturated colors, well lit even at night (glowing lamps, bright moon), never photographic. Avoid the words photo, realistic, cinematic, dark, eerie, horror. "
              "Show ONLY what each scene's own text describes: do not put a main character in scenes that do not mention one; landscapes, towns and statues scenes have no extra people. Giant statues/guardians must look like huge stone figures, much bigger than people. "
              "ALWAYS keep it child-friendly, cheerful and gentle: monsters/villains must look cute, silly or fluffy, never scary or gory. "
              "Also \"prompts2\": a second shot of the SAME moment, same characters and place, different pose or camera angle, still a wide or medium shot (like the next animation frame). "
              "Also add \"effects\": exactly one per scene, each one of snow, rain, embers, dust, fireflies, fog, none, "
              "chosen to match the scene's weather/atmosphere (embers for fire/battle, fireflies for magical night).")
    body = "\n".join(f"{i + 1}. {s['text']}" for i, s in enumerate(scenes))
    out = cloud.generate(body, system=system, max_tokens=6000)
    if not out:
        return None
    m = re.search(r"\{.*\}", out, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        pr = data.get("prompts") or []
        if len(pr) != len(scenes):
            return None
        chars = data.get("characters", "")
        fx = data.get("effects") or []
        for sc, e in zip(scenes, fx):
            if e in EFFECTS:
                sc["fx"] = e
        _state["title"] = (data.get("title") or "").strip()
        p2 = data.get("prompts2") or []
        suffix = f". Characters: {chars}" if chars else ""
        for k, sc in enumerate(scenes):
            if k < len(p2) and p2[k]:
                sc["image2"] = f"{p2[k]}{suffix}"
        return [f"{p}{suffix}" for p in pr]
    except Exception:
        return None


def split_scenes(story):
    story = re.sub(r"\s+", " ", story).strip()
    scenes = _simple_split(story)
    pr = _llm_prompts(scenes)
    if pr:
        for sc, p in zip(scenes, pr):
            sc["image"] = p
    return scenes


# ---------------- ovoz ----------------
def tts(text, path):
    """mp3 yozadi va so'zlar vaqtini qaytaradi: [(boshi, oxiri, so'z)] yoki None."""
    try:
        import voice  # sertifikat tuzatmasini ishlatadi
    except Exception:
        pass
    import edge_tts
    words = []

    async def go(kw):
        com = edge_tts.Communicate(text, VOICE, rate="-8%", **kw)
        with open(path, "wb") as f:
            async for ch in com.stream():
                if ch["type"] == "audio":
                    f.write(ch["data"])
                elif ch["type"] == "WordBoundary":
                    a = ch["offset"] / 1e7
                    words.append((a, a + ch["duration"] / 1e7, ch["text"]))
    try:
        asyncio.run(go({"boundary": "WordBoundary"}))
    except TypeError:
        words.clear()
        asyncio.run(go({}))
    return _restore_punct(text, words) if words else None


def _restore_punct(text, words):
    """Ovoz xizmati so'zlarni tinish belgilarsiz beradi; asl matndagi so'zlar bilan almashtiramiz."""
    orig = text.split()
    if len(orig) == len(words):
        return [(a, b, o) for (a, b, _), o in zip(words, orig)]
    norm = lambda x: re.sub(r"[^\w]", "", x.lower())
    out, j = [], 0
    for a, b, w in words:
        k = j
        while k < len(orig) and norm(orig[k]) != norm(w) and k - j < 3:
            k += 1
        if k < len(orig) and norm(orig[k]) == norm(w):
            out.append((a, b, orig[k]))
            j = k + 1
        else:
            out.append((a, b, w))
    return out


# ---------------- rasm ----------------
def _placeholder(prompt, seed, path):
    from PIL import Image, ImageDraw
    import random
    r = random.Random(seed)
    top = (r.randint(20, 80), r.randint(20, 80), r.randint(60, 140))
    bot = (r.randint(0, 40), r.randint(0, 40), r.randint(20, 60))
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    for y in range(H):
        k = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(top[i] * (1 - k) + bot[i] * k) for i in range(3)))
    im.save(path)


_last_good = {"path": None}


def gen_image(prompt, seed, path):
    from PIL import Image
    q = urllib.parse.quote("Cartoon illustration, " + prompt[:700] + ". Style: " + STYLE + ". Not a photo, not realistic. No text, no letters, no watermark")
    plans = [("flux", seed), ("flux", seed + 77), ("flux", seed + 191), ("turbo", seed), ("flux", seed + 5)]
    for attempt, (model, sd) in enumerate(plans):
        url = (f"https://image.pollinations.ai/prompt/{q}?width={IMG_W}&height={IMG_H}"
               f"&seed={sd}&model={model}&nologo=true&enhance=false&private=true")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "QoraShahzoda/1.0"})
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
            if len(data) > 8000:
                with open(path, "wb") as f:
                    f.write(data)
                im = Image.open(path).convert("RGB")
                w, h = im.size  # pastki-o'ng burchakdagi logoni qirqib tashlaymiz
                im = im.crop((0, 0, int(w * 0.88), int(h * 0.88))).resize((IMG_W, IMG_H), Image.LANCZOS)
                from PIL import ImageEnhance, ImageFilter
                im = ImageEnhance.Brightness(im).enhance(1.12)
                im = ImageEnhance.Color(im).enhance(1.25)
                im = ImageEnhance.Contrast(im).enhance(1.08)
                im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=80, threshold=3))
                im.save(path)
                _last_good["path"] = path
                time.sleep(3)  # bepul xizmat so'rovlarni tez-tez qabul qilmaydi
                return True
        except Exception:
            pass
        time.sleep(6 + attempt * 6)
    # rasm chiza olmadik: oldingi muvaffaqiyatli rasmni qayta ishlatamiz (qora fondan yaxshiroq)
    if _last_good["path"] and os.path.exists(_last_good["path"]):
        shutil.copy(_last_good["path"], path)
        return False
    _placeholder(prompt, seed, path)
    return False


# ---------------- subtitr ----------------
def sub_chunks(text, dur, words=None):
    """Subtitr bo'laklari [(boshi, oxiri, matn)]. words bo'lsa, ovoz bilan aniq sinxron."""
    if words:
        parts, cur = [], []
        for w in words:
            cur.append(w)
            line = " ".join(x[2] for x in cur)
            if len(line) > 38 or (w[2].endswith((".", "!", "?", ",", ";", ":")) and len(cur) >= 3):
                parts.append(cur)
                cur = []
        if cur:
            if parts and len(cur) <= 2:
                parts[-1].extend(cur)
            else:
                parts.append(cur)
        out = []
        for i, p in enumerate(parts):
            st = p[0][0]
            en = parts[i + 1][0][0] if i + 1 < len(parts) else max(p[-1][1], dur)
            out.append((st, en, " ".join(x[2] for x in p)))
        return out
    toks = text.split()
    parts, cur = [], []
    for w in toks:
        cur.append(w)
        if len(" ".join(cur)) > 38 or (w.endswith((".", "!", "?", ",")) and len(cur) > 3):
            parts.append(" ".join(cur))
            cur = []
    if cur:
        parts.append(" ".join(cur))
    total = sum(len(p) for p in parts) or 1
    out, t = [], 0.0
    for p in parts:
        d = dur * len(p) / total
        out.append((t, t + d, p))
        t += d
    return out


def _font(size):
    from PIL import ImageFont
    for f in ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


SUB_H = 190


def render_sub(text, path, big=False):
    """Katta, o'qilishi oson subtitr: yarim shaffof qora taglik ustida oq matn."""
    from PIL import Image, ImageDraw
    size = 66 if big else 50
    im = Image.new("RGBA", (W, SUB_H if not big else H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = _font(size)
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) > W - 200 and cur:
            lines.append(cur)
            cur = w
        else:
            cur = t
    lines.append(cur)
    lines = lines[:3]
    lh = int(size * 1.25)
    th = lh * len(lines)
    ih = im.size[1]
    y0 = (ih - th) // 2 if big else ih - th - 26
    widest = max(d.textlength(ln, font=f) for ln in lines)
    pad = 22
    box = ((W - widest) / 2 - pad, y0 - pad // 2, (W + widest) / 2 + pad, y0 + th + pad // 2)
    d.rounded_rectangle(box, radius=18, fill=(0, 0, 0, 150))
    y = y0
    for ln in lines:
        x = (W - d.textlength(ln, font=f)) / 2
        d.text((x, y), ln, font=f, fill=(255, 255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0, 255))
        y += lh
    im.save(path)


def _t(sec):
    ms = int(sec * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


# ---------------- sahna render ----------------
MODES = [  # (orqa fon, old qatlam): old qatlam tezroq siljiydi -> chuqurlik hissi
    ("z='min(zoom+0.0004,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
     "z='min(zoom+0.0008,1.22)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"),
    ("z='if(eq(on,0),1.12,max(zoom-0.0004,1.0))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
     "z='if(eq(on,0),1.22,max(zoom-0.0008,1.0))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"),
    ("z=1.1:x='(iw-iw/zoom)*on/{n}':y='ih/2-(ih/zoom/2)'",
     "z=1.18:x='(iw-iw/zoom)*on/{n}':y='ih/2-(ih/zoom/2)'"),
    ("z=1.1:x='(iw-iw/zoom)*(1-on/{n})':y='ih/2-(ih/zoom/2)'",
     "z=1.18:x='(iw-iw/zoom)*(1-on/{n})':y='ih/2-(ih/zoom/2)'"),
]

EFFECTS = ("snow", "rain", "embers", "dust", "fireflies", "fog", "none")
FLICKER = ("embers",)
PARALLAX = True
KEYWORDS = [
    ("snow", ("snow", "winter", "blizzard", "frost", "icy")),
    ("rain", ("rain", "storm", "thunder", "drizzle")),
    ("embers", ("fire", "flame", "torch", "battle", "fight", "burn", "spark", "dragon", "lava", "fought")),
    ("fireflies", ("night", "midnight", "moon", "forest", "magic", "glow", "star", "dark")),
    ("fog", ("fog", "mist", "shadow", "ghost", "haunt", "silent")),
    ("dust", ("dawn", "sun", "morning", "village", "desert", "road", "day")),
]


def pick_effect(text):
    t = text.lower()
    for name, words in KEYWORDS:
        if any(w in t for w in words):
            return name
    return "dust"


# ---------------- zarralar (qor, yomg'ir, uchqun...) ----------------
def make_particles(ff, kind, path, secs=6):
    """Qora fonda zarralar klipi (ekran bilan aralashtiriladi). Tsikl uzluksiz takrorlanadi."""
    import math
    import random
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    n = secs * FPS
    r = random.Random(kind)
    blur = 1.0
    parts = []
    if kind == "snow":
        for _ in range(150):
            parts.append(dict(x=r.uniform(0, W), y=r.uniform(0, H), k=r.choice((1, 1, 2, 2, 3)),
                              rad=r.uniform(1.5, 4.5), sw=r.uniform(8, 30), ph=r.uniform(0, 6.28),
                              c=r.randint(190, 255)))
    elif kind == "rain":
        for _ in range(240):
            parts.append(dict(x=r.uniform(0, W), y=r.uniform(0, H), k=r.choice((6, 7, 8)),
                              ln=r.uniform(14, 28), c=r.randint(110, 190)))
        blur = 0.6
    elif kind == "embers":
        for _ in range(90):
            parts.append(dict(x=r.uniform(0, W), y=r.uniform(0, H), k=-r.choice((1, 1, 2)),
                              rad=r.uniform(1.2, 3.2), sw=r.uniform(10, 40), ph=r.uniform(0, 6.28),
                              fl=r.choice((2, 3, 5))))
    elif kind == "fireflies":
        for _ in range(38):
            parts.append(dict(x=r.uniform(0, W), y=r.uniform(0, H), rad=r.uniform(2.5, 5),
                              ax=r.uniform(30, 90), ay=r.uniform(20, 60), ph=r.uniform(0, 6.28),
                              fl=r.choice((1, 2, 3))))
        blur = 3.0
    elif kind == "fog":
        for _ in range(9):
            parts.append(dict(x=r.uniform(0, W), y=r.uniform(H * 0.35, H), k=r.choice((1, -1)),
                              rad=r.uniform(160, 320), c=r.randint(55, 85)))
        blur = 55.0
    else:  # dust
        for _ in range(90):
            parts.append(dict(x=r.uniform(0, W), y=r.uniform(0, H), kx=r.choice((1, 1, 2)),
                              ky=r.choice((-1, 1)), rad=r.uniform(1.0, 2.6), ph=r.uniform(0, 6.28),
                              c=r.randint(120, 190)))
    cmd = [ff, "-y", "-hide_banner", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
           "-pix_fmt", "yuv420p", path]
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        for fr in range(n):
            tt = fr / n  # 0..1 (tsikl)
            im = Image.new("RGB", (W, H), (0, 0, 0))
            d = ImageDraw.Draw(im)
            for p in parts:
                if kind == "snow":
                    y = (p["y"] + p["k"] * H * tt) % H
                    x = (p["x"] + p["sw"] * math.sin(2 * math.pi * tt + p["ph"])) % W
                    c = p["c"]
                    d.ellipse([x - p["rad"], y - p["rad"], x + p["rad"], y + p["rad"]], fill=(c, c, c))
                elif kind == "rain":
                    y = (p["y"] + p["k"] * H * tt) % H
                    x = (p["x"] - 0.25 * p["k"] * H * tt) % W
                    c = p["c"]
                    d.line([x, y, x - p["ln"] * 0.25, y - p["ln"]], fill=(c, c, min(255, c + 30)), width=1)
                elif kind == "embers":
                    y = (p["y"] + p["k"] * H * tt) % H
                    x = (p["x"] + p["sw"] * math.sin(2 * math.pi * tt + p["ph"])) % W
                    b = 0.55 + 0.45 * math.sin(2 * math.pi * p["fl"] * tt + p["ph"])
                    d.ellipse([x - p["rad"], y - p["rad"], x + p["rad"], y + p["rad"]],
                              fill=(int(255 * b), int(140 * b), int(40 * b)))
                elif kind == "fireflies":
                    x = (p["x"] + p["ax"] * math.sin(2 * math.pi * tt + p["ph"])) % W
                    y = (p["y"] + p["ay"] * math.sin(4 * math.pi * tt + p["ph"])) % H
                    b = max(0.0, math.sin(2 * math.pi * p["fl"] * tt + p["ph"])) ** 2
                    d.ellipse([x - p["rad"], y - p["rad"], x + p["rad"], y + p["rad"]],
                              fill=(int(230 * b), int(255 * b), int(120 * b)))
                elif kind == "fog":
                    x = (p["x"] + p["k"] * W * tt) % W
                    for dx in (-W, 0, W):
                        d.ellipse([x + dx - p["rad"], p["y"] - p["rad"] * 0.45,
                                   x + dx + p["rad"], p["y"] + p["rad"] * 0.45], fill=(p["c"],) * 3)
                else:
                    x = (p["x"] + p["kx"] * W * tt) % W
                    y = (p["y"] + p["ky"] * H * tt + 25 * math.sin(2 * math.pi * tt + p["ph"])) % H
                    c = p["c"]
                    d.ellipse([x - p["rad"], y - p["rad"], x + p["rad"], y + p["rad"]], fill=(c, c - 10, c - 30))
            if blur:
                im = im.filter(ImageFilter.GaussianBlur(blur))
            pr.stdin.write(np.asarray(im).tobytes())
    finally:
        try:
            pr.stdin.close()
        except Exception:
            pass
        pr.wait()
    if pr.returncode != 0:
        raise RuntimeError("zarra klipi yasalmadi")


_pcache = {}


def particles_for(ff, kind, work):
    if kind in ("none", None):
        return None
    if kind not in _pcache or not os.path.exists(_pcache[kind]):
        p = os.path.join(work, f"fx_{kind}.mp4")
        try:
            make_particles(ff, kind, p)
        except Exception:
            return None
        _pcache[kind] = p
    return _pcache[kind]


def make_mask(path):
    """Old qatlam uchun yumshoq niqob: tepasi shaffof, pastki qismi ko'rinadi."""
    from PIL import Image
    im = Image.new("L", (W, H))
    px = im.load()
    for y in range(H):
        k = min(1.0, max(0.0, (y - H * 0.38) / (H * 0.30)))
        v = int(255 * k)
        for x in range(W):
            px[x, y] = v
    im.save(path)


def silence(ff, path, secs):
    _run([ff, "-y", "-hide_banner", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
          "-t", f"{secs:.2f}", "-c:a", "libmp3lame", path])


def render_scene(ff, img, audio, subs, idx, out, work, pre=0.5, post=1.1, big=False, effect="none"):
    """img: bitta rasm yoki rasmlar ro'yxati (silliq almashadi). subs vaqtlari audio boshiga nisbatan."""
    imgs = img if isinstance(img, (list, tuple)) else [img]
    if big:
        imgs = imgs[:1]
    dur = duration(ff, audio) + pre + post
    ov = 0.15 if len(imgs) > 1 else 0.0
    seg = (dur - ov * (len(imgs) - 1)) / len(imgs)
    inputs = []
    k = 0
    use_par = PARALLAX and not big
    streams = []
    fc = ""
    for i, ip in enumerate(imgs):
        L = seg + (ov if i < len(imgs) - 1 else 0.0) + (ov if i > 0 else 0.0)
        n = max(2, int(L * FPS) + 1)
        bgm, fgm = MODES[(idx + i) % len(MODES)]
        bgm, fgm = bgm.replace("{n}", str(n)), fgm.replace("{n}", str(n))
        inputs += ["-i", ip]
        vi = k
        k += 1
        if use_par:
            mp = os.path.join(work, "mask.png")
            if not os.path.exists(mp):
                make_mask(mp)
            inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{L + 0.5:.2f}", "-i", mp]
            mi = k
            k += 1
            fc += (f"[{vi}:v]scale=2560:1440:flags=lanczos,split=2[b{i}][f{i}];"
                   f"[b{i}]zoompan={bgm}:d={n}:s={W}x{H}:fps={FPS}[bg{i}];"
                   f"[f{i}]zoompan={fgm}:d={n}:s={W}x{H}:fps={FPS},format=yuva420p[fg0{i}];"
                   f"[{mi}:v]format=gray[m{i}];[fg0{i}][m{i}]alphamerge[fg{i}];"
                   f"[bg{i}][fg{i}]overlay=0:0:shortest=1,format=yuv420p[s{i}];")
        else:
            fc += f"[{vi}:v]scale=2560:1440:flags=lanczos,zoompan={bgm}:d={n}:s={W}x{H}:fps={FPS},format=yuv420p[s{i}];"
        streams.append(f"s{i}")
    audio_i = k
    inputs += ["-i", audio]
    k += 1
    last = streams[0]
    for i in range(1, len(streams)):
        off = seg * i + ov * (i - 1)
        fc += f"[{last}][{streams[i]}]xfade=transition=fade:duration={ov:.2f}:offset={off:.2f}[x{i}];"
        last = f"x{i}"
    fxp = None if big else particles_for(ff, effect, work)
    if effect in FLICKER and not big:
        fc += f"[{last}]eq=brightness='0.025*sin(2*PI*t*3.1)+0.015*sin(2*PI*t*7.7)':eval=frame[vf];"
        last = "vf"
    if fxp:
        inputs += ["-stream_loop", "-1", "-i", fxp]
        fi = k
        k += 1
        fc += (f"[{fi}:v]fps={FPS},scale={W}:{H}[fx];"
               f"[{last}]format=gbrp[vb];[fx]format=gbrp[fxg];"
               f"[vb][fxg]blend=all_mode=screen:shortest=1,format=yuv420p[vp];")
        last = "vp"
    oy = 0 if big else H - SUB_H
    for j, (a, b, txt) in enumerate(subs):
        p = os.path.join(work, f"sub_{idx}_{j}_{int(big)}.png")
        render_sub(txt, p, big)
        inputs += ["-i", p]
        fc += f"[{last}][{k}:v]overlay=0:{oy}:enable='between(t,{a + pre:.2f},{b + pre:.2f})'[v{j + 1}];"
        last = f"v{j + 1}"
        k += 1
    fc += f"[{last}]unsharp=5:5:0.7:5:5:0.0,fade=t=in:st=0:d=0.3,fade=t=out:st={dur - 0.3:.2f}:d=0.3[vout]"
    ms = int(pre * 1000)
    fc += f";[{audio_i}:a]adelay={ms}|{ms},apad,atrim=0:{dur:.2f}[aout]"
    cmd = [ff, "-y", "-hide_banner", *inputs, "-filter_complex", fc, "-map", "[vout]", "-map", "[aout]",
           "-t", f"{dur:.2f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", out]
    _run(cmd)
    return dur


def add_music(ff, src, dst, total):
    """Yumshoq fon musiqasi (ffmpeg o'zi yasaydi), ovoz ostida past balandlikda."""
    fc = ("[1:a][2:a][3:a]amix=inputs=3:normalize=0,lowpass=f=600,tremolo=f=0.15:d=0.5,volume=0.07,"
          f"afade=t=in:d=3,afade=t=out:st={max(0, total - 4):.1f}:d=4[m];"
          "[0:a][m]amix=inputs=2:duration=first:normalize=0[a]")
    _run([ff, "-y", "-hide_banner", "-i", src,
          "-f", "lavfi", "-i", f"sine=f=110:d={total + 2:.1f}",
          "-f", "lavfi", "-i", f"sine=f=164.8:d={total + 2:.1f}",
          "-f", "lavfi", "-i", f"sine=f=220:d={total + 2:.1f}",
          "-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
          "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", dst])


def concat(ff, parts, out, work):
    lst = os.path.join(work, "list.txt")
    with open(lst, "w", encoding="utf-8") as f:
        for p in parts:
            f.write("file '" + p.replace("\\", "/").replace("'", "'\\''") + "'\n")
    _run([ff, "-y", "-hide_banner", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy",
          "-movflags", "+faststart", out])


# ---------------- asosiy ----------------
def build(story, voice=None, tts_fn=None, img_fn=None, name=None):
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg topilmadi")
    tts_fn = tts_fn or tts
    img_fn = img_fn or gen_image
    stamp = name or time.strftime("hikoya_%Y%m%d_%H%M%S")
    work = os.path.join(out_dir(), stamp + "_ish")
    os.makedirs(work, exist_ok=True)
    _state["title"] = ""
    _set("Hikoya sahnalarga bo'linmoqda...")
    scenes = split_scenes(story)
    total = len(scenes)
    title = _state.get("title") or ""
    parts, srt, t0 = [], [], 0.0
    first_img = last_img = None

    def card(label, text, imgp, k, secs):
        nonlocal t0
        sil = os.path.join(work, f"sil{k}.mp3")
        silence(ff, sil, secs)
        vp = os.path.join(work, f"card{k}.mp4")
        d = render_scene(ff, imgp, sil, [(0.2, secs - 0.2, text)], k, vp, work, pre=0.0, post=0.0, big=True)
        parts.append(vp)
        t0 += d

    for i, sc in enumerate(scenes):
        if _state["stop"]:
            raise RuntimeError("to'xtatildi")
        _set(f"{i + 1}/{total}-sahna tayyorlanmoqda...")
        a = os.path.join(work, f"a{i}.mp3")
        im = os.path.join(work, f"i{i}.png")
        words = tts_fn(sc["text"], a)
        img_fn(sc["image"], 1000 + i, im)
        ims = [im]
        if SHOTS >= 2:
            im2 = os.path.join(work, f"i{i}b.png")
            img_fn(sc.get("image2") or sc["image"] + ", different pose and camera angle, next moment", 1000 + i, im2)
            ims.append(im2)
        first_img = first_img or im
        last_img = im
        if i == 0 and title:
            card("title", title, im, 900, 3.5)
        vp = os.path.join(work, f"s{i}.mp4")
        ad = max(1.0, duration(ff, a))
        chunks = sub_chunks(sc["text"], ad, words)
        d = render_scene(ff, ims, a, chunks, i, vp, work, effect=sc.get("fx") or pick_effect(sc["text"]))
        parts.append(vp)
        for (x, y, txt) in chunks:
            srt.append((t0 + 0.5 + x, t0 + 0.5 + y, txt))
        t0 += d
    card("end", "The End", last_img, 901, 3.5)
    _set("Sahnalar birlashtirilmoqda...")
    out = os.path.join(out_dir(), stamp + ".mp4")
    if MUSIC:
        raw = os.path.join(work, "raw.mp4")
        concat(ff, parts, raw, work)
        try:
            add_music(ff, raw, out, t0)
        except Exception:
            shutil.copy(raw, out)
    else:
        concat(ff, parts, out, work)
    with open(os.path.join(out_dir(), stamp + "_subtitr.txt"), "w", encoding="utf-8") as f:
        for k, (x, y, txt) in enumerate(srt, 1):
            f.write(f"{k}\n{_t(x)} --> {_t(y)}\n{txt}\n\n")
    shutil.rmtree(work, ignore_errors=True)
    return out, t0, total


def _worker(story):
    try:
        out, secs, n = build(story)
        _state["out"] = out
        _set(f"Video tayyor: {out}")
        _announce(f"Video tayyor. {n} ta sahna, taxminan {int(secs // 60)} daqiqa {int(secs % 60)} soniya. "
                  f"Fayl videolar papkasida.")
        try:
            if os.name == "nt":
                os.startfile(os.path.dirname(out))
        except Exception:
            pass
    except Exception as e:
        _set(f"Video yasab bo'lmadi: {e}")
        _announce("Video yasab bo'lmadi: " + str(e)[:150])
    finally:
        _state["busy"] = False
        _state["stop"] = False


def start(story, voice=None) -> str:
    story = (story or "").strip()
    if len(story) < 40:
        return "Hikoya juda qisqa. Kamida bir necha gap yozing."
    if _state["busy"]:
        return "Hozir boshqa video yasalmoqda. Holatini so'rang."
    if not find_ffmpeg():
        return "ffmpeg topilmadi. Terminalda: pip install imageio-ffmpeg"
    story = story[:MAX_STORY]
    _state["busy"] = True
    _state["stop"] = False
    threading.Thread(target=_worker, args=(story,), daemon=True).start()
    return "Video yasashni boshladim. Bir necha daqiqa ketadi, tayyor bo'lgach aytaman."

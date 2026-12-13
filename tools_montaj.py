"""Qora Shahzoda: video montaj (CapCut o'rniga) - klip/rasmlarni birlashtirish, ovoz, subtitr, musiqa.
Papka: data\\montaj_in  (shu yerga video va rasmlarni tashlang; tartib = fayl nomi bo'yicha)
Buyruq: "videolarimni birlashtir" / "montaj qil: matn..." / "reels yasa: matn..."
"""
import os, re, glob, shutil, threading, time, math
import paths
import tools_story as ts

VOICE = "uz-UZ-MadinaNeural"     # ovoz (Sardor: uz-UZ-SardorNeural). Ingliz: en-US-AriaNeural
IMG_SEC = 4.0                    # rasm necha soniya turadi (matn bo'lmasa)
MAX_CLIP = 8.0                   # video klip eng ko'pi bilan (matn bo'lmasa)
MUSIC = True
VEXT = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv")
IEXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")

_state = {"busy": False, "msg": "Montaj yasalmayapti.", "out": ""}
_announce = lambda m: print(m)


def set_announce(fn):
    global _announce
    _announce = fn


def status():
    return _state["msg"]


def in_dir():
    d = os.path.join(paths.app_dir(), "data", "montaj_in")
    os.makedirs(d, exist_ok=True)
    return d


def _set(m):
    _state["msg"] = m
    print("[montaj]", m)


def media():
    fs = [f for f in sorted(glob.glob(os.path.join(in_dir(), "*")), key=lambda p: p.lower())
          if f.lower().endswith(VEXT + IEXT)]
    return fs


def _split_parts(text, n):
    """Matnni n bo'lakka (gaplar bo'yicha, taxminan teng) bo'ladi."""
    sents = [s.strip() for s in re.split(r"(?<=[.!?…])\s+|\n+", text) if s.strip()]
    if not sents:
        return []
    n = max(1, min(n, len(sents)))
    total = sum(len(s) for s in sents)
    parts, cur, acc, goal = [], [], 0, total / n
    for s in sents:
        cur.append(s); acc += len(s)
        if acc >= goal * (len(parts) + 1) and len(parts) < n - 1:
            parts.append(" ".join(cur)); cur = []
    if cur:
        parts.append(" ".join(cur))
    return parts


def _sub_png(text, path, W, H):
    from PIL import Image, ImageDraw
    vertical = H > W
    size = int(W * (0.062 if vertical else 0.034))
    f = ts._font(size)
    im = Image.new("RGBA", (W, int(H * (0.30 if vertical else 0.20))), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) > W * 0.86 and cur:
            lines.append(cur); cur = w
        else:
            cur = t
    lines.append(cur)
    lines = lines[:4]
    lh = int(size * 1.28); th = lh * len(lines); y0 = im.size[1] - th - int(H * 0.05)
    widest = max(d.textlength(l, font=f) for l in lines); pad = int(size * .4)
    d.rounded_rectangle(((W - widest) / 2 - pad, y0 - pad / 2, (W + widest) / 2 + pad, y0 + th + pad / 2),
                        radius=int(size * .4), fill=(0, 0, 0, 150))
    y = y0
    for l in lines:
        d.text(((W - d.textlength(l, font=f)) / 2, y), l, font=f, fill=(255, 255, 255, 255),
               stroke_width=max(2, size // 20), stroke_fill=(0, 0, 0, 255))
        y += lh
    im.save(path)
    return im.size[1]


def _chunks(text, dur, per=6):
    ws = text.split()
    cs = [" ".join(ws[i:i + per]) for i in range(0, len(ws), per)] or [text]
    tot = sum(len(c) for c in cs) or 1
    out, t = [], 0.0
    for c in cs:
        d = dur * len(c) / tot
        out.append((t, t + d, c)); t += d
    return out


def _vf(W, H, fps, vertical):
    # fon: xira kattalashtirilgan nusxa, old: to'liq sig'adigan
    return (f"split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=25:5,"
            f"eq=brightness=-0.12[bg];[b]scale={W}:{H}:force_original_aspect_ratio=decrease,setsar=1[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,fps={fps},format=yuv420p")


def _fx(W, H, T0, B, off, style):
    """Ritmga moslangan effektlar: har zarbada yaqinlashish (puls), 4 zarbada yorug' chaqnash, rang berish, vinyetka."""
    o = (T0 - off) % (4 * B)
    amp = 0.055 if style == "energik" else 0.03
    p = f"exp(-9*mod(t+{o:.4f},{B:.4f}))"
    f = (f"scale=w='trunc({W}*(1+{amp}*{p})/2)*2':h='trunc({H}*(1+{amp}*{p})/2)*2':eval=frame,crop={W}:{H},"
         f"eq=contrast=1.07:saturation={1.25 if style == 'energik' else 1.08}:gamma=0.97,"
         f"eq=brightness='{0.20 if style == 'energik' else 0.10}*exp(-11*mod(t+{o:.4f},{4 * B:.4f}))':eval=frame,"
         f"vignette=PI/5:eval=init")
    return f


def _make_clip(ff, src, dur, out, W, H, fps, subs, work, idx, T0=0.0, B=0.5, off=0.0, style="energik", first=False):
    """Bitta klipni bir xil formatga keltiradi: ritm effekti, subtitr, kesish chaqnashi."""
    is_img = src.lower().endswith(IEXT)
    base = _vf(W, H, fps, H > W)
    if is_img:
        inp = ["-loop", "1", "-t", f"{dur:.2f}", "-i", src]
        # sekin yaqinlashish yoki uzoqlashish (navbat bilan)
        zexpr = "1+0.0009*on" if idx % 2 == 0 else "1.12-0.0009*on"
        vf = (f"scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},"
              f"zoompan=z='{zexpr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={fps},"
              f"format=yuv420p")
        fc = f"[0:v]{vf}[v0]"
    else:
        inp = ["-stream_loop", "-1", "-t", f"{dur:.2f}", "-i", src]
        fc = f"[0:v]{base}[v0]"
    fc += f";[v0]{_fx(W, H, T0, B, off, style)}[v]"
    n = 1
    last = "[v]"
    for k, (a, b, txt) in enumerate(subs):
        png = os.path.join(work, f"s{idx}_{k}.png")
        sh = _sub_png(txt, png, W, H)
        inp += ["-loop", "1", "-t", f"{dur:.2f}", "-i", png]
        fc += (f";{last}[{n}:v]overlay=0:{H - sh}:enable='between(t,{a:.2f},{b:.2f})'[o{n}]")
        last = f"[o{n}]"; n += 1
    inp += ["-f", "lavfi", "-t", f"{dur:.2f}", "-i", "anullsrc=r=44100:cl=stereo"]
    # kesish joyida oq chaqnash (birinchi klip qoradan ochiladi)
    fin = "fade=t=in:d=0.35" if first else "fade=t=in:d=0.10:color=white"
    fc += f";{last}{fin}[vv]"
    ts._run([ff, "-y", "-hide_banner", *inp, "-filter_complex", fc, "-map", "[vv]", "-map", f"{n}:a",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-shortest", out])


def build(text="", vertical=False, tts_fn=None, name=None, style="energik", music=True):
    ff = ts.find_ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg topilmadi")
    files = media()
    if not files:
        raise RuntimeError("data\\montaj_in papkasi bo'sh. Video yoki rasmlarni shu yerga tashlang.")
    W, H = (1080, 1920) if vertical else (1920, 1080)
    fps = 30
    work = os.path.join(paths.app_dir(), "data", "_montaj_tmp")
    shutil.rmtree(work, ignore_errors=True); os.makedirs(work)
    parts = _split_parts(text, len(files)) if text.strip() else []
    tts_fn = tts_fn or (lambda t, p: _tts(t, p))
    # musiqa: foydalanuvchining musiqasi (data\musiqa) bo'lsa o'sha, bo'lmasa kodda yasaladi
    import tools_music
    user_music = _user_music()
    if user_music:
        bpm, off = tools_music.analyze(ff, user_music)
        _set(f"Musiqa: {os.path.basename(user_music)} ({bpm:.0f} BPM)")
    else:
        bpm, off = tools_music.BPM_OF.get(style, 124), 0.0
    B = 60.0 / bpm
    clips, total = [], 0.0
    for i, src in enumerate(files):
        _set(f"Klip {i + 1}/{len(files)} tayyorlanmoqda…")
        voice_path, subs = None, []
        part = parts[i] if i < len(parts) else ""
        if part:
            voice_path = os.path.join(work, f"v{i}.mp3")
            tts_fn(part, voice_path)
            raw_dur = ts.duration(ff, voice_path) + 0.5
            dur = max(2 * B, math.ceil(raw_dur / B) * B)      # zarbaga qadar yaxlitlash: kesishlar ritmda tushadi
            subs = _chunks(part, raw_dur - 0.5)
        else:
            if src.lower().endswith(IEXT):
                dur = IMG_SEC
            else:
                dur = min(MAX_CLIP, ts.duration(ff, src) or MAX_CLIP)
            dur = max(2 * B, round(dur / (2 * B)) * 2 * B)    # 2 zarba karrali
        if src.lower().endswith(IEXT):   # rasm: haqiqiy formati qanday bo'lmasin, PNG ga o'tkazamiz
            try:
                from PIL import Image, ImageOps
                im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
                im.thumbnail((3000, 3000))
                png = os.path.join(work, f"img{i}.png")
                im.save(png)
                src = png
            except Exception as e:
                raise RuntimeError(f"Rasm ochilmadi ({os.path.basename(src)}): {e}")
        out = os.path.join(work, f"c{i}.mp4")
        _make_clip(ff, src, dur, out, W, H, fps, subs, work, i, T0=total, B=B, off=off, style=style, first=(i == 0))
        if voice_path:   # ovozni klipga qo'shish
            out2 = os.path.join(work, f"cv{i}.mp4")
            ts._run([ff, "-y", "-hide_banner", "-i", out, "-i", voice_path, "-filter_complex",
                     "[1:a]adelay=200|200,apad[a]", "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                     "-c:a", "aac", "-b:a", "160k", "-shortest", out2])
            out = out2
        clips.append(out); total += dur
    name = name or time.strftime("montaj_%Y%m%d_%H%M%S") + ("_reels" if vertical else "")
    final = os.path.join(ts.out_dir(), name + ".mp4")
    raw = os.path.join(work, "all.mp4")
    ts.concat(ff, clips, raw, work)
    if music:
        _set("Musiqa qo'shilmoqda…")
        if user_music:
            mpath = user_music
        else:
            mpath = os.path.join(work, "music.wav")
            tools_music.synth(mpath, total, style)
        vol = 0.20 if parts else 0.9
        fc = (f"[1:a]aformat=channel_layouts=stereo,volume={vol},afade=t=in:d=1.5,afade=t=out:st={max(0, total - 3):.1f}:d=3[m];"
              "[0:a]aformat=channel_layouts=stereo[v0];[v0][m]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]")
        ts._run([ff, "-y", "-hide_banner", "-i", raw, "-stream_loop", "-1", "-i", mpath, "-filter_complex", fc,
                 "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                 "-t", f"{total:.2f}", "-movflags", "+faststart", final])
    else:
        shutil.copy(raw, final)
    shutil.rmtree(work, ignore_errors=True)
    return final, total, len(files)


def _user_music():
    d = os.path.join(paths.app_dir(), "data", "musiqa")
    os.makedirs(d, exist_ok=True)
    fs = sorted(glob.glob(os.path.join(d, "*")), key=os.path.getmtime, reverse=True)
    fs = [f for f in fs if f.lower().endswith((".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"))]
    return fs[0] if fs else None


def _tts(text, path):
    import asyncio
    try:
        import voice  # noqa
    except Exception:
        pass
    import edge_tts

    async def go():
        await edge_tts.Communicate(text, VOICE).save(path)
    asyncio.run(go())


def _worker(text, vertical, style="energik", music=True):
    try:
        out, secs, n = build(text, vertical, style=style, music=music)
        _state["out"] = out
        _set(f"Video tayyor: {out}")
        _announce(f"Montaj tayyor. {n} ta klip, {int(secs // 60)} daqiqa {int(secs % 60)} soniya. Videolar papkasida.")
        try:
            if os.name == "nt":
                os.startfile(os.path.dirname(out))
        except Exception:
            pass
    except Exception as e:
        _set(f"Montaj yasab bo'lmadi: {e}")
        _announce("Montaj yasab bo'lmadi: " + str(e)[:150])
    finally:
        _state["busy"] = False


def start(text="", vertical=False, style="energik", music=True):
    if _state["busy"]:
        return "Hozir montaj yasalmoqda. Holatini so'rang."
    if not ts.find_ffmpeg():
        return "ffmpeg topilmadi. Terminalda: pip install imageio-ffmpeg"
    if not media():
        try:
            if os.name == "nt":
                os.startfile(in_dir())
        except Exception:
            pass
        return "Montaj uchun video yoki rasmlarni data\\montaj_in papkasiga tashlang (papkani ochdim), keyin yana ayting."
    _state["busy"] = True
    threading.Thread(target=_worker, args=(text, vertical, style, music), daemon=True).start()
    return (f"Montajni boshladim ({len(media())} ta fayl, {'vertikal 9:16' if vertical else 'gorizontal 16:9'}, "
            f"musiqa: {'sizniki' if _user_music() else style}). Tayyor bo'lgach aytaman.")


def clear():
    n = 0
    for f in media():
        try:
            os.remove(f); n += 1
        except OSError:
            pass
    return f"Montaj ro'yxati tozalandi ({n} ta fayl o'chirildi)." if n else "Montaj ro'yxati allaqachon bo'sh."


def listing():
    fs = media()
    if not fs:
        return "Montaj ro'yxati bo'sh. Video yoki rasmlarni oynaga tashlang."
    return f"Montaj ro'yxatida {len(fs)} ta fayl: " + ", ".join(os.path.basename(f) for f in fs[:8]) + (" …" if len(fs) > 8 else "")


def clear_music():
    d = os.path.join(paths.app_dir(), "data", "musiqa")
    n = 0
    for f in glob.glob(os.path.join(d, "*")):
        try:
            os.remove(f); n += 1
        except OSError:
            pass
    return "Sizning musiqangiz o'chirildi. Endi Qora o'zi musiqa yasaydi." if n else "Sizning musiqangiz yo'q, Qora o'zi yasaydi."

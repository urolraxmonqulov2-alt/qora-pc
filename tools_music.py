"""Qora Shahzoda: musiqa yasash (kodda sintez) va musiqa ritmini (BPM) aniqlash. Montaj effektlari shu ritmga moslanadi."""
import os, wave, subprocess
import numpy as np

SR = 44100
BPM_OF = {"energik": 124, "kino": 78, "sokin": 90}
NOTE = {"A": 55.0, "F": 43.65, "C": 65.41, "G": 49.0, "D": 36.71, "E": 41.2, "B": 61.74}


def _env(n, dec):
    return np.exp(-np.arange(n) / (SR * dec))


def _noise(n, rng):
    return rng.standard_normal(n)


def _add(buf, start, sig, gain=1.0):
    s = int(start * SR)
    if s >= len(buf):
        return
    e = min(len(buf), s + len(sig))
    buf[s:e] += sig[:e - s] * gain


def synth(path, total, style="energik", seed=7):
    """Qaytaradi: (bpm, offset=0). path ga stereo WAV yozadi."""
    rng = np.random.default_rng(seed)
    bpm = {"energik": 124, "kino": 78, "sokin": 90}.get(style, 124)
    B = 60.0 / bpm
    n = int((total + 2) * SR)
    L = np.zeros(n); R = np.zeros(n)
    prog = [("A", [0, 3, 7]), ("F", [0, 4, 7]), ("C", [0, 4, 7]), ("G", [0, 4, 7])]
    beats = int((total + 2) / B) + 1
    # nay: kick, clap, hat
    kn = int(.32 * SR); tk = np.arange(kn) / SR
    kick = np.sin(2 * np.pi * (45 * tk + 90 * (1 - np.exp(-tk * 30)) / 30)) * _env(kn, .12)
    cn = int(.18 * SR); clap = _noise(cn, rng); clap = np.diff(clap, prepend=0) * _env(cn, .05)
    hn = int(.06 * SR); hat = np.diff(_noise(hn, rng), prepend=0) * _env(hn, .012)
    for b in range(beats):
        t = b * B; bar = (b // 4) % 4; root, ch = prog[bar]; f0 = NOTE[root]
        if style == "energik":
            _add(L, t, kick, .9); _add(R, t, kick, .9)
            if b % 2 == 1:
                _add(L, t, clap, .35); _add(R, t, clap, .35)
            for h in (0.5,):
                _add(L, t + h * B, hat, .30); _add(R, t + h * B, hat, .22)
            # bas: sakkizlik
            for k in (0.0, 0.5):
                tt = t + k * B; ln = int(B * .45 * SR); x = np.arange(ln) / SR
                bass = np.sin(2 * np.pi * f0 * 2 * x) + .4 * np.sin(2 * np.pi * f0 * 4 * x)
                _add(L, tt, bass * _env(ln, .22) * .45, 1); _add(R, tt, bass * _env(ln, .22) * .45, 1)
            # arpeggio: o'n oltilik
            for k in range(4):
                semi = ch[(b * 4 + k) % 3] + (12 if (b * 4 + k) % 8 > 3 else 0)
                f = f0 * 4 * 2 ** (semi / 12); ln = int(B / 4 * 1.6 * SR); x = np.arange(ln) / SR
                a = (np.sin(2 * np.pi * f * x) + .3 * np.sin(2 * np.pi * 2 * f * x)) * _env(ln, .09)
                pan = .5 + .4 * np.sin(b + k)
                _add(L, t + k * B / 4, a * .16 * (1 - pan), 1); _add(R, t + k * B / 4, a * .16 * pan, 1)
        else:  # kino / sokin: yumshoq nog'ora va keng akkord
            if b % 4 == 0:
                _add(L, t, kick, .6); _add(R, t, kick, .6)
            if b % 4 == 2:
                _add(L, t, hat, .25); _add(R, t, hat, .25)
        # pad (har taktda)
        if b % 4 == 0:
            ln = int(4 * B * SR); x = np.arange(ln) / SR
            env = np.minimum(1, x / .8) * np.minimum(1, (4 * B - x) / .8)
            for sm in ch:
                f = f0 * 4 * 2 ** (sm / 12)
                for det, ch_ in ((-0.4, L), (0.4, R)):
                    s = np.sin(2 * np.pi * (f + det) * x) + .25 * np.sin(2 * np.pi * 2 * f * x)
                    _add(ch_, t, s * env * (.07 if style == "energik" else .12), 1)
            if style != "energik":   # kino: past ildiz ovozi
                bs = np.sin(2 * np.pi * f0 * x) * env * .25; _add(L, t, bs, 1); _add(R, t, bs, 1)
    # oxirida to'liq silliq pasayish, soft clip
    m = np.stack([L, R], 1)[: int(total * SR + SR)]
    fi = int(2 * SR); fo = int(3 * SR)
    m[:fi] *= np.linspace(0, 1, fi)[:, None]; m[-fo:] *= np.linspace(1, 0, fo)[:, None]
    m = np.tanh(m / (np.max(np.abs(m)) + 1e-9) * 1.6) * .85
    pcm = (m * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
    return bpm, 0.0


def analyze(ff, path):
    """Tayyor musiqa ritmi: (bpm, birinchi zarba vaqti). Xato bo'lsa (120, 0)."""
    try:
        sr = 11025
        raw = subprocess.run([ff, "-v", "error", "-i", path, "-t", "90", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                             capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        x = np.frombuffer(raw, dtype="<f4")
        if len(x) < sr * 8:
            return 120.0, 0.0
        hop = 256
        nfr = len(x) // hop
        e = np.sqrt((x[: nfr * hop].reshape(nfr, hop) ** 2).mean(1))
        on = np.maximum(0, np.diff(e, prepend=e[0]))
        on = on - np.convolve(on, np.ones(20) / 20, "same"); on = np.maximum(on, 0)
        fps = sr / hop
        ac = np.correlate(on, on, "full")[len(on) - 1:]
        lo, hi = int(fps * 60 / 170), int(fps * 60 / 75)
        lag = lo + int(np.argmax(ac[lo:hi]))
        bpm = 60 * fps / lag
        while bpm < 90:
            bpm *= 2
        while bpm > 150:
            bpm /= 2
        B = 60 / bpm; step = int(round(B * fps))
        best, off = -1, 0
        for o in range(max(1, step)):
            sc = on[o::max(1, step)].sum()
            if sc > best:
                best, off = sc, o
        return float(bpm), off / fps
    except Exception:
        return 120.0, 0.0

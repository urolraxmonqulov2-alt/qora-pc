"""Ovoz faylidan lab harakati ma'lumotini chiqaradi: har 20 ms uchun balandlik (env) va chastota markazi (cen).
Oyna shu ma'lumot bo'yicha og'izni ovozga aniq mos ochadi."""
import subprocess
import numpy as np

FPS = 50


def analyze(ffmpeg, path):
    """Qaytaradi: {"fps":50,"env":[0..100],"cen":[0..100],"dur":soniya} yoki None."""
    try:
        sr = 16000
        raw = subprocess.run([ffmpeg, "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                             capture_output=True, timeout=30,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        x = np.frombuffer(raw, dtype="<f4")
        if len(x) < sr // 5:
            return None
        hop = sr // FPS; win = int(sr * 0.032)
        n = max(1, (len(x) - win) // hop)
        w = np.hanning(win)
        fr = np.fft.rfftfreq(win, 1 / sr)
        rms = np.zeros(n); cen = np.zeros(n)
        for i in range(n):
            seg = x[i * hop:i * hop + win]
            rms[i] = np.sqrt((seg ** 2).mean())
            sp = np.abs(np.fft.rfft(seg * w))
            tot = sp.sum() + 1e-9
            cen[i] = (fr * sp).sum() / tot
        ref = np.percentile(rms, 96) + 1e-9
        env = np.clip(rms / ref, 0, 1)
        env[env < 0.07] = 0
        # kichik silliqlash (3 kadr)
        env = np.convolve(env, [.25, .5, .25], "same")
        cn = np.clip((cen - 500) / 3500, 0, 1)
        return {"fps": FPS, "env": [int(v * 100) for v in env], "cen": [int(v * 100) for v in cn],
                "dur": round(len(x) / sr, 2)}
    except Exception:
        return None

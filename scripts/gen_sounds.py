from __future__ import annotations

import base64
import io
import sys
import wave
import zlib
from pathlib import Path

import numpy as np

SR = 22050
ROOT = Path(__file__).resolve().parent.parent

N = {"C4": 261.63, "D4": 293.66, "E4": 329.63, "G4": 392.00, "A4": 440.00, "B4": 493.88,
     "C5": 523.25, "D5": 587.33, "E5": 659.25, "G5": 783.99, "A5": 880.00, "C6": 1046.50, "E6": 1318.51}


def _t(dur):
    return np.arange(int(SR * dur)) / SR


def bell(freq, dur, decay=0.09, attack=0.005, parts=((1.0, 1.0), (2.0, 0.22), (3.0, 0.06)), glide=None):
    t = _t(dur)
    f = np.full_like(t, freq)
    if glide:
        f0, gt = glide
        f = freq + (f0 - freq) * np.exp(-t / gt)
    ph = 2 * np.pi * np.cumsum(f) / SR
    y = np.zeros_like(t)
    for k, (mult, amp) in enumerate(parts):
        y += amp * np.sin(ph * mult) * np.exp(-t / (decay / (1 + 0.8 * k)))
    a = np.minimum(1.0, t / attack)
    return y * (a * a * (3 - 2 * a))                  # smoothstep attack


def place(parts, total):
    out = np.zeros(int(SR * total))
    for start, sig in parts:
        i = int(SR * start)
        n = min(len(sig), len(out) - i)
        if n > 0:
            out[i:i + n] += sig[:n]
    return out


def lowpass(x, cutoff):
    a = np.exp(-2 * np.pi * cutoff / SR)
    for _ in range(2):
        y = np.empty_like(x)
        s = 0.0
        for i, v in enumerate(x):
            s = (1 - a) * v + a * s
            y[i] = s
        x = y
    return x


def room(x, wet=1.0):
    out = np.concatenate([x, np.zeros(int(SR * 0.25))])
    for d, g in ((0.031, 0.26), (0.067, 0.16), (0.109, 0.09)):
        i = int(SR * d)
        out[i:i + len(x)] += x * g * wet
    return out


def finish(x, peak, fade=0.02, lp=5200):
    x = lowpass(x, lp)
    m = np.max(np.abs(x)) or 1.0
    idx = np.nonzero(np.abs(x) > 0.004 * m)[0]
    if len(idx):
        x = x[:min(len(x), int(idx[-1]) + int(SR * 0.03))]
    x = x / m * peak
    n = min(len(x), int(SR * fade))
    x[-n:] *= np.linspace(1, 0, n) ** 2
    x[:8] *= np.linspace(0, 1, 8)
    return x


CLICK = "tick"


def _noise_tap(ms, cutoff):
    rng = np.random.default_rng(7)
    n = rng.standard_normal(int(SR * ms / 1000))
    return lowpass(n, cutoff) * np.linspace(1, 0, len(n)) ** 2


def click_variants() -> dict[str, np.ndarray]:
    v = {}
    v["tick"] = finish(bell(1150, 0.07, decay=0.011, attack=0.0012, parts=((1, 1), (2, 0.08))), 0.40, fade=0.01, lp=4200)
    w = bell(760, 0.09, decay=0.016, attack=0.0015, glide=(980, 0.006), parts=((1, 1), (2.4, 0.12)))
    w = place([(0, w), (0, np.pad(_noise_tap(6, 2500), (0, 0)) * 0.35)], 0.09)
    v["wood"] = finish(w, 0.46, fade=0.012, lp=3600)
    v["glass"] = finish(bell(1760, 0.16, decay=0.03, attack=0.001, parts=((1, 1), (2.76, 0.12))), 0.30, fade=0.02, lp=5000)
    v["soft"] = finish(bell(520, 0.08, decay=0.017, attack=0.002, glide=(700, 0.008), parts=((1, 1), (2, 0.1))),
                       0.44, fade=0.012, lp=3000)
    k = place([(0, bell(280, 0.08, decay=0.018, attack=0.0015, parts=((1, 1),))),
               (0.004, bell(1500, 0.05, decay=0.008, attack=0.001, parts=((1, 0.55),)))], 0.09)
    v["key"] = finish(k, 0.46, fade=0.012, lp=3800)
    return v


def build() -> dict[str, np.ndarray]:
    s = {}
    s["click"] = click_variants()[CLICK]
    s["toggle_on"] = finish(room(place([(0.0, bell(N["E5"], 0.18, 0.05)), (0.06, bell(N["A5"], 0.22, 0.06))], 0.3), 0.6),
                            0.48)
    s["toggle_off"] = finish(room(place([(0.0, bell(N["G5"], 0.18, 0.05)), (0.06, bell(N["D5"], 0.22, 0.06))], 0.3), 0.6),
                             0.42)
    s["open"] = finish(room(bell(330, 0.16, decay=0.05, attack=0.012, glide=(250, 0.05),
                                 parts=((1, 1), (2, 0.12))), 0.5), 0.36, lp=3000)
    s["success"] = finish(room(bell(N["A5"], 0.5, 0.14, parts=((1, 1), (2.0, 0.2), (3.0, 0.05))), 0.9), 0.5)
    s["warn"] = finish(room(place([(0.0, bell(N["D5"], 0.2, 0.07)), (0.13, bell(N["D5"], 0.25, 0.08))], 0.45), 0.7),
                       0.46)
    s["error"] = finish(room(place([(0.0, bell(N["G4"], 0.3, 0.11, parts=((1, 1), (2, 0.1)))),
                                    (0.11, bell(N["D4"], 0.4, 0.14, parts=((1, 1), (2, 0.1))))], 0.6), 0.8), 0.52,
                        lp=2400)
    s["notify"] = finish(room(place([(0.00, bell(N["G5"], 0.3, 0.1)), (0.11, bell(N["C6"], 0.3, 0.1)),
                                     (0.22, bell(N["E6"], 0.5, 0.14))], 0.8), 0.9), 0.46)
    s["run_start"] = finish(room(place([(0.00, bell(N["C5"], 0.3, 0.1)), (0.09, bell(N["E5"], 0.3, 0.1)),
                                        (0.18, bell(N["G5"], 0.5, 0.15))], 0.8), 0.9), 0.50)
    s["quest_start"] = finish(room(place([(0.0, bell(N["E5"], 0.22, 0.07)), (0.08, bell(N["A5"], 0.3, 0.09))], 0.5),
                                   0.7), 0.40)
    s["quest_done"] = finish(room(place([(0.00, bell(N["G5"], 0.35, 0.11)), (0.10, bell(N["C6"], 0.6, 0.2)),
                                         (0.10, bell(N["E6"], 0.5, 0.12, parts=((1, 0.35),)))], 0.9), 1.0), 0.54)
    s["quest_skip"] = finish(room(bell(N["D5"], 0.25, 0.08), 0.6), 0.38)
    s["quest_fail"] = finish(room(place([(0.0, bell(N["E4"], 0.3, 0.1, parts=((1, 1), (2, 0.12)))),
                                         (0.12, bell(N["C4"], 0.4, 0.14, parts=((1, 1), (2, 0.12))))], 0.6), 0.7),
                             0.48, lp=2400)
    notes = ["C5", "E5", "G5", "C6"]
    parts = [(i * 0.13, bell(N[n], 0.9, 0.22)) for i, n in enumerate(notes)]
    parts.append((0.40, bell(N["E6"], 1.1, 0.3, parts=((1, 0.4),))))
    s["run_complete"] = finish(room(place(parts, 1.7), 1.0), 0.56, fade=0.15)
    s["run_stopped"] = finish(room(place([(0.0, bell(N["E5"], 0.25, 0.09)), (0.12, bell(N["B4"], 0.4, 0.13))], 0.6),
                                  0.7), 0.44)
    return s


def to_wav(x: np.ndarray) -> bytes:
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm)
    return b.getvalue()


def main():
    sounds = build()
    prev = ROOT / "sound_preview"
    prev.mkdir(exist_ok=True)
    opt = prev / "click_options"
    opt.mkdir(exist_ok=True)
    for cn, cx in click_variants().items():
        (opt / f"click_{cn}.wav").write_bytes(to_wav(cx))
    lines = ['# -*- coding: utf-8 -*-',
             '"""Default UI sounds (zlib-compressed WAV + base64) - generated by scripts/gen_sounds.py, do not edit by hand.',
             'To replace a sound, drop assets/sound/<name>.wav in the assets folder."""',
             "DEFAULT_SOUNDS = {"]
    total = 0
    for name, x in sounds.items():
        wav = to_wav(x)
        (prev / f"{name}.wav").write_bytes(wav)
        b64 = base64.b64encode(zlib.compress(wav, 9)).decode()
        total += len(b64)
        lines.append(f'    "{name}": (')
        for i in range(0, len(b64), 96):
            lines.append(f'        "{b64[i:i + 96]}"')
        lines.append("    ),")
        print(f"{name:13s} {len(x) / SR * 1000:6.0f} ms   wav {len(wav) / 1024:5.1f} KB   peak {np.max(np.abs(x)):.2f}")
    lines.append("}")
    (ROOT / "ui" / "_sfx_data.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("embedded:", total // 1024, "KB")


if __name__ == "__main__":
    sys.exit(main())

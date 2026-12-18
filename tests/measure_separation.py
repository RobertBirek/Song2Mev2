"""Reproducible Demucs reconstruction measurement on synthesized stereo audio."""
import json
import resource
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

from song2me.separate import separate

RATE = 44100


def synthesize():
    t = np.arange(RATE * 6) / RATE
    beat = t % 0.5
    bass = np.sin(2 * np.pi * 55 * t) * np.exp(-beat * 3) * 0.34
    snare = np.random.default_rng(42).normal(size=len(t)) * 0.08 * np.exp(-((t - 0.5) % 1) * 22)
    kick = np.sin(2 * np.pi * (41 * beat + 55 * beat * np.exp(-beat * 13))) * np.exp(-beat * 16) * 0.45
    strings = sum(np.sin(2 * np.pi * f * t) for f in (220, 261.6256, 329.6276, 493.88)) * 0.045 * np.exp(-beat * 4)
    lead = 0.16 * np.sin(2 * np.pi * 440 * t + 0.5 * np.sin(2 * np.pi * 6 * t))
    left = bass + snare + kick + strings + 0.2 * lead
    right = bass + snare + kick + 0.3 * strings + lead
    return np.rint(np.stack((left, right), axis=1) * 24000).astype("<i2")


def read(path):
    with wave.open(str(path)) as audio:
        if audio.getparams()[:4] != (2, 2, RATE, RATE * 6):
            raise ValueError("Unexpected stem format or duration")
        return np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").astype(np.int32).reshape(-1, 2)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        decoded = folder / "input.wav"
        original = synthesize()
        with wave.open(str(decoded), "wb") as file:
            file.setparams((2, 2, RATE, 0, "NONE", ""))
            file.writeframes(original.tobytes())
        start = time.monotonic()
        separate(folder, decoded, 4, "demucs")
        elapsed = time.monotonic() - start
        tracks = ("vocals", "drums", "bass", "other")
        diff = sum(read(folder / f"{name}.wav") for name in tracks) - original
        print(json.dumps({
            "frames": len(diff), "unequal_samples": int(np.count_nonzero(diff)),
            "peak_error_pcm": np.abs(diff).max(axis=0).tolist(),
            "rms_error_pcm": float(np.sqrt(np.mean(diff.astype(float) ** 2))),
            "seconds": round(elapsed, 2),
            "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        }))


if __name__ == "__main__":
    main()

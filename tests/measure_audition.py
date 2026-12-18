"""Measure automatic A/B selection using an OnAir v4-misc song directory."""
import argparse
import json
import tempfile
import wave
from pathlib import Path

import numpy as np

from measure_separation import power, read
from song2me.audition import RATE, SECONDS, TRACKS, read_audition
from song2me.separate import separate


def pcm(path):
    with wave.open(str(path)) as audio:
        if audio.getparams()[:3] != (2, 2, RATE):
            raise ValueError("Expected stereo 44.1 kHz PCM16")
        return np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").reshape(-1, 2).astype(np.float32)


def measure(source, folder):
    # Rebuild the unmastered track from independent reference stems.
    mix = sum(pcm(path) for path in sorted(source.glob("*.wav")) if "OnAir" not in path.name)
    gain = 24000 / np.max(np.abs(mix))
    original = np.rint(mix * gain).astype("<i2")
    seconds = len(original) // RATE
    energy = np.mean(original[:seconds * RATE].astype(float).reshape(seconds, -1) ** 2, axis=1)
    loudest = int(np.argmax(np.convolve(energy, np.ones(SECONDS), "valid")))
    decoded = folder / "input.wav"
    with wave.open(str(decoded), "wb") as target:
        target.setparams((2, 2, RATE, 0, "NONE", ""))
        target.writeframes(original.tobytes())
    separate(folder, decoded, 4, "audition")
    info = read_audition(folder)
    selected = info["start"]
    reference = pcm(source / "Vox.wav") * gain

    def segment(signal, start):
        return signal[start * RATE:(start + SECONDS) * RATE]

    def vocal_ratio(start):
        return round(float(10 * np.log10(power(segment(reference, start)) / power(segment(original, start)))), 2)

    voice = segment(reference, selected)
    baseline = power(segment(original, selected) - voice)
    sdr = {name: round(float(10 * np.log10(baseline / power(read(folder / f"{name}.wav", SECONDS) - voice))), 2)
           for name in TRACKS}
    return {"loudest": loudest, "selected": selected, "old_voice_db": vocal_ratio(loudest),
            "selected_voice_db": vocal_ratio(selected), "preview_sdr_improvement_db": sdr}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    with tempfile.TemporaryDirectory() as temp:
        print(json.dumps(measure(parser.parse_args().source, Path(temp))))

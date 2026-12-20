"""Reproducible Demucs reconstruction and isolation measurements on synthetic audio or OnAir v4 stems."""
import argparse
import hashlib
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
    references = {
        "bass": np.column_stack((bass, bass)) * 24000,
        "drums": np.column_stack((snare + kick, snare + kick)) * 24000,
        "other": np.column_stack((strings + 0.2 * lead, 0.3 * strings + lead)) * 24000,
    }
    return np.rint(sum(references.values())).astype("<i2"), references


def power(signal):
    return max(float(np.mean(signal.astype(float) ** 2)), 1e-12)


def lag_frames(reference, track):
    """Peak stereo cross-correlation within ±100 ms. Positive means the track is late."""
    if reference.shape != track.shape:
        raise ValueError("Reference and track shapes differ")
    if not len(reference):
        return None
    radius = RATE // 10
    # Each second of the reference contributes once. Extend the track on both
    # sides to retain pairs across block boundaries, then zero-pad for linear
    # correlation. Bin radius + k compares reference[t] with track[t + k].
    nfft = 1 << (2 * RATE + 2 * radius - 1).bit_length()
    spectrum = np.zeros(nfft // 2 + 1, dtype=np.complex128)
    ref_mean = reference.mean(axis=0)
    track_mean = track.mean(axis=0)
    for start in range(0, len(reference), RATE):
        end = start + RATE
        ref = reference[start:end] - ref_mean
        samples = track[max(0, start - radius):end + radius] - track_mean
        if start == 0:
            samples = np.pad(samples, ((radius, 0), (0, 0)))
        x = np.fft.rfft(ref, nfft, axis=0)
        y = np.fft.rfft(samples, nfft, axis=0)
        spectrum += (x.conj() * y).sum(axis=1)
    correlation = np.fft.irfft(spectrum)[:2 * radius + 1]
    peak = int(np.argmax(correlation))
    return peak - radius if correlation[peak] > 0 else None


def onair(folder, start, seconds=12):
    # OnAir Music Dataset v4-misc. Reconstruct the input from the stems to
    # keep the references independent of the mastering on the released mix.
    skin = (folder / "Break Drums.wav").exists()
    groups = {
        "vocals": ["Vox"], "bass": ["Bass"],
        "drums": ["Kick", "Snare", "Build Drums", "Break Drums" if skin else "Hats"],
        "other": ["Chords", "FX, Ambience, Drones", "Guitar", "Piano"] if skin
                 else ["Ambience, FX, Drones", "Lead Fill", "Pluck"],
    }
    refs = {}
    frames = None
    for group, names in groups.items():
        for name in names:
            samples = read(folder / (name + ".wav"), seconds, start)
            if frames is None:
                frames = len(samples)
            if len(samples) != frames:
                raise ValueError("Reference lengths differ")
            if group not in refs:
                refs[group] = samples.astype(float)
            else:
                refs[group] += samples
    if any(power(x) <= 1 for x in refs.values()):
        raise ValueError("Choose a segment with all four sources active")
    mix = sum(refs.values())
    gain = 24000 / np.max(np.abs(mix))
    return np.rint(mix * gain).astype("<i2"), {name: x * gain for name, x in refs.items()}


def read(path, seconds, start=None):
    with wave.open(str(path)) as audio:
        if start is not None:
            audio.setpos(start * RATE)
        remaining = audio.getnframes() - audio.tell()
        frames = remaining if seconds is None else RATE * seconds
        if (audio.getparams()[:3] != (2, 2, RATE) or frames <= 0 or remaining < frames
                or (start is None and remaining != frames)):
            raise ValueError("Unexpected stem format or duration")
        raw = audio.readframes(frames)
        if len(raw) != frames * 4:
            raise ValueError("Truncated PCM")
        return np.frombuffer(raw, dtype="<i2").astype(np.int32).reshape(-1, 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stems", type=int, choices=(4, 6), default=4)
    parser.add_argument("--model", choices=("demucs", "demucs_6s"), default="demucs")
    parser.add_argument("--inference-mode", action="store_true", help="Compare experimental PyTorch inference mode")
    parser.add_argument("--onair", type=Path, help="Under My Skin or Set Me Free stem directory")
    parser.add_argument("--start", type=int, default=0, help="Start of 12-second OnAir excerpt in seconds")
    args = parser.parse_args()
    count = args.stems
    if count != 4 and args.model == "demucs_6s":
        parser.error("The alternate mix uses four output stems")
    seconds = 12 if args.onair else 6
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        decoded = folder / "input.wav"
        original, references = onair(args.onair, args.start) if args.onair else synthesize()
        with wave.open(str(decoded), "wb") as file:
            file.setparams((2, 2, RATE, 0, "NONE", ""))
            file.writeframes(original.tobytes())
        start, cpu = time.monotonic(), time.process_time()
        import torch
        with torch.inference_mode(args.inference_mode):
            separate(folder, decoded, count, args.model)
        elapsed = time.monotonic() - start
        cpu_seconds = time.process_time() - cpu
        checksums = {}
        for path in sorted(folder.glob("*.wav")):
            with path.open("rb") as stream:
                checksums[path.stem] = hashlib.file_digest(stream, "sha256").hexdigest()
        tracks = ("vocals", "drums", "bass", "other")
        stems = {name: read(folder / f"{name}.wav", seconds) for name in tracks}
        # Compare on the same four groups. Fold guitar and piano back into other.
        if count == 6:
            for name in ("guitar", "piano"):
                stems["other"] += read(folder / f"{name}.wav", seconds)
        diff = sum(stems.values()) - original
        # Positive SDR improvement means less squared error than using the
        # mixture as the estimate. Only the synthetic mix has no singing.
        improvements = {
            name: round(10 * np.log10(power(original - ref) / power(stems[name] - ref)), 2)
            for name, ref in references.items()
        }
        print(json.dumps({
            "model": args.model, "stems": count, "frames": len(diff), "unequal_samples": int(np.count_nonzero(diff)),
            "peak_error_pcm": np.abs(diff).max(axis=0).tolist(),
            "rms_error_pcm": float(np.sqrt(np.mean(diff.astype(float) ** 2))),
            "sdr_improvement_db": improvements,
            "lag_frames": {name: lag_frames(ref, stems[name]) for name, ref in references.items()},
            "vocals_relative_to_mix_db": None if args.onair else round(
                10 * np.log10(power(stems["vocals"]) / power(original)), 2),
            "seconds": round(elapsed, 2),
            "cpu_seconds": round(cpu_seconds, 3),
            "inference_mode": args.inference_mode,
            "sha256": checksums,
            "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        }))


if __name__ == "__main__":
    main()

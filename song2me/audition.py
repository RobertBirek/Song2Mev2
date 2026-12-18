"""Short, synchronized vocal previews. Never treat agreement as accuracy."""
import json
import wave

from .audio_validation import validate_tracks
from .store import MAX_SECONDS

RATE = 44100
SECONDS = 12
TRACKS = ("audition-a", "audition-b")


def clear_audition(folder):
    for name in ("audition.json", *(f"{track}.wav" for track in TRACKS)):
        (folder / name).unlink(missing_ok=True)


def read_audition(folder):
    try:
        info = json.loads((folder / "audition.json").read_text())
        frames = validate_tracks(folder, TRACKS)
        if frames > SECONDS * RATE or info["frames"] != frames:
            return None
        start, similarity = info["start"], info["similarity"]
        if type(start) is not int or not 0 <= start <= MAX_SECONDS - frames / RATE:
            return None
        if similarity is not None and not -1 <= similarity <= 1:
            return None
        return {"start": start, "duration": frames / RATE, "similarity": similarity}
    except (OSError, EOFError, wave.Error, ValueError, KeyError, TypeError):
        return None


def candidate_starts(decoded):
    """Rank distinct windows by sustained mid-channel energy in the voice band."""
    import numpy as np

    # 50 ms frames. Keep one second of PCM in memory during the scan.
    levels = []
    window = np.hanning(RATE // 20)
    with wave.open(str(decoded)) as source:
        seconds = source.getnframes() // RATE
        if seconds <= SECONDS:
            return [0]
        for _ in range(seconds):
            block = np.frombuffer(source.readframes(RATE), dtype="<i2").astype(np.float32).reshape(20, -1, 2)
            power = np.mean(block ** 2, axis=(1, 2))
            spectrum = np.fft.rfft(block.mean(axis=2) * window, axis=1)
            band = np.sum(np.abs(spectrum[:, 15:180]) ** 2, axis=1)  # 300–3580 Hz
            levels.append((power, band))

    power, band = np.moveaxis(np.asarray(levels), 1, 0)
    # Downweight fades and silence. Average the ratios across frames so a
    # single loud transient cannot dominate the entire preview.
    score = np.sqrt(band / (power + max(1., .03 * power.max()))).mean(axis=1)
    ranked = np.convolve(score, np.ones(SECONDS), "valid")
    loudest = int(np.argmax(np.convolve(power.mean(axis=1), np.ones(SECONDS), "valid")))
    candidates = []
    for _ in range(2):
        index = int(np.argmax(ranked))
        if ranked[index] <= 0:
            break
        candidates.append(index)
        ranked[max(0, index - SECONDS + 1):index + SECONDS] = 0
    # The voice can be panned or out of phase. Keep the loudest mix as a fallback.
    if all(abs(loudest - index) >= SECONDS // 2 for index in candidates):
        candidates.append(loudest)
    return candidates


def excerpt(decoded, start):
    import numpy as np

    with wave.open(str(decoded)) as source:
        source.setpos(start * RATE)
        samples = np.frombuffer(source.readframes(SECONDS * RATE), dtype="<i2")
    audio = samples.reshape(-1, 2).T.astype(np.float32) / 32768
    if not audio.any():
        raise ValueError("Brak sygnału.")
    return audio


def vocal_coverage(audio, voice):
    """Fraction of 200 ms blocks with a substantial estimated vocal part."""
    import numpy as np

    def power(x):
        size = min(RATE // 5, x.shape[1])
        return np.mean(x[:, :x.shape[1] // size * size].reshape(2, -1, size) ** 2, axis=(0, 2))

    mix, vocals = power(audio), power(voice)
    return float(np.mean(vocals > np.maximum(.016 * mix, 1e-6)))


def compare_vocals(folder, decoded):
    import gc
    import numpy as np
    import torch
    from demucs.api import Separator

    def estimate(separator, samples):
        _, tracks = separator.separate_tensor(torch.from_numpy(samples.copy()), RATE)
        voice = tracks["vocals"].detach().numpy().copy()
        if voice.shape != samples.shape or not np.isfinite(voice).all():
            raise ValueError("Niepoprawna próbka wokalu.")
        return voice

    starts = candidate_starts(decoded)
    first = Separator(model="htdemucs", device="cpu", shifts=0, jobs=0)
    best = -1
    for candidate in starts:
        samples = excerpt(decoded, candidate)
        voice = estimate(first, samples)
        coverage = vocal_coverage(samples, voice)
        if coverage > best:
            best, start, audio, primary = coverage, candidate, samples, voice
        if best >= .7:
            break
    del first
    gc.collect()
    second = Separator(model="htdemucs_6s", device="cpu", shifts=0, jobs=0)
    vocals = [primary, estimate(second, audio)]
    del second
    gc.collect()

    # Same headroom for both versions. Avoid scoring near-silent estimates.
    gain = 32767 / max(1., *(float(np.max(np.abs(v))) for v in vocals))
    for name, voice in zip(TRACKS, vocals):
        with wave.open(str(folder / f"{name}.wav"), "wb") as target:
            target.setparams((2, 2, RATE, 0, "NONE", ""))
            target.writeframes(np.rint(voice.T * gain).astype("<i2").tobytes())
    rms_a, rms_b = (float(np.sqrt(np.mean(v ** 2))) for v in vocals)
    similarity = None
    if min(rms_a, rms_b) >= .001 and max(best, vocal_coverage(audio, vocals[1])) >= .25:
        cosine = np.mean(vocals[0] * vocals[1]) / (rms_a * rms_b)
        similarity = round(float(np.clip(cosine, -1, 1)), 3)
    (folder / "audition.json").write_text(json.dumps({
        "start": start, "frames": audio.shape[1], "similarity": similarity,
    }))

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


def excerpt(decoded):
    import numpy as np

    # Scan at most one second at a time even for a ten-minute source.
    with wave.open(str(decoded)) as source:
        power = []
        for _ in range(source.getnframes() // RATE):
            block = np.frombuffer(source.readframes(RATE), dtype="<i2").astype(np.float32)
            power.append(float(np.mean(block ** 2)))
        start = max(range(max(1, len(power) - SECONDS + 1)), key=lambda i: sum(power[i:i + SECONDS]))
        source.setpos(start * RATE)
        samples = np.frombuffer(source.readframes(SECONDS * RATE), dtype="<i2")
    audio = samples.reshape(-1, 2).T.astype(np.float32) / 32768
    if not audio.any():
        raise ValueError("Brak sygnału.")
    return start, audio


def compare_vocals(folder, decoded):
    import gc
    import numpy as np
    import torch
    from demucs.api import Separator

    start, audio = excerpt(decoded)
    vocals = []
    for model in ("htdemucs", "htdemucs_6s"):
        separator = Separator(model=model, device="cpu", shifts=0, jobs=0)
        _, tracks = separator.separate_tensor(torch.from_numpy(audio.copy()), RATE)
        voice = tracks["vocals"].detach().numpy().copy()
        if voice.shape != audio.shape or not np.isfinite(voice).all():
            raise ValueError("Niepoprawna próbka wokalu.")
        vocals.append(voice)
        del tracks, separator
        gc.collect()

    # Same headroom for both versions. Avoid scoring near-silent estimates.
    gain = 32767 / max(1., *(float(np.max(np.abs(v))) for v in vocals))
    for name, voice in zip(TRACKS, vocals):
        with wave.open(str(folder / f"{name}.wav"), "wb") as target:
            target.setparams((2, 2, RATE, 0, "NONE", ""))
            target.writeframes(np.rint(voice.T * gain).astype("<i2").tobytes())
    rms_a, rms_b = (float(np.sqrt(np.mean(v ** 2))) for v in vocals)
    similarity = None
    if min(rms_a, rms_b) >= .001:
        cosine = np.mean(vocals[0] * vocals[1]) / (rms_a * rms_b)
        similarity = round(float(np.clip(cosine, -1, 1)), 3)
    (folder / "audition.json").write_text(json.dumps({
        "start": start, "frames": audio.shape[1], "similarity": similarity,
    }))

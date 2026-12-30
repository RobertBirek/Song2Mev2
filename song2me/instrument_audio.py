"""Non-destructive instrument estimates and sample-exact hybrid mixes (worker only)."""
import sys
import wave
from contextlib import ExitStack
from pathlib import Path

import numpy as np

from .audio_validation import frame_count, validate_tracks
from .demucs_progress import DemucsProgress
from .separate import decode
from .versions import STEMS, STANDARD, DIRECT, BANQUET, CUSTOM, inputs


def read_pcm(path):
    with wave.open(str(path)) as stream:
        return np.frombuffer(stream.readframes(stream.getnframes()), '<i2').reshape(-1, 2).T


def output(path):
    stream = wave.open(str(path), 'wb')
    stream.setparams((2, 2, 44100, 0, 'NONE', 'not compressed'))
    return stream


def pcm(data):
    if not np.isfinite(data).all() or data.min() < -32768 or data.max() > 32767:
        raise ValueError("Przekroczenie zakresu PCM. Poprzedni miks pozostaje dostępny.")
    return data.astype('<i2').tobytes()


def render(folder, code, estimates, temp):
    """Apply changes as deltas to the saved PCM. If a peak would overflow,
    back off the deltas towards the known safe mix on both channels together.
    Keep unchanged stems byte-identical and allocate rounding to the residual.
    """
    base = inputs(folder, STANDARD)
    changed = [name for name, letter in zip(STEMS, code) if letter != "s"]
    baseline = {name: read_pcm(base[name]) for name in changed}
    other = read_pcm(folder / 'refined/other.wav')
    if any(x.shape != other.shape for x in [*baseline.values(), *estimates.values()]):
        raise ValueError("Niezgodna długość ścieżki")
    count = 0
    with ExitStack() as stack:
        writers = {name: stack.enter_context(output(temp / (name + '.wav'))) for name in [*changed, 'other']}
        for start in range(0, other.shape[1], 65536):
            region = slice(start, start+65536)
            before = np.stack([baseline[name][:, region] for name in changed]).astype(np.int32)
            after = np.stack([estimates[name][:, region] for name in changed]).astype(np.float64)
            if not np.isfinite(after).all():
                raise ValueError("Niepoprawna próbka")
            delta = np.rint(after) - before
            rest = other[:, region].astype(np.int32)
            original = np.concatenate((before, rest[None]))
            move = np.concatenate((delta, -delta.sum(axis=0, keepdims=True)))
            headroom = np.where(move > 0, 32767 - original, original + 32768)
            ratio = np.min(np.maximum(0, headroom-len(changed)) / np.maximum(1, abs(move)),
                           axis=(0, 1), where=move != 0, initial=1.)
            unsafe = (abs(move) > headroom).any(axis=(0, 1))
            count += int(unsafe.sum())
            delta[:, :, unsafe] = np.trunc(delta[:, :, unsafe] * ratio[unsafe])
            delta = delta.astype(np.int32)
            for name, block in zip(changed, before + delta):
                writers[name].writeframesraw(pcm(block.T))
            writers['other'].writeframesraw(pcm((rest - delta.sum(axis=0)).T))
    return count


def gain(folder, decoded):
    ref = read_pcm(decoded)
    # Estimate the common scale without loading multiple full-length stems into memory.
    target = np.zeros(ref.shape, dtype=np.int32)
    for name in ('vocals', 'bass', 'drums', 'other'):
        target += read_pcm(folder / (name + '.wav'))
    # Legacy projects summed independently rounded estimates. Match their level,
    # but retain all legacy residuals exactly when composing a new selection.
    xx = np.sum(ref.astype(np.float32)**2, dtype=np.float64)
    yy = np.sum(target.astype(np.float32)**2, dtype=np.float64)
    xy = np.sum(ref.astype(np.float32) * target, dtype=np.float64)
    if not xx and not yy:
        return 1.
    if not xx or not yy or xy <= 0 or xy * xy < .98 * xx * yy:
        raise ValueError("Niezgodny oryginał")
    return xy / xx


def direct(decoded, progress):
    from demucs.api import Separator
    model = Separator(model='htdemucs_6s', device='cpu', shifts=0, jobs=0, callback=progress.chunk)
    progress.start()
    _, tracks = model.separate_audio_file(decoded)
    return {name: tracks[name].detach().numpy() for name in STEMS}


def build(folder, code, temp):
    progress = DemucsProgress(folder / 'versions-progress.json')
    selected = inputs(folder, code, candidates=True)
    if code in (DIRECT, BANQUET, CUSTOM):
        import torch
        torch.set_num_threads(2)
        torch.set_num_interop_threads(1)
        decoded = decode(folder, temp)
        scale = gain(folder, decoded)
        with torch.inference_mode():
            if code == DIRECT:
                estimates = direct(decoded, progress)
            elif code == BANQUET:
                from .banquet import separate
                estimates = separate(read_pcm(decoded), folder, progress)
            else:
                from .instrument_model import load_adapter
                from .banquet import separate
                estimates = separate(read_pcm(decoded), folder, progress, learned=load_adapter())
        for estimate in estimates.values():
            estimate *= 32768 * scale
        fallback = [name for name in ('guitar', 'piano') if name not in estimates]
        if fallback:
            for name in fallback:
                estimates[name] = read_pcm(folder / 'refined' / (name+'.wav'))
            (temp / "fallback").write_text(" ".join(fallback))
        decoded.unlink()
    else:
        progress.start()
        estimates = {name: read_pcm(selected[name]) for name, choice in zip(STEMS, code) if choice != "s"}
    progress.saving()
    peaks = render(folder, code, estimates, temp)
    print(f"Zabezpieczono {peaks} ramek przed przesterowaniem.", flush=True)
    validate_tracks(temp, [p.stem for p in temp.glob('*.wav')], frame_count(folder / 'other.wav'))


if __name__ == '__main__':
    build(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))

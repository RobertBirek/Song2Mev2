"""Write separated tracks whose integer sum matches the decoded mix."""
import wave
from contextlib import ExitStack

from .audio_validation import frame_count


def write_stems(source, folder, stems, remainder, *, allow_attenuation):
    import numpy as np

    frames = frame_count(source)
    if any(samples.shape != (2, frames) for samples in stems.values()):
        raise ValueError("Niezsynchronizowane ścieżki.")
    names = (*stems, remainder)

    def blocks(gain):
        with wave.open(str(source), "rb") as audio:
            for start in range(0, frames, 65536):
                end = min(start + 65536, frames)
                raw = audio.readframes(end - start)
                if len(raw) != (end - start) * 4:
                    raise ValueError("Niepełny WAV.")
                rest = np.rint(np.frombuffer(raw, dtype="<i2").reshape(-1, 2) * gain)
                block = {}
                for name, samples in stems.items():
                    part = samples[:, start:end].T.astype(np.float64)
                    if not np.isfinite(part).all():
                        raise ValueError("Niepoprawne próbki audio.")
                    block[name] = np.rint(part * (32768 * gain))
                    rest -= block[name]
                block[remainder] = rest
                yield block

    # Quantize the isolated parts first. Derive the remainder in PCM units
    # so their rounding errors cancel, even at the last frame of a block.
    minimum = maximum = 0
    for block in blocks(1.0):
        for part in block.values():
            minimum = min(minimum, part.min())
            maximum = max(maximum, part.max())
    gain = 1.0
    if minimum < -32768 or maximum > 32767:
        if not allow_attenuation:
            raise ValueError("Wynik przekracza zakres audio; oryginalny miks pozostaje bez zmian.")
        # Leave room for rounding each stem again after common attenuation.
        gain = (32767 - len(names)) / max(-minimum, maximum)

    with ExitStack() as stack:
        outputs = {}
        for name in names:
            target = stack.enter_context(wave.open(str(folder / f"{name}.wav"), "wb"))
            target.setparams((2, 2, 44100, frames, "NONE", "not compressed"))
            outputs[name] = target
        for block in blocks(gain):
            for name, part in block.items():
                if part.min() < -32768 or part.max() > 32767:
                    raise ValueError("Wynik przekracza zakres audio.")
                outputs[name].writeframesraw(part.astype("<i2").tobytes())
    return gain

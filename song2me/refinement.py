"""Dodatkowy podział ścieżki „Pozostałe”, bez modyfikowania źródła."""
import gc
import sys
import wave
from pathlib import Path
from .demucs_progress import DemucsProgress

RATE = 44100


def refine(source: Path, destination: Path):
    import torch
    from demucs.api import Separator

    torch.set_num_threads(2)
    progress = DemucsProgress(source.parent / "refinement-progress.json")
    model = Separator(model="htdemucs_6s", device="cpu", shifts=0, jobs=0, callback=progress.chunk)
    progress.start()
    original, tracks = model.separate_audio_file(source)
    progress.saving()
    guitar = tracks["guitar"]
    piano = tracks["piano"]
    del tracks, model
    gc.collect()

    if original.ndim != 2 or original.shape[0] != 2 or guitar.shape != original.shape or piano.shape != original.shape:
        raise ValueError("Niezsynchronizowane ścieżki.")
    remaining = original - guitar - piano
    for name, samples in (("guitar", guitar), ("piano", piano), ("other", remaining)):
        if not torch.isfinite(samples).all() or samples.abs().max().item() > 1:
            raise ValueError("Wynik przekracza zakres audio; oryginalny miks pozostaje bez zmian.")
        encoded = (samples.T * 32768).round().clamp(-32768, 32767).to(torch.int16).contiguous()
        with wave.open(str(destination / f"{name}.wav"), "wb") as target:
            target.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
            target.writeframes(encoded.numpy().tobytes())


if __name__ == "__main__":
    import torch
    torch.set_num_interop_threads(1)
    refine(Path(sys.argv[1]), Path(sys.argv[2]))

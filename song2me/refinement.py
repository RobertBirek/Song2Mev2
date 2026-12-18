"""Dodatkowy podział ścieżki „Pozostałe”, bez modyfikowania źródła."""
import gc
import sys
from pathlib import Path
from .demucs_progress import DemucsProgress
from .pcm import write_stems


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
    del original, tracks, model
    gc.collect()

    write_stems(source, destination, {"guitar": guitar.detach().numpy(), "piano": piano.detach().numpy()},
                "other", allow_attenuation=False)


if __name__ == "__main__":
    import torch
    torch.set_num_interop_threads(1)
    refine(Path(sys.argv[1]), Path(sys.argv[2]))

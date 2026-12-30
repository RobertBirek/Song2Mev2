"""Offline separation benchmark on an explicitly provided multi-track test folder."""
import argparse
import json
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import time
import shutil

import numpy as np
from song2me import versions as v
from song2me.instrument_audio import read_pcm
from song2me.audio_validation import validate_tracks


def measure(source, candidate=None):
    frames = validate_tracks(source, ["mix", "guitar", "piano"])
    stats = {}

    def execute(module, *args):
        start = time.monotonic()
        subprocess.run([sys.executable, "-m", "song2me."+module, *args], check=True)
        return round(time.monotonic()-start, 2)

    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        shutil.copyfile(source / "mix.wav", folder / "original")
        (folder / "refined").mkdir()
        seconds = execute("separate", folder, "4", "demucs")
        seconds += execute("refinement", folder / "other.wav", folder / "refined")
        original = read_pcm(source / "mix.wav").astype(float)
        for code in [v.STANDARD, v.DIRECT, v.BANQUET] + ([v.CUSTOM] if candidate else []):
            if code != v.STANDARD:
                dest = folder / "versions" / code
                dest.mkdir(parents=True)
                if code == v.CUSTOM:
                    from song2me.banquet import separate
                    from song2me.demucs_progress import DemucsProgress
                    from song2me.instrument_audio import render
                    from song2me.model_files import SHA
                    import torch
                    weights = torch.load(candidate, weights_only=True, map_location="cpu")
                    if weights["base"] != SHA or weights["instruments"] != ("guitar", "piano"):
                        raise ValueError("Incompatible checkpoint")
                    start = time.monotonic()
                    with torch.inference_mode():
                        estimates = separate(original, folder, DemucsProgress(folder / "bench.json"), weights["embeddings"])
                    render(folder, code, {k: a*32768*gain for k, a in estimates.items()}, dest)
                    seconds = round(time.monotonic()-start, 2)
                else:
                    seconds = execute("instrument_audio", folder, code, dest)
            tracks = v.paths(folder, code)
            total = sum(read_pcm(path).astype(np.int32) for path in tracks.values())
            if code == v.STANDARD:
                reference = total
                gain = np.sum(reference * original) / np.sum(original ** 2)
            if total.shape != (2, frames) or not np.array_equal(total, reference):
                raise ValueError("Reconstruction mismatch")
            metrics = {"seconds": seconds}
            for stem in ("piano", "guitar"):
                expected = read_pcm(source / (stem + ".wav")).astype(float)*gain
                observed = read_pcm(tracks[stem]).astype(float)
                energy = np.sum(expected**2)
                if energy:
                    metrics[stem+"_snr_db"] = round(float(10*np.log10(energy / max(1e-8, np.sum((observed-expected)**2)))), 3)
                else:
                    metrics[stem+"_leak_dbfs"] = round(float(10*np.log10(max(1e-12, np.mean((observed/32768)**2)))), 3)
            fallback = folder / "versions" / code / "fallback"
            if fallback.exists():
                metrics["fallback"] = fallback.read_text().split()
            stats[code] = metrics
    print(json.dumps({"results": stats, "child_max_rss_mib": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--candidate", type=Path)
    args = parser.parse_args()
    measure(args.source, args.candidate)

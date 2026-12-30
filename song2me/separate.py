import math
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

from .demucs_progress import DemucsProgress
from .pcm import write_stems
from .store import MAX_SECONDS, STEMS, STEMS_6

RATE = 44100
INPUT_ARGS = ["-protocol_whitelist", "file", "-format_whitelist", "wav,mp3,flac,mov"]


def decode(folder, destination=None):
    source = folder / "original"
    probe = subprocess.run(
        ["ffprobe", "-v", "error", *INPUT_ARGS, "-show_entries", "format=duration",
         "-of", "csv=p=0", str(source)], capture_output=True, text=True, check=True, timeout=30
    )
    duration = float(probe.stdout.strip())
    # Container durations can include encoder padding; decoded frames below
    # remain the authoritative limit and prevent truncating longer inputs.
    if not math.isfinite(duration) or not 0 < duration <= MAX_SECONDS + 1:
        raise ValueError("Invalid duration")
    decoded = (destination or folder) / "input.wav"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-threads", "2", *INPUT_ARGS, "-i", str(source),
         "-map", "0:a:0", "-vn", "-t", str(MAX_SECONDS + 1), "-ac", "2", "-ar", str(RATE),
         "-c:a", "pcm_s16le", str(decoded)], check=True, timeout=90
    )
    with wave.open(str(decoded)) as audio:
        if not 0 < audio.getnframes() <= MAX_SECONDS * RATE:
            raise ValueError("Invalid decoded duration")
    return decoded


def separate_karaoke(folder, decoded):
    from mel_band_roformer import MelBandRoformerSession

    work = folder / "karaoke-work"
    work.mkdir()
    try:
        inputs = work / "input"
        outputs = work / "output"
        inputs.mkdir()
        outputs.mkdir()
        os.link(decoded, inputs / "track.wav")
        with MelBandRoformerSession(device="cpu") as session:
            manifest = session.infer(inputs, store_dir=outputs, output_format="wav_s16")
        files = {item["output_id"]: Path(item["output_path"]) for item in manifest}
        if set(files) != {"vocals", "instrumental"}:
            raise ValueError("Niepoprawny zestaw ścieżek karaoke.")
        lengths = set()
        for path in files.values():
            with wave.open(str(path)) as audio:
                if audio.getframerate() != RATE or audio.getnchannels() != 2 or audio.getsampwidth() != 2:
                    raise ValueError("Niepoprawny format ścieżki karaoke.")
                lengths.add(audio.getnframes())
        if len(lengths) != 1 or 0 in lengths:
            raise ValueError("Niezsynchronizowane ścieżki karaoke.")
        with wave.open(str(decoded)) as original:
            if next(iter(lengths)) != original.getnframes():
                raise ValueError("Niepoprawna długość ścieżek karaoke.")
        for name, path in files.items():
            os.replace(path, folder / f"{name}.wav")
        decoded.unlink()
    finally:
        shutil.rmtree(work)


def separate(folder, decoded, stem_count=4, model="melband"):
    if stem_count == 2 and model == "melband":
        return separate_karaoke(folder, decoded)
    import torch
    from demucs.api import Separator

    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    if model == "audition":
        from .audition import compare_vocals
        compare_vocals(folder, decoded)
        decoded.unlink()
        return
    if stem_count == 16:
        import gc

        def progress(stage):
            temp = folder / "progress.tmp"
            temp.write_text(str(stage))
            os.replace(temp, folder / "progress")

        def write_group(prefix, tracks, names):
            for name in names:
                # The same headroom applies to all groups, so A/B levels remain comparable.
                samples = (tracks[name].T.clamp(-4, 4) * (32767 / 4)).round().to(torch.int16).contiguous()
                with wave.open(str(folder / f"{prefix}_{name}.wav"), "wb") as target:
                    target.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
                    target.writeframes(samples.numpy().tobytes())

        progress(1)
        first_model = Separator(model="htdemucs", device="cpu", shifts=0, jobs=0)
        _, first = first_model.separate_audio_file(decoded)
        other = first["other"].clone()
        write_group("a", first, STEMS)
        del first, first_model
        gc.collect()
        progress(2)
        second_model = Separator(model="htdemucs_6s", device="cpu", shifts=0, jobs=0)
        _, second = second_model.separate_audio_file(decoded)
        write_group("b", second, STEMS_6)
        del second
        gc.collect()
        progress(3)
        _, third = second_model.separate_tensor(other, RATE)
        write_group("c", third, STEMS_6)
        decoded.unlink()
        return
    selected = STEMS_6 if stem_count == 6 else STEMS
    progress = DemucsProgress(folder / "separation-progress.json")
    # For the alternate four-stem mix use the 6s estimates for vocals,
    # drums and bass. The PCM residual keeps guitar and piano in other.
    use_six = stem_count == 6 or model == "demucs_6s"
    separator = Separator(model="htdemucs_6s" if use_six else "htdemucs", device="cpu",
                          shifts=0, jobs=0, callback=progress.chunk)
    progress.start()
    original, tracks = separator.separate_audio_file(decoded)
    del original, separator
    progress.saving()
    remainder = "instrumental" if stem_count == 2 else "other"
    parts = ("vocals",) if stem_count == 2 else tuple(name for name in selected if name != "other")
    write_stems(decoded, folder, {name: tracks[name].detach().numpy() for name in parts},
                remainder, allow_attenuation=True)
    decoded.unlink()


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        decoded = decode(folder)
    except (ValueError, subprocess.SubprocessError, wave.Error) as error:
        print(f"Odrzucono import: {error}", file=sys.stderr)
        sys.exit(2)
    separate(folder, decoded, int(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "melband")

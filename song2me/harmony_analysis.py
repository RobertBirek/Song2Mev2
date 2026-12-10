"""Rozszerzona propozycja akordów z gotowych, zsynchronizowanych ścieżek."""

import json
import re
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

from .store import MAX_SECONDS

PITCH_NAMES = "C C# D Eb E F F# G Ab A Bb B".split()
NOTE_ALIASES = {"Db": "C#", "D#": "Eb", "Gb": "F#", "G#": "Ab", "A#": "Bb"}
QUALITIES = {"maj": "", "min": "m", "maj7": "maj7", "min7": "m7", "7": "7"}


def chord_changes(intervals, duration):
    changes = []
    previous = ""
    for interval in intervals:
        time = interval["start_time"]
        if not 0 <= time < duration:
            continue
        root, _, suffix = interval["chord"].partition(":")
        root = NOTE_ALIASES.get(root, root)
        quality = re.split(r"[(/]", suffix, maxsplit=1)[0]
        chord = root + QUALITIES[quality] if root in PITCH_NAMES and quality in QUALITIES else ""
        if chord != previous:
            changes.append({"time": time, "chord": chord})
            previous = chord
    return changes


def analysis_sources(folder, stem_count, refined):
    if stem_count == 2:
        return [folder / "instrumental.wav"]
    if stem_count == 16:
        return [folder / "a_bass.wav", folder / "a_other.wav"]
    if refined:
        return [folder / "bass.wav", *(folder / "refined" / f"{stem}.wav" for stem in ("guitar", "piano", "other"))]
    names = ("bass", "guitar", "piano", "other") if stem_count == 6 else ("bass", "other")
    return [folder / f"{stem}.wav" for stem in names]


def analyze(folder, stem_count, refined):
    from lv_chordia.chord_recognition import chord_recognition

    sources = analysis_sources(folder, stem_count, refined)
    with tempfile.TemporaryDirectory(prefix="song2me-harmony-") as directory:
        mix = Path(directory) / "harmonia.wav"
        command = ["ffmpeg", "-nostdin", "-v", "error", "-filter_complex_threads", "2"]
        for source in sources:
            command.extend(["-i", str(source)])
        if len(sources) > 1:
            command.extend(["-filter_complex", f"amix=inputs={len(sources)}:duration=first:normalize=1"])
        command.extend(["-ac", "1", "-ar", "22050", "-t", str(MAX_SECONDS), str(mix)])
        subprocess.run(command, timeout=60, check=True)
        with wave.open(str(mix), "rb") as audio:
            duration = audio.getnframes() / audio.getframerate()
        return chord_changes(chord_recognition(audio_path=str(mix)), duration)


if __name__ == "__main__":
    print(json.dumps(analyze(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3] == "1")))

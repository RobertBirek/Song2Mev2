"""Integrity checks shared by the worker and the backup verifier."""
import wave

from .store import MAX_SECONDS, STEMS, STEMS_2, STEMS_6, STEMS_16

STEM_SETS = {2: STEMS_2, 4: STEMS, 6: STEMS_6, 16: STEMS_16}
REFINED = ("guitar", "piano", "other")


def frame_count(path):
    with wave.open(path if hasattr(path, "read") else str(path), "rb") as audio:
        frames = audio.getnframes()
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (2, 2, 44100):
            raise ValueError("Niepoprawny format WAV.")
        if not 0 < frames <= MAX_SECONDS * 44100:
            raise ValueError("Niepoprawna długość WAV.")
        # A header alone can still declare the full duration after a short write.
        audio.setpos(frames - 1)
        if len(audio.readframes(1)) != 4:
            raise ValueError("Niepełny WAV.")
        return frames


def validate_tracks(folder, names, expected=None):
    for name in names:
        frames = frame_count(folder / f"{name}.wav")
        if expected is not None and frames != expected:
            raise ValueError("Niezsynchronizowane ścieżki.")
        expected = frames
    return expected

import math
import json
import sys
import wave
from pathlib import Path

from .lyrics import validate_lyrics


def transcribe(source: Path):
    from faster_whisper import WhisperModel

    with wave.open(str(source), "rb") as audio:
        duration = audio.getnframes() / audio.getframerate()
    model = WhisperModel("base", device="cpu", compute_type="int8", cpu_threads=2,
                         revision="ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66")
    segments, _ = model.transcribe(str(source), word_timestamps=True, beam_size=5)
    words = []
    for line, segment in enumerate(segments):
        for word in segment.words or []:
            text = word.word.strip()
            start, end = float(word.start), float(word.end)
            if not text or not math.isfinite(start) or not math.isfinite(end):
                continue
            start, end = max(0.0, start), min(duration, end)
            if end <= start:
                continue
            words.append({"text": text, "start": start, "end": end, "line": line})
    return validate_lyrics(words, duration)


if __name__ == "__main__":
    print(json.dumps({"words": transcribe(Path(sys.argv[1]))}, ensure_ascii=False))

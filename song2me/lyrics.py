import math


def validate_lyrics(words, duration):
    """Validate editable word timings without modifying the source audio."""
    if not isinstance(words, list) or not math.isfinite(duration) or duration <= 0:
        raise ValueError("Niepoprawne dane tekstu.")
    previous_start = -1.0
    previous_line = -1
    for word in words:
        if not isinstance(word, dict):
            raise ValueError("Niepoprawny znacznik czasu lub tekst.")
        text, start, end, line = (word.get(key) for key in ("text", "start", "end", "line"))
        if (not isinstance(text, str) or not text.strip() or len(text) > 200 or
                not isinstance(start, (int, float)) or isinstance(start, bool) or not math.isfinite(start) or
                not isinstance(end, (int, float)) or isinstance(end, bool) or not math.isfinite(end) or
                not isinstance(line, int) or isinstance(line, bool) or line < 0 or line < previous_line or
                not 0 <= start < end <= duration or start < previous_start):
            raise ValueError("Niepoprawny znacznik czasu lub tekst.")
        previous_start, previous_line = start, line
    return words


def active_word(words, position):
    return next((index for index, word in enumerate(words) if word["start"] <= position < word["end"]), None)


def to_enhanced_lrc(words):
    def timestamp(seconds):
        centiseconds = round(seconds * 100)
        return f"{centiseconds // 6000:02d}:{centiseconds // 100 % 60:02d}.{centiseconds % 100:02d}"

    lines = []
    current = None
    for word in words:
        if word["line"] != current:
            current = word["line"]
            lines.append(f"[{timestamp(word['start'])}]")
        elif not lines[-1].endswith("]"):
            lines[-1] += " "
        text = " ".join(word["text"].split())
        lines[-1] += f"<{timestamp(word['start'])}>{text}<{timestamp(word['end'])}>"
    return "\n".join(lines) + ("\n" if lines else "")

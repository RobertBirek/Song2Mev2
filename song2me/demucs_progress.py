import json
import sys
import time
from pathlib import Path


class DemucsProgress:
    def __init__(self, path: Path):
        self.path = path
        self.started_at = time.time()
        self.started = time.monotonic()
        self.percent = -1
        self._publish("loading")

    def _publish(self, phase, percent=None, remaining=None):
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps({
                "phase": phase, "percent": percent, "remaining_seconds": remaining,
                "started_at": self.started_at,
            }))
            temporary.replace(self.path)
        except OSError as error:
            print(f"Demucs: nie można zapisać postępu ({error.strerror}).", file=sys.stderr, flush=True)

    def start(self):
        self.inference_started = time.monotonic()
        self._publish("separating", 0)
        print(f"Demucs: model załadowany ({self.inference_started - self.started:.0f} s).",
              file=sys.stderr, flush=True)

    def chunk(self, chunk):
        if chunk["state"] != "end":
            return
        percent = min(99, 100 * chunk["segment_offset"] // max(1, chunk["audio_length"]))
        if percent <= self.percent:
            return
        elapsed = time.monotonic() - self.inference_started
        remaining = round(elapsed * (100 - percent) / percent) if percent >= 20 else None
        if percent // 10 > self.percent // 10:
            print(f"Demucs: {percent}% osi utworu ({elapsed:.0f} s separacji).", file=sys.stderr, flush=True)
        self.percent = percent
        self._publish("separating", percent, remaining)

    def saving(self):
        self._publish("saving", 100)
        print(f"Demucs: zapis ścieżek ({time.monotonic() - self.started:.0f} s).", file=sys.stderr, flush=True)

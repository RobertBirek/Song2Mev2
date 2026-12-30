"""Private, CPU-only piano analysis. Called in a bounded child of the queue worker."""
import contextlib
import json
import math
import subprocess
import sys
from pathlib import Path


def infer(path, start, end, progress):
    import numpy as np
    import torch
    from piano_transcription_inference import PianoTranscription
    from piano_transcription_inference.utilities import RegressionPostProcessor

    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-ss", str(start), "-i", str(path), "-t", str(end - start),
        "-ac", "1", "-ar", "16000", "-f", "f32le", "-"
    ], timeout=90)
    audio = np.frombuffer(raw, dtype=np.float32)
    if not len(audio):
        raise ValueError("Empty audio")
    # Compare each attack with the upper envelope of this recording. Keep
    # quiet passages in quiet recordings, reject the residual separation floor.
    padded = np.pad(audio, (0, -len(audio) % 800))
    rms = np.sqrt(np.mean(padded.reshape(-1, 800) ** 2, axis=1))
    reference = max(float(np.quantile(rms, .95)), float(rms.max()) * .08)
    floor = max(1e-5, reference * .012)
    if reference < 1e-5:
        return {"notes": [], "pedals": []}
    checkpoint = Path("/app/piano.pth")
    if checkpoint.stat().st_size != 171966578:
        raise ValueError("Missing model")
    torch.set_num_threads(2)
    with contextlib.redirect_stdout(sys.stderr):
        engine = PianoTranscription(device="cpu", checkpoint_path=str(checkpoint))
    # Stitch overlapping windows BEFORE extracting events so even long
    # notes and pedal holds crossing a boundary are emitted only once.
    length = max(1, math.ceil(len(audio) / 160000))
    samples = np.pad(audio, (0, length * 160000 - len(audio)))
    samples *= min(8, .12 / reference, .98 / float(np.abs(samples).max()))
    frames = {}
    with torch.inference_mode():
        engine.model.eval()
        for i in range(2 * length - 1):
            segment = torch.from_numpy(samples[80000*i:80000*i+160000]).unsqueeze(0)
            for name, value in engine.model(segment).items():
                frames.setdefault(name, []).append(value[0].numpy())
            progress(5 + int(85 * (i+1) / (2 * length - 1)))
    data = {k: engine.deframe(np.stack(v))[:math.ceil(len(audio)/160)] for k, v in frames.items()}
    processor = RegressionPostProcessor(100, 88, .3, .3, .1, .2)
    events, holds = processor.output_dict_to_midi_events(data)
    notes = []
    for event in events:
        t = max(0, float(event["onset_time"]))
        duration = min(end-start, float(event["offset_time"])) - t
        p = event["midi_note"]
        if duration < .035 or max(rms[int(t*20):int(t*20)+3], default=0) < floor:
            continue
        onset = data["reg_onset_output"][max(0, round(t*100)-2):round(t*100)+3, p-21]
        notes.append(dict(time=start+t, duration=duration, pitch=p,
                          confidence=round(float(max(onset, default=0)), 4),
                          velocity=min(127, max(1, event["velocity"]))))
    pedals = [{"time": start + max(0., float(h["onset_time"])),
               "end": min(end, start + float(h["offset_time"]))} for h in holds or []
              if 0 <= h["onset_time"] < min(h["offset_time"], end-start)]
    return dict(notes=sorted(notes, key=lambda n: n["time"]), pedals=pedals)


if __name__ == "__main__":
    result = infer(Path(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]),
                   lambda percent: print(percent, flush=True))
    Path(sys.argv[4]).write_text(json.dumps(result, allow_nan=False))

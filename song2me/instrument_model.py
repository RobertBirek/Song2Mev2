"""Offline supervised adaptation for Banquet. Never called by the project queue for training."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import wave

import torch

from .audio_validation import frame_count
from .banquet import Banquet, CHUNK, INSTRUMENTS, example
from .instrument_audio import read_pcm
from .model_files import ADAPTER, CACHE, SHA, verified


def load_adapter():
    digest = (CACHE / "instruments.approved").read_text().strip()
    if not verified(ADAPTER, digest):
        raise ValueError("Brak zatwierdzonych wag Song2Me")
    data = torch.load(ADAPTER, map_location="cpu", weights_only=True)
    z = data["embeddings"]
    if (data["base"] != SHA or data["instruments"] != INSTRUMENTS or z.shape != (2, 768)
            or z.dtype != torch.float32 or not torch.isfinite(z).all()):
        raise ValueError("Niezgodne wagi")
    return z


def examples(root):
    # Split by recording before training, including alternate masters of a song.
    seen = set()
    groups = []
    for split in ("train", "validation"):
        songs = []
        for folder in sorted((root / split).iterdir()):
            if not folder.is_dir():
                continue
            paths = [folder / (s + ".wav") for s in ("mix", *INSTRUMENTS)]
            sizes = {frame_count(path) for path in paths}
            if len(sizes) != 1 or min(sizes) < CHUNK:
                raise ValueError("Wymagane są zsynchronizowane nagrania trwające co najmniej 6 sekund")
            with paths[0].open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").digest()
            if digest in seen:
                raise ValueError("Powtórzony miks")
            seen.add(digest)
            songs.append((paths, min(sizes)))
        if not songs:
            raise ValueError(f"Brak nagrań w {split}")
        groups.append(songs)
    return groups


def segment(paths, start, device):
    parts = []
    for path in paths:
        with wave.open(str(path)) as stream:
            stream.setpos(start)
            values = torch.frombuffer(bytearray(stream.readframes(CHUNK)), dtype=torch.int16)
            parts.append(values.view(-1, 2).T.float() / 32768)
    batch = torch.stack(parts).to(device)
    return batch[0], batch[1:]


def objective(pred, truth):
    # Penalize leakage in absent targets and protect attacks and sustained partials.
    window = torch.hann_window(2048, device=pred.device)

    def spectrum(value):
        return torch.stft(value.flatten(0, 1), 2048, 512, window=window, return_complex=True).abs()

    return (pred - truth).abs().mean() + .02 * (spectrum(pred) - spectrum(truth)).abs().mean()


@torch.no_grad()
def evaluate(model, embeddings, songs, device):
    power, error = torch.zeros(2), torch.zeros(2)
    for paths, length in songs:
        for start in range(0, length-CHUNK+1, CHUNK):
            mix, target = segment(paths, start, device)
            result = model.decode(*model.encode(mix), embeddings, CHUNK)
            power += target.square().mean((1, 2)).cpu()
            error += (result-target).square().mean((1, 2)).cpu()
    if (power < 1e-8).any():
        raise ValueError("Brak instrumentu w zbiorze walidacyjnym")
    return (10 * torch.log10(power / error.clamp_min(1e-12))).tolist()


def train(root, output, epochs, device):
    train_set, validation = examples(root)
    if output.exists() or epochs < 1:
        raise ValueError("Podaj nowy plik wynikowy i dodatnią liczbę epok")
    model = Banquet(device=device)
    rng = random.Random(42)
    initial = []
    with torch.no_grad():
        for index in (1, 2):
            queries = []
            for paths, _ in train_set:
                audio = example(read_pcm(paths[index]))
                if audio is not None:
                    queries.append(model.query(audio.to(device)))
            if not queries:
                raise ValueError("Brak słyszalnych wzorców treningowych")
            initial.append(torch.cat(queries).mean(0))
    # Only the two continuous instrument queries are trainable (1536 scalars).
    embeddings = torch.nn.Parameter(torch.stack(initial))
    optimizer = torch.optim.Adam([embeddings], lr=.01)
    best = -float("inf")
    candidate = None
    for epoch in range(epochs):
        rng.shuffle(train_set)
        for paths, length in train_set:
            mix, truth = segment(paths, rng.randint(0, length-CHUNK), device)
            with torch.no_grad():
                encoded = model.encode(mix)
            optimizer.zero_grad()
            loss = objective(model.decode(*encoded, embeddings, CHUNK), truth)
            loss.backward()
            optimizer.step()
        scores = evaluate(model, embeddings, validation, device)
        print(json.dumps({"epoch": epoch+1, "validation_snr": dict(zip(INSTRUMENTS, scores))}), flush=True)
        if sum(scores) > best:
            best = sum(scores)
            candidate = embeddings.detach().cpu().clone()
    if candidate is None or not torch.isfinite(candidate).all():
        raise ValueError("Niestabilny trening")
    with output.open("xb") as stream:
        torch.save({"base": SHA, "instruments": INSTRUMENTS, "embeddings": candidate}, stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    args = parser.parse_args()
    torch.set_num_threads(2)
    train(args.dataset, args.output, args.epochs, args.device)

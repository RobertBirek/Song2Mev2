"""CPU adapter for Banquet vdbgp-pre-aug-bal (Watcharasupat & Lerch, 2024).

Implements the published Bandit GRU, OpenMIC PaSST and FiLM inference graph in
PyTorch. Both instruments share the expensive time/frequency encoder. See
docs/instrument-versions.md for attribution, weight license and windowing.
"""
import hashlib
import math

import numpy as np
import torch
from torch.nn import functional as F

from .model_files import CHECKPOINT, SHA

RATE = 44100
CHUNK = RATE * 6
INSTRUMENTS = ("guitar", "piano")


class Banquet:
    def __init__(self, path=CHECKPOINT, device="cpu"):
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != SHA:
                raise ValueError("Niepoprawne wagi Banquet")
        state = torch.load(path, weights_only=True, map_location="cpu", mmap=True)["state_dict"]
        self.w = {k[6:]: v.to(device) for k, v in state.items() if k.startswith("model.")}
        self.grus = []
        for i in range(16):
            prefix = f"tf_model.seqband.{i}.rnn."
            layer = torch.nn.GRU(128, 256, batch_first=True, bidirectional=True)
            layer.load_state_dict({k[len(prefix):]: v for k, v in self.w.items() if k.startswith(prefix)})
            self.grus.append(layer.eval().requires_grad_(False).to(device))
        # Filter centers are uniformly spaced in log2 from bin 1 to 1024.
        self.bands = []
        for i in range(64):
            start = math.floor(2 ** (10 * (i / 63 - 1 / 64)))
            width = self.w[f"mask_estim.freq_weights/{i}"].numel()
            self.bands.append(slice(start, start + width))
        self.window = self.w["stft.window"]

    def pair(self, key):
        return self.w[key + ".weight"], self.w[key + ".bias"]

    def norm(self, x, key, eps=1e-5):
        return F.layer_norm(x, (x.size(-1),), *self.pair(key), eps)

    def linear(self, x, key):
        return F.linear(x, *self.pair(key))

    def query(self, stereo):
        """One ten-second timbre example, encoded locally without model downloads."""
        kernel = self.w["query_encoder.resample.kernel"]
        width = (kernel.size(-1) - 441) // 2
        audio = F.pad(stereo.mean(0)[None, None], (width, width + 441))
        x = F.conv1d(audio, kernel, stride=441).transpose(1, 2).reshape(1, -1)[:, :320000]
        x = x[:, 1:] - .97 * x[:, :-1]
        power = torch.stft(x, 1024, 320, 800, torch.hann_window(800, periodic=False, device=x.device),
                           return_complex=True).abs().square()
        # Kaldi triangular mel filters at 32 kHz, from 0 to 15 kHz.
        bins = torch.arange(512, device=x.device) * (32000 / 1024)
        scale = torch.log1p(bins / 700.) * (129 / math.log1p(15000 / 700.))
        centers = torch.arange(1, 129, device=x.device)[:, None]
        banks = (1 - (scale - centers).abs()).clamp_min(0)
        mel = ((banks @ power[:, :-1, :998] + 1e-5).log() + 4.5) / 5
        p = "query_encoder.passt.net."
        x = F.conv2d(mel[:, None], *self.pair(p+"patch_embed.proj"), stride=10)
        x = x + self.w[p+"time_new_pos_embed"][..., :x.size(-1)] + self.w[p+"freq_new_pos_embed"]
        tokens = torch.cat([self.w[p+"cls_token"], self.w[p+"dist_token"]], 1)
        x = torch.cat([tokens + self.w[p+"new_pos_embed"], x.flatten(2).transpose(1, 2)], 1)
        for i in range(12):
            b = p + f"blocks.{i}."
            qkv = self.linear(self.norm(x, b+"norm1", 1e-6), b+"attn.qkv")
            q, k, v = qkv.reshape(1, -1, 3, 12, 64).permute(2, 0, 3, 1, 4)
            attended = F.scaled_dot_product_attention(q, k, v).transpose(1, 2).reshape_as(x)
            x = x + self.linear(attended, b+"attn.proj")
            hidden = self.linear(self.norm(x, b+"norm2", 1e-6), b+"mlp.fc1")
            x = x + self.linear(F.gelu(hidden), b+"mlp.fc2")
        return self.norm(x[:, :2], p+"norm", 1e-6).mean(1)

    def encode(self, stereo):
        spec = torch.stft(stereo, 2048, 512, window=self.window, return_complex=True)
        real = torch.view_as_real(spec / self.window.norm()).permute(2, 0, 3, 1)
        bands = []
        for i, band in enumerate(self.bands):
            p = f"band_split.norm_fc_modules.{i}."
            bands.append(self.linear(self.norm(real[..., band].flatten(1), p+"norm"), p+"fc"))
        x = torch.stack(bands)
        for i, gru in enumerate(self.grus):
            p = f"tf_model.seqband.{i}."
            result, _ = gru(self.norm(x, p+"norm"))
            x = (x + self.linear(result, p+"fc")).transpose(0, 1)
        z = F.group_norm(x.permute(2, 0, 1)[None], 8, *self.pair("film.gn"))
        return spec, z.permute(0, 2, 3, 1)

    def decode(self, spec, z, embeddings, length):
        def film(name):
            p = "film." + name
            return self.linear(F.elu(self.linear(embeddings, p+".0")), p+".2")[:, None, None, :]

        x = z * film("gamma") + film("beta")
        masks = spec.new_zeros((len(x), *spec.shape))
        for i, band in enumerate(self.bands):
            p = f"mask_estim.norm_mlp.{i}."
            hidden = self.linear(self.norm(x[:, i], p+"norm"), p+"hidden.0").tanh()
            out = F.glu(self.linear(hidden, p+"output.0"), dim=-1)
            mask = torch.view_as_complex(out.reshape(len(x), len(hidden[0]), 2, -1, 2).contiguous())
            weights = self.w[f"mask_estim.freq_weights/{i}"]
            masks[:, :, band, :] += mask.permute(0, 2, 3, 1) * weights.float()[:, None]
        wave = torch.istft((spec * masks).flatten(0, 1), 2048, 512, window=self.window, length=length)
        return wave.reshape(len(x), 2, length)


def example(samples):
    """Use the highest-energy ten seconds of the corresponding existing stem as query only."""
    length = RATE * 10
    if samples.shape[-1] < length:
        samples = np.tile(samples, (1, math.ceil(length / samples.shape[-1])))
    energies = [np.mean(samples[:, i:i+length].astype(np.float32)**2)
                for i in range(0, samples.shape[-1]-length+1, RATE)]
    start = int(np.argmax(energies)) * RATE
    if max(energies) < (32768 * .001)**2:
        # A near-silent timbre query can return an unrelated, loud instrument.
        return None
    return torch.from_numpy(samples[:, start:start+length].astype(np.float32) / 32768)


def separate(samples, folder, progress, learned=None):
    from .instrument_audio import read_pcm
    model = Banquet()
    progress.start()
    names = list(INSTRUMENTS)
    if learned is None:
        queries = []
        for name in INSTRUMENTS:
            audio = read_pcm(folder / 'refined' / (name+'.wav'))
            query = example(audio)
            if query is None:
                names.remove(name)
            else:
                queries.append(model.query(query))
        if not queries:
            raise ValueError("Brak słyszalnych wzorców instrumentów")
        learned = torch.cat(queries)
    length = samples.shape[1]
    result = np.zeros((len(names), 2, length), dtype=np.float32)
    hop = CHUNK // 2
    window = torch.hann_window(CHUNK)
    for start in range(-hop, length, hop):
        a, b = max(0, start), min(length, start+CHUNK)
        chunk = torch.zeros(2, CHUNK)
        chunk[:, a-start:b-start] = torch.from_numpy(samples[:, a:b].astype(np.float32)) / 32768
        estimate = model.decode(*model.encode(chunk), learned, CHUNK) * window
        result[:, :, a:b] += estimate[:, :, a-start:b-start].numpy()
        progress.chunk(dict(state="end", segment_offset=start+hop, audio_length=length))
    return dict(zip(names, result))

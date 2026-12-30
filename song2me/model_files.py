"""Only locally provisioned weights are eligible for the private worker."""
import hashlib
from pathlib import Path

from .versions import BANQUET, CUSTOM

CACHE = Path.home() / ".cache/song2me"
CHECKPOINT = CACHE / "banquet.ckpt"
SHA = "2b2941f55625d7347b38aac7f290773b7ccaf6ab87a7e8a9241f06c48bd50b23"
ADAPTER = CACHE / "instruments.pt"


def verified(path, digest):
    try:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == digest
    except OSError:
        return False


def installed():
    if not verified(CHECKPOINT, SHA):
        return []
    try:
        digest = (CACHE / "instruments.approved").read_text().strip()
    except OSError:
        return [BANQUET]
    return [BANQUET, CUSTOM] if verified(ADAPTER, digest) else [BANQUET]

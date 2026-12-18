"""Copy only a verified local Song2Me snapshot to a dedicated Restic repository."""
import argparse
import configparser
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .backup import REPO, VERIFIED, file_hashes, fingerprint, verify

REMOTE = "s3:https://eu2.contabostorage.com/song2me/song2me-restic"
PROFILE = Path(os.environ.get("CREDENTIALS_DIRECTORY", "/root/.aws")) / "credentials"
PASSWORD = Path("/etc/song2me/restic-s3-password")
LOCAL_PASSWORD = Path("/etc/song2me/restic-password")
STATE = Path("/var/lib/song2me-s3")


def credentials(path):
    # The same Contabo profile is used by other VPS services. Limit our
    # subprocess to this profile and a fixed destination, without proxy overrides.
    config = configparser.ConfigParser(interpolation=None)
    try:
        with path.open() as stream:
            config.read_file(stream)
    except (configparser.Error, UnicodeError):
        raise ValueError("Nie można odczytać profilu Contabo") from None
    env = {"PATH": "/usr/bin:/bin", "GOMAXPROCS": "2", "AWS_EC2_METADATA_DISABLED": "true",
           "AWS_DEFAULT_REGION": "eu2"}
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        value = config.get("contabo", name, fallback="").strip()
        if not value:
            raise ValueError(f"Brak {name} dla Contabo")
        env[name] = value
    return env


def read_verified(path):
    if not 0 <= time.time() - path.stat().st_mtime < 24 * 3600:
        raise ValueError("Brak aktualnej zweryfikowanej kopii lokalnej")
    record = json.loads(path.read_text())
    if not all(re.fullmatch("[0-9a-f]{64}", record[key]) for key in ("id", "sha256")):
        raise ValueError("Nieprawidłowe potwierdzenie kopii lokalnej")
    if not isinstance(record.get("bytes"), int) or record["bytes"] <= 0:
        raise ValueError("Brak rozmiaru kopii")
    return record


def copy_snapshot(remote, source, record, state, *, restore=False):
    remote("copy", *source, record["id"])
    snapshots = json.loads(remote("snapshots", "--json", "--tag", "song2me"))
    matches = [s["id"] for s in snapshots if s.get("original") == record["id"]]
    if len(matches) != 1 or not re.fullmatch("[0-9a-f]{64}", matches[0]):
        raise ValueError("Nie można jednoznacznie ustalić kopii S3")
    snapshot_id = matches[0]
    remote("check")
    last = state / "last-restore"
    if restore or not last.exists() or time.time() - last.stat().st_mtime >= 7 * 86400:
        if shutil.disk_usage(state).free < record["bytes"] + 8 * 1024**3:
            raise OSError("Brak rezerwy miejsca na odtworzenie z S3")
        with tempfile.TemporaryDirectory(dir=state) as target:
            remote("restore", snapshot_id, "--target", target, "--verify")
            if fingerprint(file_hashes(Path(target))) != record["sha256"]:
                raise ValueError("Pliki z S3 różnią się od zweryfikowanej kopii")
            projects, tracks = verify(Path(target))
            print(f"S3 odtworzono {projects} projektów i {tracks} WAV, SHA-256 zgodne")
        last.write_text(snapshot_id)
    print(f"S3 zweryfikowano repozytorium i kopię {snapshot_id}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true")
    mode.add_argument("--restore", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    for path in (PROFILE, PASSWORD, LOCAL_PASSWORD):
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            raise ValueError(f"Wymagany prywatny plik {path} (0600)")
    if not PASSWORD.read_bytes().strip() or PASSWORD.read_bytes().strip() == LOCAL_PASSWORD.read_bytes().strip():
        raise ValueError("Repozytorium S3 wymaga odrębnego hasła")
    env = credentials(PROFILE)
    source = ("--from-repo", REPO, "--from-password-file", LOCAL_PASSWORD)

    def remote(*command):
        return subprocess.check_output(["restic", "-r", REMOTE, "-p", PASSWORD, "--no-cache",
                                        "-o", "s3.region=eu2", "-o", "s3.bucket-lookup=path",
                                        "--retry-lock", "2m", *command], env=env, text=True, timeout=3600)

    if args.init:
        remote("init", *source, "--copy-chunker-params")
        return
    record = read_verified(VERIFIED)
    STATE.mkdir(mode=0o700, exist_ok=True)
    copy_snapshot(remote, source, record, STATE, restore=args.restore)


if __name__ == "__main__":
    main()

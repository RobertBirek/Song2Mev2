import io
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient

from song2me.api import create_app
from song2me.stem_export import open_archive
from song2me.store import STEMS, STEMS_6, STEMS_16, Store


class StemExportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.store = Store(root)
        self.key = self.store.reserve("song.wav")
        self.base = f"/api/projects/{self.key}"
        self.folder = root / self.key
        self.folder.mkdir()
        self.store.update(self.key, "ready")
        self.client = TestClient(create_app(root, "test"))
        self.addCleanup(self.client.close)
        self.client.auth = ("song2me", "test")
        for value, name in enumerate(STEMS, 1):
            self.write(name, value)

    def write(self, name, value, frames=100):
        with wave.open(str(self.folder / f"{name}.wav"), "wb") as file:
            file.setparams((2, 2, 44100, 0, "NONE", ""))
            file.writeframes(struct.pack("<hh", value, -value) * frames)

    def test_zip_is_private_and_contains_only_original_stems(self):
        (self.folder / "original").write_bytes(b"input")
        url = self.base + "/stems.zip"
        self.assertEqual(self.client.get(url, auth=None).status_code, 401)
        response = self.client.get(url)
        self.assertEqual(response.headers["content-type"], "application/zip")
        self.assertEqual(response.headers["cache-control"], "no-store")
        with ZipFile(io.BytesIO(response.content)) as archive:
            self.assertEqual(archive.namelist(), [f"{name}.wav" for name in STEMS])
            for name in archive.namelist():
                self.assertEqual(archive.read(name), (self.folder / name).read_bytes())

    def test_refinement_does_not_change_open_four_track_project(self):
        (self.folder / "refined").mkdir()
        for name in ("guitar", "piano", "other"):
            self.write(f"refined/{name}", 50)
        self.store.enqueue_refinement(self.key)
        self.store.claim_refinement()
        self.store.finish_refinement(self.key, "ready")
        for layout, names, prefix in ((4, STEMS, ""), (6, STEMS_6, "refined/")):
            expected = (self.folder / f"{prefix}other.wav").read_bytes()
            other = self.base + "/stems/other"
            self.assertEqual(self.client.get(other, headers={"X-Song2Me-Layout": str(layout)}).content, expected)
            self.assertEqual(self.client.get(f"{other}?layout={layout}").content, expected)
            response = self.client.get(f"{self.base}/stems.zip?layout={layout}")
            with ZipFile(io.BytesIO(response.content)) as archive:
                self.assertEqual(archive.namelist(), [f"{name}.wav" for name in names])
                self.assertEqual(archive.read("other.wav"), expected)

    def test_damaged_or_inconsistent_audio_is_rejected_before_streaming(self):
        url = self.base + "/stems.zip"
        self.assertEqual(self.client.get(url + "?layout=6").status_code, 409)
        self.write("bass", 1, frames=99)
        self.assertEqual(self.client.get(url).status_code, 409)
        (self.folder / "bass.wav").unlink()
        self.assertEqual(self.client.get(url).status_code, 409)
        self.store.update(self.key, "failed")
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_stream_keeps_open_files_and_bounds_chunk_size(self):
        paths = {}
        for name in STEMS_16:
            self.write(name, 70, frames=70000)
            paths[name] = self.folder / f"{name}.wav"
        chunks = open_archive(paths)
        for path in paths.values():
            path.unlink()
        data = io.BytesIO()
        for chunk in chunks:
            self.assertLess(len(chunk), 270000)
            data.write(chunk)
        with ZipFile(data) as archive:
            self.assertEqual(len(archive.namelist()), 16)
            self.assertIsNone(archive.testzip())

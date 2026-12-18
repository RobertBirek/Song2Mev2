import io
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from song2me.api import create_app
from song2me.audition import RATE, TRACKS, candidate_starts, compare_vocals, read_audition
from song2me.store import Store
from song2me.worker import run


class AuditionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name))
        self.project = self.store.reserve("song.wav")
        self.folder = self.store.root / self.project
        self.folder.mkdir()
        self.store.update(self.project, "uploaded")
        self.original = self.folder / "original"
        self.path = "/api/projects/" + self.project
        self.client = TestClient(create_app(self.store.root, "test"))
        self.addCleanup(self.client.close)
        self.client.auth = ("song2me", "test")
        self.client.headers["X-Song2Me-Request"] = "1"

    def audio(self, seconds=14, active=1):
        with wave.open(str(self.original), "wb") as target:
            target.setparams((2, 2, RATE, 0, "NONE", ""))
            target.writeframes(bytes(4 * RATE * (seconds - active)))
            target.writeframes(np.tile(np.array([3000, -3000], dtype="<i2"), RATE * active).tobytes())

    def compare(self, silent_first=False):
        models, inputs = [], []

        class FakeSeparator:
            def __init__(self, model, **kwargs):
                models.append(model)

            def separate_tensor(self, audio, rate):
                inputs.append(audio.copy())
                result = audio.copy() * (1 if len(models) == 1 else -.25)
                if silent_first and len(inputs) == 1:
                    result.fill(0)
                audio[:] = 0
                return None, {"vocals": SimpleNamespace(detach=lambda: SimpleNamespace(numpy=lambda: result))}

        with patch.dict(sys.modules, {"torch": SimpleNamespace(from_numpy=lambda x: x),
                                     "demucs.api": SimpleNamespace(Separator=FakeSeparator)}):
            compare_vocals(self.folder, self.original)
        self.assertEqual(models, ["htdemucs", "htdemucs_6s"])

        return inputs

    def test_voice_band_over_louder_bass_and_retry_when_first_is_instrumental(self):
        with wave.open(str(self.original), "wb") as target:
            target.setparams((2, 2, RATE, 0, "NONE", ""))
            for frequency, gain in [(60, 20000), (600, 8000), (850, 5000)]:
                tone = (gain * np.sin(np.arange(RATE) * 2 * np.pi * frequency / RATE)).astype("<i2")
                target.writeframes(np.repeat(tone, 2).tobytes() * 12)
        self.assertEqual(candidate_starts(self.original), [12, 24, 0])
        inputs = self.compare(silent_first=True)
        self.assertEqual(len(inputs), 3)
        self.assertEqual(read_audition(self.folder)["start"], 24)
        np.testing.assert_array_equal(inputs[1], inputs[2])

    def test_sparse_voice_skips_similarity(self):
        self.audio()
        self.compare()
        self.assertIsNone(read_audition(self.folder)["similarity"])

    def test_preview_then_full_separation(self):
        self.audio(active=6)
        self.assertFalse(self.store.enqueue(self.project, 6, "audition"))
        post = self.path + "/separate"
        sample = self.path + "/audition/"
        self.assertEqual(self.client.post(post, json={"model": "audition"}).status_code, 202)
        self.assertEqual(self.client.post(post, json={"model": "demucs"}).status_code, 409)

        def separate(args, **kwargs):
            self.assertEqual(args[-2:], ["4", "audition"])
            self.compare()
            self.assertEqual(self.client.get(sample + "a").status_code, 404)
            return SimpleNamespace(returncode=0)

        with patch("song2me.worker.subprocess.run", side_effect=separate), \
                patch("song2me.worker.faulthandler"), \
                patch("song2me.worker.time.sleep", side_effect=StopIteration), self.assertRaises(StopIteration):
            run(self.store.root)
        project = self.client.get("/api/projects").json()[0]
        self.assertEqual(project["status"], "uploaded")
        self.assertEqual(project["audition"], {"start": 2, "duration": 12, "similarity": -1})
        self.assertEqual(self.client.get(sample + "a", auth=None).status_code, 401)
        for variant in "ab":
            response = self.client.get(sample + variant)
            self.assertEqual(response.content, (self.folder / f"audition-{variant}.wav").read_bytes())
        self.assertEqual(self.client.get(sample + "original").status_code, 422)
        self.assertEqual(self.client.post(post, json={"model": "demucs_6s"}).status_code, 202)
        self.assertEqual(self.client.get(sample + "a").status_code, 404)
        self.assertIsNone(self.client.get("/api/projects").json()[0]["audition"])

    def test_short_clip_and_truncated_output(self):
        self.audio(1)
        self.compare()
        self.assertEqual(read_audition(self.folder)["duration"], 1)
        (self.folder / f"{TRACKS[1]}.wav").write_bytes(b"")
        self.assertIsNone(read_audition(self.folder))


class MobileTest(unittest.TestCase):
    def test_mobile_mixer_and_audition(self):
        from playwright.sync_api import sync_playwright, expect
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((2, 2, RATE, 0, "NONE", ""))
            target.writeframes(bytes(4 * RATE * 3))

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True)
            page.set_default_timeout(12000)
            project = {"id": "test", "name": "Test.wav", "status": "uploaded", "mix": None, "stem_count": 4}
            choices = []

            def submit(route):
                choices.append(route.request.post_data_json)
                if choices[-1]["model"] == "audition":
                    project.update(model="audition", audition={"start": 2, "duration": 3, "similarity": .85})
                else:
                    project.update(model="demucs_6s", status="ready", audition=None)
                route.fulfill(status=202, json={"id": "test"})

            page.route("**/api/**", lambda route: route.fulfill(json=[]))
            page.route("**/api/projects", lambda route: route.fulfill(json=[project]))
            page.route("**/api/projects/test/separate", submit)
            for path in ("original", "audition/*", "stems/*"):
                page.route("**/api/projects/test/" + path,
                           lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")

            def button(name):
                return page.get_by_role("button", name=name, exact=True)

            button("Projekty").tap()
            button("Oryginał").tap()
            button("Porównaj modele wokalu").tap()
            button("Odtwórz próbki").tap()
            button("Zatrzymaj próbki").wait_for()
            button("B · HTDemucs 6s").tap()
            expect(button("B · HTDemucs 6s")).to_have_attribute("aria-pressed", "true")
            button("Zatrzymaj próbki").tap()
            button("Rozdziel ścieżki").tap()
            button("Otwórz mikser").tap()
            self.assertEqual(choices, [{"model": model, "stem_count": 4} for model in ("audition", "demucs_6s")])
            for width in (320, 390, 430):
                page.set_viewport_size({"width": width, "height": 700})
                page.locator("#gain-vocals").evaluate("e => e.scrollIntoView({block:'center'})")
                expect(button("Odtwórz")).to_be_in_viewport(ratio=1)
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                self.assertGreater(page.locator("#gain-vocals").bounding_box()["width"], width * .25)
            button("Odtwórz").tap()
            button("Pauza").tap()
            browser.close()

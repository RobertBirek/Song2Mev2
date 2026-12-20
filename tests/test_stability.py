import fcntl
import io
import math
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from song2me.api import create_app
from song2me.store import Store


def wav(seconds=1):
    data = io.BytesIO()
    with wave.open(data, "wb") as audio:
        audio.setparams((1, 1, 8000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\x80" * (8000 * seconds))
    return data.getvalue()


class ImportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.client = TestClient(create_app(self.root, "test"))
        self.addCleanup(self.client.close)
        self.client.auth = ("song2me", "test")
        self.client.headers.update({"X-Song2me-Request": "1", "X-Filename": "test.wav"})

    def test_bad_upload_releases_slot_and_files(self):
        for content in (b"not audio", wav(601)):
            with self.subTest(length=len(content)):
                response = self.client.post("/api/projects", content=content)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(Store(self.root).list(), [])
                self.assertFalse(any(self.root.glob("*/original")))

    def test_publish_only_after_metadata(self):
        states = []

        def tags(path, *, probe):
            states.append(Store(self.root).find(path.parent.name)["status"])
            return {"title": "Test"}

        with patch("song2me.metadata.read_tags", tags):
            response = self.client.post("/api/projects", content=wav())
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(states, ["uploading"])
        self.assertEqual(self.client.get("/api/projects").json()[0]["metadata"]["title"], "Test")

    def test_import_reads_duration_tags_and_cover_in_one_probe(self):
        source = self.root / "sample.mp3"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1",
                        "-f", "lavfi", "-i", "color=blue:s=64x64:d=0.1",
                        "-map", "0:a", "-map", "1:v", "-frames:v", "1", "-threads", "1",
                        "-c:v", "mjpeg", "-disposition:v", "attached_pic",
                        "-metadata", "title=Próba", "-metadata", "date=2026", str(source)], check=True)
        probes = []
        run = subprocess.run

        def trace(args, **kwargs):
            if args[0] == "ffprobe":
                probes.append(args)
            return run(args, **kwargs)

        content = source.read_bytes()
        with patch("subprocess.run", trace):
            response = self.client.post("/api/projects", headers={"X-Filename": source.name}, content=content)
        self.assertEqual(response.status_code, 202, response.text)
        item, = self.client.get("/api/projects").json()
        self.assertEqual(item["metadata"]["title"], "Próba")
        self.assertEqual(item["metadata"]["release_date"], "2026")
        self.assertTrue(item["has_cover"])
        self.assertEqual((self.root / item["id"] / "original").read_bytes(), content)
        self.assertEqual(len(probes), 1)

    def test_container_with_only_video_is_not_an_audio_upload(self):
        source = self.root / "video.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=64x64:d=1",
                        "-c:v", "mpeg4", str(source)], check=True)
        response = self.client.post("/api/projects", headers={"X-Filename": "video.m4a"}, content=source.read_bytes())
        self.assertEqual(response.status_code, 422)
        self.assertEqual(Store(self.root).list(), [])

    def test_low_disk_blocks_reservation(self):
        with patch("shutil.disk_usage") as usage:
            usage.return_value.free = 1024
            response = self.client.post("/api/projects", content=wav())
        self.assertEqual(response.status_code, 507)
        self.assertFalse(Store(self.root).list())

    def test_disk_reservations_cover_retries_and_queued_refinements(self):
        store = Store(self.root)
        first = store.reserve("first.wav")
        second = store.reserve("second.wav")
        store.update(first, "failed")
        store.update(second, "ready")
        folder = self.root / second
        folder.mkdir()
        (folder / "other.wav").touch()
        with patch("song2me.store.shutil.disk_usage") as usage:
            usage.return_value.free = 0
            separate = f"/api/projects/{first}/separate"
            refine = f"/api/projects/{second}/refinement"
            self.assertEqual(self.client.post(separate, json={}).status_code, 507)
            self.assertEqual(self.client.post(refine).status_code, 507)
            self.assertEqual(store.find(first)["status"], "failed")
            self.assertIsNone(store.find_refinement(second))
            usage.return_value.free = 1024**3
            self.assertEqual(self.client.post(refine).status_code, 202)
            self.assertEqual(self.client.post(separate, json={}).status_code, 507)
            usage.return_value.free += 512 * 1024**2
            self.assertEqual(self.client.post(separate, json={}).status_code, 202)

    def test_health_is_private_and_checks_database(self):
        self.assertEqual(self.client.get("/api/health", auth=None).status_code, 401)
        self.assertEqual(self.client.get("/api/health").status_code, 200)

    def test_worker_check_requires_lock_owner(self):
        from song2me.health import refresh_worker

        def healthy():
            return subprocess.run([sys.executable, "-m", "song2me.health", "worker", str(self.root)]).returncode == 0

        with (self.root / "worker.lock").open("w+b") as lock:
            self.assertFalse(healthy())
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertFalse(healthy())
            refresh_worker(lock)
            self.assertTrue(healthy())
        self.assertFalse(healthy())

    def test_tempo_map_validation_and_persistence(self):
        store = Store(self.root)
        project = store.reserve("tempo.wav")
        store.update(project, "ready")
        path = f"/api/projects/{project}"
        rhythm = dict(bpm=100.5, beats=3, anchor=.12, grid=True, snap=True, click=False,
                      changes=[dict(at=12, bpm=125), dict(at=25, bpm=98)])
        mix = dict(start=0, end=5, rhythm=rhythm, tracks={
            stem: dict(gain=1, mute=False, solo=False) for stem in ("vocals", "bass", "drums", "other")
        })
        self.assertEqual(self.client.put(path + "/mix", json=mix).status_code, 204)
        preset = self.client.post(path + "/mix-presets", json={"name": "Tempo", "mix": mix})
        self.assertEqual(preset.json()["mix"], mix)
        for patch in (dict(bpm=0), dict(beats=5), dict(anchor=-1), dict(snap="true"),
                      dict(changes=[dict(at=0, bpm=123)]), dict(changes=[dict(at=1, bpm=301)]),
                      dict(changes=rhythm["changes"][::-1]), dict(changes=rhythm["changes"] * 2),
                      dict(changes=[dict(at=i+1, bpm=120) for i in range(65)])):
            invalid = {**mix, "rhythm": {**rhythm, **patch}}
            self.assertEqual(self.client.put(path + "/mix", json=invalid).status_code, 422)
        self.assertEqual(self.client.get("/api/projects").json()[0]["mix"], mix)
        self.assertEqual(self.client.get(path + "/mix-presets").json()[0]["mix"], mix)

    def test_master_is_bounded_and_persists_in_mix_and_preset(self):
        store = Store(self.root)
        project = store.reserve("mix.wav")
        store.update(project, "ready")
        path = f"/api/projects/{project}"
        mix = {"master": 1.5, "start": 0, "end": 1, "tracks": {
            stem: {"gain": 1, "mute": False, "solo": False}
            for stem in ("vocals", "bass", "drums", "other")
        }}
        self.assertEqual(self.client.put(path + "/mix", json=mix).status_code, 422)
        mix["master"] = 0.35
        mix["tracks"]["vocals"]["pan"] = -1.01
        self.assertEqual(self.client.put(path + "/mix", json=mix).status_code, 422)
        mix["tracks"]["vocals"]["pan"] = -0.75
        for invalid in ([0] * 4, [0] * 6, [0, 0, 0, 0, 13], [-13, 0, 0, 0, 0], [True] * 5):
            mix["tracks"]["vocals"]["eq"] = invalid
            self.assertEqual(self.client.put(path + "/mix", json=mix).status_code, 422)
        mix["tracks"]["vocals"]["eq"] = [12, 0, -6, 3, -12]
        mix["limiter"] = "false"
        self.assertEqual(self.client.put(path + "/mix", json=mix).status_code, 422)
        mix["limiter"] = True
        self.assertEqual(self.client.put(path + "/mix", json=mix).status_code, 204)
        self.assertEqual(self.client.get("/api/projects").json()[0]["mix"], mix)
        preset = self.client.post(path + "/mix-presets", json={"name": "Cicho", "mix": mix})
        self.assertEqual(preset.json()["mix"], mix)


class MixerTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        page = self.page = browser.new_page()
        page.set_default_timeout(20000)
        page.route("**/api/**", lambda route: route.fulfill(json=[]))
        page.route("**/api/projects", lambda route: route.fulfill(json=[
            {"id": key, "name": key + ".wav", "status": "ready", "mix": None, "stem_count": 4} for key in ("one", "two")
        ]))
        page.route("**/api/projects/one/stems/*", lambda route: route.fulfill(body=wav(), content_type="audio/wav"))
        page.route("**/api/projects/two/stems/*", lambda route: route.fulfill(status=404, json={"detail": "Brak audio"}))
        page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        page.get_by_role("button", name="Projekty", exact=True).click()
        page.locator(".projects li").filter(has_text="one.wav").get_by_text("Otwórz", exact=True).click()
        page.locator("#gain-vocals").fill("0.4")

    def test_misaligned_tracks_keep_the_previous_mix(self):
        page = self.page
        page.on("dialog", lambda dialog: dialog.accept())
        page.route("**/api/projects/two/stems/*", lambda route: route.fulfill(
            body=wav(2 if route.request.url.endswith("/bass") else 1), content_type="audio/wav"))
        page.get_by_role("button", name="Projekty", exact=True).click()
        page.locator(".projects li").filter(has_text="two.wav").get_by_text("Otwórz", exact=True).click()
        page.get_by_text("Ścieżki mają różną długość", exact=False).wait_for()
        page.get_by_role("button", name="Studio", exact=True).click()
        self.assertEqual(page.locator("#gain-vocals").input_value(), "0.4")

    def test_failed_switch_keeps_unsaved_mix(self):
        page = self.page
        page.get_by_role("button", name="Projekty", exact=True).click()
        dialogs = []
        page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.accept()))
        page.locator(".projects li").filter(has_text="two.wav").get_by_text("Otwórz", exact=True).click()
        page.get_by_text("Brak audio", exact=True).wait_for()
        self.assertEqual(len(dialogs), 1)
        page.get_by_role("button", name="Studio", exact=True).click()
        self.assertEqual(page.locator("#gain-vocals").input_value(), "0.4")
        page.get_by_text("Niezapisane zmiany").wait_for()

    def test_export_without_full_render_and_master_gain(self):
        page = self.page
        page.evaluate("""() => {
            window.OfflineAudioContext = class { constructor() { throw Error("full render"); } };
        }""")
        export = page.get_by_role("tab", name="Eksport", exact=True)
        download = page.get_by_role("button", name="Pobierz cały miks", exact=True)
        export.click()
        download.click()
        download.click(trial=True)
        self.assertFalse(page.get_by_text("full render", exact=True).is_visible())
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(struct.pack("<hh", 4096, -2048) * 44101)
        page.route("**/api/projects/two/stems/*", lambda route: route.fulfill(body=data.getvalue(), content_type="audio/wav"))
        page.on("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="Projekty", exact=True).click()
        page.locator(".projects li").filter(has_text="two.wav").get_by_text("Otwórz", exact=True).click()
        master = page.get_by_role("slider", name="Głośność miksu")
        self.assertEqual(master.input_value(), "1")
        master.fill("0.5")
        export.click()
        with page.expect_download() as downloaded:
            download.click()
        with wave.open(str(downloaded.value.path())) as output:
            self.assertEqual(output.getnframes(), 44101)
            self.assertEqual(output.readframes(44101), struct.pack("<hh", 8192, -4096) * 44101)
        page.get_by_role("button", name="Przywróć głośność miksu").click()
        self.assertEqual(master.input_value(), "1")

    def test_pcm_endpoints_and_optional_wav_level_are_independent_of_stem_downloads(self):
        page = self.page
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", ""))
            target.writeframes(struct.pack("<hhhh", 32767, -32768, 22000, -22000) * 22050)
        page.route("**/api/projects/two/stems/*", lambda route: route.fulfill(
            body=data.getvalue(), content_type="audio/wav"))
        page.on("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="Projekty", exact=True).click()
        page.locator(".projects li").filter(has_text="two.wav").get_by_text("Otwórz", exact=True).click()
        page.get_by_label("Solo: Wokal").click()
        page.get_by_role("tab", name="Eksport", exact=True).click()
        download = page.get_by_role("button", name="Pobierz cały miks", exact=True)
        with page.expect_download() as downloaded:
            download.click()
        with wave.open(str(downloaded.value.path())) as output:
            self.assertEqual(struct.unpack("<hh", output.readframes(1)), (32767, -32768))
            self.assertEqual(struct.unpack("<hh", output.readframes(1)), (22000, -22000))
        page.get_by_label("Wyrównaj głośność pobieranego miksu WAV").check()
        with page.expect_download() as normalized:
            download.click()
        with wave.open(str(normalized.value.path())) as output:
            left, right = struct.unpack("<hh", output.readframes(1))
            amplitude = 32768 * 10 ** (-18 / 20) / ((1 + (22000 / 32768) ** 2) / 2) ** 0.5
            self.assertAlmostEqual(left, amplitude, delta=1)
            self.assertAlmostEqual(right, -amplitude, delta=1)
        page.get_by_text("Pobierz osobne ścieżki", exact=False).click()
        self.assertEqual(page.get_by_role("link", name="Pobierz WAV · Bas").get_attribute("href"),
                         "/api/projects/two/stems/bass?layout=4")
        self.assertEqual(page.get_by_role("link", name="Wszystkie w ZIP").get_attribute("href"),
                         "/api/projects/two/stems.zip?layout=4")

    def test_edit_during_save_stays_dirty(self):
        page = self.page
        pending = []
        page.route("**/api/projects/one/mix", lambda route: pending.append(route))
        save = page.get_by_role("button", name="Zapisz miks", exact=True)
        with page.expect_request("**/api/projects/one/mix"):
            save.click()
        page.locator("#gain-vocals").fill("0.7")
        pending[0].fulfill(status=204)
        save.click(trial=True)
        self.assertIn("Niezapisane zmiany", page.locator(".save-state").inner_text())

    def test_mix_history_respects_save_and_discards_redo_after_edit(self):
        page = self.page
        undo = page.get_by_role("button", name="Cofnij zmianę miksu")
        redo = page.get_by_role("button", name="Ponów zmianę miksu")
        self.assertTrue(undo.is_visible())
        page.get_by_role("button", name="Zapisz miks", exact=True).click()
        page.get_by_text("Zapisano ustawienia miksu.").wait_for()
        page.locator("#master-gain").fill("0.3")
        undo.click()
        self.assertEqual(page.locator("#master-gain").input_value(), "1")
        self.assertIn("Ustawienia zapisane", page.locator(".save-state").inner_text())
        redo.click()
        self.assertEqual(page.locator("#master-gain").input_value(), "0.3")
        undo.click()
        page.get_by_label("Wycisz: Bas").click()
        self.assertTrue(redo.is_disabled())
        undo.click()
        self.assertEqual(page.get_by_label("Wycisz: Bas").get_attribute("aria-pressed"), "false")

    def test_eq_and_stereo_limiter_in_playback_and_wav(self):
        page = self.page
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", ""))
            samples = [round(4096 * math.sin(2 * math.pi * 1000 * i / 44100)) for i in range(441)]
            target.writeframes(b"".join(struct.pack("<hh", 2 * x, x) for x in samples) * 300)
        page.route("**/api/projects/two/stems/*", lambda route: route.fulfill(
            body=data.getvalue(), content_type="audio/wav"))
        page.on("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="Projekty", exact=True).click()
        page.locator(".projects li").filter(has_text="two.wav").get_by_text("Otwórz", exact=True).click()
        solo = page.get_by_label("Solo: Wokal")
        solo.click()
        page.get_by_role("button", name="Korektor ścieżek").click()
        band = page.get_by_label("Wokal · 1 kHz", exact=True)
        band.fill("6")
        page.get_by_role("button", name="Wyzeruj EQ").click()
        self.assertEqual(band.input_value(), "0")
        page.get_by_role("button", name="Cofnij zmianę miksu").click()
        self.assertEqual(band.input_value(), "6")
        page.get_by_role("button", name="Pętla A–B", exact=True).click()

        def verify(left_db, peak):
            expect(page.get_by_role("meter")).to_have_count(2)
            page.wait_for_function("""db => [...document.querySelectorAll('[role=meter]')].every((e, i) =>
                Math.abs(parseFloat(e.getAttribute('aria-valuetext')) - (db - i * 6.02)) < 0.2)""", arg=left_db)
            page.get_by_role("tab", name="Eksport", exact=True).click()
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="Pobierz cały miks", exact=True).click()
            page.get_by_role("tab", name="Miks", exact=True).click()
            with wave.open(str(downloaded.value.path())) as output:
                frames = list(struct.iter_unpack("<hh", output.readframes(output.getnframes())))
            self.assertEqual(len(frames), 132300)
            self.assertAlmostEqual(max(abs(l) for l, _ in frames), peak, delta=3)
            self.assertLessEqual(max(abs(l - 2 * r) for l, r in frames), 2)
            self.assertAlmostEqual(max(abs(l) for l, _ in frames[-441:]), peak, delta=3)

        play = page.get_by_role("button", name="Odtwórz", exact=True)
        play.click()
        verify(-6.04, 8192 * 10 ** (6 / 20))
        solo.click()
        page.get_by_label("Limiter stereo").click()
        expect(page.get_by_label("Limiter stereo")).to_be_checked()
        verify(-1, 32768 * 10 ** (-1 / 20))
        page.get_by_role("button", name="Pauza", exact=True).click()
        play.click()
        verify(-1, 32768 * 10 ** (-1 / 20))

    def test_pan_moves_audio_on_meters_and_in_wav(self):
        page = self.page
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(struct.pack("<hh", 4096, 2048) * 44100)
        page.route("**/api/projects/two/stems/*", lambda route: route.fulfill(body=data.getvalue(), content_type="audio/wav"))
        page.on("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="Projekty", exact=True).click()
        page.locator(".projects li").filter(has_text="two.wav").get_by_text("Otwórz", exact=True).click()
        page.get_by_label("Solo: Wokal").click()
        pan = page.get_by_role("slider", name="Panorama: Wokal")
        self.assertTrue(pan.is_visible())
        pan.fill("-1")
        page.get_by_role("button", name="Pętla A–B", exact=True).click()
        page.get_by_role("button", name="Odtwórz", exact=True).click()
        for side, sign in (("L", "-1"), ("P", "1")):
            pan.fill(sign)
            page.wait_for_function("""side => {
                const [l, r] = [...document.querySelectorAll('[role=meter]')].map(e => Number(e.ariaValueNow));
                return side === 'L' ? l > -16 && r <= -60 : r > -16 && l <= -60;
            }""", arg=side)
            page.get_by_role("tab", name="Eksport", exact=True).click()
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="Pobierz cały miks", exact=True).click()
            page.get_by_role("tab", name="Miks", exact=True).click()
            with wave.open(str(downloaded.value.path())) as output:
                self.assertEqual(struct.unpack("<hh", output.readframes(1)), (6144, 0) if side == "L" else (0, 6144))
        page.get_by_role("button", name="Pauza", exact=True).click()
        expect(page.get_by_role("meter")).to_have_count(2)
        page.wait_for_function("() => [...document.querySelectorAll('[role=meter]')].every(e => e.ariaValueNow === '-60')")

    def test_refinement_reuses_only_unchanged_audio(self):
        page = self.page
        fetched = []
        page.route("**/api/projects", lambda route: route.fulfill(json=[{
            "id": "one", "name": "one.wav", "status": "ready", "mix": None,
            "stem_count": 4, "refinement": {"status": "ready"},
        }]))
        page.route("**/api/projects/one/stems/*", lambda route: (
            fetched.append(route.request.url.split("/")[-1]), route.fulfill(body=wav(), content_type="audio/wav")))
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.get_by_role("button", name="Wczytaj gitarę i pianino").click()
        page.locator("#gain-guitar").wait_for()
        self.assertCountEqual(fetched, ["other", "piano", "guitar"])
        self.assertEqual(page.locator("#gain-vocals").input_value(), "0.4")
        self.assertIn("Niezapisane zmiany", page.locator(".save-state").inner_text())

    def test_cancel_loading_returns_to_previous_mix(self):
        page = self.page
        page.on("dialog", lambda dialog: dialog.accept())
        pending = []
        page.route("**/api/projects/two/stems/*", lambda route: pending.append(route))
        page.get_by_role("button", name="Projekty", exact=True).click()
        with page.expect_request("**/api/projects/two/stems/*"):
            page.locator(".projects li").filter(has_text="two.wav").get_by_text("Otwórz", exact=True).click()
        cancel = page.get_by_role("button", name="Anuluj wczytywanie")
        self.assertTrue(cancel.is_visible())
        cancel.click()
        page.locator(".loading-backdrop").wait_for(state="hidden")
        pending[0].abort()
        page.get_by_role("button", name="Studio", exact=True).click()
        self.assertEqual(page.locator("#gain-vocals").input_value(), "0.4")

    def test_idle_project_list_does_not_reload_every_three_seconds(self):
        page = self.page
        requests = []
        page.on("request", lambda request: requests.append(request.url) if request.url.endswith("/api/projects") else None)
        page.clock.install()
        page.reload(wait_until="domcontentloaded")
        page.get_by_role("button", name="Otwórz", exact=True).first.wait_for()
        page.clock.fast_forward(6500)
        self.assertEqual(len(requests), 1)

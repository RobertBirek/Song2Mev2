"""Przeglądarkowe testy interfejsu; wymagają uruchomionego Vite na porcie 5173."""
import io
import os
from pathlib import Path
import struct
import tempfile
import unittest
import wave
import zipfile

from playwright.sync_api import expect, sync_playwright

from song2me.lyrics import to_enhanced_lrc


def mock_setlists(page):
    lists = {}

    def handle(route):
        request = route.request
        if request.method == "GET":
            route.fulfill(json=list(lists.values()))
            return
        payload = request.post_data_json
        identifier = str(len(lists) + 1) if request.method == "POST" else request.url.rsplit("/", 1)[-1]
        saved = {"id": identifier, "name": payload["name"], "project_ids": payload["project_ids"],
                 "revision": lists.get(identifier, {}).get("revision", 0) + 1}
        lists[identifier] = saved
        route.fulfill(json=saved)

    page.route("**/api/setlists", handle)
    page.route("**/api/setlists/*", handle)


class FrontendTest(unittest.TestCase):
    def test_setlist_uses_only_the_saved_lyrics_even_after_a_late_refresh(self):
        pcm = io.BytesIO()
        with wave.open(pcm, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 4))
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(10000)
            mock_setlists(page)
            page.add_init_script('localStorage.setItem("song2me-setlist", JSON.stringify(["test"]));')
            original = [{"id": "test", "status": "ready", "name": "Test.wav", "mix": None, "stem_count": 2}]
            page.route("**/api/projects", lambda r: r.fulfill(json=original))
            page.route("**/api/projects/*/stems/*", lambda r: r.fulfill(body=pcm.getvalue(), content_type="audio/wav"))
            words = [{"line": 0, "text": "Test", "start": .125, "end": .375},
                     {"line": 0, "text": "Drugi   wyraz", "start": .5, "end": .75}]
            page.route("**/api/projects/*/lyrics/transcription",
                       lambda r: r.fulfill(json={"status": "ready", "result": {"words": words}}))
            page.route("**/api/projects/*/lyrics", lambda r: r.fulfill(status=204))
            page.route("**/api/projects/*/lyrics.lrc", lambda r: r.fulfill(body="Inna wersja z drugiej karty"))
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Tekst", exact=True).click()
            page.get_by_text("Wczytaj propozycję", exact=True).click()
            waiting = []
            page.route("**/api/projects", lambda r: waiting.append(r), times=1)
            with page.expect_request("**/api/projects"):
                page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            field = page.get_by_label("Słowo 1", exact=True)
            for value in ("Pierwszy", "Poprawiony"):
                field.fill(value)
                page.get_by_role("button", name="Zapisz tekst", exact=True).click()
                page.get_by_text("Zapisano tekst karaoke.", exact=True).wait_for()
                if waiting:
                    with page.expect_response("**/api/projects"):
                        waiting.pop().fulfill(json=original + [
                            {"id": "second", "name": "Drugi.wav", "status": "uploaded", "mix": None}])
                    page.get_by_role("button", name="Projekty", exact=True).click()
                    expect(page.get_by_text("Drugi.wav", exact=True)).to_be_visible(timeout=2500)
                    expect(field).to_have_count(0)
                    page.get_by_role("button", name="Studio", exact=True).click()
                    expect(page.get_by_role("tab", name="Tekst", exact=True)).to_have_attribute("aria-selected", "true")
                field.fill("Szkic")
                page.get_by_role("button", name="Setlista", exact=True).click()
                expect(page.locator(".setlist-checks")).to_contain_text("Tekst karaoke zapisany", timeout=2500)
                with page.expect_download() as downloaded:
                    page.get_by_role("button", name="Pobierz paczkę ZIP", exact=True).click()
                with zipfile.ZipFile(downloaded.value.path()) as archive:
                    words[0]["text"] = value
                    self.assertEqual(archive.read("01 - Test.lrc").decode(), to_enhanced_lrc(words))
                    html = archive.read("index.html").decode()
                    self.assertIn(value, html)
                    self.assertNotIn("Szkic", html)
                page.get_by_role("button", name="Studio", exact=True).click()
                expect(field).to_have_value("Szkic")
            browser.close()

    def test_metadata_lookup_cannot_replace_the_new_project_form(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(8000)
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=[
                {"id": key, "status": "ready", "name": f"{key}.wav", "mix": None, "stem_count": 2,
                 "metadata": {"title": key}} for key in ("A", "B")]))
            pcm = io.BytesIO()
            with wave.open(pcm, "wb") as target:
                target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                target.writeframes(bytes(44100 * 4))
            page.route("**/api/projects/A/stems/*", lambda r: r.fulfill(body=pcm.getvalue(), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.locator("#gain-vocals").wait_for()
            for path, label, link in [
                ("recognize", "Rozpoznaj utwór", None),
                ("metadata-from-spotify", "Uzupełnij z linku Spotify", "Link Spotify"),
                ("metadata-from-youtube", "Uzupełnij z linku YouTube", "Link z YouTube"),
            ]:
                with self.subTest(path=path):
                    page.get_by_role("button", name="Projekty", exact=True).click()
                    page.locator(".projects li").filter(has_text="B.wav").get_by_text("Oryginał").click()
                    page.get_by_text("Informacje o utworze", exact=True).click()
                    if link:
                        page.get_by_label(link, exact=True).fill("https://example.test/track")
                    waiting = []
                    url = f"**/api/projects/B/{path}"
                    page.route(url, lambda r: waiting.append(r))
                    with page.expect_request(url):
                        page.get_by_role("button", name=label, exact=True).click()
                    page.get_by_role("button", name="Studio", exact=True).click()
                    page.get_by_role("button", name="Oryginał", exact=True).click()
                    page.get_by_text("Informacje o utworze", exact=True).click()
                    title = page.get_by_label("Tytuł", exact=True)
                    expect(title).to_have_value("A")
                    waiting.pop().fulfill(json={"title": "Wynik B"})
                    expect(title).to_be_enabled()
                    self.assertEqual(title.input_value(), "A")
            browser.close()

    def test_setlist_download_contains_full_mixes_and_saved_lyrics_in_setlist_order(self):
        def stem_audio(sample):
            audio = io.BytesIO()
            with wave.open(audio, "wb") as target:
                target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                target.writeframes(struct.pack("<hh", sample, sample) * 44100)
            return audio.getvalue()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(12000)
            mock_setlists(page)
            page.add_init_script('localStorage.setItem("song2me-setlist", JSON.stringify(["second", "waiting", "first"]));')
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "first", "name": "Zażółć.wav", "status": "ready", "stem_count": 2, "mix": None},
                {"id": "waiting", "name": "W kolejce.wav", "status": "queued", "mix": None},
                {"id": "second", "name": "Zażółć.wav", "status": "ready", "stem_count": 2,
                 "mix": {"start": 0.02, "end": 0.08, "tracks": {
                     "vocals": {"gain": 0.5, "mute": False, "solo": True},
                     "instrumental": {"gain": 1, "mute": False, "solo": False}}},
                 "lyrics": {"words": [
                     {"text": "Hej", "line": 0, "start": 0.10, "end": 0.40},
                     {"text": "</script><script>window.injected=true</script>", "line": 1, "start": 0.50, "end": 0.85},
                 ]}},
            ]))
            page.route("**/api/projects/*/stems/*", lambda route: route.fulfill(
                body=stem_audio(8192 if route.request.url.endswith("/vocals") else 1024),
                content_type="audio/wav"))
            lyrics = ("[00:00.10]<00:00.10>Hej<00:00.40>\n"
                      "[00:00.50]<00:00.50></script><script>window.injected=true</script><00:00.85>\n")
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Setlista", exact=True).click()
            page.get_by_role("button", name="Rozpocznij setlistę").wait_for()
            button = page.get_by_role("button", name="Pobierz paczkę ZIP", exact=True)
            self.assertTrue(button.is_visible(), "W gotowej setliście brakuje przycisku eksportu")
            with page.expect_download() as downloaded:
                button.click()
            with tempfile.TemporaryDirectory() as temp, zipfile.ZipFile(downloaded.value.path()) as archive:
                self.assertEqual(set(archive.namelist()),
                                 {"01 - Zażółć.wav", "01 - Zażółć.lrc", "02 - Zażółć.wav", "setlista.m3u8", "index.html"})
                self.assertEqual(archive.read("setlista.m3u8").decode().splitlines(),
                                 ["#EXTM3U", "01 - Zażółć.wav", "02 - Zażółć.wav"])
                self.assertEqual(archive.read("01 - Zażółć.lrc").decode(), lyrics)
                for name, expected in (("01 - Zażółć.wav", 4096), ("02 - Zażółć.wav", 1024)):
                    with wave.open(io.BytesIO(archive.read(name)), "rb") as audio:
                        self.assertEqual(audio.getnframes(), 44100)
                        self.assertEqual(struct.unpack("<hh", audio.readframes(1)), (expected, expected))
                archive.extractall(temp)
                offline = browser.new_page(offline=True)
                offline.set_default_timeout(12000)
                offline.goto((Path(temp) / "index.html").as_uri())
                current = offline.get_by_label("Bieżący wers", exact=True)
                audio = offline.locator("audio")
                offline.wait_for_function("document.querySelector('audio').duration === 1")
                self.assertTrue(audio.evaluate("(audio) => audio.paused"))
                stage = offline.get_by_role("main", name="Tekst karaoke i skróty")
                stage.click()
                stage.press("Space")
                offline.wait_for_function("!document.querySelector('audio').paused")
                stage.press("Space")
                offline.wait_for_function("document.querySelector('audio').paused")
                stage.press("ArrowRight")
                self.assertEqual(offline.get_by_label("Utwór w setliście").input_value(), "1")
                stage.press("ArrowLeft")
                self.assertEqual(offline.get_by_label("Utwór w setliście").input_value(), "0")
                self.assertTrue(current.get_by_text("Hej", exact=True).is_visible())
                audio.evaluate("(audio) => { audio.currentTime = 0.2; }")
                current.locator(".active-word").get_by_text("Hej", exact=True).wait_for()
                audio.evaluate("(audio) => { audio.currentTime = 0.6; }")
                current.locator(".active-word").get_by_text("</script><script>window.injected=true</script>", exact=True).wait_for()
                self.assertIsNone(offline.evaluate("window.injected"))
                stage.press("f")
                offline.get_by_role("button", name="Opuść pełny ekran", exact=True).wait_for()
                offline.get_by_role("button", name="Opuść pełny ekran", exact=True).click()
                offline.get_by_role("button", name="Pełny ekran", exact=True).wait_for()
                audio.evaluate("(audio) => audio.play()")
                offline.wait_for_function("document.querySelector('audio').ended")
                self.assertEqual(offline.get_by_label("Utwór w setliście").input_value(), "0")
                offline.get_by_role("button", name="Następny", exact=True).click()
                offline.get_by_text("Ten utwór nie ma zapisanego tekstu.", exact=True).wait_for()
                self.assertEqual(offline.get_by_label("Utwór w setliście").input_value(), "1")
                self.assertTrue(audio.evaluate("(audio) => audio.paused"))
            page.get_by_label("Wyrównaj głośność podkładów").check()
            with page.expect_download() as normalized:
                button.click()
            with zipfile.ZipFile(normalized.value.path()) as archive:
                for name in ("01 - Zażółć.wav", "02 - Zażółć.wav"):
                    with wave.open(io.BytesIO(archive.read(name)), "rb") as audio:
                        left, right = struct.unpack("<hh", audio.readframes(1))
                        self.assertAlmostEqual(left, 4125, delta=2)
                        self.assertEqual(right, left)
            browser.close()

    def test_tap_timing_previews_new_line_times_without_saving(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 4 * 3))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(12000)
            page.add_init_script("""
                window.outputClockReads = 0;
                const read = AudioContext.prototype.getOutputTimestamp;
                AudioContext.prototype.getOutputTimestamp = function () {
                    window.outputClockReads++;
                    return read.call(this);
                };
            """)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "stem_count": 2, "mix": None,
                "lyrics": {"words": [
                    {"text": "Raz", "line": 0, "start": 1.0, "end": 1.2},
                    {"text": "Dwa", "line": 1, "start": 2.0, "end": 2.2},
                ]},
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/lyrics/transcription", lambda route: route.fulfill(
                json={"status": "none", "result": None, "error": None}))
            saves = []
            def save(route):
                saves.append(route.request.post_data_json)
                route.fulfill(status=204)
            page.route("**/api/projects/test/lyrics", save)
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Tekst", exact=True).click()
            start = page.get_by_role("button", name="Wystukaj czasy wersów", exact=True)
            self.assertTrue(start.is_visible(), "W panelu karaoke brakuje wystukiwania czasów")
            start.click()
            page.get_by_text("Raz", exact=True).wait_for()
            page.locator("body").press("Space")
            page.get_by_text("Dwa", exact=True).wait_for()
            page.wait_for_function("performance.now() > (window.tapStarted ??= performance.now()) + 180")
            page.locator("body").press("Space")
            page.get_by_role("button", name="Zastosuj czasy", exact=True).click()
            self.assertGreaterEqual(page.evaluate("window.outputClockReads"), 2)
            self.assertLess(float(page.get_by_label("Początek 1", exact=True).input_value()), 1)
            self.assertLess(float(page.get_by_label("Początek 2", exact=True).input_value()), 2)
            self.assertEqual(saves, [])
            page.get_by_role("button", name="Zapisz tekst", exact=True).click()
            page.get_by_text("Zapisano tekst karaoke.").wait_for()
            self.assertEqual(len(saves), 1)
            browser.close()

    def test_named_mix_can_be_saved_and_loaded_without_saving_as_default(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(12000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "stem_count": 4, "mix": None,
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            presets = [{"id": "later", "name": "Z pianinem", "mix": {"start": 0, "end": 1, "tracks": {
                stem: {"gain": 1, "mute": False, "solo": False}
                for stem in ("vocals", "bass", "drums", "other", "guitar", "piano")
            }}}]
            def handle_presets(route):
                if route.request.method == "POST":
                    preset = {"id": "preset", **route.request.post_data_json}
                    presets.append(preset)
                    route.fulfill(status=201, json=preset)
                else:
                    route.fulfill(json=presets)
            page.route("**/api/projects/test/mix-presets", handle_presets)
            default_saves = []
            page.route("**/api/projects/test/mix", lambda route: (
                default_saves.append(route.request.post_data_json), route.fulfill(status=204)))
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            vocal = page.get_by_role("button", name="Wycisz: Wokal", exact=True)
            vocal.click()
            page.get_by_role("button", name="Korektor ścieżek").click()
            eq = page.get_by_label("Wokal · 250 Hz", exact=True)
            eq.fill("-3")
            limiter = page.get_by_label("Limiter stereo")
            limiter.click()
            expect(limiter).to_be_checked()
            page.get_by_text("Nazwane miksy", exact=True).click()
            page.get_by_label("Nazwa miksu").fill("Karaoke")
            page.get_by_role("button", name="Zapisz wariant", exact=True).click()
            preset = page.locator("details").filter(has_text="Nazwane miksy").get_by_role("button", name="Karaoke", exact=True)
            preset.wait_for()
            limiter.uncheck()
            eq.fill("0")
            vocal.click()
            self.assertEqual(vocal.get_attribute("aria-pressed"), "false")
            preset.click()
            expect(limiter).to_be_checked()
            expect(eq).to_have_value("-3")
            self.assertEqual(vocal.get_attribute("aria-pressed"), "true")
            page.get_by_role("button", name="Z pianinem", exact=True).click()
            page.get_by_text("Wariant wymaga dodatkowych ścieżek. Wczytaj ponownie projekt.", exact=True).wait_for(timeout=1500)
            self.assertEqual(vocal.get_attribute("aria-pressed"), "true")
            self.assertEqual(default_saves, [])
            browser.close()

    def test_youtube_metadata_fills_blanks_and_keeps_unsaved_edits(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(12000)
            projects = [{"id": "test", "name": "Utwór.mp3", "status": "uploaded", "error": None,
                         "mix": None, "stem_count": 4, "metadata": {"title": "Zapisany tytuł"}}]
            page.route("**/api/projects", lambda route: route.fulfill(json=projects))
            submitted = []

            def fill_metadata(route):
                submitted.append(route.request.post_data_json)
                projects[0]["metadata"]["artist"] = "Wykonawca"
                route.fulfill(json={"artist": "Wykonawca"})

            page.route("**/api/projects/test/metadata-from-youtube", fill_metadata)
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("button", name="Oryginał", exact=True).click()
            page.get_by_text("Informacje o utworze", exact=True).click()
            page.get_by_label("Tytuł", exact=True).fill("Ręczna poprawka")
            page.get_by_label("Link z YouTube", exact=True).fill("https://youtu.be/abcd1234_EF")
            page.get_by_role("button", name="Uzupełnij z linku YouTube", exact=True).click()
            page.get_by_text("Zapisano znalezione informacje z linku YouTube.", exact=True).wait_for()
            self.assertEqual(submitted, [{"url": "https://youtu.be/abcd1234_EF", "skip_fields": ["title"]}])
            self.assertEqual(page.get_by_label("Tytuł", exact=True).input_value(), "Ręczna poprawka")
            self.assertEqual(page.get_by_label("Wykonawca", exact=True).input_value(), "Wykonawca")
            self.assertTrue(page.get_by_role("button", name="Rozdziel ścieżki").is_visible())
            browser.close()

    def test_setlist_checks_preparation_and_opens_missing_lyrics_editor(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(10000)
            mock_setlists(page)
            page.add_init_script('localStorage.setItem("song2me-setlist", JSON.stringify(["running", "ready", "deleted"]));')
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "running", "name": "W kolejce.wav", "status": "running", "mix": None, "stem_count": 4},
                {"id": "ready", "name": "Podkład.wav", "status": "ready", "mix": None, "stem_count": 4,
                 "lyrics": {"words": []}},
            ]))
            page.route("**/api/projects/ready/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/ready/lyrics/transcription", lambda route: route.fulfill(
                json={"status": "none", "result": None, "error": None}))
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Setlista", exact=True).click()
            ready = page.get_by_role("listitem").filter(has_text="Podkład.wav")
            ready.get_by_text("Ścieżki gotowe", exact=True).wait_for()
            self.assertTrue(ready.get_by_text("Brak zapisanego miksu", exact=True).is_visible())
            self.assertTrue(ready.get_by_text("Brak tekstu karaoke", exact=True).is_visible())
            page.get_by_text("Trwa separacja ścieżek", exact=True).wait_for()
            self.assertTrue(page.get_by_text("Projekt niedostępny", exact=True).is_visible())
            self.assertTrue(page.get_by_role("button", name="Rozpocznij setlistę").is_enabled())
            ready.get_by_role("button", name="Uzupełnij tekst").click()
            page.get_by_role("heading", name="Podkład", exact=True).wait_for()
            expect(page.get_by_role("tab", name="Tekst", exact=True)).to_have_attribute("aria-selected", "true")
            self.assertTrue(page.get_by_role("button", name="Przygotuj tekst").is_visible())
            self.assertTrue(page.get_by_role("button", name="Odtwórz", exact=True).is_visible())
            browser.close()

    def test_practice_tempo_slows_mix_without_lowering_pitch(self):
        import math
        import struct

        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(b"".join(struct.pack("<hh", sample, sample) for sample in
                                        (round(2500 * math.sin(2 * math.pi * 440 * i / 44100)) for i in range(44100 * 5))))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(12000)
            page.add_init_script("""
                const connect = AudioNode.prototype.connect;
                AudioNode.prototype.connect = function (...args) {
                    if (this instanceof AudioWorkletNode) {
                        const analyser = this.context.createAnalyser();
                        analyser.fftSize = 8192;
                        connect.call(this, analyser);
                        window.peakFrequency = () => {
                            const bins = new Float32Array(analyser.frequencyBinCount);
                            analyser.getFloatFrequencyData(bins);
                            let peak = 1;
                            for (let i = 2; i < bins.length; i++) if (bins[i] > bins[peak]) peak = i;
                            return bins[peak] > -60 ? peak * this.context.sampleRate / analyser.fftSize : 0;
                        };
                    }
                    return connect.apply(this, args);
                };
                const start = AudioBufferSourceNode.prototype.start;
                window.rates = [];
                AudioBufferSourceNode.prototype.start = function (...args) {
                    window.rates.push(this.playbackRate.value);
                    return start.apply(this, args);
                };
            """)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 4,
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(
                body=audio.getvalue(), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Próba", exact=True).click()
            tempo = page.get_by_label("Tempo ćwiczeń", exact=True)
            tempo.select_option("0.75")
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            page.wait_for_function("window.peakFrequency?.() > 425 && window.peakFrequency?.() < 455")
            self.assertEqual(page.evaluate("window.rates"), [0.75] * 4)
            tempo.select_option("1")
            page.wait_for_function("window.rates.length === 8")
            self.assertEqual(page.evaluate("window.rates.slice(4)"), [1] * 4)
            browser.close()

    def test_setlist_preserves_order_and_switches_audience_without_autoplay(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 4 * 3))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(12000)
            mock_setlists(page)
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": project, "name": name, "status": "ready", "error": None, "stem_count": 4,
                 "mix": {"start": 0, "end": 3, "tracks": {
                     stem: {"gain": 1, "mute": stem == "vocals", "solo": False}
                     for stem in ("vocals", "bass", "drums", "other")}},
                 "lyrics": {"words": [{"text": lyric, "start": 0.1, "end": 2.8, "line": 0}]}}
                for project, name, lyric in (("a", "Pierwszy.wav", "Rano"), ("b", "Drugi.wav", "Wieczór"))
            ]))
            page.route("**/api/projects/*/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/*/lyrics/transcription", lambda route: route.fulfill(
                json={"status": "none", "result": None, "error": None}))
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Setlista", exact=True).click()
            for project in ("a", "b"):
                page.get_by_label("Gotowy projekt").select_option(project)
                page.get_by_role("button", name="Dodaj do setlisty").click()
                page.get_by_label("Gotowy projekt").locator(f'option[value="{project}"]').wait_for(state="detached")
            page.get_by_role("button", name="Przenieś Drugi.wav wyżej").click()
            entries = page.get_by_role("list", name="Utwory w setliście")
            entries.get_by_role("listitem").first.get_by_role("button", name="Drugi.wav", exact=True).wait_for()
            page.get_by_label("Nazwa setlisty").fill("Występ")
            page.get_by_role("button", name="Kopiuj setlistę").click()
            page.wait_for_function("document.querySelector('.setlist-card select').selectedOptions[0].text === 'Występ'")
            page.reload(wait_until="domcontentloaded")
            page.get_by_role("button", name="Setlista", exact=True).click()
            page.wait_for_function("document.querySelector('.setlist-card select')?.selectedOptions[0]?.text === 'Występ'")
            page.get_by_role("button", name="Rozpocznij setlistę").click()
            page.get_by_role("tab", name="Tekst", exact=True).click()
            with page.expect_popup() as popup_info:
                page.get_by_role("button", name="Otwórz ekran karaoke").click()
            viewer = popup_info.value
            viewer.get_by_text("Drugi.wav", exact=True).wait_for()
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            viewer.get_by_text("ODTWARZANIE", exact=False).wait_for()
            page.get_by_role("button", name="Następny", exact=True).click()
            viewer.get_by_text("Pierwszy.wav", exact=True).wait_for()
            viewer.get_by_text("Rano", exact=True).wait_for()
            self.assertTrue(viewer.get_by_text("PAUZA", exact=False).is_visible())
            expect(page.get_by_role("tab", name="Miks", exact=True)).to_have_attribute("aria-selected", "true")
            self.assertEqual(page.get_by_role("button", name="Wycisz: Wokal").get_attribute("aria-pressed"), "true")
            self.assertEqual(page.get_by_label("Pozycja odtwarzania").input_value(), "0")
            browser.close()

    def test_karaoke_previews_vocals_and_saves_adjusted_word_times(self):
        def audio(sample):
            output = io.BytesIO()
            with wave.open(output, "wb") as target:
                target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                target.writeframes(sample.to_bytes(2, "little", signed=True) * (44100 * 2 * 3))
            return output.getvalue()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(10000)
            page.add_init_script("""
                window.previews = [];
                const start = AudioBufferSourceNode.prototype.start;
                AudioBufferSourceNode.prototype.start = function (when, offset, duration) {
                    if (duration !== undefined) window.previews.push({
                        offset, duration, firstSample: this.buffer.getChannelData(0)[0],
                    });
                    return start.apply(this, arguments);
                };
            """)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 4,
                "lyrics": {"words": [{"text": "Raz", "start": 1.0, "end": 1.4, "line": 0}]},
            }]))
            stems = {"vocals": audio(1000), "others": audio(0)}
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(
                body=stems["vocals" if route.request.url.endswith("/vocals") else "others"], content_type="audio/wav"))
            page.route("**/api/projects/test/lyrics/transcription", lambda route: route.fulfill(
                json={"status": "none", "result": None, "error": None}))
            saved = []

            def save(route):
                saved.append(route.request.post_data_json)
                route.fulfill(status=204)

            page.route("**/api/projects/test/lyrics", save)
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            playhead = page.get_by_label("Pozycja odtwarzania")
            playhead.fill("0.2")
            page.get_by_role("tab", name="Tekst", exact=True).click()
            page.get_by_role("button", name="Odsłuchaj słowo 1").click()
            preview = page.evaluate("window.previews[0]")
            self.assertAlmostEqual(preview["offset"], 0.65)
            self.assertAlmostEqual(preview["duration"], 1.1)
            self.assertAlmostEqual(preview["firstSample"], 1000 / 32768, delta=1 / 32768)
            self.assertEqual(playhead.input_value(), "0.2")
            page.get_by_role("button", name="Przesuń początek o +0,1 s", exact=True).click()
            page.get_by_role("button", name="Przesuń koniec o −0,1 s", exact=True).click()
            page.get_by_role("button", name="Odsłuchaj ponownie").click()
            self.assertAlmostEqual(page.evaluate("window.previews[1].offset"), 0.75)
            page.get_by_role("button", name="Zapisz tekst").click()
            page.get_by_text("Zapisano tekst karaoke.").wait_for()
            self.assertEqual(saved[0]["words"], [{"text": "Raz", "start": 1.1, "end": 1.3, "line": 0}])
            browser.close()

    def test_saved_fragment_restores_loop_after_reopening_project(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 4 * 3))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(10000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 4,
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            saved = []

            def fragments(route):
                if route.request.method == "POST":
                    saved.append({"id": "fragment", **route.request.post_data_json})
                    route.fulfill(status=201, json=saved[-1])
                else:
                    route.fulfill(json=saved)

            page.route("**/api/projects/test/fragments", fragments)

            def open_mixer():
                page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
                page.get_by_role("button", name="Otwórz", exact=True).first.click()
                page.get_by_role("tab", name="Próba", exact=True).click()
                page.get_by_text("Zapisane fragmenty", exact=True).click()

            open_mixer()
            playhead = page.get_by_label("Pozycja odtwarzania")
            playhead.fill("1")
            page.get_by_role("button", name="A 0:00", exact=True).click()
            playhead.fill("2")
            page.get_by_role("button", name="B 0:03", exact=True).click()
            page.get_by_label("Nazwa fragmentu").fill("Refren")
            page.get_by_role("button", name="Zapisz fragment A–B").click()
            page.get_by_role("button", name="Refren", exact=True).wait_for()
            self.assertEqual(saved, [{"id": "fragment", "name": "Refren", "start": 1, "end": 2}])
            open_mixer()
            page.get_by_role("button", name="Refren", exact=True).click()
            self.assertEqual(playhead.input_value(), "1")
            expect(page.get_by_role("button", name="Pętla A–B", exact=True)).to_have_attribute("aria-pressed", "true")
            self.assertIn("0:02", page.get_by_role("button", name="B 0:02", exact=True).inner_text())
            browser.close()

    def test_open_background_tab_notifies_when_separation_finishes(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(10000)
            page.add_init_script("""
                Object.defineProperty(document, 'hidden', { value: true });
                window.notices = [];
                window.Notification = class {
                    static permission = 'default';
                    static async requestPermission() {
                        this.permission = 'granted';
                        return this.permission;
                    }
                    constructor(title, options) { this.title = title; this.options = options; window.notices.push(this); }
                    close() {}
                };
            """)
            project = {"id": "test", "name": "Test.wav", "status": "running", "error": None, "mix": None, "stem_count": 4}
            other = {**project, "id": "other", "name": "Drugi.wav", "status": "ready"}
            page.route("**/api/projects", lambda route: route.fulfill(json=[project, other]))
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_text("Separacja w toku", exact=True).wait_for()
            page.get_by_role("button", name="Włącz powiadomienia").click()
            page.get_by_role("button", name="Wyłącz powiadomienia").wait_for()
            self.assertEqual(page.evaluate("window.notices"), [])
            project["status"] = "ready"
            page.wait_for_function("window.notices.length === 1")
            self.assertEqual(page.evaluate("window.notices[0].title"), "Song2Me: ścieżki są gotowe")
            project["refinement"] = {"status": "running", "error": None}
            page.get_by_text("Wydzielanie gitary i pianina", exact=True).wait_for()
            project["refinement"] = {"status": "failed", "error": "Błąd testowy"}
            page.wait_for_function("window.notices.length === 2")
            self.assertEqual(page.evaluate("window.notices[1].title"), "Song2Me: dodatkowa separacja nie powiodła się")
            pending = []
            page.route("**/projects/other/metadata", lambda route: pending.append(route))
            page.locator("li").filter(has_text="Drugi.wav").get_by_role("button", name="Oryginał").click()
            page.get_by_text("Informacje o utworze", exact=True).click()
            title = page.get_by_label("Tytuł", exact=True)
            title.fill("Nowe informacje")
            with page.expect_request("**/projects/other/metadata"):
                page.get_by_role("button", name="Zapisz informacje").click()
            page.evaluate("notices[0].onclick()")
            pending[0].fulfill(status=503, json={"detail": "Zapis chwilowo niedostępny"})
            expect(page.get_by_text("Zapis chwilowo niedostępny", exact=True)).to_be_visible()
            expect(title).to_have_value("Nowe informacje")
            page.evaluate("notices[1].onclick()")
            expect(page.get_by_role("heading", name="Test.wav", exact=True)).to_be_visible()
            browser.close()

    def test_library_displays_real_separation_progress_and_estimate(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "running", "error": None,
                "stem_count": 4, "mix": None, "separation_progress": {
                    "phase": "separating", "percent": 40, "elapsed_seconds": 90, "remaining_seconds": 135,
                }
            }]))
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Projekty", exact=True).click()
            bar = page.get_by_role("progressbar", name="Postęp separacji")
            bar.wait_for()
            self.assertEqual(bar.get_attribute("value"), "40")
            self.assertTrue(page.get_by_text("około 2:15 do końca").is_visible())
            browser.close()

    def test_refined_project_opens_six_stems_and_preserves_other_settings(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        track = {"gain": 0.4, "mute": True, "solo": False}
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(10000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "error": None,
                "stem_count": 4, "refinement": {"status": "ready", "error": None},
                "mix": {"start": 0, "end": 1, "tracks": {name: track for name in ("vocals", "bass", "drums", "other")}}
            }]))
            fetched = []
            def stem(route):
                fetched.append(route.request.url.split("/")[-1])
                route.fulfill(body=audio.getvalue(), content_type="audio/wav")
            page.route("**/api/projects/test/stems/*", stem)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("button", name="Wycisz: Gitara").wait_for()
            self.assertEqual(set(fetched), {"vocals", "bass", "drums", "guitar", "piano", "other"})
            self.assertEqual(page.get_by_role("button", name="Wycisz: Gitara").get_attribute("aria-pressed"), "true")
            self.assertEqual(page.locator("#gain-guitar").input_value(), "0.4")
            browser.close()

    def test_refinement_can_be_queued_from_mixer(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(10000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "error": None,
                "mix": None, "stem_count": 4, "refinement": {"status": "none", "error": None}
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            queued = []
            def enqueue(route):
                queued.append(route.request.method)
                route.fulfill(status=202, json={"id": "test"})
            page.route("**/api/projects/test/refinement", enqueue)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("button", name="Wydziel gitarę i pianino").click()
            page.get_by_text("Dodatkowa separacja jest w kolejce.").wait_for()
            self.assertEqual(queued, ["POST"])
            browser.close()

    def test_karaoke_marks_words_not_present_in_reference(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(10000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 2,
                "lyrics": {"words": [{"text": "Hej", "start": 0.1, "end": 0.4, "line": 0},
                                     {"text": "niebo", "start": 0.5, "end": 0.9, "line": 0}]}
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/lyrics/transcription", lambda route: route.fulfill(json={"status": "none", "result": None, "error": None}))
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Tekst", exact=True).click()
            page.get_by_text("Porównaj z własnym tekstem").click()
            page.get_by_label("Tekst referencyjny").fill("Hej świat")
            first = page.get_by_role("textbox", name="Słowo 1", exact=True)
            second = page.get_by_role("textbox", name="Słowo 2", exact=True)
            self.assertEqual(first.get_attribute("aria-invalid"), "false")
            self.assertEqual(second.get_attribute("aria-invalid"), "true")
            page.get_by_label("Tekst referencyjny").fill("Hej piękne niebo")
            self.assertEqual(second.get_attribute("aria-invalid"), "false")
            self.assertTrue(page.get_by_text("Brak w transkrypcji: piękne").is_visible())
            page.get_by_label("Tekst referencyjny").fill("niebo")
            self.assertEqual(first.get_attribute("aria-invalid"), "true")
            self.assertEqual(second.get_attribute("aria-invalid"), "false")
            browser.close()

    def test_karaoke_audience_window_tracks_seek_and_paused_playhead(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4 * 3))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(10000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 2,
                "lyrics": {"words": [{"text": "Raz", "start": 0.1, "end": 0.9, "line": 0},
                                     {"text": "Dwa", "start": 1.0, "end": 1.9, "line": 0}]}
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/lyrics/transcription", lambda route: route.fulfill(json={"status": "none", "result": None, "error": None}))
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Tekst", exact=True).click()
            with page.expect_popup() as popup_info:
                page.get_by_role("button", name="Otwórz ekran karaoke").click()
            viewer = popup_info.value
            page.get_by_label("Pozycja odtwarzania").fill("1.2")
            viewer.locator(".karaoke-active").get_by_text("Dwa").wait_for()
            self.assertTrue(viewer.get_by_text("PAUZA", exact=False).is_visible())
            page.get_by_label("Pozycja odtwarzania").fill("0.95")
            viewer.locator(".karaoke-active").wait_for(state="hidden")
            page.get_by_label("Pozycja odtwarzania").fill("1.2")
            viewer.locator(".karaoke-active").get_by_text("Dwa").wait_for()
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            viewer.get_by_text("ODTWARZANIE", exact=False).wait_for()
            page.get_by_role("button", name="Pauza", exact=True).click()
            viewer.get_by_text("PAUZA", exact=False).wait_for()
            page.get_by_label("Pozycja odtwarzania").fill("0.1")
            page.get_by_role("button", name="A 0:00", exact=True).click()
            page.get_by_label("Pozycja odtwarzania").fill("0.9")
            page.get_by_role("button", name="B 0:03", exact=True).click()
            page.get_by_role("button", name="Pętla A–B", exact=True).click()
            page.get_by_label("Pozycja odtwarzania").fill("1.2")
            viewer.locator(".karaoke-active").get_by_text("Dwa").wait_for()
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_label("Tempo ćwiczeń", exact=True).select_option("0.75")
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            viewer.locator(".karaoke-active").get_by_text("Raz").wait_for()
            page.wait_for_function("""() => {
                const slider = document.querySelector('[aria-label="Pozycja odtwarzania"]');
                return Number(slider.value) > 0.6;
            }""")
            page.wait_for_function("""() => {
                const slider = document.querySelector('[aria-label="Pozycja odtwarzania"]');
                return Number(slider.value) < 0.4;
            }""")
            viewer.locator(".karaoke-active").get_by_text("Raz").wait_for()
            browser.close()

    def test_karaoke_transcription_proposal_can_be_edited_and_saved(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(10000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "error": None,
                "mix": None, "stem_count": 2, "lyrics": None
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/lyrics/transcribe", lambda route: route.fulfill(status=202, json={}))
            page.route("**/api/projects/test/lyrics/transcription", lambda route: route.fulfill(json={
                "status": "ready", "error": None,
                "result": {"words": [{"text": "Test", "start": 0.1, "end": 0.5, "line": 0}]}
            }))
            saved = []
            def save(route):
                saved.append(route.request.post_data_json)
                route.fulfill(status=204)
            page.route("**/api/projects/test/lyrics", save)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Tekst", exact=True).click()
            page.get_by_role("button", name="Przygotuj tekst").click()
            page.get_by_role("button", name="Wczytaj propozycję").click()
            page.get_by_role("textbox", name="Słowo 1", exact=True).fill("Hej")
            page.get_by_role("button", name="Zapisz tekst").click()
            page.get_by_text("Zapisano tekst karaoke.").wait_for()
            self.assertEqual(saved[0]["words"][0]["text"], "Hej")
            browser.close()

    def test_spotify_link_fills_form_only_after_explicit_request(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "error": None,
                "mix": None, "stem_count": 4,
                "metadata": {"title": "Błędny", "artist": "Inny", "album": "", "release_date": "", "cover_url": ""}
            }]))
            calls = []
            def lookup(route):
                calls.append(route.request.post_data_json)
                route.fulfill(json={"title": "Somewhere Only We Know", "artist": "Keane",
                                    "album": "Hopes And Fears", "release_date": "2004", "cover_url": ""})
            page.route("**/api/projects/test/metadata-from-spotify", lookup)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("button", name="Oryginał").click()
            page.get_by_text("Informacje o utworze", exact=True).click()
            page.get_by_label("Link Spotify").fill("https://open.spotify.com/track/0ll8uFnc0nANY35E0Lfxvg")
            self.assertEqual(calls, [])
            page.get_by_role("button", name="Uzupełnij z linku Spotify").click()
            page.get_by_text("Sprawdź dane z linku i zapisz informacje.").wait_for()
            self.assertEqual(page.get_by_label("Wykonawca").input_value(), "Keane")
            self.assertEqual(page.get_by_label("Album").input_value(), "Hopes And Fears")
            self.assertEqual(len(calls), 1)
            browser.close()

    def test_conflicting_recognition_requires_user_to_choose_performer(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "uploaded", "error": None,
                "mix": None, "stem_count": 4, "metadata": None
            }]))
            page.route("**/api/projects/test/recognize", lambda route: route.fulfill(json={"candidates": [
                {"title": "Somewhere Only We Know", "artist": "Clever Lopez"},
                {"title": "Somewhere Only We Know", "artist": "Keane"}]}))
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("button", name="Oryginał").click()
            page.get_by_text("Informacje o utworze", exact=True).click()
            page.get_by_role("button", name="Rozpoznaj utwór").click()
            page.get_by_role("button", name="Keane — Somewhere Only We Know").click()
            self.assertEqual(page.get_by_label("Wykonawca").input_value(), "Keane")
            self.assertEqual(page.get_by_label("Tytuł").input_value(), "Somewhere Only We Know")
            browser.close()

    def test_recognized_extra_metadata_can_be_saved(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "uploaded", "error": None,
                "mix": None, "stem_count": 4, "metadata": None
            }]))
            page.route("**/api/projects/test/recognize", lambda route: route.fulfill(json={
                "title": "Tytuł", "artist": "Artysta", "album": "Album", "release_date": "",
                "cover_url": "https://is3-ssl.mzstatic.com/image/test.jpg", "genres": "Rock",
                "label": "Wytwórnia", "isrc": "US1234567890", "spotify_id": "", "acr_id": "123abc"
            }))
            page.route("https://is3-ssl.mzstatic.com/**", lambda route: route.abort())
            saved = []
            def save(route):
                saved.append(route.request.post_data_json)
                route.fulfill(status=204)
            page.route("**/api/projects/test/metadata", save)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("button", name="Oryginał").click()
            page.get_by_text("Informacje o utworze", exact=True).click()
            page.get_by_role("button", name="Rozpoznaj utwór").click()
            page.get_by_text("Sprawdź rozpoznane dane i zapisz informacje.").wait_for()
            self.assertEqual(page.get_by_label("Gatunek").input_value(), "Rock")
            self.assertEqual(page.get_by_label("ISRC").input_value(), "US1234567890")
            page.get_by_role("button", name="Zapisz informacje").click()
            page.get_by_text("Zapisano informacje o utworze.").wait_for()
            self.assertEqual(saved[0]["label"], "Wytwórnia")
            browser.close()

    def test_recognition_is_explicit_and_needs_save(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "uploaded", "error": None,
                "mix": None, "stem_count": 4, "metadata": None
            }]))
            calls = []
            def recognize(route):
                calls.append(1)
                route.fulfill(json={"title": "Rozpoznany", "artist": "Artysta", "album": "Album",
                                    "release_date": "2020", "cover_url": ""})
            page.route("**/api/projects/test/recognize", recognize)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("button", name="Oryginał").click()
            page.get_by_text("Informacje o utworze", exact=True).click()
            self.assertEqual(calls, [])
            page.get_by_role("button", name="Rozpoznaj utwór").click()
            page.get_by_text("Sprawdź rozpoznane dane i zapisz informacje.").wait_for()
            self.assertEqual(page.get_by_label("Tytuł").input_value(), "Rozpoznany")
            self.assertEqual(len(calls), 1)
            browser.close()

    def test_metadata_can_be_edited_and_saved_without_recognition(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "uploaded", "error": None,
                "mix": None, "stem_count": 4,
                "metadata": {"title": "Stary tytuł", "artist": "Wykonawca", "album": "", "release_date": "", "cover_url": ""}
            }]))
            saved = []
            def save(route):
                saved.append(route.request.post_data_json)
                route.fulfill(status=204)
            page.route("**/api/projects/test/metadata", save)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            self.assertTrue(page.get_by_text("Wykonawca — Stary tytuł").is_visible())
            page.get_by_role("button", name="Oryginał").click()
            page.get_by_text("Informacje o utworze", exact=True).click()
            self.assertEqual(page.get_by_label("Tytuł").input_value(), "Stary tytuł")
            page.get_by_label("Tytuł").fill("Nowy tytuł")
            page.get_by_role("button", name="Zapisz informacje").click()
            page.get_by_text("Zapisano informacje o utworze.").wait_for()
            self.assertEqual(saved[0]["title"], "Nowy tytuł")
            browser.close()

    def test_comparison_shows_all_tracks_and_mixes_groups(self):
        def audio(sample):
            stream = io.BytesIO()
            with wave.open(stream, "wb") as wav:
                wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                wav.writeframes(sample.to_bytes(2, "little", signed=True) * 2 * 44100)
            return stream.getvalue()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(accept_downloads=True)
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 16}
            ]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(
                body=audio(1000 if route.request.url.endswith(("/a_vocals", "/b_guitar")) else 0),
                content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            # Wait for the complete 16-track transfer, as in the settings test.
            page.get_by_label("Wycisz: B · Gitara").wait_for(timeout=20000)
            self.assertEqual(page.locator("canvas.waveform").count(), 16)
            self.assertEqual(page.get_by_label("Wycisz: A · Wokal").get_attribute("aria-pressed"), "false")
            self.assertEqual(page.get_by_label("Wycisz: B · Gitara").get_attribute("aria-pressed"), "true")
            page.get_by_label("Wycisz: B · Gitara").click()
            page.get_by_role("tab", name="Eksport", exact=True).click()
            with page.expect_download() as result:
                page.get_by_role("button", name="Pobierz cały miks", exact=True).click()
            with wave.open(str(result.value.path()), "rb") as wav:
                first = int.from_bytes(wav.readframes(1)[:2], "little", signed=True)
                self.assertGreater(first, 1900)
                self.assertLess(first, 2100)
            browser.close()

    def test_comparison_reopens_saved_mix_with_global_solo(self):
        stream = io.BytesIO()
        with wave.open(stream, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes((1000).to_bytes(2, "little", signed=True) * 2 * 44100)
        groups = {"a": ("vocals", "bass", "drums", "other"),
                  "b": ("vocals", "bass", "drums", "guitar", "piano", "other"),
                  "c": ("vocals", "bass", "drums", "guitar", "piano", "other")}
        tracks = {f"{group}_{stem}": {"gain": 1, "mute": False, "solo": group == "c" and stem == "piano"}
                  for group, stems in groups.items() for stem in stems}
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(accept_downloads=True)
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "ready", "error": None,
                 "mix": {"tracks": tracks, "start": 0.1, "end": 0.9}, "stem_count": 16}
            ]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(body=stream.getvalue(), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_label("Solo: C · Pianino").wait_for(timeout=20000)
            self.assertEqual(page.get_by_label("Solo: C · Pianino").get_attribute("aria-pressed"), "true")
            page.get_by_role("tab", name="Eksport", exact=True).click()
            with page.expect_download() as result:
                page.get_by_role("button", name="Pobierz cały miks", exact=True).click()
            with wave.open(str(result.value.path()), "rb") as wav:
                first = int.from_bytes(wav.readframes(1)[:2], "little", signed=True)
                self.assertGreater(first, 950)
                self.assertLess(first, 1050)
            browser.close()

    def test_comparison_loads_all_groups(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 16}
            ]))
            fetched = []
            def stem(route):
                fetched.append(route.request.url.split("/")[-1])
                route.fulfill(body=audio.getvalue(), content_type="audio/wav")
            page.route("**/api/projects/test/stems/*", stem)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_label("Wycisz: C · Pianino").wait_for(timeout=20000)
            self.assertEqual(set(fetched), {f"{group}_{stem}" for group, names in (
                ("a", ("vocals", "bass", "drums", "other")),
                ("b", ("vocals", "bass", "drums", "guitar", "piano", "other")),
                ("c", ("vocals", "bass", "drums", "guitar", "piano", "other"))) for stem in names})
            self.assertTrue(page.get_by_text("C · 6 z pozostałych").is_visible())
            browser.close()

    def test_comparison_saves_individual_track_settings(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            # Ten test sprawdza zapis 16 ustawień, a nie długość odtwarzania.
            wav.writeframes(bytes(4410 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 16}
            ]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            saved = []
            def save(route):
                saved.append(route.request.post_data_json)
                route.fulfill(status=204)
            page.route("**/api/projects/test/mix", save)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_label("Wycisz: C · Pianino").wait_for(timeout=20000)
            page.get_by_label("Wycisz: A · Wokal").click()
            page.get_by_label("Wycisz: B · Gitara").click()
            self.assertEqual(page.get_by_label("Wycisz: A · Wokal").get_attribute("aria-pressed"), "true")
            page.get_by_role("button", name="Zapisz miks").click()
            page.get_by_text("Zapisano ustawienia miksu.").wait_for()
            self.assertEqual(len(saved[0]["tracks"]), 16)
            self.assertTrue(saved[0]["tracks"]["a_vocals"]["mute"])
            self.assertFalse(saved[0]["tracks"]["b_guitar"]["mute"])
            self.assertTrue(saved[0]["tracks"]["c_piano"]["mute"])
            browser.close()

    def test_comparison_export_respects_unmuted_group(self):
        def audio(sample):
            stream = io.BytesIO()
            with wave.open(stream, "wb") as wav:
                wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                wav.writeframes(sample.to_bytes(2, "little", signed=True) * 2 * 44100)
            return stream.getvalue()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(accept_downloads=True)
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 16}
            ]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(
                body=audio(1000 if "/b_" in route.request.url else 0), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_label("Wycisz: B · Gitara").wait_for(timeout=20000)
            for name in ("Wokal", "Bas", "Perkusja", "Gitara", "Pianino", "Pozostałe"):
                page.get_by_label(f"Wycisz: B · {name}").click()
            page.get_by_role("tab", name="Eksport", exact=True).click()
            with page.expect_download() as result:
                page.get_by_role("button", name="Pobierz cały miks", exact=True).click()
            with wave.open(str(result.value.path()), "rb") as wav:
                first = int.from_bytes(wav.readframes(1)[:2], "little", signed=True)
                self.assertGreater(first, 5000)
            browser.close()

    def test_new_projects_do_not_offer_comparison_mode(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(4000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "uploaded", "error": None, "mix": None, "stem_count": 4}
            ]))
            choices = []
            def submit(route):
                choices.append(route.request.post_data_json)
                route.fulfill(status=202, json={"id": "test"})
            page.route("**/api/projects/test/separate", submit)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("button", name="Oryginał").click()
            self.assertEqual(page.get_by_label("Test Demucs — porównaj 3 przebiegi").count(), 0)
            page.get_by_role("button", name="Rozdziel ścieżki").click()
            page.get_by_text("Utwór został dodany do kolejki separacji.").wait_for()
            self.assertEqual(choices, [{"stem_count": 4, "model": "demucs"}])
            browser.close()

    def test_karaoke_two_tracks_save_and_export(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Karaoke.wav", "status": "ready", "error": None, "mix": None, "stem_count": 2}
            ]))
            fetched = []
            def stem(route):
                fetched.append(route.request.url.split("/")[-1])
                route.fulfill(body=audio.getvalue(), content_type="audio/wav")
            page.route("**/api/projects/test/stems/*", stem)
            saved = []
            def save(route):
                saved.append(route.request.post_data_json)
                route.fulfill(status=204, body="")
            page.route("**/api/projects/test/mix", save)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz").first.click()
            page.get_by_role("button", name="Wycisz: Wokal").wait_for()
            self.assertEqual(fetched, ["vocals", "instrumental"])
            self.assertEqual(page.locator("canvas.waveform").count(), 2)
            page.get_by_role("button", name="Wycisz: Wokal").click()
            page.get_by_role("button", name="Zapisz miks").click()
            page.get_by_text("Zapisano ustawienia miksu.").wait_for()
            self.assertEqual(set(saved[0]["tracks"]), {"vocals", "instrumental"})
            page.get_by_role("tab", name="Eksport", exact=True).click()
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="Pobierz cały miks", exact=True).click()
            with wave.open(str(downloaded.value.path())) as output:
                self.assertEqual(output.getnframes(), 44100)
            browser.close()

    def test_karaoke_mode_is_visible_and_requested(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            project = {"id": "test", "name": "Test.wav", "status": "uploaded", "error": None, "mix": None, "stem_count": 4}
            page.route("**/api/projects", lambda route: route.fulfill(json=[project]))
            page.route("**/api/projects/test/original", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            choices = []
            def submit(route):
                choices.append(route.request.post_data_json)
                route.fulfill(status=202, json={"id": "test"})
            page.route("**/api/projects/test/separate", submit)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("button", name="Oryginał").click()
            self.assertEqual(page.get_by_label("Karaoke — wokal i podkład").count(), 0)
            page.get_by_role("button", name="Rozdziel ścieżki").click()
            page.get_by_text("Utwór został dodany do kolejki separacji.").wait_for()
            self.assertEqual(choices, [{"stem_count": 4, "model": "demucs"}])
            browser.close()

    def test_alternate_vocal_model_keeps_four_stems(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "uploaded", "error": None, "mix": None, "stem_count": 4}
            ]))
            choices = []
            def submit(route):
                choices.append(route.request.post_data_json)
                route.fulfill(status=202, json={"id": "test"})
            page.route("**/api/projects/test/separate", submit)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("button", name="Oryginał").click()
            variant = page.get_by_label("Alternatywna separacja wokalu")
            self.assertFalse(variant.is_checked())
            variant.check()
            page.get_by_role("button", name="Rozdziel ścieżki").click()
            page.get_by_text("Utwór został dodany do kolejki separacji.").wait_for()
            self.assertEqual(choices, [{"stem_count": 4, "model": "demucs_6s"}])
            browser.close()

    def test_progress_counts_four_and_six_loaded_tracks(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for count in (4, 6):
                page = browser.new_page(viewport={"width": 390, "height": 844})
                page.route("**/api/projects", lambda route: route.fulfill(json=[
                    {"id": "test", "name": "Test.wav", "status": "ready", "error": None,
                     "mix": None, "stem_count": count}
                ]))
                seen = []
                def stem(route):
                    progress = page.get_by_role("progressbar", name="Wczytywanie ścieżek")
                    seen.append((progress.get_attribute("value"), progress.get_attribute("max")))
                    route.fulfill(body=audio.getvalue(), content_type="audio/wav")
                page.route("**/api/projects/test/stems/*", stem)
                page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
                page.get_by_role("button", name="Otwórz").first.click()
                page.get_by_role("button", name="Wycisz: Bas").wait_for(timeout=5000)
                self.assertEqual(seen, [(str(index), str(count)) for index in range(count)])
                self.assertEqual(page.get_by_role("progressbar", name="Wczytywanie ścieżek").count(), 0)
                page.close()
            browser.close()

    def test_open_project_displays_truthful_progress_and_recovers_on_error(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 4}
            ]))
            seen = []
            def stem(route):
                progress = page.get_by_role("progressbar", name="Wczytywanie ścieżek")
                seen.append((progress.get_attribute("value"), page.get_by_text("Wczytywanie projektu").is_visible()))
                if len(seen) == 2:
                    route.fulfill(status=500, json={"detail": "Nie udało się pobrać ścieżki."})
                else:
                    route.fulfill(body=audio.getvalue(), content_type="audio/wav")
            page.route("**/api/projects/test/stems/*", stem)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz").first.click()
            page.get_by_role("alert").get_by_text("Nie udało się pobrać ścieżki.").wait_for(timeout=5000)
            self.assertEqual(seen, [("0", True), ("1", True)])
            self.assertEqual(page.get_by_role("progressbar", name="Wczytywanie ścieżek").count(), 0)
            self.assertTrue(page.get_by_role("button", name="Otwórz").first.is_enabled())
            browser.close()

    def test_preview_before_explicit_separation(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            state = {"uploaded": False, "queued": False, "choice": None}

            def projects(route):
                if route.request.method == "POST":
                    state["uploaded"] = True
                    route.fulfill(status=202, json={"id": "test"})
                else:
                    row = {"id": "test", "name": "Test.wav", "status": "queued" if state["queued"] else "uploaded",
                           "error": None, "mix": None, "stem_count": 4}
                    route.fulfill(json=[row] if state["uploaded"] else [])

            def separate(route):
                state["choice"] = route.request.post_data_json["stem_count"]
                state["queued"] = True
                route.fulfill(status=202, json={"id": "test"})

            page.route("**/api/projects", projects)
            page.route("**/api/projects/test/original",
                       lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/separate", separate)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.locator("input[type=file]").set_input_files(
                {"name": "Test.wav", "mimeType": "audio/wav", "buffer": audio.getvalue()})
            page.get_by_text("ORYGINALNY UTWÓR").wait_for()
            self.assertFalse(state["queued"])
            self.assertTrue(page.locator("audio").is_visible())
            page.get_by_role("button", name="Rozdziel ścieżki").click()
            page.get_by_text("W kolejce", exact=True).wait_for()
            self.assertEqual(state["choice"], 4)
            browser.close()

    def test_six_stem_project_opens_saves_and_exports(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            project = {"id": "test", "name": "Test.wav", "status": "ready", "error": None,
                       "mix": None, "stem_count": 6}
            page.route("**/api/projects", lambda route: route.fulfill(json=[project]))
            page.route("**/api/projects/test/stems/*",
                       lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            saved = []
            def save(route):
                saved.append(route.request.post_data_json)
                route.fulfill(status=204, body="")
            page.route("**/api/projects/test/mix", save)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz").first.click()
            page.get_by_role("button", name="Wycisz: Gitara").wait_for()
            self.assertEqual(page.locator("canvas.waveform").count(), 6)
            page.get_by_role("button", name="Wycisz: Gitara").click()
            page.get_by_role("button", name="Zapisz miks").click()
            page.get_by_text("Zapisano ustawienia miksu.").wait_for()
            self.assertEqual(set(saved[0]["tracks"]), {"vocals", "bass", "drums", "guitar", "piano", "other"})
            self.assertTrue(saved[0]["tracks"]["guitar"]["mute"])
            page.get_by_role("tab", name="Eksport", exact=True).click()
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="Pobierz cały miks", exact=True).click()
            with wave.open(str(downloaded.value.path())) as output:
                self.assertEqual(output.getnframes(), 44100)
            browser.close()

    def test_mobile_and_keyboard_full_workflow(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4 * 3))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for keyboard in (False, True):
                options = {"viewport": {"width": 390, "height": 844}, "has_touch": not keyboard}
                password_file = os.environ.get("SONG2ME_TEST_PASSWORD_FILE")
                page = browser.new_page(**options)
                project = {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None}
                state = {"uploaded": False, "mix": None}

                def projects(route):
                    if route.request.method == "POST":
                        state["uploaded"] = True
                        route.fulfill(status=202, json={"id": "test"})
                    else:
                        route.fulfill(json=[project] if state["uploaded"] else [])

                def save(route):
                    state["mix"] = route.request.post_data_json
                    route.fulfill(status=204, body="")

                page.route("**/api/projects", projects)
                page.route("**/api/projects/test/stems/*",
                           lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
                page.route("**/api/projects/test/mix", save)
                page.goto(os.environ.get("SONG2ME_TEST_URL", "http://127.0.0.1:5173/"),
                          wait_until="networkidle")

                if password_file:
                    page.get_by_label("Hasło", exact=True).fill(Path(password_file).read_text().strip())
                    page.get_by_role("button", name="Zaloguj się").click()

                def focus_by_tab(locator, *, reverse=False):
                    for _ in range(60):
                        if locator.evaluate("(element) => element === document.activeElement"):
                            return
                        page.keyboard.press("Shift+Tab" if reverse else "Tab")
                    self.fail("Nie można przejść klawiszem Tab do elementu")

                def activate(locator):
                    if keyboard:
                        focus_by_tab(locator)
                        page.keyboard.press("Enter")
                    else:
                        locator.tap()

                activate(page.get_by_role("button", name="Projekty", exact=True))
                chooser = page.locator("input[type=file]")
                with page.expect_file_chooser() as picker:
                    activate(chooser)
                with page.expect_response(lambda response: response.url.endswith("/api/projects")
                                          and response.request.method == "POST"):
                    picker.value.set_files({"name": "Test.wav", "mimeType": "audio/wav",
                                            "buffer": audio.getvalue()})
                activate(page.get_by_role("button", name="Otwórz").first)
                mute = page.get_by_role("button", name="Wycisz: Bas")
                mute.wait_for()
                mix = page.get_by_role("tab", name="Miks", exact=True)
                expect(mix).to_have_attribute("aria-selected", "true")
                track_buttons = page.locator(".track-buttons button")
                expect(track_buttons).to_have_count(8)
                for button in track_buttons.all():
                    bounds = button.bounding_box()
                    self.assertGreaterEqual(bounds["width"], 44)
                    self.assertGreaterEqual(bounds["height"], 44)
                activate(mute)
                self.assertEqual(mute.get_attribute("aria-pressed"), "true")
                slider = page.get_by_role("slider", name="Pozycja odtwarzania")
                if keyboard:
                    focus_by_tab(slider, reverse=True)
                    page.keyboard.press("End")
                    for _ in range(100):
                        page.keyboard.press("ArrowLeft")
                else:
                    slider.tap()
                activate(page.get_by_role("button", name="A 0:00", exact=True))
                loop = page.get_by_role("button", name="Pętla A–B", exact=True)
                activate(loop)
                self.assertEqual(loop.get_attribute("aria-pressed"), "true")
                activate(page.get_by_role("button", name="Zapisz miks", exact=True))
                page.get_by_text("Zapisano ustawienia miksu.").wait_for()
                self.assertTrue(state["mix"]["tracks"]["bass"]["mute"])
                export = page.get_by_role("tab", name="Eksport", exact=True)
                if keyboard:
                    focus_by_tab(mix)
                    practice = page.get_by_role("tab", name="Próba", exact=True)
                    page.keyboard.press("ArrowRight")
                    expect(practice).to_be_focused()
                    expect(mix).to_have_attribute("aria-selected", "true")
                    page.keyboard.press("Enter")
                    expect(practice).to_have_attribute("aria-selected", "true")
                    for key, name in (("Home", "Miks"), ("End", "Eksport"),
                                      ("ArrowLeft", "Nuty"), ("ArrowRight", "Eksport")):
                        page.keyboard.press(key)
                        expect(page.get_by_role("tab", name=name, exact=True)).to_be_focused()
                        expect(practice).to_have_attribute("aria-selected", "true")
                    page.keyboard.press("Space")
                else:
                    export.tap()
                expect(export).to_have_attribute("aria-selected", "true")
                expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_visible()
                with page.expect_download() as downloaded:
                    activate(page.get_by_role("button", name="Pobierz A–B", exact=True))
                with wave.open(str(downloaded.value.path())) as output:
                    self.assertGreater(output.getnframes(), 0)
                    self.assertLess(output.getnframes(), 44100 * 3)
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
                page.close()
            browser.close()

    def test_studio_and_future_navigation(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4 * 3))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None}
            ]))
            page.route("**/api/projects/test/stems/*",
                       lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/mix", lambda route: route.fulfill(status=204, body=""))
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            exercises = page.get_by_role("button", name="Ćwiczenia", exact=True)
            open_practice = page.get_by_role("button", name="Otwórz próbę", exact=True)
            exercises.click()
            expect(page.get_by_role("heading", name="Plan na 15 minut", exact=True)).to_be_visible()
            expect(open_practice).to_have_count(0)
            page.get_by_role("button", name="Studio", exact=True).click()
            page.get_by_role("button", name="Otwórz").first.click()
            page.get_by_role("button", name="Wycisz: Bas").click()
            self.assertEqual(page.get_by_role("button", name="Wycisz: Bas").get_attribute("aria-pressed"), "true")
            self.assertEqual(page.locator("canvas.waveform").count(), 4)
            slider = page.get_by_role("slider", name="Pozycja odtwarzania")
            self.assertTrue(slider.get_attribute("aria-valuetext"))
            slider.fill("1")
            page.get_by_role("button", name="A 0:00", exact=True).click()
            loop = page.get_by_role("button", name="Pętla A–B", exact=True)
            loop.click()
            self.assertEqual(loop.get_attribute("aria-pressed"), "true")
            page.get_by_role("button", name="Zapisz miks").click()
            page.get_by_text("Zapisano ustawienia miksu.").wait_for()
            page.get_by_role("tab", name="Eksport", exact=True).click()
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="Pobierz A–B", exact=True).click()
            with wave.open(str(downloaded.value.path())) as output:
                self.assertEqual(output.getnframes(), 88200)
            exercises.click()
            expect(open_practice).to_be_visible()
            for outdated in ("W planach", "Tryby ćwiczeń", "Nagraj własną partię",
                             "Ustaw pętlę A–B i otwórz drabinkę tempa w mikserze."):
                expect(page.get_by_text(outdated, exact=True)).to_have_count(0)
            practice_link = page.locator(".practice-link")
            expect(practice_link).to_contain_text("Test.wav")
            for width in (320, 390, 768, 1920):
                page.set_viewport_size({"width": width, "height": 844})
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                self.assertTrue(practice_link.evaluate("(el) => el.scrollWidth <= el.clientWidth"))
                self.assertTrue(open_practice.is_visible())
            open_practice.click()
            expect(page.get_by_role("tab", name="Próba", exact=True)).to_have_attribute("aria-selected", "true")
            expect(page.get_by_label("Tempo ćwiczeń", exact=True)).to_be_visible()
            expect(loop).to_have_attribute("aria-pressed", "true")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.set_viewport_size({"width": 320, "height": 844})
            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
            page.get_by_role("textbox", name="Szukaj projektów").fill("brak")
            self.assertTrue(page.get_by_text("Nie znaleziono pasujących projektów.").is_visible())
            browser.close()


if __name__ == "__main__":
    unittest.main()

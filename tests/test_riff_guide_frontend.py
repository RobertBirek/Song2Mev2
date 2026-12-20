import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class RiffGuideTest(unittest.TestCase):
    def test_resumes_a_saved_fragment_with_its_last_exercise_settings(self):
        source = io.BytesIO()
        with wave.open(source, "wb") as audio:
            audio.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(44100 * 2 * 4))

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Zespół.wav", "status": "ready", "stem_count": 6,
            }]))
            page.route("**/stems/*", lambda route: route.fulfill(body=source.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/fragments", lambda route: route.fulfill(json=[
                {"id": "part", "name": "Riff", "start": 1, "end": 2.4},
                {"id": "other", "name": "Solo", "start": 2.4, "end": 3.4},
            ]))
            page.route("**/api/projects/test/fragments/part/riffs/guitar", lambda route: route.fulfill(json={"notes": [
                {"time": 1.15, "duration": 0.1, "pitch": 40, "string": 6, "fret": 0},
                {"time": 1.65, "duration": 0.1, "pitch": 88, "string": 1, "fret": 24},
            ]}))
            page.route("**/api/projects/test/fragments/part/riffs/bass", lambda route: route.fulfill(json={"notes": [
                {"time": 1.25, "duration": 0.14, "pitch": 33, "string": 3, "fret": 0},
            ]}))
            writes = []
            page.on("request", lambda request: writes.append(request.url) if request.method == "PUT" else None)
            practice = page.get_by_role("tab", name="Próba", exact=True)
            notation = page.get_by_role("tab", name="Nuty", exact=True)
            mix = page.get_by_role("tab", name="Miks", exact=True)

            def open_fragments():
                page.get_by_role("button", name="Otwórz", exact=True).click()
                practice.click()
                page.get_by_text("Zapisane fragmenty", exact=True).click()

            page.goto("http://127.0.0.1:5173/")
            open_fragments()
            page.get_by_role("button", name="Riff", exact=True).click()
            notation.click()
            instrument = page.get_by_role("combobox", name="Instrument", exact=True)
            page.set_viewport_size({"width": 360, "height": 800})
            page.get_by_role("button", name="Przejdź do nuty 1", exact=True).click()
            neck = page.get_by_role("img", name="Gryf gitary")
            expect(neck.locator('[data-now="6:0"]')).to_be_visible()
            expect(neck.locator('[data-next="1:24"]')).to_be_visible()
            self.assertTrue(neck.evaluate("""el => [...el.querySelectorAll('[data-now],[data-next]')].every(m => {
                const r = m.getBoundingClientRect();
                return r.left >= 0 && r.right <= innerWidth && r.width >= 12;
            })"""))
            page.set_viewport_size({"width": 1280, "height": 720})
            instrument.select_option("bass")
            expect(page.get_by_role("img", name="Gryf basu").locator('[data-next="3:0"]')).to_be_visible()
            mix.click()
            page.get_by_role("button", name="Wycisz: Bas", exact=True).click()
            practice.click()
            tempo = page.get_by_label("Tempo ćwiczeń", exact=True)
            tempo.select_option("0.75")
            notation.click()
            guide = page.get_by_role("checkbox", name="Odtwarzaj nuty z tabulatury", exact=True)
            guide.check()
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            expect(page.get_by_role("button", name="Pauza", exact=True)).to_be_visible()
            page.get_by_role("button", name="Pauza", exact=True).click()
            practice.click()
            resume = page.get_by_role("button", name="Wznów ćwiczenie: Riff", exact=True)
            expect(resume).to_be_visible(timeout=2500)

            page.reload()
            open_fragments()
            expect(page.get_by_role("button", name="Wznów ćwiczenie: Solo", exact=True)).to_have_count(0)
            stored = """localStorage.getItem('song2me:exercise:v1:["test","part"]')"""
            last_exercise = page.evaluate(stored)
            self.assertIsNotNone(last_exercise)
            notation.click()
            practice.click()
            page.get_by_role("button", name="Riff", exact=True).click()
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            page.wait_for_function("""+document.querySelector('[aria-label="Pozycja odtwarzania"]').value > 1.15""")
            page.get_by_role("button", name="Pauza", exact=True).click()
            self.assertEqual(page.evaluate(stored), last_exercise)
            # Looking at the notation during playback is not a new exercise.
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            notation.click()
            expect(instrument).to_have_value("guitar")
            expect(page.get_by_role("img", name="Gryf gitary")).to_be_visible()
            panel = page.get_by_role("button", name="Nuty i tabulatura", exact=True)
            panel.click()
            panel.click()
            expect(page.get_by_role("img", name="Gryf gitary")).to_be_visible()
            page.get_by_role("button", name="Pauza", exact=True).click()
            practice.click()
            self.assertEqual(page.evaluate(stored), last_exercise)
            resume.click()
            expect(notation).to_have_attribute("aria-selected", "true")
            expect(instrument).to_have_value("bass")
            expect(guide).to_be_checked()
            practice.click()
            expect(tempo).to_have_value("0.75")
            mix.click()
            expect(page.get_by_role("button", name="Wycisz: Bas", exact=True)).to_have_attribute("aria-pressed", "true")
            expect(page.get_by_role("button", name="Wycisz: Perkusja", exact=True)).to_have_attribute("aria-pressed", "false")
            expect(page.get_by_role("button", name="Pętla A–B", exact=True)).to_have_attribute("aria-pressed", "true")
            expect(page.get_by_label("Pozycja odtwarzania", exact=True)).to_have_value("1")
            expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_visible()
            # Changing tempo or tracks outside Nuty still edits an exercise started in that panel.
            notation.click()
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            mix.click()
            solo = page.get_by_role("button", name="Solo: Perkusja", exact=True)
            solo.click()
            practice.click()
            tempo.select_option("0.9")
            expect(tempo).to_have_value("0.9")
            page.get_by_role("button", name="Pauza", exact=True).click()
            resume.click()
            expect(instrument).to_have_value("bass")
            expect(guide).to_be_checked()
            practice.click()
            expect(tempo).to_have_value("0.9")
            mix.click()
            expect(solo).to_have_attribute("aria-pressed", "true")
            self.assertEqual(writes, [])
            browser.close()

    def test_tab_guide_shares_backing_clock_and_can_be_switched_during_playback(self):
        source = io.BytesIO()
        with wave.open(source, "wb") as audio:
            audio.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(44100 * 2 * 4))

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.add_init_script("""(() => {
                window.sources = [];
                const start = AudioBufferSourceNode.prototype.start;
                const stop = AudioBufferSourceNode.prototype.stop;
                const instances = new WeakMap();
                AudioBufferSourceNode.prototype.start = function (when, offset, ...args) {
                    if (this.context instanceof AudioContext && this.loop) {
                        const { sampleRate, duration } = this.buffer;
                        const samples = this.buffer.getChannelData(0);
                        const audible = (seconds) => {
                            const i = Math.round(seconds * sampleRate);
                            return samples.slice(i, i + 32).some(s => Math.abs(s) > 0.005);
                        };
                        const entry = {
                            when, offset, duration, rate: this.playbackRate.value,
                            a: this.loopStart, b: this.loopEnd, stopped: false,
                            signal: [0.1, 0.3, 0.5, 0.95, 1.2].map(audible),
                        };
                        window.sources.push(entry);
                        instances.set(this, entry);
                        this.addEventListener("ended", () => { entry.stopped = true; }, { once: true });
                    }
                    return start.call(this, when, offset, ...args);
                };
                AudioBufferSourceNode.prototype.stop = function (...args) {
                    const entry = instances.get(this);
                    if (entry) {
                        if (args.length) entry.stopAt = args[0];
                        else entry.stopped = true;
                    }
                    return stop.apply(this, args);
                };
            })();""")
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Bas.wav", "status": "ready", "stem_count": 4,
            }]))
            page.route("**/stems/*", lambda route: route.fulfill(body=source.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/fragments", lambda route: route.fulfill(json=[
                {"id": "part", "name": "Ćwiczenie", "start": 1, "end": 2.4},
            ]))
            page.route("**/api/projects/test/fragments/part/riffs/bass", lambda route: route.fulfill(json={"notes": [
                {"time": 1.25, "duration": 0.14, "pitch": 33, "string": 3, "fret": 0},
                {"time": 1.85, "duration": 0.20, "pitch": 36, "string": 3, "fret": 3},
            ]}))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).click()
            page.get_by_role("button", name="Wycisz: Bas", exact=True).click()
            practice = page.get_by_role("tab", name="Próba", exact=True)
            practice.click()
            page.get_by_text("Zapisane fragmenty", exact=True).click()
            page.get_by_role("button", name="Ćwiczenie", exact=True).click()
            page.get_by_label("Tempo ćwiczeń", exact=True).select_option("0.75")
            page.get_by_role("tab", name="Nuty", exact=True).click()
            guide = page.get_by_role("checkbox", name="Odtwarzaj nuty z tabulatury", exact=True)
            expect(guide).to_be_enabled(timeout=2500)
            guide.check()
            page.get_by_role("button", name="Odtwórz", exact=True).click()

            def running():
                return page.evaluate("window.sources.filter(note => !note.stopped)")

            def assert_synchronized(project_position):
                active = running()
                self.assertEqual(len(active), 5, active)
                synthetic = next(entry for entry in active if entry["duration"] < 2)
                backing = [entry for entry in active if entry["duration"] == 4]
                self.assertAlmostEqual(synthetic["duration"], 1.4)
                self.assertEqual(synthetic["signal"], [False, True, False, True, False])
                self.assertEqual(synthetic["rate"], 0.75)
                self.assertAlmostEqual(synthetic["a"], 0)
                self.assertAlmostEqual(synthetic["b"], 1.4)
                for track in backing:
                    self.assertAlmostEqual(track["offset"], project_position, delta=0.005)
                    phase = (track["offset"] - 1 + (synthetic["when"] - track["when"]) * 0.75) % 1.4
                    self.assertAlmostEqual(synthetic["offset"], phase, delta=0.005)
                    self.assertAlmostEqual(track["b"] - track["a"], synthetic["b"] - synthetic["a"])

            assert_synchronized(1)
            page.get_by_role("button", name="Przejdź do nuty 2", exact=True).click()
            assert_synchronized(1.85)
            page.wait_for_function(
                """() => Number(document.querySelector('[aria-label="Pozycja odtwarzania"]').value) < 1.2"""
            )
            page.wait_for_function(
                """() => document.querySelector('.riff-table tbody tr')?.getAttribute('aria-current') === 'true'"""
            )
            assert_synchronized(1.85)
            guide.uncheck()
            expect(page.get_by_role("button", name="Pauza", exact=True)).to_be_visible()
            sources = running()
            self.assertEqual(len(sources), 4)
            self.assertTrue(all(entry["duration"] == 4 for entry in sources))
            guide.check()
            self.assertEqual([entry for entry in running() if entry["duration"] == 4], sources)
            self.assertEqual(len(running()), 5)
            panel = page.get_by_role("button", name="Nuty i tabulatura", exact=True)
            panel.click()
            self.assertEqual(running(), sources)
            page.get_by_role("button", name="Pauza", exact=True).click()
            self.assertEqual(running(), [])
            panel.click()
            guide.check()
            page.get_by_role("button", name="Posłuchaj i zagraj", exact=True).click(timeout=2500)
            active = running()
            synthetic = next(entry for entry in active if entry["duration"] < 2)
            self.assertAlmostEqual(synthetic["stopAt"] - active[0]["when"], 1.4 / 0.75, delta=0.005)
            self.assertTrue(all("stopAt" not in entry for entry in active if entry["duration"] == 4))
            # Headless Chromium's audio clock can advance slower than wall time.
            expect(page.get_by_text("Graj z podkładem: 1 z 3", exact=True)).to_be_visible(timeout=15000)
            expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_visible(timeout=30000)
            self.assertEqual(running(), [])
            expect(page.get_by_label("Pozycja odtwarzania", exact=True)).to_have_value("2.4")
            expect(guide).to_be_checked()
            page.get_by_role("button", name="Drabinka 1+3: 60–100%", exact=True).click(timeout=2500)
            expect(page.get_by_text("60% · Posłuchaj tabulatury: 1 z 1", exact=True)).to_be_visible()
            voices = [s for s in running() if s["duration"] < 2]
            self.assertEqual(len(voices), 5)
            for voice, rate, offset in zip(voices, [0.6, 0.7, 0.8, 0.9, 1], [0, 9.33333, 17.33333, 24.33333, 30.55556]):
                self.assertAlmostEqual(voice["rate"], rate, places=5)
                self.assertAlmostEqual(voice["when"] - voices[0]["when"], offset, delta=0.005)
                self.assertAlmostEqual(voice["stopAt"] - voice["when"], 1.4 / rate, delta=0.005)
            page.get_by_role("button", name="Tonacja i akordy", exact=True).click()
            page.get_by_role("button", name="Setlista", exact=True).click()
            self.assertIn(voices[-1], running())
            page.get_by_role("button", name="Studio", exact=True).click()
            panel.click()
            expect(page.get_by_text("70% · Graj z podkładem: 1 z 3", exact=True)).to_be_visible(timeout=35000)
            page.get_by_role("button", name="Pauza", exact=True).click()
            self.assertEqual(running(), [])
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            self.assertTrue(any(s["duration"] < 2 and s["rate"] == 1 for s in running()))
            expect(page.get_by_text("100% · Graj z podkładem: 3 z 3", exact=True)).to_be_visible(timeout=70000)
            expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_visible()
            practice.click()
            expect(page.get_by_label("Tempo ćwiczeń", exact=True)).to_have_value("0.75")
            expect(page.get_by_label("Pozycja odtwarzania", exact=True)).to_have_value("2.4")
            self.assertEqual(running(), [])
            browser.close()

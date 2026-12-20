import io
import json
import math
import struct
import subprocess
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class RiffsFrontendTest(unittest.TestCase):
    def test_failed_read_blocks_edits_and_analysis_until_retry(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", ""))
            target.writeframes(bytes(4 * 16000))
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=[{
                "id": "test", "name": "Solo.wav", "status": "ready", "stem_count": 6,
            }]))
            page.route("**/stems/*", lambda r: r.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/fragments", lambda r: r.fulfill(json=[
                {"id": "part", "name": "Zwrotka", "start": 1, "end": 3},
            ]))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_text("Zapisane fragmenty", exact=True).click()
            page.get_by_role("button", name="Zwrotka", exact=True).click()
            for path, analyze in (("fragments/part/riffs", "Rozpoznaj nuty"), ("tabs", "Rozpoznaj cały utwór")):
                with self.subTest(path=path):
                    url = f"**/api/projects/test/{path}/guitar"
                    pending = []
                    page.route(url, lambda route: pending.append(route), times=1)
                    page.route(url, lambda route: route.fulfill(status=503), times=1)
                    if path == "tabs":
                        page.get_by_label("Zakres tabulatury").select_option("full")
                    else:
                        page.get_by_role("tab", name="Nuty", exact=True).click()
                    expect(page.get_by_text("Nie udało się odczytać zapisanej tabulatury.")).to_be_visible()
                    add = page.get_by_role("button", name="Dodaj nutę")
                    save = page.get_by_role("button", name="Zapisz tabulaturę", exact=True)
                    self.assertTrue(add.is_disabled())
                    expect(save).to_be_disabled()
                    expect(page.get_by_role("button", name=analyze)).to_be_disabled()
                    if path != "tabs":
                        page.get_by_text("Siatka rytmiczna", exact=True).click()
                        expect(page.get_by_label("BPM siatki")).to_be_disabled()
                    with page.expect_request(url):
                        page.get_by_role("button", name="Ponów odczyt").click()
                    expect(add).to_be_disabled()
                    expect(save).to_be_disabled()
                    pending[0].fulfill(json={"notes": [
                        {"time": 1.1, "duration": .3, "pitch": 67, "string": 1, "fret": 3},
                    ]})
                    expect(page.get_by_label("MIDI nuty 1")).to_have_value("67")
                    expect(add).to_be_enabled()
                    expect(save).to_be_enabled()
                    expect(page.get_by_role("button", name=analyze)).to_be_enabled()
                    expect(page.locator(".riff-panel [role=alert]")).to_have_count(0)
            browser.close()

    def test_late_get_after_reopening_during_put_cannot_revert_saved_pitch(self):
        self.reopen_during_save(get_first=False)

    def test_reopened_tab_cannot_send_a_newer_save_before_the_first_finishes(self):
        self.reopen_during_save(get_first=True)

    def reopen_during_save(self, get_first):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", ""))
            target.writeframes(bytes(4 * 16000))
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=[{
                "id": "test", "name": "Solo.wav", "status": "ready", "stem_count": 6,
            }]))
            page.route("**/stems/*", lambda r: r.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            url = "**/tabs/guitar"
            old = {"notes": [dict(time=1, duration=.3, pitch=64, string=1, fret=0)]}
            pending = {}
            page.route(url, lambda r: pending.update({r.request.method: r}))
            page.route(url, lambda r: r.fulfill(json=old), times=1)
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            panel = page.get_by_role("button", name="Nuty i tabulatura", exact=True)
            scope = page.get_by_label("Zakres tabulatury")
            scope.select_option("full")
            midi = page.get_by_label("MIDI nuty 1", exact=True)
            expect(midi).to_have_value("64")
            midi.fill("67")
            save = page.get_by_role("button", name="Zapisz tabulaturę", exact=True)
            with page.expect_request(url) as first:
                save.click()
            self.assertEqual(first.value.post_data_json["notes"][0]["pitch"], 67)
            panel.click()
            expect(scope).to_have_count(0)
            panel.click()
            with page.expect_request(url):
                scope.select_option("full")
            expect(save).to_be_disabled()
            if get_first:
                pending["GET"].fulfill(json=old)
                expect(midi).to_be_enabled()
                expect(midi).to_have_value("67")
                midi.fill("69")
                expect(save).to_be_disabled(timeout=1500)
            with page.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/tabs/guitar")):
                pending["PUT"].fulfill(status=204)
            if not get_first:
                pending["GET"].fulfill(json=old)
            expect(save).to_be_enabled()
            expect(midi).to_have_value("69" if get_first else "67")
            page.route(url, lambda r: r.fulfill(status=204), times=1)
            with page.expect_request(url) as second:
                save.click()
            self.assertEqual(second.value.post_data_json["notes"][0]["pitch"], 69 if get_first else 67)
            browser.close()

    def test_long_tab_reopen_and_seek(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", ""))
            target.writeframes(bytes(65 * 16000))
        notes = [dict(pitch=64, string=1, fret=0, time=i / 10, duration=.08) for i in range(601)]
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=[{
                "id": "test", "name": "Solo.wav", "status": "ready", "stem_count": 6,
                "mix": {"start": 2, "end": 4, "tracks": {}},
            }]))
            page.route("**/stems/*", lambda r: r.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/tabs/guitar", lambda r: r.fulfill(json={"notes": notes}))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_label("Zakres tabulatury").select_option("full")
            expect(page.get_by_text("Nuty 1–40 z 601")).to_be_visible()
            page.get_by_label("Pozycja odtwarzania", exact=True).fill("60")
            page.get_by_role("button", name="Pokaż miejsce odsłuchu").click()
            expect(page.get_by_label("MIDI nuty 601")).to_have_value("64")
            loop = page.get_by_role("button", name="Pętla A–B", exact=True)
            loop.click()
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            page.get_by_role("button", name="Przejdź do nuty 601").click()
            expect(loop).to_have_attribute("aria-pressed", "false", timeout=2000)
            browser.close()

    def test_full_chord_keeps_high_string_free(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("Test wymaga Node")
        result = subprocess.check_output(["node", "--experimental-strip-types", "--input-type=module", "-e", """
            import {suggestPositions} from './src/riffs.ts';
            const notes = [64,84].map(pitch => ({pitch, time: 0, duration: 1, fret: null, string: null}));
            console.log(JSON.stringify(suggestPositions('guitar', notes, .000001).map(n => n.string)));
        """], cwd="web", text=True)
        self.assertEqual(json.loads(result), [2, 1])

    def test_full_song(self):
        rate = 22050
        samples = bytearray(33 * rate * 2)
        for start, frequencies in [(1, [196, 329.63]), (23.7, [261.63]), (31, [392])]:
            for i in range(rate):
                t = i / rate
                tone = sum(math.sin(math.tau * frequency * t * h) / (h * h)
                           for frequency in frequencies for h in range(1, 5))
                struct.pack_into("<h", samples, 2 * (round(start * rate) + i), round(8000 * tone * math.exp(-2 * t)))
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, rate, 0, "NONE", ""))
            target.writeframes(samples)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            saved = {}

            def tabs(route):
                instrument = route.request.url.split("/")[-1]
                if route.request.method == "PUT":
                    saved[instrument] = route.request.post_data_json
                    route.fulfill(status=204)
                else:
                    route.fulfill(body=json.dumps(saved.get(instrument)), content_type="application/json")

            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=[{
                "id": "test", "name": "Solo.wav", "status": "ready", "stem_count": 6,
                "mix": {"start": 2, "end": 4, "tracks": {}},
            }]))
            page.route("**/stems/*", lambda r: r.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/tabs/*", tabs)
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_label("Zakres tabulatury").select_option("full", timeout=3500)
            analyze = page.get_by_role("button", name="Rozpoznaj cały utwór")
            analyze.click()
            page.get_by_role("button", name="Anuluj analizę nut").click()
            expect(page.get_by_text("Anulowano analizę nut.")).to_be_visible()
            analyze.click()
            expect(page.get_by_label("MIDI nuty 1", exact=True)).to_be_visible(timeout=180000)
            self.assertEqual(len(saved), 0)
            page.get_by_label("Pozycja odtwarzania", exact=True).fill("1.3")
            expect(page.locator(".fretboard [data-now]")).to_have_count(2)
            page.get_by_role("button", name="Zapisz tabulaturę", exact=True).click()
            expect(page.get_by_text("Zapisano tabulaturę.", exact=True)).to_be_visible()
            notes = saved["guitar"]["notes"]
            self.assertEqual({n["pitch"] for n in notes if n["time"] < 2}, {55, 64})
            self.assertEqual(len({n["string"] for n in notes if n["time"] < 2}), 2)
            self.assertEqual(len([n for n in notes if n["pitch"] == 60 and 23 < n["time"] < 25]), 1)
            self.assertTrue(any(n["time"] > 30 and n["pitch"] == 67 for n in notes))
            instrument = page.get_by_role("combobox", name="Instrument", exact=True)
            instrument.select_option("bass")
            expect(page.get_by_label("MIDI nuty 1", exact=True)).to_have_count(0)
            page.get_by_role("button", name="Dodaj nutę").click()
            page.once("dialog", lambda dialog: dialog.accept())
            analyze.click()
            page.get_by_role("button", name="Anuluj analizę nut").click(timeout=3000)
            expect(page.get_by_label("MIDI nuty 1", exact=True)).to_have_value("43")
            instrument.select_option("guitar")
            expect(page.get_by_label("MIDI nuty 1", exact=True)).to_have_value(str(notes[0]["pitch"]))
            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
            browser.close()

    def test_bass_sustains_do_not_generate_extra_attacks(self):
        phrase = list(zip(
            (0.35, 0.60, 0.90, 1.65, 1.95, 2.40, 2.70, 3.30, 3.60, 4.20),
            (28, 31, 33, 35, 38, 40, 35, 33, 31, 28),
            (0.19, 0.19, 0.55, 0.19, 0.32, 0.19, 0.44, 0.19, 0.44, 0.46),
        ))
        rate = 44100
        samples = [0] * (5 * rate)
        for start, pitch, length in phrase:
            frequency = 440 * 2 ** ((pitch - 69) / 12)
            for index in range(round(length * rate)):
                time = index / rate
                envelope = min(1, time / 0.005, (length - time) / 0.035) * math.exp(-time * 3)
                tone = sum(math.sin(math.tau * frequency * harmonic * time) / harmonic**1.4
                           for harmonic in range(1, 7))
                samples[round(start * rate) + index] = round(10000 * envelope * tone)
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            target.writeframes(struct.pack(f"<{len(samples)}h", *samples))

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Bas.wav", "status": "ready", "stem_count": 4,
                "mix": {"start": 0, "end": 5, "tracks": {}},
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(
                body=audio.getvalue(), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_role("button", name="Rozpoznaj nuty", exact=True).click()
            expect(page.get_by_text("Sprawdź szkic nut i proponowane struny oraz progi.")).to_be_visible(timeout=60000)
            detected = page.locator(".riff-table tbody tr").evaluate_all("""rows => rows.map(row => {
                const [time, , pitch] = row.querySelectorAll('input');
                return [time.valueAsNumber, pitch.valueAsNumber];
            })""")
            for start, pitch, _ in phrase:
                self.assertTrue(any(note == pitch and abs(time - start) <= 0.1 for time, note in detected),
                                (start, pitch, detected))
            self.assertLessEqual(len(detected), len(phrase) + 2, detected)
            browser.close()

    def test_slow_fragment_save_does_not_change_the_selection_in_another_project(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 2 * 3))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": identifier, "name": label, "status": "ready", "stem_count": 6,
                 "mix": {"start": 1, "end": 2, "tracks": {}}}
                for identifier, label in (("a", "Utwór A.wav"), ("b", "Utwór B.wav"))
            ]))
            page.route("**/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            pending = []

            def first_fragments(route):
                if route.request.method == "POST":
                    pending.append(route)
                else:
                    route.fulfill(json=[])

            page.route("**/api/projects/a/fragments", first_fragments)
            page.route("**/api/projects/b/fragments", lambda route: route.fulfill(json=[
                {"id": "second", "name": "Drugi fragment", "start": 1, "end": 2},
            ]))
            page.route("**/api/projects/b/fragments/second/riffs/guitar", lambda route: route.fulfill(
                json={"notes": [{"time": 1.1, "duration": 0.3, "pitch": 64, "string": 1, "fret": 0}]}))
            page.goto("http://127.0.0.1:5173/")
            page.locator("li").filter(has_text="Utwór A.wav").get_by_role("button", name="Otwórz").click()
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_text("Zapisane fragmenty", exact=True).click()
            page.get_by_label("Nazwa fragmentu").fill("Pierwszy fragment")
            page.get_by_role("button", name="Zapisz fragment A–B").click()
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.locator("li").filter(has_text="Utwór B.wav").get_by_role("button", name="Otwórz").click()
            expect(page.get_by_role("tab", name="Miks", exact=True)).to_have_attribute("aria-selected", "true")
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_text("Zapisane fragmenty", exact=True).click()
            page.get_by_role("button", name="Drugi fragment", exact=True).click()
            assert pending
            with page.expect_response("**/api/projects/a/fragments"):
                pending[0].fulfill(json={"id": "first", "name": "Pierwszy fragment", "start": 1, "end": 2})
            page.get_by_role("tab", name="Nuty", exact=True).click()
            expect(page.get_by_label("MIDI nuty 1")).to_have_value("64")
            page.route("**/api/projects/b/fragments/second/riffs/bass", lambda r: r.fulfill(status=503))
            page.get_by_role("combobox", name="Instrument", exact=True).select_option("bass")
            expect(page.get_by_text("Nie udało się odczytać zapisanej tabulatury.", exact=False)).to_be_visible()
            expect(page.get_by_role("button", name="Zapisz tabulaturę", exact=True)).to_be_disabled()
            browser.close()

    def test_analyzes_local_guitar_and_saves_an_edited_tab(self):
        samples = []
        for i in range(44100 * 3):
            time = i / 44100
            local = (time - 1) % 0.6
            frequency = 329.63 if time < 1.6 else 392
            tone = sum(math.sin(math.tau * frequency * time * h) / (h * h) for h in range(1, 5))
            samples.append(round(10000 * tone * math.exp(-local * 5)) if 1 <= time < 2.2 and local < 0.5 else 0)
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(struct.pack(f"<{len(samples)}h", *samples))

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(accept_downloads=True)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "stem_count": 6,
                "mix": {"start": 1, "end": 2.3, "tracks": {}},
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(
                body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/fragments", lambda route: route.fulfill(json=[
                {"id": "part", "name": "Riff próbny", "start": 1, "end": 2.3},
            ]))
            saved = []

            def riffs(route):
                if route.request.method == "PUT":
                    saved[:] = route.request.post_data_json["notes"]
                    route.fulfill(status=204)
                else:
                    route.fulfill(body=json.dumps({"notes": saved} if saved else None), content_type="application/json")

            page.route("**/api/projects/test/fragments/part/riffs/guitar", riffs)
            page.route("**/api/projects/test/fragments/part/riffs/bass", lambda route: route.fulfill(
                body="null", content_type="application/json"))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_text("Zapisane fragmenty", exact=True).click()
            page.get_by_role("button", name="Riff próbny", exact=True).click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            panel = page.get_by_role("button", name="Nuty i tabulatura", exact=True)
            expect(panel).to_be_visible(timeout=5000)
            page.get_by_role("button", name="Rozpoznaj nuty", exact=True).click()
            expect(page.get_by_label("MIDI nuty 1")).to_have_value("64", timeout=60000)
            expect(page.get_by_label("MIDI nuty 2")).to_have_value("67")
            page.get_by_label("Czas nuty 1").fill("1.05")
            instrument = page.get_by_role("combobox", name="Instrument", exact=True)
            instrument.select_option("bass")
            instrument.select_option("guitar")
            expect(page.get_by_label("Czas nuty 1")).to_have_value("1.05")
            page.get_by_role("button", name="Przejdź do nuty 1", exact=True).click()
            expect(page.get_by_label("Pozycja odtwarzania")).to_have_value("1.05")
            page.get_by_role("button", name="Zapisz tabulaturę", exact=True).click()
            expect(page.get_by_text("Zapisano tabulaturę.", exact=True)).to_be_visible()
            self.assertEqual(saved[0]["time"], 1.05)
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="Pobierz MIDI", exact=True).click()
            midi_notes = json.loads(subprocess.check_output([
                "node", "-e", """
                const { Midi } = require('@tonejs/midi');
                const midi = new Midi(require('node:fs').readFileSync(process.argv[1]));
                console.log(JSON.stringify(midi.tracks[0].notes.map(n => [n.midi, n.time])));
                """, str(downloaded.value.path()),
            ], cwd="web", text=True))
            self.assertEqual([note[0] for note in midi_notes], [64, 67])
            self.assertAlmostEqual(midi_notes[0][1], 0.05, delta=0.002)
            self.assertAlmostEqual(midi_notes[1][1], saved[1]["time"] - 1, delta=0.002)
            panel.click()
            expect(page.get_by_label("Czas nuty 1")).to_have_count(0)
            panel.click()
            expect(page.get_by_label("Czas nuty 1")).to_have_value("1.05")
            playhead = page.get_by_label("Pozycja odtwarzania", exact=True)
            for _ in range(3):
                playhead.press("ArrowRight")
            expect(playhead).to_have_value("1.08")
            add_note = page.get_by_role("button", name="Dodaj nutę", exact=True)
            add_note.click()
            expect(page.get_by_label("Czas nuty 3", exact=True)).to_have_value("1.08", timeout=2000)
            for _ in range(4):
                playhead.press("PageUp")
            expect(playhead).to_have_value("2.28")
            add_note.click()
            expect(page.get_by_label("Czas nuty 4", exact=True)).to_have_value("2.28")
            self.assertAlmostEqual(float(page.get_by_label("Długość nuty 4", exact=True).input_value()), 0.02)
            playhead.press("Home")
            expect(playhead).to_have_value("0")
            add_note.click()
            expect(page.get_by_label("Czas nuty 5", exact=True)).to_have_value("1")
            page.set_viewport_size({"width": 390, "height": 844})
            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
            page.get_by_role("button", name="Porównaj wysokość nuty 3", exact=True).click()
            compare = page.get_by_role("group", name="Porównanie nuty 3", exact=True)
            compare.get_by_role("button", name="+ półton", exact=True).click()
            expect(page.get_by_label("MIDI nuty 3", exact=True)).to_have_value("64")
            compare.get_by_role("button", name="Zastosuj wysokość", exact=True).click()
            expect(page.get_by_label("MIDI nuty 3", exact=True)).to_have_value("65")
            expect(page.get_by_label("Struna nuty 3", exact=True)).to_have_value("1")
            expect(page.get_by_label("Próg nuty 3", exact=True)).to_have_value("1")
            expect(page.get_by_label("Czas nuty 3", exact=True)).to_have_value("1.08")
            page.get_by_label("MIDI nuty 3", exact=True).fill("38")
            page.get_by_role("button", name="Porównaj wysokość nuty 3", exact=True).click()
            step_up = compare.get_by_role("button", name="+ półton", exact=True)
            apply_pitch = compare.get_by_role("button", name="Zastosuj wysokość", exact=True)
            expect(step_up).to_be_enabled(timeout=2000)
            step_up.click()
            expect(compare).to_contain_text("38 → 39")
            expect(apply_pitch).to_be_disabled()
            step_up.click()
            apply_pitch.click()
            expect(page.get_by_label("MIDI nuty 3", exact=True)).to_have_value("40")
            expect(page.get_by_label("Struna nuty 3", exact=True)).to_have_value("6")
            expect(page.get_by_label("Próg nuty 3", exact=True)).to_have_value("0")
            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
            browser.close()

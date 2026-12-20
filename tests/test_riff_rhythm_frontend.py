import io
import unittest
import wave
from xml.etree import ElementTree

from playwright.sync_api import expect, sync_playwright


class RiffRhythmTest(unittest.TestCase):
    def test_previews_and_corrects_rhythm_without_changing_original_note_times(self):
        source = io.BytesIO()
        with wave.open(source, "wb") as audio:
            audio.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(44100 * 2 * 4))
        bass = io.BytesIO()
        with wave.open(bass, "wb") as audio:
            audio.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            audio.writeframes(b"\0\x40" + bytes(44100 * 2 * 4 - 2))

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.add_init_script("""(() => {
                window.previews = [];
                const start = AudioBufferSourceNode.prototype.start;
                AudioBufferSourceNode.prototype.start = function (...args) {
                    if (args.length === 3 && this.buffer) {
                        const { sampleRate } = this.buffer;
                        const samples = this.buffer.getChannelData(0);
                        const crossings = [];
                        if (args[1] === 0) {
                            for (let i = Math.floor(sampleRate * 0.05); i < sampleRate * 0.35; i++) {
                                if (samples[i - 1] < 0 && samples[i] >= 0) crossings.push(i);
                            }
                        }
                        const hz = crossings.length > 1
                            ? sampleRate * (crossings.length - 1) / (crossings.at(-1) - crossings[0]) : 0;
                        window.previews.push({ offset: args[1], duration: args[2], firstSample: samples[0], hz });
                    }
                    return start.apply(this, args);
                };
            })();""")
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Synkopa.wav", "status": "ready", "stem_count": 4,
                "mix": {"start": 1, "end": 3.5, "tracks": {}},
            }]))
            page.route("**/stems/*", lambda route: route.fulfill(
                body=(bass if route.request.url.endswith("/bass") else source).getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/fragments", lambda route: route.fulfill(json=[
                {"id": "riff", "name": "Fragment próbny", "start": 1, "end": 3.5},
            ]))
            notes = [
                {"time": time, "duration": duration, "pitch": pitch, "string": None, "fret": None}
                for time, duration, pitch in [(1.26, 0.21, 40), (1.87, 0.24, 43), (2.12, 0.20, 43), (2.78, 0.21, 45)]
            ]
            notes[0].update(string=3, fret=7)
            saves = []

            def riffs(route):
                if route.request.method == "PUT":
                    saves.append(route.request.post_data_json)
                    route.fulfill(status=204)
                else:
                    route.fulfill(json=saves[-1] if saves else {"notes": notes})

            page.route("**/api/projects/test/fragments/riff/riffs/bass", riffs)
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_text("Zapisane fragmenty", exact=True).click()
            page.get_by_role("button", name="Fragment próbny", exact=True).click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            expect(page.get_by_label("Czas nuty 2", exact=True)).to_have_value("1.87")
            follow = page.get_by_role("group", name="Nuty podczas odtwarzania", exact=True)
            table = page.get_by_role("table", name="Tabulatura · struna 1 jest najwyższa")
            expect(follow).to_contain_text("Następna: struna 3 · próg 7", timeout=2500)
            neck = follow.get_by_role("img", name="Gryf basu")
            expect(neck).to_be_visible(timeout=2500)
            expect(neck.locator('[data-next="3:7"]')).to_be_visible()
            page.get_by_role("button", name="Przejdź do nuty 1", exact=True).click()
            expect(follow).to_contain_text("Teraz: struna 3 · próg 7")
            expect(neck.locator('[data-now="3:7"]')).to_be_visible()
            expect(neck.locator("[data-next]")).to_have_count(0)
            expect(table.locator("tbody tr").nth(0)).to_have_attribute("aria-current", "true")
            seek = page.get_by_label("Pozycja odtwarzania", exact=True)
            seek.press("PageUp")
            expect(seek).to_have_value("1.66")
            expect(follow).to_contain_text("Teraz: pauza")
            expect(neck.locator("[data-now]")).to_have_count(0)
            expect(table.locator('tr[aria-current="true"]')).to_have_count(0)
            page.get_by_role("button", name="Przejdź do nuty 4", exact=True).click()
            expect(follow).to_contain_text("Po powrocie do A: struna 3 · próg 7")
            expect(neck.locator('[data-next="3:7"]')).to_be_visible()
            for key in ("PageUp", "ArrowRight", "ArrowRight"):
                seek.press(key)
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_label("Tempo ćwiczeń", exact=True).select_option("0.75")
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            page.wait_for_function(
                """() => Number(document.querySelector('[aria-label="Pozycja odtwarzania"]').value) < 1.2"""
            )
            page.wait_for_function(
                """() => document.querySelector('.riff-table tbody tr')?.getAttribute('aria-current') === 'true'"""
            )
            page.get_by_role("button", name="Pauza", exact=True).click()
            seek.press("End")
            seek.press("PageDown")
            for _ in range(10):
                seek.press("ArrowLeft")
            expect(seek).to_have_value("3.5")
            with self.subTest("zapowiedź po przewinięciu na B"):
                expect(follow).to_contain_text("Po powrocie do A: struna 3 · próg 7", timeout=2000)
            page.get_by_label("MIDI nuty 3", exact=True).fill("44")
            page.get_by_label("Czas nuty 3", exact=True).fill("1.87")
            page.get_by_role("button", name="Przejdź do nuty 1", exact=True).click()
            expect(follow).to_contain_text("Następna: MIDI 43")
            page.get_by_role("button", name="Przejdź do nuty 2", exact=True).click()
            with self.subTest("dwie nuty o tym samym czasie wejścia"):
                expect(follow).to_contain_text("Teraz: MIDI 43", timeout=2000)
            page.get_by_label("Czas nuty 3", exact=True).fill("2.12")
            page.get_by_label("MIDI nuty 3", exact=True).fill("43")
            panel = page.get_by_text("Siatka rytmiczna", exact=True)
            expect(panel).to_be_visible(timeout=2000)
            panel.click()
            page.get_by_label("BPM siatki", exact=True).fill("120")
            page.get_by_label("Metrum siatki", exact=True).select_option("3")
            page.get_by_label("Początek pierwszego taktu", exact=True).fill("1.25")
            page.get_by_label("Podział siatki", exact=True).select_option("4")
            preview = page.get_by_role("table", name="Podgląd rytmu")
            expect(preview.locator("tbody tr").nth(1)).to_contain_text("Takt 1 · 2 + 1/4")
            expect(preview.locator("tbody tr").nth(2)).to_contain_text("Takt 1 · 2 + 3/4")
            expect(preview.locator("tbody tr").nth(3)).to_contain_text("Takt 2 · 1")
            page.get_by_role("button", name="Przesuń nutę 2 później", exact=True).click()
            expect(preview.locator("tbody tr").nth(1)).to_contain_text("Takt 1 · 2 + 2/4")
            length = page.get_by_label("Długość na siatce nuty 2", exact=True)
            expect(length).to_have_value("2")
            length.fill("1")
            expect(length).to_have_value("1")
            page.get_by_role("button", name="Porównaj wysokość nuty 2", exact=True).click(timeout=3000)
            compare = page.get_by_role("group", name="Porównanie nuty 2", exact=True)
            compare.get_by_role("button", name="Odsłuchaj nagranie", exact=True).click()
            compare.get_by_role("button", name="Odsłuchaj wysokość", exact=True).click()
            compare.get_by_role("button", name="− półton", exact=True).click()
            previews = page.evaluate("window.previews")
            self.assertEqual(previews[0]["offset"], 1.87)
            self.assertAlmostEqual(previews[0]["duration"], 0.24)
            self.assertAlmostEqual(previews[0]["firstSample"], 0.5, delta=0.001)
            self.assertAlmostEqual(previews[1]["hz"], 98.0, delta=0.1)
            self.assertAlmostEqual(previews[2]["hz"], 92.5, delta=0.1)
            expect(page.get_by_label("MIDI nuty 2", exact=True)).to_have_value("43")
            self.assertEqual(len(saves), 0)
            compare.get_by_role("button", name="Zastosuj wysokość", exact=True).click()
            expect(page.get_by_label("MIDI nuty 2", exact=True)).to_have_value("42")
            expect(page.get_by_label("Struna nuty 2", exact=True)).to_have_value("2")
            expect(page.get_by_label("Próg nuty 2", exact=True)).to_have_value("4")
            expect(length).to_have_value("1")
            page.get_by_role("button", name="Przejdź do nuty 2 na siatce", exact=True).click()
            expect(page.get_by_label("Pozycja odtwarzania")).to_have_value("2")
            page.get_by_role("button", name="Przejdź do oryginału nuty 2", exact=True).click()
            expect(page.get_by_label("Pozycja odtwarzania")).to_have_value("1.87")
            expect(follow).to_contain_text("Teraz: struna 2 · próg 4")
            expect(neck.locator('[data-now="2:4"]')).to_be_visible()
            expect(table.locator("tbody tr").nth(1)).to_have_attribute("aria-current", "true")
            page.get_by_role("button", name="Przesuń nutę 1 wcześniej", exact=True).click()
            page.get_by_label("Długość na siatce nuty 3", exact=True).fill("6")
            export = page.get_by_role("button", name="Pobierz MusicXML", exact=True)
            expect(export).to_be_disabled(timeout=2000)
            page.get_by_role("button", name="Przesuń nutę 4 później", exact=True).click()
            with page.expect_download() as downloaded:
                export.click()
            self.assertTrue(downloaded.value.suggested_filename.endswith(".musicxml"))
            score = ElementTree.parse(downloaded.value.path()).getroot()
            measures = score.findall("./part/measure")
            pickup, first, second = measures
            self.assertEqual(pickup.get("implicit"), "yes")
            self.assertEqual(first.get("number"), "1")
            self.assertEqual(second.get("number"), "2")
            self.assertEqual(pickup.findtext("./attributes/staff-details/staff-lines"), "4")
            self.assertEqual(pickup.findtext("./attributes/time/beats"), "3")
            self.assertEqual(pickup.findtext("./direction/sound[@tempo='120']"), "")
            opening_rest = pickup.find("./note[staff='1']")
            self.assertIsNotNone(opening_rest.find("rest"))
            self.assertEqual(opening_rest.findtext("duration"), "1")
            self.assertEqual(pickup.findtext("./note[staff='2']/notations/technical/string"), "3")
            self.assertEqual(pickup.findtext("./note[staff='2']/notations/technical/fret"), "7")
            self.assertEqual(pickup.find("./note[staff='1']/tie").get("type"), "start")
            self.assertEqual(first.find("./note[staff='1']/tie").get("type"), "stop")
            self.assertEqual(second.find("./note[staff='1']/tie").get("type"), "stop")
            self.assertEqual([sum(int(note.findtext("duration")) for note in m.findall("./note[staff='1']"))
                              for m in measures], [2, 12, 6])
            page.get_by_role("button", name="Zapisz tabulaturę", exact=True).click()
            expect(page.get_by_text("Zapisano tabulaturę.", exact=True)).to_be_visible()
            expected_notes = [note.copy() for note in notes]
            expected_notes[1].update(pitch=42, string=2, fret=4)
            self.assertEqual(saves[0]["notes"], expected_notes)
            self.assertEqual(saves[0].get("rhythm"), {
                "bpm": 120, "beats": 3, "division": 4, "firstBar": 1.25,
                "corrections": [{"start": -1, "length": 2}, {"start": 6, "length": 1},
                                {"start": 7, "length": 6}, {"start": 13, "length": 2}],
            })
            page.reload()
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_text("Zapisane fragmenty", exact=True).click()
            page.get_by_role("button", name="Fragment próbny", exact=True).click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_text("Siatka rytmiczna", exact=True).click()
            expect(length).to_have_value("1")
            expect(page.get_by_label("Początek pierwszego taktu", exact=True)).to_have_value("1.25")
            with page.expect_download() as reopened:
                page.get_by_role("button", name="Pobierz MusicXML", exact=True).click()
            self.assertEqual(downloaded.value.path().read_bytes(), reopened.value.path().read_bytes())
            page.get_by_label("Podział siatki", exact=True).select_option("2")
            page.get_by_label("Początek pierwszego taktu", exact=True).fill("1.5")
            expect(preview.locator("tbody tr").first).to_contain_text("Przedtakt · 3 + 1/2")
            page.set_viewport_size({"width": 390, "height": 844})
            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
            analyze = page.get_by_role("button", name="Rozpoznaj nuty", exact=True)
            page.once("dialog", lambda dialog: dialog.dismiss())
            analyze.click()
            expect(page.get_by_label("Czas nuty 2", exact=True)).to_have_value("1.87")
            page.once("dialog", lambda dialog: dialog.accept())
            analyze.click()
            expect(page.get_by_text("Nie wykryto nut.", exact=False)).to_be_visible(timeout=60000)
            self.assertEqual(len(saves), 1)
            self.assertEqual(saves[0]["rhythm"]["corrections"][1], {"start": 6, "length": 1})
            browser.close()

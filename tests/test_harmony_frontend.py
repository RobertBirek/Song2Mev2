import io
import math
import struct
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class HarmonyTest(unittest.TestCase):
    def test_extended_suggestion_only_replaces_the_editor_after_clicking(self):
        pcm = io.BytesIO()
        with wave.open(pcm, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 2))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "stem_count": 2, "mix": None,
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(
                body=pcm.getvalue(), content_type="audio/wav"))
            harmony = {"key": "Am", "uncertain": False, "changes": [{"time": 0, "chord": "Am"}]}
            writes = []

            def saved_harmony(route):
                if route.request.method == "PUT":
                    writes.append(route.request.post_data_json)
                    route.fulfill(status=204)
                else:
                    route.fulfill(json=harmony)

            page.route("**/api/projects/test/harmony", saved_harmony)
            submitted = []

            def analysis(route):
                if route.request.method == "POST":
                    submitted.append(True)
                    route.fulfill(status=202, json={"id": "test"})
                else:
                    route.fulfill(json={"available": True, "error": None,
                                        "status": "ready" if submitted else "none",
                                        "result": [{"time": 0, "chord": "Am7"}] if submitted else None})

            page.route("**/api/projects/test/harmony/analysis", analysis)
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_role("button", name="Tonacja i akordy", exact=True).click()
            page.get_by_role("button", name="Rozpoznaj rozszerzone akordy", exact=True).click()
            apply = page.get_by_role("button", name="Wczytaj propozycję akordów", exact=True)
            expect(apply).to_be_visible(timeout=12000)
            expect(page.get_by_label("Akord 1", exact=True)).to_have_value("Am")
            page.once("dialog", lambda dialog: dialog.accept())
            apply.click()
            expect(page.get_by_label("Akord 1", exact=True)).to_have_value("Am7")
            self.assertEqual(writes, [])
            page.get_by_role("button", name="Zapisz akordy", exact=True).click()
            expect(page.get_by_text("Zapisano tonację i akordy.", exact=True)).to_be_visible()
            self.assertEqual(writes[0]["changes"][0]["chord"], "Am7")
            browser.close()

    def test_transposes_sound_and_chord_symbols_without_rewriting_the_project(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(b"".join(struct.pack("<h", round(5000 * math.sin(math.tau * 440 * i / 44100)))
                                        for i in range(44100 * 4)))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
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
            """)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "stem_count": 2,
                "mix": {"start": 0.1, "end": 1.5, "tracks": {}},
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(
                body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/harmony", lambda route: route.fulfill(json={
                "key": "Am", "uncertain": False, "changes": [{"time": 0, "chord": "Am"}],
            }))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_role("button", name="Tonacja i akordy", exact=True).click()
            expect(page.get_by_role("table", name="Chwyt Am")).to_be_visible(timeout=5000)
            page.get_by_role("tab", name="Próba", exact=True).click()
            transpose = page.get_by_label("Transpozycja odsłuchu", exact=True)
            expect(transpose).to_be_visible(timeout=1500)
            transpose.select_option("2")
            page.get_by_role("tab", name="Nuty", exact=True).click()
            expect(page.get_by_role("table", name="Chwyt Bm")).to_be_visible()
            expect(page.get_by_label("Akord 1", exact=True)).to_have_value("Am")
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            page.wait_for_function("window.peakFrequency?.() > 480 && window.peakFrequency?.() < 505")
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_text("Drabinka tempa", exact=True).click()
            page.get_by_role("button", name="Rozpocznij ćwiczenie", exact=True).click()
            progress = page.get_by_role("status", name="Postęp ćwiczenia")
            expect(progress).to_contain_text("60%")
            page.wait_for_function("window.peakFrequency?.() > 480 && window.peakFrequency?.() < 505")
            transpose.select_option("0")
            page.get_by_role("tab", name="Nuty", exact=True).click()
            expect(page.get_by_role("table", name="Chwyt Am")).to_be_visible()
            page.wait_for_function("window.peakFrequency?.() > 425 && window.peakFrequency?.() < 455")
            page.get_by_role("tab", name="Próba", exact=True).click()
            # Three loops take seven audio-clock seconds; headless audio can lag wall time.
            expect(progress).to_contain_text("65%", timeout=30000)
            page.wait_for_function("window.peakFrequency?.() > 425 && window.peakFrequency?.() < 455")
            browser.close()

    def test_detects_chord_changes_and_saves_corrected_timing(self):
        pcm = bytearray()
        for chord in ((48, 52, 55), (53, 57, 60), (55, 59, 62), (48, 52, 55)):
            frequencies = [440 * 2 ** ((note - 69) / 12) for note in chord]
            for frame in range(88200):
                sample = round(1900 * sum(math.sin(2 * math.pi * hz * frame / 44100) for hz in frequencies))
                pcm.extend(struct.pack("<hh", sample, sample))
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(pcm)

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Progresja.wav", "status": "ready", "stem_count": 2, "mix": None},
            ]))
            page.route("**/api/setlists", lambda route: route.fulfill(json=[]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            saves = []

            def harmony(route):
                if route.request.method == "PUT":
                    saves.append(route.request.post_data_json)
                    route.fulfill(status=204)
                else:
                    route.fulfill(body="null", content_type="application/json")

            page.route("**/api/projects/test/harmony", harmony)
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("button", name="Odtwórz", exact=True).wait_for()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            panel_button = page.get_by_role("button", name="Tonacja i akordy", exact=True)
            self.assertTrue(panel_button.is_visible(), "W zakładce Nuty brakuje analizy harmonii")
            panel_button.click()
            page.get_by_role("button", name="Rozpoznaj tonację i akordy", exact=True).click()
            page.get_by_text("Sprawdź propozycję przed zapisaniem.", exact=True).wait_for()
            self.assertEqual(page.get_by_label("Tonacja", exact=True).input_value(), "C")
            chords = page.get_by_role("combobox", name="Akord", exact=False).all()
            self.assertEqual([chord.input_value() for chord in chords], ["C", "F", "G", "C"])
            page.get_by_label("Czas akordu 2").fill("2.1")
            page.get_by_role("button", name="Przejdź do akordu 2", exact=True).click()
            page.get_by_role("table", name="Chwyt F").wait_for()
            page.get_by_role("button", name="Zapisz akordy", exact=True).click()
            page.get_by_text("Zapisano tonację i akordy.", exact=True).wait_for()
            self.assertEqual(saves[0]["changes"][1], {"time": 2.1, "chord": "F"})

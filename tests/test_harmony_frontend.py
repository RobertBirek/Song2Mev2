import io
import math
import struct
import unittest
import wave

from playwright.sync_api import sync_playwright


class HarmonyTest(unittest.TestCase):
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
            panel_button = page.get_by_role("button", name="Tonacja i akordy", exact=True)
            self.assertTrue(panel_button.is_visible(), "W mikserze brakuje analizy harmonii")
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

import io
import math
import struct
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class RiffsFrontendTest(unittest.TestCase):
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
                    route.fulfill(json={"notes": saved} if saved else None)

            page.route("**/api/projects/test/fragments/part/riffs/guitar", riffs)
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_text("Zapisane fragmenty", exact=True).click()
            page.get_by_role("button", name="Riff próbny", exact=True).click()
            expect(page.get_by_role("button", name="Nuty i tabulatura", exact=True)).to_be_visible(timeout=5000)
            page.get_by_role("button", name="Nuty i tabulatura", exact=True).click()
            page.get_by_role("button", name="Rozpoznaj nuty", exact=True).click()
            expect(page.get_by_label("MIDI nuty 1")).to_have_value("64", timeout=60000)
            expect(page.get_by_label("MIDI nuty 2")).to_have_value("67")
            page.get_by_label("Czas nuty 1").fill("1.05")
            page.get_by_role("button", name="Przejdź do nuty 1", exact=True).click()
            expect(page.get_by_label("Pozycja odtwarzania")).to_have_value("1.05")
            page.get_by_role("button", name="Zapisz tabulaturę", exact=True).click()
            expect(page.get_by_text("Zapisano tabulaturę.", exact=True)).to_be_visible()
            self.assertEqual(saved[0]["time"], 1.05)
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="Pobierz MIDI", exact=True).click()
            self.assertEqual(downloaded.value.path().read_bytes()[:4], b"MThd")
            page.get_by_role("button", name="Nuty i tabulatura", exact=True).click()
            page.get_by_role("button", name="Nuty i tabulatura", exact=True).click()
            expect(page.get_by_label("Czas nuty 1")).to_have_value("1.05")
            browser.close()

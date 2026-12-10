import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class PracticeTest(unittest.TestCase):
    def test_tempo_steps_after_three_full_loops_without_counting_a_seek(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 2 * 4))

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(8000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "stem_count": 4,
                "mix": {"start": 1, "end": 1.5, "tracks": {}},
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(
                body=audio.getvalue(), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_text("Drabinka tempa", exact=True).click()
            expect(page.get_by_role("button", name="Rozpocznij ćwiczenie")).to_be_visible(timeout=2000)
            page.get_by_role("button", name="Rozpocznij ćwiczenie").click()
            progress = page.get_by_role("status", name="Postęp ćwiczenia")
            expect(progress).to_contain_text("60%")
            expect(progress).to_contain_text("Powtórki: 1")
            page.get_by_role("button", name="Pauza", exact=True).click()
            page.get_by_label("Pozycja odtwarzania").fill("1.45")
            expect(progress).to_contain_text("Powtórki: 1")
            page.get_by_role("button", name="Odtwórz", exact=True).click()
            expect(progress).to_contain_text("Powtórki: 2")
            expect(progress).to_contain_text("60%")
            expect(progress).to_contain_text("65%")
            expect(progress).to_contain_text("Powtórki: 3")
            page.get_by_label("Odlicz cztery uderzenia").check()
            page.get_by_role("button", name="Rozpocznij ćwiczenie").click()
            expect(progress).to_contain_text("Odliczanie")
            expect(page.get_by_label("Pozycja odtwarzania")).to_have_value("1")
            expect(progress).not_to_contain_text("Odliczanie")
            expect(progress).to_contain_text("Powtórki: 1")
            page.get_by_role("button", name="B 0:01", exact=True).click()
            expect(progress).to_have_count(0)
            browser.close()

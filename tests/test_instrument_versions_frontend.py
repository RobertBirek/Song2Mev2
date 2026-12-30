import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class InstrumentVersionsFrontend(unittest.TestCase):
    def test_compare_and_reload_chosen_version(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", ""))
            target.writeframes(bytes(44100 * 4))
        versions = dict(selected='sssss', engines=['ddddd', 'sssbb'], ready=['ddddd'], status='ready')
        library = [dict(id="test", name="Test.wav", status="ready", stem_count=4,
                        refinement=dict(status="ready", versions=versions))]
        loaded, requests, errors = [], [], []

        def change(route):
            choice = route.request.post_data_json
            requests.append(choice)
            if choice["apply"]:
                versions["selected"] = choice["code"]
            route.fulfill(json=choice)

        def data(route):
            loaded.append(route.request.url)
            route.fulfill(body=audio.getvalue(), content_type="audio/wav")

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 830})
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=library))
            page.route("**/stems/*", data)
            page.route("**/versions/*/*", data)
            page.route("**/test/versions", change)
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            panel = page.locator(".instrument-versions")
            panel.locator("summary").click()
            panel.get_by_role("button", name="Odsłuchaj", exact=True).click()
            expect(panel.get_by_text("Zatrzymaj odsłuch")).to_be_visible(timeout=10000)
            self.assertEqual(len([s for s in loaded if "/versions/" in s]), 2)
            toggle = panel.get_by_text("B · Demucs 6s")
            toggle.click()
            expect(toggle).to_have_attribute("aria-pressed", "true")
            panel.get_by_text("Zatrzymaj odsłuch").click()
            panel.get_by_role("combobox", name="Pianino", exact=True).select_option("d")
            panel.get_by_text("Zastosuj wybór").click()
            panel.get_by_text("Wczytaj wybrane ścieżki").click()
            expect(panel.get_by_text("Własny wybór")).to_be_visible()
            self.assertEqual(requests, [dict(previous="sssss", code="ssssd", apply=True)])
            self.assertEqual(len([s for s in loaded if s.endswith("?version=ssssd")]), 6)
            self.assertLessEqual(panel.evaluate("el => el.getBoundingClientRect().right"), 390)
            panel.get_by_text("Przywróć standard").click()
            expect(panel.get_by_text("Wczytaj wybrane ścieżki")).to_be_visible()
            self.assertEqual(requests[-1]['code'], "sssss")
            self.assertFalse(errors)
            browser.close()

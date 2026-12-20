import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class LearningTest(unittest.TestCase):
    def test_fullscreen_loop_and_pedal(self):
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(bytes(8000 * 2 * 5))
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 360, "height": 800})
            page.add_init_script("""
              window.clicks = [];
              const start = OscillatorNode.prototype.start;
              OscillatorNode.prototype.start = function(at) { clicks.push(at); return start.call(this, at) };
            """)
            for lyrics in [True, False]:
                page.route("**/api/projects", lambda r: r.fulfill(json=[{
                    "id": "test", "name": "Bas.wav", "status": "ready", "stem_count": 4,
                    "lyrics": {"words": [{"text": "Refren", "start": 2, "end": 3, "line": 0}]} if lyrics else None,
                }]))
                page.route("**/stems/*", lambda r: r.fulfill(body=data.getvalue(), content_type="audio/wav"))
                page.route("**/harmony", lambda r: r.fulfill(json={"changes": [
                    {"time": 1, "chord": "C"}, {"time": 2, "chord": "Dm"}]} if lyrics else None))
                page.route("**/fragments", lambda r: r.fulfill(json=[
                    {"id": "riff", "name": "Zwrotka", "start": 1, "end": 3},
                ]))
                page.route("**/riffs/bass", lambda r: r.fulfill(json={"notes": [
                    {"time": 1, "duration": 0.4, "pitch": 28, "string": 4, "fret": 0},
                    {"time": 2, "duration": 0.4, "pitch": 35, "string": 3, "fret": 2},
                ]}))
                page.goto("http://127.0.0.1:5173/")
                page.get_by_role("button", name="Otwórz", exact=True).click()
                page.get_by_role("tab", name="Próba", exact=True).click()
                page.get_by_text("Zapisane fragmenty", exact=True).click()
                page.get_by_role("button", name="Zwrotka", exact=True).click()
                page.get_by_role("tab", name="Nuty", exact=True).click()
                page.get_by_role("button", name="Tryb nauki", exact=True).click(timeout=4000)
                view = page.get_by_role("dialog", name="Tryb nauki")
                expect(view.get_by_role("img", name="Gryf basu")).to_be_visible()
                if page.evaluate("document.fullscreenEnabled"):
                    fullscreen = view.get_by_role("button", name="Pełny ekran")
                    fullscreen.click()
                    page.wait_for_function("!!document.fullscreenElement", timeout=2500)
                    fullscreen.click()
                    page.wait_for_function("!document.fullscreenElement", timeout=2500)
                page.keyboard.press("PageDown")
                expect(view.locator('[data-now="3:2"]')).to_be_visible()
                if lyrics:
                    expect(view.get_by_text("Dm", exact=True)).to_be_visible()
                    expect(view).to_contain_text("Refren")
                view.dispatch_event("keydown", {"key": "PageDown", "repeat": True})
                expect(view.locator('[data-now="3:2"]')).to_be_visible()
                page.keyboard.press("PageDown")
                expect(view.locator('[data-now="4:0"]')).to_be_visible()
                view.get_by_label("Odlicz 4 uderzenia").check()
                view.get_by_role("button", name="Start od A").click()
                self.assertEqual(len(page.evaluate("clicks")), 4)
                view.get_by_label("Pozycja w ćwiczeniu").focus()
                page.keyboard.press("Space")
                expect(view.get_by_role("button", name="Odtwórz", exact=True)).to_be_visible()
                self.assertTrue(view.evaluate("el => el.scrollWidth <= el.clientWidth"))
                page.keyboard.press("Escape")
                expect(view).to_have_count(0)
            browser.close()

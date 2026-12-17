import unittest

from playwright.sync_api import expect, sync_playwright
from test_sections_frontend import audio


class SongPracticeTest(unittest.TestCase):
    def test_song_sequence(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.add_init_script("""
              window.activeTracks = new Set();
              const start = AudioBufferSourceNode.prototype.start;
              AudioBufferSourceNode.prototype.start = function(...args) {
                if (this.loop) {
                  activeTracks.add(this);
                  this.addEventListener("ended", () => activeTracks.delete(this));
                }
                return start.apply(this,args);
              };
            """)
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=[{
                "id": "test", "name": "Sesja.wav", "status": "ready", "stem_count": 4,
                "mix": {"start": 2, "end": 5, "tracks": {}},
            }]))
            page.route("**/stems/*", lambda r: r.fulfill(body=audio([2000, 8500, 2000]), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).click()
            page.get_by_text("Części utworu", exact=True).click()
            page.get_by_role("button", name="Rozpoznaj części").click()
            start = page.get_by_role("button", name="Ćwicz cały utwór")
            start.click(timeout=3500)
            view = page.get_by_role("dialog", name="Tryb nauki")
            slider = view.get_by_label("Pozycja w ćwiczeniu")
            expect(view.get_by_role("button", name="Pauza")).to_be_visible()
            expect(view.get_by_role("img", name="Gryf basu")).to_have_count(0)
            starts = []
            for index in range(4):
                expect(view).to_contain_text(f"Etap {index + 1} z 4")
                starts.append(float(slider.get_attribute("min")))
                if index == 1:
                    view.get_by_role("button", name="Powtórz część").click()
                    expect(view).to_contain_text("Etap 2 z 4")
                if index < 3:
                    view.get_by_role("button", name="Pomiń część").click()
            self.assertEqual(starts, [0, 8, 16, 0])
            expect(view).to_contain_text("Cały utwór")
            page.keyboard.press("Space")
            expect(view.get_by_role("button", name="Odtwórz", exact=True)).to_be_visible(timeout=2000)
            page.keyboard.press("Space")
            slider.fill("23.5")
            expect(view).to_have_count(0, timeout=8000)
            page.wait_for_function("activeTracks.size === 0", timeout=4000)
            expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_visible()
            self.assertEqual(page.locator(".loop strong").all_text_contents(), ["0:02", "0:05"])
            start.click()
            page.wait_for_function("activeTracks.size === 4", timeout=4000)
            page.keyboard.press("Escape")
            expect(view).to_have_count(0)
            page.wait_for_function("activeTracks.size === 0", timeout=4000)
            self.assertEqual(page.locator(".loop strong").all_text_contents(), ["0:02", "0:05"])
            browser.close()

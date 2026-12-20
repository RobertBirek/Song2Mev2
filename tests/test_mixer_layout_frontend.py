import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class MixerLayoutTest(unittest.TestCase):
    def test_polish_interface_fonts_load_without_external_requests(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(service_workers="block")
            origin = "http://127.0.0.1:5173/"
            external = []

            def local_only(route):
                if route.request.url.startswith(origin):
                    return route.continue_()
                external.append(route.request.url)
                route.abort()

            page.route("**/*", local_only)
            page.route("**/api/**", lambda route: route.fulfill(json=[]))
            page.goto(origin, wait_until="domcontentloaded")
            expect(page.get_by_role("button", name="Projekty", exact=True)).to_be_visible()
            loaded = page.evaluate("""async () => {
              const faces = await Promise.all(['400 16px "DM Sans"', '700 24px "Space Grotesk"']
                .flatMap(font => ['Zaó', 'żłćęśąźń'].map(text => document.fonts.load(font, text))));
              return faces.map(fonts => fonts.length > 0 && fonts.every(f => f.status === 'loaded'));
            }""")
            self.assertEqual(external, [])
            self.assertEqual(loaded, [True, True, True, True])
            browser.close()

    def test_long_next_title_and_keyboard_and_touch_controls_fit(self):
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(bytes(8000 * 2 * 6))
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(has_touch=True)
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/setlists", lambda r: r.fulfill(json=[{
                "id": "set", "revision": 1, "name": "Koncert", "project_ids": ["one", "two"]}]))
            title = "Zmierzch_" + "ZbytDługaNazwa" * 4 + ".wav"
            page.route("**/api/projects", lambda r: r.fulfill(json=[
                {"id": key, "name": name, "status": "ready", "stem_count": 6, "mix": None}
                for key, name in [("one", "Świt.wav"), ("two", title)]]))
            page.route("**/stems/*", lambda r: r.fulfill(body=data.getvalue(), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Otwórz", exact=True).first.tap()
            expect(page.get_by_text("Kolejny utwór: " + title)).to_be_visible()
            mixer = page.locator(".mixer-card")
            mute = mixer.get_by_role("button", name="Wycisz: Bas")
            solo = mixer.get_by_role("button", name="Solo: Bas")
            pan = mixer.get_by_role("slider", name="Panorama: Bas")
            center = mixer.get_by_role("button", name="Wyśrodkuj panoramę: Bas")
            mixer.get_by_role("button", name="Korektor ścieżek").tap()
            for width, height in [(320, 640), (390, 844), (1440, 900)]:
                with self.subTest(width=width):
                    page.set_viewport_size({"width": width, "height": height})
                    self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                    small = mixer.locator("button:visible, input[type=range]:visible, select:visible").evaluate_all("""
                      els => els.filter(el => {
                        const {width, height} = el.getBoundingClientRect();
                        return Math.min(width, height) < 44;
                      }).map(el => el.getAttribute("aria-label") || el.outerHTML)
                    """)
                    self.assertEqual(small, [])
                    mute.tap()
                    expect(mute).to_have_attribute("aria-pressed", "true")
                    mute.focus()
                    page.keyboard.press("Space")
                    expect(mute).to_have_attribute("aria-pressed", "false")
                    page.keyboard.press("Tab")
                    expect(solo).to_be_focused()
                    page.keyboard.press("Tab")
                    expect(mixer.locator("#gain-bass")).to_be_focused()
                    page.keyboard.press("Tab")
                    expect(pan).to_be_focused()
                    page.keyboard.press("End")
                    expect(pan).to_have_value("1")
                    page.keyboard.press("Tab")
                    expect(center).to_be_focused()
                    self.assertTrue(center.evaluate("""el => {
                      const r = el.getBoundingClientRect();
                      return document.elementFromPoint(r.x+r.width/2, r.y+r.height/2) === el;
                    }"""))
                    center.tap()
                    expect(pan).to_have_value("0")
            browser.close()

import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class StageTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        p = self.page = browser.new_page()
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(bytes(8000 * 2 * 4))
        p.route("**/api/**", lambda r: r.fulfill(json=[]))
        p.route("**/api/setlists", lambda r: r.fulfill(json=[{
            "id": "set", "revision": 1, "name": "Koncert", "project_ids": ["one", "gone", "two"]}]))
        p.route("**/api/projects", lambda r: r.fulfill(json=[
            {"id": key, "name": name + ".wav", "status": "ready", "stem_count": 2, "mix": None,
             "lyrics": {"words": [{"text": name, "start": 0, "end": 1, "line": 0},
                                  {"text": "koniec", "start": 3.6, "end": 4, "line": 1}]}}
            for key, name in [("one", "Świt"), ("two", "Zmierzch")]]))
        p.route("**/stems/*", lambda r: r.fulfill(body=audio.getvalue(), content_type="audio/wav"))
        p.route("**/harmony", lambda r: r.fulfill(json={"key": "D", "uncertain": False, "changes": [
            {"time": 0, "chord": "D"}, {"time": 2, "chord": "G"}]}))
        self.stage = p.get_by_role("dialog", name="Tryb sceniczny")
        self.open()

    def open(self):
        p = self.page
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        p.get_by_role("button", name="Śpiewnik", exact=True).wait_for()
        button = p.get_by_role("button", name="Tryb sceniczny", exact=True)
        self.assertTrue(button.is_visible())
        button.click()
        expect(self.stage.locator(".singing .sheet-word")).to_have_text("Świt")

    def test_simplified_view_fits_and_follows_the_setlist_in_play_and_pause(self):
        p, stage = self.page, self.stage
        mode = stage.get_by_role("button", name="Widok uproszczony")
        expect(mode).to_be_visible()
        stage.get_by_label("Odliczanie").uncheck()
        stage.get_by_label("Przewijanie").uncheck()
        mode.click()
        expect(mode).to_have_attribute("aria-pressed", "true")
        expect(stage.get_by_label("Tempo", exact=True)).to_be_hidden()
        for width, height in [(320, 640), (390, 844), (1440, 900)]:
            p.set_viewport_size({"width": width, "height": height})
            expect(stage.get_by_text("Zmierzch.wav", exact=True)).to_be_in_viewport(ratio=1)
            self.assertTrue(stage.evaluate("el => el.scrollWidth <= el.clientWidth"))
            for name in ("Graj", "Od początku", "Poprzedni", "Następny"):
                button = stage.get_by_role("button", name=name, exact=True)
                expect(button).to_be_in_viewport(ratio=1)
                bounds = button.bounding_box()
                self.assertGreaterEqual(min(bounds["width"], bounds["height"]), 60)

            p.keyboard.press("Space")
            expect(stage.get_by_role("button", name="Pauza")).to_be_visible()
            p.keyboard.press("ArrowDown")
            expect(stage.locator(".sheet-word").first).to_have_text("Zmierzch")
            expect(mode).to_have_attribute("aria-pressed", "true")
            expect(stage.get_by_text("Ostatni utwór", exact=True)).to_be_in_viewport()
            expect(stage.get_by_role("button", name="Następny")).to_be_disabled()
            p.wait_for_function("document.querySelector('.stage progress').value > 0.1", timeout=6000)
            p.keyboard.press("Space")
            expect(stage.get_by_role("button", name="Graj", exact=True)).to_be_enabled()
            p.keyboard.press("ArrowUp")
            expect(stage.locator(".sheet-word").first).to_have_text("Świt")
            expect(stage.get_by_role("button", name="Graj", exact=True)).to_be_enabled()
            self.assertEqual(stage.locator("progress").evaluate("el => el.value"), 0)
        mode.click()
        expect(stage.get_by_label("Odliczanie")).not_to_be_checked()
        expect(stage.get_by_label("Przewijanie")).not_to_be_checked()
        p.keyboard.press("Escape")
        expect(stage).to_have_count(0)
        expect(p.get_by_role("button", name="Odtwórz", exact=True)).to_be_visible()

    def test_pedal_respects_controls_and_ignores_held_or_modified_keys(self):
        p, stage = self.page, self.stage
        mode = stage.get_by_role("button", name="Widok uproszczony")
        mode.focus()
        p.keyboard.press("Space")
        expect(mode).to_have_attribute("aria-pressed", "true")
        p.keyboard.press("Enter")
        expect(mode).to_have_attribute("aria-pressed", "false")
        count = stage.get_by_label("Odliczanie")
        count.focus()
        p.keyboard.press("Space")
        expect(count).not_to_be_checked()
        expect(stage.get_by_role("button", name="Graj", exact=True)).to_be_enabled()
        capo = stage.get_by_label("Kapodaster", exact=True)
        capo.focus()
        p.keyboard.press("ArrowDown")
        expect(capo).to_have_value("1")
        p.keyboard.press("PageDown")
        expect(capo).not_to_have_value("1")
        stage.locator(".sheet-lines").focus()
        p.keyboard.press("Shift+ArrowRight")
        stage.dispatch_event("keydown", {"key": "PageDown", "repeat": True})
        stage.dispatch_event("keydown", {"key": " ", "repeat": True})
        expect(stage.get_by_role("button", name="Graj", exact=True)).to_be_enabled()
        expect(stage.locator(".sheet-word").first).to_have_text("Świt")
        stage.dispatch_event("keydown", {"key": "MediaTrackNext"})
        expect(stage.locator(".sheet-word").first).to_have_text("Zmierzch")
        stage.dispatch_event("keydown", {"key": "MediaTrackPrevious"})
        expect(stage.locator(".sheet-word").first).to_have_text("Świt")

    def test_pedal_count_in_and_preferences(self):
        p, stage = self.page, self.stage
        stage.get_by_label("Kapodaster", exact=True).select_option("2")
        expect(stage.locator(".sheet-chord.next")).to_have_text("F")
        stage.get_by_label("Tonacja", exact=True).select_option("2")
        expect(stage.locator(".sheet-chord.next")).to_have_text("G", timeout=15000)
        stage.get_by_label("Tempo", exact=True).select_option("0.75")
        expect(stage.get_by_label("Tempo", exact=True)).to_have_value("0.75", timeout=15000)
        p.evaluate("document.activeElement.blur()")
        p.keyboard.press("Space")
        expect(stage.get_by_label("Pozostałe uderzenia")).to_be_visible(timeout=1500)
        expect(stage.get_by_label("Odliczanie")).to_be_disabled()
        p.keyboard.press("Space")
        p.set_viewport_size({"width": 320, "height": 640})
        word = stage.locator(".sheet-word").first
        size = word.evaluate("el=>parseFloat(getComputedStyle(el).fontSize)")
        stage.get_by_role("button", name="Powiększ tekst").click()
        self.assertGreater(word.evaluate("el=>parseFloat(getComputedStyle(el).fontSize)"), size)
        self.assertTrue(stage.evaluate("el=>el.scrollWidth<=el.clientWidth"))
        stage.get_by_label("Odliczanie").check()
        p.keyboard.press("Space")
        expect(stage.get_by_label("Pozostałe uderzenia")).to_be_visible()
        p.keyboard.press("Space")
        expect(stage.get_by_label("Pozostałe uderzenia")).to_have_count(0)
        p.keyboard.press("Escape")
        expect(stage).to_have_count(0)
        self.open()
        for label, value in [("Tempo", "0.75"), ("Tonacja", "2"), ("Kapodaster", "2")]:
            expect(stage.get_by_label(label, exact=True)).to_have_value(value, timeout=15000)

    def test_auto_advance_and_stop_at_end(self):
        stage = self.stage
        stage.get_by_label("Odliczanie").uncheck()
        stage.get_by_label("Automatycznie dalej").check()
        stage.get_by_label("Kapodaster", exact=True).select_option("2")
        stage.get_by_text("koniec", exact=True).click()
        stage.get_by_role("button", name="Graj", exact=True).click()
        expect(stage.locator(".sheet-word").first).to_have_text("Zmierzch", timeout=12000)
        expect(stage.get_by_label("Kapodaster", exact=True)).to_have_value("0")
        expect(stage.get_by_role("button", name="Pauza")).to_be_visible()
        expect(stage.get_by_role("button", name="Graj", exact=True)).to_be_visible(timeout=9000)
        self.page.keyboard.press("PageUp")
        expect(stage.locator(".sheet-word").first).to_have_text("Świt")
        expect(stage.get_by_label("Kapodaster", exact=True)).to_have_value("2")

    def test_cancel_pedal_transition(self):
        p, stage = self.page, self.stage
        pending = []
        p.route("**/two/stems/*", lambda r: pending.append(r))
        stage.get_by_label("Odliczanie").check()
        p.keyboard.press("Space")
        expect(stage.get_by_label("Pozostałe uderzenia")).to_be_visible()
        with p.expect_request("**/two/stems/*"):
            p.keyboard.press("PageDown")
        stage.get_by_role("button", name="Anuluj wczytywanie").click(timeout=5000)
        expect(stage.get_by_role("button", name="Graj", exact=True)).to_be_enabled()
        for route in pending:
            route.abort()
        expect(stage.locator(".sheet-word").first).to_have_text("Świt")
        expect(stage.get_by_label("Pozostałe uderzenia")).to_have_count(0, timeout=1000)

    def test_fullscreen_count_in_and_resume(self):
        p, stage = self.page, self.stage
        stage.get_by_role("button", name="Pełny ekran").click()
        p.wait_for_function("document.fullscreenElement !== null", timeout=5000)
        p.keyboard.press("Space")
        expect(stage.get_by_label("Pozostałe uderzenia")).to_be_visible()
        expect(stage.locator("progress")).to_have_js_property("value", 0)
        p.wait_for_function("document.querySelector('.stage progress').value > 0.1", timeout=6000)
        p.keyboard.press("Space")
        p.keyboard.press("Space")
        expect(stage.get_by_label("Pozostałe uderzenia")).to_have_count(0)
        stage.get_by_role("button", name="Wyjdź").click()
        p.wait_for_function("document.fullscreenElement === null", timeout=5000)
        expect(p.get_by_role("button", name="Odtwórz", exact=True)).to_be_visible()

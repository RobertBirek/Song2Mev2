import io
import unittest
import wave
from playwright.sync_api import expect, sync_playwright


class PianoFrontendTest(unittest.TestCase):
    def test_chord_hands_and_editor(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", ""))
            target.writeframes(bytes(4 * 16000))
        score = dict(start=0, end=4, beats=4, bpm=120, anchor=0, changes=[], division=4,
                     notes=[dict(hand=h, pitch=p, time=0, duration=d)
                            for h, p, d in [(1, 72, .5), (1, 76, .25), (2, 48, 3)]])
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=[
                dict(id="test", name="Keys.wav", status="ready", stem_count=6)]))
            page.route("**/stems/*", lambda r: r.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/piano-score", lambda r: r.fulfill(json=score))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_role("button", name="Pianino", exact=True).click()
            panel = page.locator(".piano-panel")
            expect(panel.locator(".measure")).to_have_count(2, timeout=15000)
            expect(panel.locator(".chord").first).to_be_visible()
            panel.get_by_label("Partia", exact=True).select_option("2")
            expect(panel.locator(".note")).to_have_count(2)
            panel.locator("summary").click()
            panel.get_by_label("Ręka nuty").select_option("2")
            page.on("dialog", lambda dialog: dialog.accept())
            with page.expect_request(lambda r: r.method == "PUT" and r.url.endswith("/piano-score")) as sent:
                panel.get_by_text("Zapisz partyturę").click()
            self.assertEqual(sent.value.post_data_json["notes"][0]["hand"], 2)
            browser.close()

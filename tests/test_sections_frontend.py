import io
import math
import struct
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


def audio(levels, resonant=False):
    data = io.BytesIO()
    with wave.open(data, "wb") as target:
        rate = 44100 if resonant else 8000
        target.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        if resonant:
            # A half-period of 17 samples exposed aliasing in the RMS estimate.
            period = struct.pack("<34h", *(round(8000 * math.sin(math.tau * i / 34)) for i in range(34)))
            target.writeframes((period * (rate * 40 // 34 + 1))[:rate * 40 * 2])
            return data.getvalue()
        for level in levels:
            period = struct.pack("<80h", *(round(level * math.sin(math.tau * i / 80)) for i in range(80)))
            target.writeframes(period * 800)
    return data.getvalue()


class SectionsTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        page = self.page = browser.new_page()
        page.on("dialog", lambda dialog: dialog.accept())
        page.route("**/api/**", lambda route: route.fulfill(json=[]))
        page.route("**/api/projects", lambda route: route.fulfill(json=[
            {"id": key, "name": key + ".wav", "status": "ready", "stem_count": 2, "mix": None}
            for key in ("song", "silence", "tone")]))

        def stem(route):
            project, _, track = route.request.url.split("/")[-3:]
            levels = [0 if project == "silence" else 3000] * 5
            if project == "song":
                levels = [0, 2200, 8500, 2200, 8500] if track == "vocals" else [2000, 3000, 6000, 3000, 6000]
            route.fulfill(body=audio(levels, project == "tone"), content_type="audio/wav")

        page.route("**/api/projects/*/stems/*", stem)
        page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        page.get_by_role("button", name="Otwórz", exact=True).first.click()
        page.get_by_label("Wycisz: Wokal").click()
        page.get_by_role("tab", name="Próba", exact=True).click()
        self.panel = page.get_by_text("Części utworu", exact=True)
        self.assertTrue(self.panel.is_visible())
        self.panel.click()
        self.analyze = page.get_by_role("button", name="Rozpoznaj części")
        self.analyze.click()

    def test_repeated_chorus(self):
        p = self.page
        posts = []

        def fragments(route):
            if route.request.method == "POST":
                posts.append(route.request.post_data_json)
                route.fulfill(status=201, json={"id": "new", **posts[-1]})
            else:
                route.fulfill(json=[])

        p.route("**/api/projects/song/fragments", fragments)
        p.set_viewport_size({"width": 320, "height": 844})
        choruses = p.get_by_role("button", name="Refren")
        self.assertEqual([button.inner_text().split("–")[0].split()[-1] for button in choruses.all()],
                         ["0:16", "0:32"])
        self.assertEqual(p.evaluate("document.documentElement.scrollWidth"), 320)
        choruses.last.click()
        expect(p.get_by_label("Pozycja odtwarzania")).to_have_value("32")
        expect(p.get_by_role("button", name="Pętla A–B", exact=True)).to_have_attribute("aria-pressed", "true")
        self.assertEqual(p.locator(".loop strong").all_text_contents(), ["0:32", "0:40"])
        name = p.get_by_label("Nazwa fragmentu")
        expect(name).to_have_value("Refren")
        name.fill("Finał")
        p.get_by_label("Pozycja odtwarzania").press("ArrowRight")
        p.locator(".loop button").first.click()
        self.analyze.click()
        self.assertEqual(posts, [])
        p.get_by_role("button", name="Zapisz fragment A–B").click()
        expect(p.get_by_role("button", name="Finał", exact=True)).to_be_visible()
        self.assertEqual(posts, [{"start": 32.01, "end": 40, "name": "Finał"}])
        p.get_by_text("Rytm i metronom", exact=True).click()
        p.get_by_label("Metrum utworu").select_option("3")
        expect(choruses).to_have_count(0)

    def test_saving_first_chorus_keeps_second_chorus_name(self):
        p = self.page
        pending = []
        p.route("**/api/projects/song/fragments", lambda route:
                pending.append(route) if route.request.method == "POST" else route.fulfill(json=[]))
        choruses = p.get_by_role("button", name="Refren")
        choruses.first.click()
        with p.expect_request(lambda r: r.method == "POST" and r.url.endswith("/fragments")):
            p.get_by_role("button", name="Zapisz fragment A–B").click()
        choruses.last.click()
        pending[0].fulfill(status=201, json={"id": "first", **pending[0].request.post_data_json})
        expect(p.get_by_label("Usuń fragment: Refren")).to_be_visible()
        self.assertEqual(p.get_by_label("Nazwa fragmentu").input_value(), "Refren")

    def test_silence_and_project_switch(self):
        p = self.page
        p.get_by_role("button", name="Refren").last.click()
        for project in ("silence", "tone"):
            p.get_by_role("button", name="Projekty", exact=True).click()
            project_row = p.locator(".projects li").filter(has_text=project + ".wav")
            project_row.get_by_role("button", name="Otwórz", exact=True).click()
            expect(p.get_by_role("tab", name="Miks", exact=True)).to_have_attribute("aria-selected", "true")
            p.get_by_role("tab", name="Próba", exact=True).click()
            self.panel.click()
            expect(p.locator(".section-list button")).to_have_count(0)
            p.get_by_text("Zapisane fragmenty", exact=True).click()
            expect(p.get_by_label("Nazwa fragmentu")).to_have_value("")
            self.analyze.click()
            self.assertEqual(p.locator(".section-list button").count(), 0, project)
            expect(p.get_by_text("Brak wyraźnych zmian", exact=False)).to_be_visible()
            expect(p.locator(".section-list button")).to_have_count(0)

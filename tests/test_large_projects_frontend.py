import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class LargeProjectTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        p = self.page = browser.new_page(viewport={"width": 375, "height": 800})
        p.set_default_timeout(12000)
        p.route("**/api/**", lambda r: r.fulfill(json=[]))
        p.route("**/api/setlists", lambda r: r.fulfill(json=[
            {"id": "list", "name": "Próba", "project_ids": ["one"], "revision": 1}]))
        self.song = {"id": "one", "status": "ready", "name": "Test.wav", "stem_count": 2, "mix": None}
        p.route("**/api/projects", lambda r: r.fulfill(json=[self.song]))
        pcm = io.BytesIO()
        with wave.open(pcm, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 4))
        self.requests = []

        def stem(route):
            self.requests.append((route.request.url.split("/")[-1], route.request.headers.get("x-song2me-layout")))
            route.fulfill(body=pcm.getvalue(), content_type="audio/wav")

        p.route("**/api/projects/*/stems/*", stem)

    def test_long_lyrics_keep_original_numbers_and_save_all_pages(self):
        p = self.page
        self.song["lyrics"] = {"words": [
            {"line": i // 10, "text": f"raz{i}", "start": i / 5000, "end": (i + 1) / 5000}
            for i in range(5000)]}
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        text = p.get_by_role("tab", name="Tekst", exact=True)
        text.click()
        rows = p.locator(".karaoke-word-row")
        rows.first.wait_for(timeout=30000)
        self.assertEqual(rows.count(), 50)
        p.get_by_label("Słowo 1", exact=True).fill("Początek")
        p.get_by_role("combobox", name="Zakres słów", exact=True).select_option(label="4951–5000")
        last = p.get_by_label("Słowo 5000", exact=True)
        expect(last).to_have_value("raz4999")
        last.fill("Koniec")
        p.get_by_role("tab", name="Miks", exact=True).click()
        expect(last).to_be_hidden()
        text.click()
        expect(last).to_be_visible()
        expect(last).to_have_value("Koniec")
        with p.expect_request("**/api/projects/one/lyrics") as put:
            p.get_by_role("button", name="Zapisz tekst", exact=True).click()
        words = put.value.post_data_json["words"]
        self.assertEqual((len(words), words[0]["text"], words[-1]["text"]), (5000, "Początek", "Koniec"))

    def test_fresh_lyrics_update_the_open_editor_but_leave_local_edits_intact(self):
        p = self.page
        self.song["lyrics"] = {"words": [{"line": 0, "text": "Dawne", "start": 0, "end": 1}]}
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        p.get_by_role("tab", name="Tekst", exact=True).click()
        field = p.get_by_label("Słowo 1", exact=True)
        expect(field).to_have_value("Dawne")
        for value, expected in [("Pierwsza zmiana", "Pierwsza zmiana"), ("Druga zmiana", "Szkic")]:
            self.song["lyrics"]["words"][0]["text"] = value
            with p.expect_response("**/api/projects"):
                p.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            expect(field).to_have_value(expected, timeout=3000)
            field.fill("Szkic")

    def test_closed_project_releases_decoded_buffers_before_opening_the_next_one(self):
        p = self.page
        self.song["stem_count"] = 16
        p.add_init_script("""
          window.decoded = [];
          const create = AudioContext.prototype.createBuffer;
          AudioContext.prototype.createBuffer = function(...args) {
            const buffer = create.apply(this, args);
            if (buffer.length === 44100 && buffer.numberOfChannels === 2) decoded.push(new WeakRef(buffer));
            return buffer;
          };
        """)
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        p.locator("#gain-c_other").wait_for()
        self.assertEqual(p.evaluate("decoded.length"), 16)
        p.get_by_role("button", name="Zamknij projekt", exact=True).click()
        p.locator(".empty-studio").wait_for()
        p.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))")
        client = p.context.new_cdp_session(p)
        client.send("HeapProfiler.collectGarbage")
        self.assertEqual(p.evaluate("decoded.filter(ref => ref.deref()).length"), 0)

    def test_memory_notices_fit_a_narrow_project_list_and_cover_tempo_exports(self):
        p = self.page
        self.song["stem_count"] = 16
        self.song["name"] = "Długie nagranie z próby na koncercie.wav"
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        load = p.get_by_role("button", name="Otwórz", exact=True).first
        warning = p.get_by_text("16 ścieżek może zająć", exact=False)
        warning.wait_for()
        for width in (320, 375):
            with self.subTest(width=width):
                p.set_viewport_size({"width": width, "height": 800})
                self.assertTrue(warning.evaluate("""el => {
                    const copy = el.parentElement;
                    const other = el.closest('li').querySelector(':scope > button').getBoundingClientRect();
                    const rect = copy.getBoundingClientRect();
                    return copy.scrollWidth <= copy.clientWidth && (rect.right <= other.left || rect.bottom <= other.top);
                }"""))
        load.click()
        p.get_by_role("tab", name="Eksport", exact=True).click()
        p.get_by_label("Eksportuj z tempem i tonacją odsłuchu").check()
        expect(p.get_by_text("dodatkowej pamięci", exact=False)).to_be_visible(timeout=2000)

    def test_light_comparison_loads_the_remaining_tracks_on_demand(self):
        p = self.page
        self.song["stem_count"] = 16
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        p.get_by_role("button", name="Otwórz tylko A", exact=True).first.click(timeout=4000)
        p.locator("#gain-a_vocals").fill("0.4")
        self.assertEqual(self.requests, [(f"a_{stem}", "16") for stem in ("vocals", "bass", "drums", "other")])
        p.get_by_role("tab", name="Eksport", exact=True).click()
        p.get_by_text("Pobierz osobne ścieżki", exact=False).click()
        archive = p.get_by_role("link", name="Wszystkie w ZIP", exact=True)
        expect(archive).to_have_attribute("href", "/api/projects/one/stems.zip?layout=16")
        with p.expect_request("**/api/projects/one/mix") as put:
            p.get_by_role("button", name="Zapisz miks").click()
        tracks = put.value.post_data_json["tracks"]
        self.assertEqual(len(tracks), 16)
        self.assertTrue(tracks["b_guitar"]["mute"])
        p.get_by_role("tab", name="Miks", exact=True).click()
        p.get_by_role("button", name="Wczytaj grupy B i C").click()
        expect(p.locator("#gain-c_other")).to_be_visible()
        self.assertEqual(len(self.requests), 16)
        self.assertEqual(len(set(self.requests)), 16)
        expect(p.locator("#gain-a_vocals")).to_have_value("0.4")
        p.get_by_role("button", name="Zamknij projekt", exact=True).click()
        expect(p.locator(".empty-studio")).to_be_visible()

    def test_comparison_preserves_audible_tracks_and_recovers_after_a_failed_load(self):
        p = self.page
        self.song["stem_count"] = 16
        ids = [f"{group}_{part}" for group in "abc" for part in
               ("vocals", "bass", "drums", "guitar", "piano", "other") if group != "a" or part not in ("guitar", "piano")]
        tracks = {name: {"gain": .7, "mute": not name.startswith("a_"), "solo": False} for name in ids}
        self.song["mix"] = {"start": 0, "end": 1, "tracks": tracks}
        tracks["b_guitar"]["mute"] = False
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        p.get_by_role("button", name="Otwórz", exact=True).first.wait_for()
        light = p.get_by_role("button", name="Otwórz tylko A", exact=True)
        expect(light).to_have_count(0)
        tracks["b_guitar"]["mute"] = True
        p.reload(wait_until="domcontentloaded")
        light.first.click()
        p.locator("#gain-a_drums").fill("0.3")
        p.route("**/api/projects/one/stems/b_bass", lambda r: r.fulfill(status=503), times=1)
        expand = p.get_by_role("button", name="Wczytaj grupy B i C")
        expand.click()
        expect(p.get_by_role("alert")).to_be_visible()
        expect(p.locator("#gain-b_vocals")).to_have_count(0)
        expect(p.locator("#gain-a_drums")).to_have_value("0.3")
        expand.click()
        expect(p.locator("#gain-b_guitar")).to_have_value("0.7")
        expect(p.locator("#gain-a_drums")).to_have_value("0.3")
        p.get_by_role("button", name="Cofnij zmianę miksu").click()
        expect(p.locator("#gain-a_drums")).to_have_value("0.7")
        self.assertEqual(len([s for s, _ in self.requests if s.startswith("a_")]), 4)

    def test_edit_during_save_survives_reopening_a_different_song(self):
        p = self.page
        other = dict(self.song, id="two", name="Inny.wav")
        for project in (self.song, other):
            project["lyrics"] = {"words": [{"line": 0, "text": project["id"], "start": 0, "end": 1}]}
        p.route("**/api/projects", lambda r: r.fulfill(json=[self.song, other]))
        pending = []
        p.route("**/api/projects/one/lyrics", lambda r: pending.append(r), times=1)
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        text = p.get_by_role("tab", name="Tekst", exact=True)
        mix = p.get_by_role("tab", name="Miks", exact=True)
        karaoke = p.get_by_role("button", name="Karaoke", exact=True)
        field = p.get_by_label("Słowo 1", exact=True)
        save = p.get_by_role("button", name="Zapisz tekst", exact=True)
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        text.click()
        field.fill("Zapisane")
        with p.expect_request("**/api/projects/one/lyrics"):
            save.click()
        field.fill("Nowsza wersja")
        karaoke.click()
        expect(field).to_have_count(0)
        karaoke.click()
        expect(field).to_have_value("Nowsza wersja")
        expect(save).to_be_disabled()
        p.get_by_role("button", name="Projekty", exact=True).click()
        expect(field).to_have_count(0)
        p.get_by_role("button", name="Otwórz", exact=True).click()
        expect(mix).to_have_attribute("aria-selected", "true")
        text.click()
        expect(field).to_have_value("two")
        with p.expect_response("**/api/projects/one/lyrics"):
            pending.pop().fulfill(status=204)
        expect(field).to_have_value("two")
        p.get_by_role("button", name="Projekty", exact=True).click()
        p.get_by_role("button", name="Otwórz", exact=True).click()
        expect(mix).to_have_attribute("aria-selected", "true")
        text.click()
        expect(field).to_have_value("Nowsza wersja")
        expect(save).to_be_enabled()
        expect(p.get_by_text("Niezapisane zmiany tekstu.", exact=True)).to_be_visible()

    def test_zip_export_can_be_cancelled_during_download_then_retried(self):
        p = self.page
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        p.get_by_role("button", name="Setlista", exact=True).click()
        pending = []
        p.route("**/api/projects/one/stems/instrumental", lambda r: pending.append(r), times=1)
        download = p.get_by_role("button", name="Pobierz paczkę ZIP")
        with p.expect_request("**/api/projects/one/stems/instrumental"):
            download.click()
        with p.expect_event("requestfailed", predicate=lambda req: req.url.endswith("/instrumental")):
            p.get_by_role("button", name="Anuluj eksport").click(timeout=3000)
        pending.pop().abort()
        expect(p.get_by_text("Anulowano eksport.", exact=True)).to_be_visible()
        expect(p.get_by_role("alert")).to_have_count(0)
        with p.expect_download() as downloaded:
            download.click()
        self.assertTrue(downloaded.value.suggested_filename.endswith(".zip"))

    def test_cancel_wav_stops_processing_and_does_not_download(self):
        p = self.page
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        p.locator("#gain-vocals").wait_for()
        p.get_by_role("tab", name="Eksport", exact=True).click()
        # Force a yield between each block and stop at the first opportunity.
        p.evaluate("""() => {
            let clock = 0;
            performance.now = () => clock += 20;
            const copy = AudioBuffer.prototype.copyFromChannel;
            window.blocks = 0;
            AudioBuffer.prototype.copyFromChannel = function(...args) {
                if (!window.blocks++) setTimeout(() => {
                    [...document.querySelectorAll('button')].find(b => b.textContent === 'Anuluj eksport')?.click();
                }, 0);
                return copy.apply(this, args);
            };
            window.downloads = 0;
            HTMLAnchorElement.prototype.click = () => window.downloads++;
        }""")
        p.get_by_role("button", name="Pobierz cały miks", exact=True).click()
        expect(p.get_by_text("Anulowano eksport.", exact=True)).to_be_visible(timeout=3000)
        self.assertEqual(p.evaluate("window.downloads"), 0)
        self.assertLess(p.evaluate("window.blocks"), 12)

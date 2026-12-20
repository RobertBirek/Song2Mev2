import io
import re
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class SongbookTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        p = self.page = browser.new_page()
        pcm = io.BytesIO()
        with wave.open(pcm, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(bytes(8000 * 2 * 65))
        words = [{"text": word, "start": i + 1, "end": i + 1.9, "line": i // 2}
                 for i, word in enumerate(["Zażółć", "gęślą", "jaźń"] + [f"słowo{i}" for i in range(60)])]
        p.route("**/api/**", lambda r: r.fulfill(json=[]))
        p.route("**/api/projects", lambda r: r.fulfill(json=[{
            "id": "test", "name": "Światło.wav", "status": "ready", "stem_count": 2,
            "mix": {"start": 0, "end": 2, "tracks": {}}, "lyrics": {"words": words},
        }]))
        p.route("**/api/projects/test/stems/*", lambda r: r.fulfill(body=pcm.getvalue(), content_type="audio/wav"))
        p.route("**/api/projects/test/harmony", lambda r: r.fulfill(json={
            "key": "D", "uncertain": False, "changes": [
                {"time": 0, "chord": "D"}, {"time": 1, "chord": "Bm7"}, {"time": 1.5, "chord": "G"},
                {"time": 2, "chord": "A7"}, {"time": 3, "chord": ""}, {"time": 6, "chord": "Cmaj7"},
            ]}))
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        self.open_songbook()
        self.book = p.get_by_role("region", name="Śpiewnik", exact=True)
        expect(self.book.get_by_text("Zażółć", exact=True)).to_be_visible()

    def select_tab(self, name):
        self.page.get_by_role("tab", name=name, exact=True).click()

    def open_songbook(self):
        self.select_tab("Tekst")
        button = self.page.get_by_role("button", name="Śpiewnik", exact=True)
        self.assertTrue(button.is_visible())
        button.click()

    def test_chords_follow_voice_and_capo_without_changing_piano_pitch(self):
        p, book = self.page, self.book
        book.get_by_label("Kapodaster").select_option("2")
        expect(book.get_by_role("img", name="Gitara: C", exact=True)).to_be_visible()
        expect(book.get_by_role("img", name="Gitara: Am7", exact=True)).to_be_visible()
        self.assertEqual(book.locator(".sheet-chord").all_text_contents(), ["C", "Am7", "F", "G7", "Bbmaj7"])
        book.get_by_text("Zażółć", exact=True).click()
        expect(p.get_by_label("Pozycja odtwarzania")).to_have_value("1")
        expect(book.locator(".sheet-chord[aria-current=true]")).to_have_text("Am7")
        expect(book.locator(".sheet-chord.next")).to_have_text("F")
        book.get_by_label("Instrument śpiewnika").select_option("piano")
        expect(book.get_by_role("img", name="Pianino: Bm7", exact=True)).to_be_visible()
        expect(book.locator(".sheet-chord[aria-current=true]")).to_have_text("Bm7")
        self.select_tab("Próba")
        p.get_by_label("Transpozycja odsłuchu", exact=True).select_option("2")
        self.select_tab("Tekst")
        expect(book.locator(".sheet-chord[aria-current=true]")).to_have_text("C#m7", timeout=20000)
        book.get_by_label("Instrument śpiewnika").select_option("guitar")
        expect(book.locator(".sheet-chord[aria-current=true]")).to_have_text("Bm7")
        book.get_by_text("jaźń", exact=True).click()
        expect(book.locator(".sheet-chord[aria-current=true]")).to_have_count(0)
        expect(book.locator(".sheet-chord.next")).to_have_text("Cmaj7")

    def test_guitar_assistant(self):
        p, book = self.page, self.book
        easy = book.get_by_label("Łatwiejsze chwyty")
        self.assertTrue(easy.is_visible())
        easy.check()
        expect(book.locator(".sheet-diagram title").last).to_have_text("× · 2 · 0 · 2 · 0 · 2")
        self.select_tab("Próba")
        pitch = p.get_by_label("Transpozycja odsłuchu", exact=True)
        pitch.select_option("2")
        self.select_tab("Tekst")
        expect(book.locator(".sheet-chord").first).to_have_text("E", timeout=20000)
        book.get_by_role("button", name="Dobierz kapodaster").click()
        expect(book.get_by_role("combobox", name="Kapodaster", exact=True)).to_have_value("2")
        self.select_tab("Próba")
        expect(pitch).to_have_value("2")
        self.select_tab("Tekst")
        self.assertEqual(book.locator(".sheet-chord").all_text_contents(), ["D", "Bm7", "G", "A7", "Cmaj7"])
        expect(book.locator(".sheet-rest")).to_have_count(1)
        easy.uncheck()
        expect(book.locator(".sheet-diagram title").last).to_have_text("× · 2 · 4 · 2 · 3 · 2")

    def start_trainer(self):
        p, book = self.page, self.book
        book.get_by_label("Kapodaster").select_option("2")
        p.evaluate("""() => {
          navigator.mediaDevices.getUserMedia = async () => {
            const ctx = new AudioContext(), out = ctx.createMediaStreamDestination();
            window.mic = out.stream.getAudioTracks()[0];
            let tones = [];
            window.playNotes = (notes, harmonic = false, levels = []) => {
              tones.forEach(t => t.stop());
              tones = notes.map((frequency, index) => {
                const t = new OscillatorNode(ctx, {frequency});
                t.connect(new GainNode(ctx, {gain: .12 * (levels[index] ?? 1) / (harmonic ? index + 1 : 1)})).connect(out);
                t.start();
                return t;
              });
            };
            await ctx.resume();
            return out.stream;
          };
        }""")
        start = book.get_by_role("button", name="Włącz trenera")
        expect(start).to_be_visible(timeout=1500)
        start.click()
        panel = book.get_by_role("region", name="Trener akordów na żywo")
        expect(panel).to_contain_text("Zagraj akord")
        return panel

    def test_live_no_targets(self):
        self.start_trainer()
        self.select_tab("Nuty")
        self.page.wait_for_function("mic.readyState==='ended'", timeout=2500)
        self.page.get_by_role("button", name="Tonacja i akordy", exact=True).click()
        for _ in range(6):
            self.page.get_by_role("button", name="Usuń akord 1", exact=True).click()
        self.page.wait_for_function("mic.readyState==='ended'", timeout=2500)
        self.select_tab("Tekst")
        expect(self.book).to_be_visible()
        expect(self.book.get_by_role("region", name="Trener akordów na żywo")).to_have_count(0)

    def test_live_detuned_chord(self):
        panel = self.start_trainer()
        self.page.evaluate("playNotes([146.83,220,293.66,369.99].map(f => f * 2 ** (44/1200)))")
        expect(panel).to_contain_text("Zgodny")

    def test_live_harmonics(self):
        panel = self.start_trainer()
        self.page.evaluate("playNotes([146.83,220,293.66,369.99])")
        expect(panel).to_contain_text("Zgodny")
        panel.evaluate("""el => {
          window.falseHit = false;
          window.until = performance.now() + 900;
          new MutationObserver(() => {
            if (el.innerText.includes('Słyszę A')) window.falseHit = true;
          }).observe(el, {childList:true,subtree:true,characterData:true});
          // A faint unrelated tone must not make one string sound like a major triad.
          playNotes([110,220,330,440,550,146.83], true);
        }""")
        self.page.wait_for_function("mic.readyState==='live' && performance.now() > window.until",
                                    timeout=3000)
        self.assertFalse(self.page.evaluate("window.falseHit"))
        expect(panel).to_contain_text("Zagraj akord", timeout=2500)

    def test_live_seventh_or_harmonic(self):
        panel = self.start_trainer()
        self.page.evaluate("playNotes([130.81,164.81,196,494.43],false,[1,1,1,.33])")
        expect(panel.locator("strong")).to_have_text("Słyszę C")
        self.page.evaluate("playNotes([130.81,164.81,196,246.94])")
        expect(panel.locator("strong")).to_have_text("Słyszę Cmaj7")

    def test_live_early(self):
        panel = self.start_trainer()
        p = self.page
        p.get_by_label("Pozycja odtwarzania").fill("4")
        self.book.get_by_role("button", name="Graj utwór").click()
        p.wait_for_function("document.querySelector('[aria-label=\"Pozycja odtwarzania\"]').valueAsNumber > 4.5")
        p.evaluate("playNotes([130.81,164.81,196,246.94])")
        expect(panel).to_contain_text("Zgodny")
        expect(panel).to_contain_text("Za wcześnie", timeout=1500)

    def test_live_chords(self):
        p, book = self.page, self.book
        panel = self.start_trainer()
        p.evaluate("playNotes([146.83,220,293.66,369.99])")
        expect(panel).to_contain_text("Zgodny")
        expect(panel).to_contain_text("Słyszę D")
        p.evaluate("playNotes([220])")
        expect(panel).to_contain_text("Zagraj akord")
        p.evaluate("playNotes([130.81,164.81,196,261.63,329.63])")
        expect(panel).to_contain_text("Inny akord")
        p.get_by_label("Pozycja odtwarzania").fill("5.7")
        book.get_by_role("button", name="Graj utwór").click()
        p.wait_for_function("document.querySelector('[aria-label=\"Pozycja odtwarzania\"]').valueAsNumber > 6.35")
        p.evaluate("playNotes([130.81,164.81,196,246.94])")
        expect(panel).to_contain_text("Za późno")
        expect(book.get_by_role("button", name="Wstrzymaj utwór")).to_be_visible()
        p.get_by_label("Pozycja odtwarzania").fill("20")
        expect(panel).not_to_contain_text("Za późno")
        p.evaluate("playNotes([])")
        expect(panel).to_contain_text("Zagraj akord")
        p.evaluate("playNotes([130.81,164.81,196,246.94])")
        expect(panel).to_contain_text("Zgodny")
        self.assertNotIn("Za późno", panel.inner_text())
        p.set_viewport_size({"width": 360, "height": 800})
        self.assertTrue(panel.evaluate("el => el.scrollWidth <= el.clientWidth"))
        book.get_by_role("button", name="Wyłącz trenera").click()
        p.wait_for_function("mic.readyState==='ended'")

    def test_live_permission(self):
        p, book = self.page, self.book
        start = book.get_by_role("button", name="Włącz trenera")
        expect(start).to_be_visible(timeout=1500)
        p.evaluate("""() => {
          navigator.mediaDevices.getUserMedia = async () => { throw new DOMException('', 'NotAllowedError') };
        }""")
        start.click()
        expect(book.get_by_role("alert")).to_contain_text("Zezwól")
        p.evaluate("""() => {
          navigator.mediaDevices.getUserMedia = () => new Promise(resolve => {
            const stream = new AudioContext().createMediaStreamDestination().stream;
            window.mic = stream.getTracks()[0];
            window.allowMic = () => resolve(stream);
          });
        }""")
        start.click()
        p.wait_for_function("!!window.allowMic")
        book.get_by_label("Instrument śpiewnika").select_option("piano")
        p.evaluate("allowMic()")
        p.wait_for_function("mic.readyState==='ended'")

    def test_tuner_pitch_silence_and_release(self):
        p, book = self.page, self.book
        start = book.get_by_role("button", name="Włącz stroik")
        self.assertTrue(start.is_visible())
        p.evaluate("""() => {
          navigator.mediaDevices.getUserMedia = async () => {
            const ctx = new AudioContext();
            const out = ctx.createMediaStreamDestination();
            const tone = window.tone = ctx.createOscillator();
            window.mic = out.stream.getAudioTracks()[0];
            tone.frequency.value = 110;
            tone.connect(out);
            tone.start();
            await ctx.resume();
            return out.stream;
          };
        }""")
        start.click()
        tuner = book.get_by_role("region", name="Stroik gitarowy")
        expect(tuner).to_contain_text("A2 · 110", timeout=10000)
        expect(tuner).to_contain_text("Nastrojona")
        p.evaluate("tone.frequency.value=108")
        expect(tuner).to_contain_text("Za nisko")
        p.evaluate("tone.frequency.value=112")
        expect(tuner).to_contain_text("Za wysoko")
        tuner.get_by_role("button", name="6 · E2").click()
        p.evaluate("tone.frequency.value=82.407")
        expect(tuner).to_contain_text("E2 · 82")
        expect(tuner).to_contain_text("Nastrojona")
        tuner.get_by_role("button", name="Auto").click()
        p.evaluate("tone.frequency.value=440*2**((-5+0.04)/12)")
        expect(tuner).to_contain_text("E4 · 330")
        expect(tuner).to_contain_text("Nastrojona", timeout=2500)
        p.evaluate("tone.frequency.value=440*2**((-5-0.07)/12)")
        expect(tuner).to_contain_text("E4 · 328")
        expect(tuner).to_contain_text("Za nisko", timeout=2500)
        p.set_viewport_size({"width": 320, "height": 844})
        self.assertEqual(p.evaluate("document.documentElement.scrollWidth"), 320)
        p.evaluate("tone.stop()")
        expect(tuner).to_contain_text("Szarpnij")
        book.get_by_label("Instrument śpiewnika").select_option("piano")
        p.wait_for_function("mic.readyState==='ended'", timeout=3000)

    def test_tuner_cancel_pending_permission(self):
        p, book = self.page, self.book
        start = book.get_by_role("button", name="Włącz stroik")
        self.assertTrue(start.is_visible())
        p.evaluate("""() => {
          navigator.mediaDevices.getUserMedia = () => new Promise(resolve => {
            const stream = new AudioContext().createMediaStreamDestination().stream;
            window.mic = stream.getTracks()[0];
            window.allowMic = () => resolve(stream);
          });
        }""")
        start.click()
        p.wait_for_function("!!window.allowMic")
        book.get_by_role("button", name="Wyłącz stroik").click()
        p.evaluate("allowMic()")
        p.wait_for_function("mic.readyState==='ended'", timeout=3000)

    def test_inner_word_changes(self):
        self.page.set_viewport_size({"width": 360, "height": 800})
        book = self.book
        word = book.get_by_role("button", name="Zażółć", exact=True)
        parts = word.locator("span").all_text_contents()
        self.assertEqual(parts, ["Za", "żółć"])
        for i, chord in enumerate(["Bm7", "G"]):
            marker = book.get_by_role("button", name=chord, exact=True)
            self.assertAlmostEqual(marker.bounding_box()["x"], word.locator("span").nth(i).bounding_box()["x"], delta=1)
        expect(book.locator(".sheet-line").first).to_have_text("D")
        expect(book.locator(".sheet-rest")).to_have_text("—")
        self.assertTrue(book.locator(".sheet-lines").evaluate("el => el.scrollWidth <= el.clientWidth"))
        with self.page.expect_download() as download:
            book.get_by_role("button", name="Pobierz PDF").click()
        # Compare actual PDF text origins, independent of embedded font glyph IDs.
        pdf = download.value.path().read_bytes().split(b"endstream", 1)[0]
        origins = [(float(x), float(y)) for x, y in re.findall(rb"([\d.]+) ([\d.]+) Td\s*<[\da-fA-F]+> Tj", pdf)]
        first, second = sorted({y for x, y in origins}, reverse=True)[3:5]
        symbols = sorted(x for x, y in origins if y == first)
        lyrics = sorted(x for x, y in origins if y == second)
        self.assertGreaterEqual(len(symbols), 2)
        self.assertEqual(symbols[:2], lyrics[:2])
        self.assertGreater(symbols[1], symbols[0])

    def reopen_with_changes(self, changes):
        self.page.route("**/api/projects/test/harmony", lambda r: r.fulfill(json={
            "key": "D", "uncertain": False, "changes": changes,
        }))
        show = self.page.get_by_role("button", name="Śpiewnik", exact=True)
        show.click()
        show.click()
        expect(self.book.get_by_text("Zażółć", exact=True)).to_be_visible()

    def test_close_changes_use_separate_syllables(self):
        self.reopen_with_changes([{"time": 1, "chord": "D"}, {"time": 1.2, "chord": "G"}])
        word = self.book.get_by_role("button", name="Zażółć", exact=True)
        chord = self.book.get_by_role("button", name="G", exact=True)
        self.assertAlmostEqual(chord.bounding_box()["x"], word.locator("span").last.bounding_box()["x"], delta=1)

    def test_pickup_boundary_and_instrumental_break(self):
        self.reopen_with_changes([{"time": .82, "chord": "D"}, {"time": 1.2, "chord": "G"},
                                  {"time": 64.5, "chord": "C"}])
        expect(self.book.locator(".sheet-cell").first).to_contain_text("Zażółć")
        expect(self.book.locator(".sheet-line").last).to_have_text("C")

    def test_pdf_places_lyrics_below_all_chord_rows(self):
        self.reopen_with_changes([{"time": 3 + i / 100, "chord": "Cmaj7"} for i in range(60)])
        with self.page.expect_download() as download:
            self.book.get_by_role("button", name="Pobierz PDF").click()
        stream = download.value.path().read_bytes().split(b"endstream", 1)[0]
        rows = [(float(y), len(glyphs)) for y, glyphs in re.findall(rb"[\d.]+ ([\d.]+) Td\s*<([\da-fA-F]+)> Tj", stream)]
        dense = [y for y, length in rows[3:] if length > 160]
        self.assertGreater(len(dense), 1)
        # Skip the four-glyph fragment "żółć" on the preceding lyric line.
        lyric = next(y for y, length in rows if length == 16 and y < max(dense))
        self.assertLess(lyric, min(dense))

    def test_reselecting_does_not_discard_undo(self):
        book = self.book
        book.get_by_role("button", name="Dopasuj akordy").click()
        for _ in range(2):
            book.get_by_role("button", name="G", exact=True).click()
            book.get_by_role("button", name="żółć", exact=True).click()
        book.get_by_role("button", name="Cofnij").click()
        expect(book).to_contain_text("1,500 s", timeout=1500)

    def test_pdf_wraps_at_page_edge_with_chords_and_lyrics_together(self):
        # A long final word at the bottom of page one forces a new row.
        words = [{"text": "Raz", "start": i, "end": i + .9, "line": min(i, 16)} for i in range(33)]
        words.append({"text": "Zażółć", "start": 33, "end": 33.9, "line": 16})
        self.page.route("**/api/projects", lambda r: r.fulfill(json=[{
            "id": "test", "name": "Światło.wav", "status": "ready", "stem_count": 2, "lyrics": {"words": words},
        }]))
        self.page.reload()
        self.page.get_by_role("button", name="Otwórz", exact=True).click()
        self.open_songbook()
        self.reopen_with_changes([{"time": 33, "chord": "Cmaj7"}, {"time": 33.5, "chord": "Cmaj7"}])
        expect(self.book.locator(".sheet-chord")).to_have_count(2)
        with self.page.expect_download() as download:
            self.book.get_by_role("button", name="Pobierz PDF").click()
        pdf = download.value.path().read_bytes()
        streams = re.findall(rb"stream\n(.*?)endstream", pdf, re.S)
        page = streams[1]
        origins = re.findall(rb"([\d.]+) ([\d.]+) Td\s*<[\da-fA-F]+> Tj", page)
        self.assertGreaterEqual(len(origins), 7)
        a, b, c, d = origins[-4:]
        self.assertEqual((a[0], c[0]), (b[0], d[0]))
        self.assertEqual((a[1], b[1]), (c[1], d[1]))
        self.assertGreater(float(a[1]), float(b[1]))

    def test_adjust_chord(self):
        p, book = self.page, self.book
        puts = []

        def harmony(route):
            if route.request.method == "PUT":
                puts.append(route.request.post_data_json)
                route.fulfill(json={})
            else:
                route.fulfill(json=puts[-1])

        p.route("**/api/projects/test/harmony", harmony)
        p.set_viewport_size({"width": 360, "height": 800})
        book.get_by_role("combobox", name="Kapodaster", exact=True).select_option("2")
        adjust = book.get_by_role("button", name="Dopasuj akordy")
        expect(adjust).to_be_visible(timeout=2000)
        adjust.click()
        book.get_by_role("button", name="F", exact=True).click()
        book.get_by_role("button", name="+50 ms").press("Enter")
        expect(book).to_contain_text("1,550 s")
        book.get_by_role("button", name="Cofnij").click()
        expect(book).to_contain_text("1,500 s")
        book.get_by_role("button", name="gęś", exact=True).click()
        expect(book.get_by_role("alert")).to_contain_text("zajęty")
        book.get_by_role("button", name="żółć", exact=True).click()
        expect(book).to_contain_text("1,450 s")
        self.assertEqual(puts, [])
        self.assertEqual(p.evaluate("document.documentElement.scrollWidth"), 360)
        book.get_by_role("button", name="Zapisz akordy").click()
        expect(book).to_contain_text("Zapisano tonację i akordy.")
        self.assertEqual(len(puts), 1)
        self.assertEqual(puts[0]["changes"][2], {"time": 1.45, "chord": "G"})
        self.assertEqual(len(puts[0]["changes"]), 6)
        show = p.get_by_role("button", name="Śpiewnik", exact=True)
        show.click()
        show.click()
        book.get_by_role("button", name="G", exact=True).click()
        expect(p.get_by_label("Pozycja odtwarzania")).to_have_value("1.45")

    def test_failed_save_keeps_timing_and_loop_for_preview(self):
        p, book = self.page, self.book
        p.route("**/api/projects/test/harmony", lambda r: r.fulfill(status=503, json={"detail": "Spróbuj ponownie"}))
        loop = p.locator(".loop button").last
        loop.click()
        book.get_by_role("button", name="Dopasuj akordy").click()
        book.get_by_role("button", name="G", exact=True).click()
        book.get_by_role("button", name="−50 ms").click()
        book.get_by_role("button", name="Zapisz akordy").click()
        expect(book.get_by_role("alert")).to_have_text("Spróbuj ponownie")
        expect(book).to_contain_text("1,450 s")
        book.get_by_role("button", name="Odsłuchaj").click()
        expect(loop).to_have_attribute("aria-pressed", "true")
        expect(book.locator(".sheet-chord[aria-current=true]")).to_have_text("G")
        book.get_by_role("button", name="Wstrzymaj utwór").click()
        book.get_by_role("button", name="Cofnij").click()
        expect(book).to_contain_text("1,500 s")

    def test_scroll_and_pdf(self):
        p, book = self.page, self.book
        p.set_viewport_size({"width": 320, "height": 844})
        self.assertEqual(p.evaluate("document.documentElement.scrollWidth"), 320)
        p.get_by_label("Pozycja odtwarzania").press("End")
        p.wait_for_function("document.querySelector('.sheet-lines').scrollTop > 100")
        book.get_by_label("Autoprzewijanie").uncheck()
        p.get_by_label("Pozycja odtwarzania").press("Home")
        self.assertGreater(book.locator(".sheet-lines").evaluate("el => el.scrollTop"), 100)
        with p.expect_download(timeout=30000) as download:
            book.get_by_role("button", name="Pobierz PDF").click()
        self.assertTrue(download.value.suggested_filename.endswith(".pdf"))
        pdf = download.value.path().read_bytes()
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertIn(b"/FontFile2", pdf)
        self.assertGreaterEqual(pdf.count(b"/Type /Page\n"), 2)

    def test_unsaved_chord_edits_are_shared(self):
        p = self.page
        self.select_tab("Nuty")
        p.get_by_role("button", name="Tonacja i akordy", exact=True).click()
        p.get_by_label("Akord 1", exact=True).select_option("Em")
        p.get_by_role("button", name="Tonacja i akordy", exact=True).click()
        self.select_tab("Tekst")
        expect(self.book.locator(".sheet-chord").first).to_have_text("Em")

    def test_edits_invalidate_save_notice_and_survive_closing_both_panels(self):
        p = self.page
        editor = p.get_by_role("button", name="Tonacja i akordy", exact=True)
        book = p.get_by_role("button", name="Śpiewnik", exact=True)
        self.select_tab("Nuty")
        editor.click()
        panel = p.get_by_role("region", name="Tonacja i akordy", exact=True)
        panel.get_by_role("button", name="Zapisz akordy").click()
        saved = panel.get_by_text("Zapisano tonację i akordy.", exact=True)
        expect(saved).to_be_visible()
        p.get_by_label("Akord 1", exact=True).select_option("Em")
        with self.subTest("notice"):
            expect(saved).to_have_count(0, timeout=1000)
        editor.click()
        self.select_tab("Tekst")
        book.click()
        book.click()
        expect(self.book.locator(".sheet-chord").first).to_have_text("Em", timeout=2000)
        self.select_tab("Nuty")
        editor.click()
        expect(p.get_by_label("Akord 1", exact=True)).to_have_value("Em")
        expect(panel).to_contain_text("Niezapisane")

    def test_unknown_chord_breaks_previous_symbol(self):
        expect(self.book.get_by_role("button", name="Brak rozpoznanego akordu")).to_have_text("—", timeout=2000)

    def test_leave_loop_when_seeking_a_later_verse(self):
        p = self.page
        loop = p.locator(".loop button").last
        loop.click()
        self.book.get_by_role("button", name="Graj utwór").click()
        self.book.get_by_text("jaźń", exact=True).click()
        expect(loop).to_have_attribute("aria-pressed", "false", timeout=2000)
        self.assertGreaterEqual(float(p.get_by_label("Pozycja odtwarzania").input_value()), 3)

    def test_overlapping_words_follow_first_active_line(self):
        p = self.page
        p.route("**/api/projects", lambda r: r.fulfill(json=[{
            "id": "test", "name": "Światło.wav", "status": "ready", "stem_count": 2,
            "mix": None, "lyrics": {"words": [
                {"text": "Długi", "start": 1, "end": 4, "line": 0},
                {"text": "chór", "start": 2, "end": 3, "line": 1},
            ]},
        }]))
        p.reload(wait_until="domcontentloaded")
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        self.open_songbook()
        self.book.get_by_text("chór", exact=True).click()
        expect(self.book.locator(".singing .sheet-word")).to_have_text("Długi", timeout=2000)
        self.book.get_by_role("button", name="Brak rozpoznanego akordu").click()
        expect(self.book.locator(".singing .sheet-word")).to_have_text("Długi")

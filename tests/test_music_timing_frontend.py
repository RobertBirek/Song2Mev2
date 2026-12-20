import io
import math
import struct
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


def pulses(events):
    data = io.BytesIO()
    with wave.open(data, "wb") as target:
        target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        samples = bytearray(4 * 8000 * 2)
        for start, end, amplitude in events:
            for i in range(round(start * 8000), round(end * 8000)):
                volume = amplitude(i / 8000 - start) if callable(amplitude) else amplitude
                struct.pack_into("<h", samples, 2 * i, round(volume * math.sin(i * math.pi / 20)))
        target.writeframes(samples)
    return data.getvalue()


class MusicTimingTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        p = self.page = browser.new_page(viewport={"width": 360, "height": 840})
        self.puts = []
        self.words = [{"text": "Jeszcze", "line": 0, "start": .87, "end": 1.65},
                 {"text": "raz", "line": 0, "start": 2, "end": 2.5}]
        p.route("**/api/**", lambda r: r.fulfill(json=[]))
        p.route("**/api/projects", lambda r: r.fulfill(json=[{
            "id": "test", "name": "Swing", "status": "ready", "stem_count": 6,
            "lyrics": {"words": self.words},
        }]))
        p.route("**/lyrics", lambda r: (self.puts.append(r.request.post_data_json), r.fulfill(json={})))
        self.events = {"vocals": [(1, 1.5, 8000)], "guitar": [(.5, .61, 15000), (.75, .85, 6000), (1.5, 1.6, 6000)]}
        p.route("**/stems/*", lambda r: r.fulfill(content_type="audio/wav",
                body=pulses(self.events.get(r.request.url.split("/")[-1], []))))
        self.open()

    def open(self):
        self.page.goto("http://127.0.0.1:5173/")
        self.page.get_by_role("button", name="Otwórz", exact=True).click()

    def select_tab(self, name):
        self.page.get_by_role("tab", name=name, exact=True).click()

    def open_songbook(self):
        self.select_tab("Tekst")
        self.page.get_by_role("button", name="Śpiewnik", exact=True).click()

    def test_vocal_boundaries(self):
        p = self.page
        self.select_tab("Tekst")
        p.get_by_role("button", name="Dopasuj do wokalu").click(timeout=3000)
        start = p.get_by_label("Początek 1", exact=True)
        expect(start).to_have_value("0.87")
        p.evaluate("""() => {
          const begin = AudioBufferSourceNode.prototype.start;
          AudioBufferSourceNode.prototype.start = function(...args) {
            window.preview = args.slice(1);
            return begin.apply(this, args);
          }
        }""")
        p.get_by_role("button", name="Odsłuchaj propozycję").click()
        offset, length = p.evaluate("window.preview")
        self.assertAlmostEqual(offset, 1, delta=.02)
        self.assertAlmostEqual(length, .5, delta=.02)
        p.get_by_role("button", name="Zastosuj czasy słów").click()
        self.assertAlmostEqual(float(start.input_value()), 1, delta=.02)
        self.assertAlmostEqual(float(p.get_by_label("Koniec 1", exact=True).input_value()), 1.5, delta=.02)
        expect(p.get_by_label("Początek 2", exact=True)).to_have_value("2")
        self.assertEqual(self.puts, [])
        p.get_by_role("button", name="Zapisz tekst", exact=True).click()
        expect(p.get_by_text("Zapisano tekst karaoke.")).to_be_visible()
        self.assertEqual(self.puts[0]["words"][0]["text"], "Jeszcze")
        self.events.clear()
        self.open()
        self.select_tab("Tekst")
        p.get_by_role("button", name="Dopasuj do wokalu").click()
        expect(p.get_by_text("Brak pewnych zmian czasu.")).to_be_visible()

    def test_shared_delay_can_be_reviewed_and_rejected_before_save(self):
        self.words = [{"line": i, "text": str(i), "start": start, "end": start + .32}
                      for i, start in enumerate([.25, 1.26, 2.73])]
        self.events["vocals"] = [(w["start"] + .6, w["end"] + .6, 8500) for w in self.words]
        self.open()
        p = self.page
        self.select_tab("Tekst")
        propose = p.get_by_role("button", name="Dopasuj do wokalu")
        propose.click()
        expect(p.get_by_text("Przesunięcie tekstu o 600 ms później.")).to_be_visible()
        p.get_by_role("button", name="Odrzuć propozycje").click()
        expect(p.get_by_label("Początek 1", exact=True)).to_have_value("0.25")
        propose.click()
        p.get_by_role("button", name="Zastosuj czasy słów").click()
        expect(p.get_by_label("Początek 3", exact=True)).to_have_value("3.33")
        self.assertEqual(self.puts, [])
        p.get_by_role("button", name="Zapisz tekst", exact=True).click()
        expect(p.get_by_text("Zapisano tekst karaoke.")).to_be_visible()
        self.assertAlmostEqual(self.puts[0]["words"][1]["start"], 1.86)

    def test_preview_choices_are_not_rebuilt_when_the_playhead_moves(self):
        p = self.page
        self.words = [{"line": i, "text": f"pomiar-{i}", "start": start, "end": start + .32}
                      for i, start in enumerate([.25, 1.26, 2.73])]
        self.events["vocals"] = [(w["start"] + .6, w["end"] + .6, 8500) for w in self.words]
        self.open()
        self.select_tab("Tekst")
        p.get_by_role("button", name="Dopasuj do wokalu").click()
        expect(p.get_by_label("Propozycje czasów").locator("option")).to_have_count(3)
        p.evaluate("""() => {
          window.formats = 0;
          const slice = String.prototype.slice;
          String.prototype.slice = function(...args) {
            if (args[1] === 20 && this.startsWith("pomiar-")) window.formats++;
            return slice.apply(this, args);
          };
        }""")
        p.get_by_label("Pozycja odtwarzania").fill("1")
        expect(p.get_by_label("Pozycja odtwarzania")).to_have_value("1")
        self.assertEqual(p.evaluate("window.formats"), 0)

    def test_soft_onset(self):
        self.events["vocals"] = [(1, 1.5, lambda t: 6000 * min(1, t / .1))]
        self.open()
        p = self.page
        self.select_tab("Tekst")
        p.get_by_role("button", name="Dopasuj do wokalu").click()
        p.get_by_role("button", name="Zastosuj czasy słów").click(timeout=3000)
        self.assertAlmostEqual(float(p.get_by_label("Początek 1", exact=True).input_value()), 1, delta=.03)

    def test_guitar_pattern(self):
        p = self.page
        self.open_songbook()
        p.get_by_role("button", name="Rozpoznaj bicie").click(timeout=3000)
        grid = p.get_by_role("region", name="Bicie gitarowe")
        beats = grid.get_by_role("button")
        expect(beats).to_have_count(8)
        expect(beats.nth(2)).to_contain_text("↓")
        expect(beats.nth(2)).to_have_accessible_name("2: w dół, akcent")
        expect(beats.nth(3)).to_contain_text("↑")
        expect(beats.nth(4)).to_contain_text("–")
        p.get_by_label("Pozycja odtwarzania").fill("0.78")
        expect(beats.nth(3)).to_have_attribute("aria-current", "true")
        beats.nth(3).click()
        expect(beats.nth(3)).to_contain_text("↓")
        p.get_by_label("Instrument śpiewnika").select_option("piano")
        p.get_by_label("Instrument śpiewnika").select_option("guitar")
        expect(beats.nth(3)).to_contain_text("↓", timeout=2000)
        p.get_by_label("Pozycja odtwarzania").fill("2.1")
        expect(grid).to_contain_text("Takt 2")
        expect(grid).to_contain_text("Brak wyraźnych uderzeń")
        p.get_by_label("Pozycja odtwarzania").fill("0.78")
        expect(beats.nth(3)).to_contain_text("↓")
        self.assertTrue(grid.evaluate("el => el.scrollWidth <= el.clientWidth"))

    def test_strumming_follows_tempo_change_and_truncated_bar(self):
        p = self.page
        self.select_tab("Próba")
        p.get_by_text("Rytm i metronom", exact=True).click()
        p.get_by_label("BPM utworu", exact=True).fill("100")
        playhead = p.get_by_label("Pozycja odtwarzania", exact=True)
        playhead.fill("0.5")
        p.get_by_role("button", name="Dodaj zmianę w miejscu odtwarzania").click()
        tempo = p.get_by_label("Tempo zmiany 1 (BPM)")
        tempo.fill("120")
        tempo.blur()
        self.open_songbook()
        p.get_by_role("button", name="Rozpoznaj bicie").click()
        grid = p.get_by_role("region", name="Bicie gitarowe")
        slots = grid.get_by_role("button")
        expect(grid).to_contain_text("Takt 2 · 4/4 · 120 BPM")
        expect(slots.first).to_have_attribute("aria-current", "true")
        expect(slots.first).to_have_accessible_name("1: w dół, akcent")
        playhead.fill("0.75")
        expect(slots.nth(1)).to_have_attribute("aria-current", "true")
        expect(slots.nth(1)).to_contain_text("↑")
        slots.nth(1).click()
        playhead.fill("0.49")
        expect(grid).to_contain_text("Takt 1 · 4/4 · 100 BPM")
        expect(slots.nth(1)).to_have_attribute("aria-current", "true")
        expect(slots.nth(1)).to_contain_text("–")
        expect(slots.nth(2)).to_be_disabled()
        playhead.fill("2.5")
        expect(grid).to_contain_text("Takt 3 · 4/4 · 120 BPM")
        expect(slots.first).to_have_attribute("aria-current", "true")
        expect(slots.nth(6)).to_be_disabled()
        playhead.fill("0.75")
        expect(slots.nth(1)).to_contain_text("↓")

    def test_strumming_edits_reset_on_tempo_map_changes_only(self):
        p = self.page
        self.select_tab("Próba")
        p.get_by_text("Rytm i metronom", exact=True).click()
        self.open_songbook()
        p.get_by_role("button", name="Rozpoznaj bicie").click()
        first = p.get_by_role("region", name="Bicie gitarowe").get_by_role("button").first
        reset = p.get_by_role("button", name="Przywróć wykryte bicie")
        first.click()
        self.select_tab("Próba")
        p.get_by_label("Metronom", exact=True).check()
        self.select_tab("Tekst")
        expect(reset).to_be_enabled()
        p.get_by_label("Pozycja odtwarzania", exact=True).fill("1")
        self.select_tab("Próba")
        p.get_by_role("button", name="Dodaj zmianę w miejscu odtwarzania").click()
        self.select_tab("Tekst")
        expect(reset).to_be_disabled()
        for label, value in (("Tempo zmiany 1 (BPM)", "100"), ("Czas zmiany 1 (s)", "0.9")):
            first.click()
            expect(reset).to_be_enabled()
            self.select_tab("Próba")
            field = p.get_by_label(label)
            field.fill(value)
            field.blur()
            self.select_tab("Tekst")
            expect(reset).to_be_disabled()
        first.click()
        self.select_tab("Próba")
        p.get_by_role("button", name="Usuń zmianę tempa 1").click()
        self.select_tab("Tekst")
        expect(reset).to_be_disabled()
        expect(first).to_contain_text("–")

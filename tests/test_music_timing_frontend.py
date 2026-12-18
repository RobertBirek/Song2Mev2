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

    def test_vocal_boundaries(self):
        p = self.page
        p.get_by_role("button", name="Karaoke", exact=True).click()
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
        p.get_by_role("button", name="Karaoke", exact=True).click()
        p.get_by_role("button", name="Dopasuj do wokalu").click()
        expect(p.get_by_text("Brak pewnych zmian czasu.")).to_be_visible()

    def test_shared_delay_can_be_reviewed_and_rejected_before_save(self):
        self.words = [{"line": i, "text": str(i), "start": start, "end": start + .32}
                      for i, start in enumerate([.25, 1.26, 2.73])]
        self.events["vocals"] = [(w["start"] + .6, w["end"] + .6, 8500) for w in self.words]
        self.open()
        p = self.page
        p.get_by_role("button", name="Karaoke", exact=True).click()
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

    def test_soft_onset(self):
        self.events["vocals"] = [(1, 1.5, lambda t: 6000 * min(1, t / .1))]
        self.open()
        p = self.page
        p.get_by_role("button", name="Karaoke", exact=True).click()
        p.get_by_role("button", name="Dopasuj do wokalu").click()
        p.get_by_role("button", name="Zastosuj czasy słów").click(timeout=3000)
        self.assertAlmostEqual(float(p.get_by_label("Początek 1", exact=True).input_value()), 1, delta=.03)

    def test_guitar_pattern(self):
        p = self.page
        p.get_by_role("button", name="Śpiewnik", exact=True).click()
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

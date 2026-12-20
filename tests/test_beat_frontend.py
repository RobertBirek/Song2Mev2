import io
import math
import struct
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class BeatTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        page = self.page = browser.new_page()
        page.set_default_timeout(20000)
        page.route("**/api/**", lambda route: route.fulfill(json=[]))
        page.route("**/api/projects", lambda route: route.fulfill(json=[{
            "id": "beat", "name": "Beat.wav", "status": "ready", "stem_count": 4,
            "mix": {"start": 1, "end": 4, "tracks": {}},
        }]))

        def stem(route):
            audio = io.BytesIO()
            with wave.open(audio, "wb") as target:
                target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
                if route.request.url.endswith("/drums"):
                    samples = bytearray(44100 * 2 * 8)
                    for start in range(4410, 44100 * 8, 26460):
                        samples[start * 2:start * 2 + 800] = struct.pack("<h", 8000) * 400
                    target.writeframes(samples)
                elif route.request.url.endswith("/vocals"):
                    target.writeframes(b"".join(struct.pack("<h", round(8000 * math.sin(math.tau * 440 * i / 44100)))
                                                for i in range(44100)) * 8)
                else:
                    target.writeframes(bytes(44100 * 2 * 8))
            route.fulfill(body=audio.getvalue(), content_type="audio/wav")

        page.route("**/api/projects/beat/stems/*", stem)
        page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        page.get_by_role("button", name="Otwórz", exact=True).first.click()
        page.get_by_label("Solo: Wokal").click()
        self.mix = page.get_by_role("tab", name="Miks", exact=True)
        self.practice = page.get_by_role("tab", name="Próba", exact=True)
        self.practice.click()

    def test_snap_bar(self):
        page = self.page
        page.get_by_text("Rytm i metronom", exact=True).click()
        snap = page.get_by_label("Przyciągaj A–B do taktów")
        self.assertTrue(snap.is_visible())
        self.assertFalse(snap.is_checked())
        page.get_by_label("Metrum utworu").select_option("3")
        page.get_by_label("Początek taktu (s)").fill("0.25")
        snap.check()
        a, b, _ = page.locator(".loop button").all()

        def seek(time):
            page.get_by_label("Pozycja odtwarzania").evaluate("""(el, time) => {
                Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, time);
                el.dispatchEvent(new Event('input',{bubbles:true}));
            }""", time)

        def bounds():
            with page.expect_request("**/beat/mix") as request:
                page.get_by_role("button", name="Zapisz miks", exact=True).click()
            mix = request.value.post_data_json
            return [mix["start"], mix["end"]]

        seek(1.6)
        a.click()
        b.click()
        self.assertEqual(bounds(), [1.75, 4])
        seek(7.99)
        b.click()
        self.assertEqual(bounds(), [1.75, 8])
        snap.uncheck()
        seek(1.6)
        a.click()
        self.assertAlmostEqual(bounds()[0], 1.6, places=2)
        self.mix.click()
        page.get_by_label("Cofnij zmianę miksu").click()
        self.assertEqual(bounds(), [1.75, 8])

    def test_detect_beat_and_follow_slowed_playback(self):
        page = self.page
        panel = page.get_by_text("Rytm i metronom", exact=True)
        self.assertTrue(panel.is_visible())
        panel.click()
        page.get_by_role("button", name="Wykryj BPM").click()
        expect(page.get_by_label("BPM utworu", exact=True)).to_have_value("100", timeout=10000)
        self.assertAlmostEqual(float(page.get_by_label("Początek taktu (s)").input_value()), 0.1, delta=0.015)
        self.mix.click()
        self.assertEqual(page.locator(".beat-grid").count(), 4)
        self.practice.click()
        page.get_by_role("button", name="Podwój BPM").click()
        expect(page.get_by_label("BPM utworu", exact=True)).to_have_value("200")
        expect(page.get_by_role("button", name="Podwój BPM")).to_be_disabled()
        page.get_by_role("button", name="Podziel BPM przez dwa").click()
        expect(page.get_by_label("BPM utworu", exact=True)).to_have_value("100")
        expect(page.get_by_label("Początek taktu (s)")).to_have_value("0.1")
        page.get_by_label("Tempo ćwiczeń", exact=True).select_option("0.75")
        page.get_by_label("Metronom", exact=True).check()
        page.evaluate("""() => {
            const start = AudioBufferSourceNode.prototype.start;
            window.clicks = [];
            AudioBufferSourceNode.prototype.start = function(at, offset, ...args) {
              if (this.buffer?.sampleRate === 8000) {
                const data = this.buffer.getChannelData(0);
                for (let i=0;i<data.length;i++) if (Math.abs(data[i]) > .01) {
                  window.clicks.push([i/8000, this.playbackRate.value, offset]); i+=500;
                }
              }
              return start.call(this, at, offset, ...args);
            };
        }""")
        page.get_by_role("button", name="Odtwórz", exact=True).click()
        page.wait_for_function("window.clicks.length > 3")
        first, second = page.evaluate("window.clicks.slice(0,2)")
        self.assertAlmostEqual((second[0] - first[0]) / first[1], 0.8, places=3)
        self.assertEqual(first[2], 0)

    def test_export_tempo_and_pitch_for_fragment(self):
        page = self.page
        page.get_by_label("Tempo ćwiczeń", exact=True).select_option("0.75")
        page.get_by_label("Transpozycja odsłuchu", exact=True).select_option("2")
        page.get_by_role("tab", name="Eksport", exact=True).click()
        option = page.get_by_label("Eksportuj z tempem i tonacją odsłuchu")
        self.assertTrue(option.is_visible())
        option.check()
        with page.expect_download(timeout=30000) as downloaded:
            page.get_by_role("button", name="Pobierz A–B").click()
        with wave.open(str(downloaded.value.path())) as output:
            self.assertEqual(output.getnframes(), 44100 * 4)
            output.setpos(44100)
            samples = struct.unpack("<88200h", output.readframes(44100))[::2]
            crossings = sum(a < 0 <= b for a, b in zip(samples, samples[1:]))
            self.assertAlmostEqual(crossings, 494, delta=4)

    def test_fractional_beat_period_keeps_first_hit_at_zero(self):
        page = self.page
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            samples = bytearray(44100 * 2 * 24)
            for hit in range(52):
                start = round(hit * 44100 * 60 / 128)
                samples[start * 2:start * 2 + 800] = struct.pack("<h", 8000) * 400
            target.writeframes(samples)
        self.detect(data, len(samples))
        self.assertEqual(page.get_by_label("BPM utworu", exact=True).input_value(), "128")
        self.assertEqual(page.get_by_label("Początek taktu (s)").input_value(), "0")

    def test_quieter_subdivisions_do_not_double_tempo(self):
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", ""))
            samples = bytearray(44100 * 2 * 15)
            for hit in range(39):
                start = round((.137 + hit * 30 / 79.5) * 44100)
                amplitude = 2000 if hit % 2 else 8000
                samples[start * 2:start * 2 + 800] = struct.pack("<h", amplitude) * 400
            target.writeframes(samples)
        self.detect(data, len(samples))
        expect(self.page.get_by_label("BPM utworu", exact=True)).to_have_value("79.5")
        expect(self.page.get_by_label("Początek taktu (s)")).to_have_value("0.137")

    def test_tempo_changes_save_restore_snap_and_click(self):
        page = self.page
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", ""))
            samples = bytearray(44100 * 2 * 24)
            for start, step in [(0, .6), (12, .5)]:
                for i in range(round(12 / step)):
                    at = round((start + i * step) * 44100) * 2
                    samples[at:at + 800] = struct.pack("<h", 8000) * 400
            target.writeframes(samples)
        page.on("dialog", lambda dialog: dialog.accept())
        self.detect(data, len(samples))
        page.get_by_role("button", name="Wykryj zmiany tempa").click()
        at = page.get_by_label("Czas zmiany 1 (s)")
        tempo = page.get_by_label("Tempo zmiany 1 (BPM)")
        expect(at).to_have_value("12")
        expect(tempo).to_have_value("120")
        expect(page.get_by_label("BPM utworu", exact=True)).to_have_value("100")
        page.get_by_label("Metronom", exact=True).check()
        page.get_by_label("Przyciągaj A–B do taktów").check()
        page.get_by_label("Pozycja odtwarzania").fill("14.2")
        page.locator(".loop button").nth(1).click()
        with page.expect_request("**/beat/mix") as request:
            page.get_by_role("button", name="Zapisz miks", exact=True).click()
        mix = request.value.post_data_json
        self.assertEqual(mix["rhythm"]["changes"], [{"at": 12, "bpm": 120}])
        self.assertEqual(mix["end"], 14)
        page.get_by_text("Zapisano ustawienia miksu.").wait_for()
        page.route("**/api/projects", lambda r: r.fulfill(json=[{
            "id": "beat", "name": "Beat.wav", "status": "ready", "stem_count": 4, "mix": mix,
        }]))
        page.reload(wait_until="domcontentloaded")
        page.get_by_role("button", name="Otwórz", exact=True).first.click()
        self.practice.click()
        page.get_by_text("Rytm i metronom", exact=True).click()
        expect(page.get_by_label("Metronom", exact=True)).to_be_checked()
        expect(at).to_have_value("12")
        page.evaluate("""() => {
            const start = AudioBufferSourceNode.prototype.start;
            window.clicks = [];
            AudioBufferSourceNode.prototype.start = function(...args) {
              if (this.buffer?.sampleRate === 8000) {
                const data = this.buffer.getChannelData(0);
                for (let i=0;i<data.length;i++) if (Math.abs(data[i]) > .01) {
                  window.clicks.push(i/8000); i+=500;
                }
              }
              return start.apply(this, args);
            };
        }""")
        page.get_by_role("button", name="Odtwórz", exact=True).click()
        page.wait_for_function("window.clicks.length >= 44")
        clicks = page.evaluate("window.clicks")
        self.assertEqual(len(clicks), 44)
        self.assertAlmostEqual(clicks[20] - clicks[19], .6, places=3)
        self.assertAlmostEqual(clicks[21] - clicks[20], .5, places=3)
        page.get_by_role("button", name="Pauza", exact=True).click()
        tempo.fill("135")
        tempo.blur()
        expect(tempo).to_have_value("135")
        page.get_by_role("button", name="Usuń zmianę tempa 1").click()
        expect(tempo).to_have_count(0)
        for expected in ("135", "120"):
            self.mix.click()
            page.get_by_label("Cofnij zmianę miksu").click()
            self.practice.click()
            expect(tempo).to_have_value(expected)

    def detect(self, data, size):
        page = self.page
        silent = io.BytesIO()
        with wave.open(silent, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(size))
        page.route("**/api/projects/beat/stems/*", lambda route: route.fulfill(
            body=(data if route.request.url.endswith("/drums") else silent).getvalue(), content_type="audio/wav"))
        page.reload(wait_until="domcontentloaded")
        page.get_by_role("button", name="Otwórz", exact=True).first.click()
        self.practice.click()
        page.get_by_text("Rytm i metronom", exact=True).click()
        page.get_by_role("button", name="Wykryj BPM").click()

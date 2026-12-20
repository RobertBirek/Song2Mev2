import io
import math
import struct
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class VocalCoachTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        p = self.page = browser.new_page()
        # 2–8 s of the source at 75% lasts eight seconds. Leave a gap
        # before each of four phrases, then sing the last two a tone higher.
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 4))
            for freq in [220, 220, 220 * 2 ** (2/12), 220 * 2 ** (2/12)]:
                target.writeframes(bytes(16538 * 2))
                target.writeframes(b"".join(struct.pack("<h", round(9000 * math.sin(math.tau * freq * i / 44100)))
                                            for i in range(49612)))
        p.route("**/api/**", lambda r: r.fulfill(json=[]))
        p.route("**/api/projects", lambda r: r.fulfill(json=[
            {"id": "test", "name": "Śpiew.wav", "status": "ready", "stem_count": 2, "mix": None}]))
        p.route("**/api/projects/test/stems/*", lambda r: r.fulfill(body=data.getvalue(), content_type="audio/wav"))
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        # Existing takes use database version 1. Never record a real microphone.
        p.evaluate("""() => new Promise((resolve, reject) => {
          const req = indexedDB.open('song2me-takes', 1);
          req.onupgradeneeded = () => req.result.createObjectStore('takes');
          req.onsuccess = () => {
            const tx = req.result.transaction('takes','readwrite');
            for (const name of ['Czysto','Za wysoko','Za nisko','Cisza','Spóźnione','Gitara']) {
              const samples = new Float32Array(44100*8);
              for (let i=0; i<samples.length; ++i) {
                const t = i/44100 + 0.1 - (name==='Spóźnione'?0.24:0);
                if (name==='Cisza' || t<0 || t>=8 || t%2<0.5) continue;
                const error = t<4 ? 0 : name==='Za wysoko'?1:name==='Za nisko'?-1:0;
                const freq = 220*2**(((t>=4?2:0)+3+error)/12);
                samples[i] = 0.3*Math.sin(2*Math.PI*freq*t);
              }
              tx.objectStore('takes').add({name,start:2,end:8,tempo:0.75,semitones:3,shift:100,
                gain:1,latency:0,samples,part:name==='Gitara'?'guitar':'vocals'},['test',name,name]);
            }
            tx.oncomplete=()=>{req.result.close();resolve()};tx.onabort=reject;
          };
        })""")

    def test_low_transposed_voice_and_early_entry(self):
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(7056 * 2))
            for freq in [110, 82.4]:
                target.writeframes(b"".join(struct.pack("<h", round(9000 * math.sin(math.tau * freq * i / 44100)))
                                            for i in range(44100)))
        self.page.route("**/api/projects/test/stems/*", lambda r: r.fulfill(body=data.getvalue(), content_type="audio/wav"))
        self.page.evaluate("""() => new Promise((resolve, reject) => {
          const req = indexedDB.open('song2me-takes');
          req.onsuccess = () => {
            const tx = req.result.transaction('takes','readwrite');
            const samples = new Float32Array(95256);
            for (let i=3528; i<samples.length; ++i) {
              const freq = (i<51156?110:82.4)*2**(-5/12);
              samples[i] = 0.3*Math.sin(2*Math.PI*freq*i/44100);
            }
            tx.objectStore('takes').add({name:'Bas',start:0,end:2.16,tempo:1,semitones:-5,shift:0,
              gain:1,latency:0,samples,part:'vocals'},['test','Bas','Bas']);
            tx.oncomplete=()=>{req.result.close();resolve()};tx.onabort=reject;
          };
        })""")
        self.open()
        self.assess("Bas")
        for label in ["Pokrycie", "Rytm wejść"]:
            with self.subTest(label=label):
                self.assertGreaterEqual(float(self.dialog.get_by_label(label, exact=True).inner_text().strip("%")), 95)

    def open(self):
        p = self.page
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        self.dialog = p.get_by_role("dialog", name="Nagraj partię")
        self.analyze = self.dialog.get_by_role("button", name="Oceń śpiew", exact=True)

    def choose(self, name):
        self.dialog.get_by_role("button", name=name, exact=True).click()
        expect(self.dialog.get_by_label("Nazwa podejścia")).to_have_value(name)

    def assess(self, name):
        self.choose(name)
        self.assertEqual(self.dialog.get_by_role("region", name="Wynik śpiewu").count(), 0)
        self.assertTrue(self.analyze.is_visible())
        self.analyze.click()
        expect(self.dialog.get_by_role("img", name="Melodia oryginału i nagrania")).to_be_visible(timeout=15000)

    def test_pitch_timing_and_history(self):
        self.open()
        p = self.page
        self.assess("Czysto")
        results = self.dialog.get_by_role("region", name="Wynik śpiewu")
        for label in ["Intonacja", "Rytm wejść", "Pokrycie"]:
            self.assertGreaterEqual(float(results.get_by_label(label, exact=True).inner_text().strip("%")), 95)
        self.assess("Spóźnione")
        self.assertLess(float(results.get_by_label("Rytm wejść", exact=True).inner_text().strip("%")), 25)
        self.assess("Za nisko")
        expect(results.get_by_text("Za nisko", exact=False).first).to_be_visible()
        p.set_viewport_size({"width": 320, "height": 844})
        self.assertTrue(self.dialog.evaluate("el=>el.scrollWidth<=el.clientWidth"))
        history = self.dialog.get_by_role("region", name="Historia postępów")
        expect(history.get_by_role("listitem")).to_have_count(3)
        p.reload(wait_until="domcontentloaded")
        self.open()
        expect(history.get_by_role("listitem")).to_have_count(3)
        p.once("dialog", lambda dialog: dialog.accept())
        self.dialog.get_by_label("Usuń podejście: Czysto").click()
        expect(history.get_by_role("listitem")).to_have_count(2)

    def test_inaccurate_phrase_maps_to_source_loop(self):
        self.open()
        self.assess("Za wysoko")
        p = self.page
        results = self.dialog.get_by_role("region", name="Wynik śpiewu")
        self.assertAlmostEqual(float(results.get_by_label("Intonacja", exact=True).inner_text().strip("%")), 50, delta=5)
        expect(results.get_by_text("Za wysoko", exact=False).first).to_be_visible()
        results.get_by_role("button", name="Ćwicz w pętli").first.click()
        expect(self.dialog).to_have_count(0, timeout=15000)
        expect(p.get_by_role("tab", name="Próba", exact=True)).to_have_attribute("aria-selected", "true")
        expect(p.get_by_role("button", name="Pętla A–B", exact=True)).to_have_attribute("aria-pressed", "true")
        start = float(p.get_by_label("Pozycja odtwarzania").input_value())
        self.assertGreaterEqual(start, 4.5)
        self.assertLess(start, 5.7)
        expect(p.get_by_label("Tempo ćwiczeń", exact=True)).to_have_value("0.75")
        expect(p.get_by_label("Transpozycja odsłuchu", exact=True)).to_have_value("3")

    def test_no_grade_for_silence_guitar_or_stale_alignment(self):
        self.open()
        self.choose("Gitara")
        self.assertEqual(self.analyze.count(), 0)
        self.choose("Cisza")
        self.assertTrue(self.analyze.is_visible())
        self.analyze.click()
        expect(self.dialog.get_by_text("Za mało wspólnego śpiewu", exact=False)).to_be_visible()
        self.assertEqual(self.dialog.get_by_role("region", name="Wynik śpiewu").count(), 0)
        self.assess("Czysto")
        self.dialog.get_by_label("Korekta nagrania (ms)").fill("-100")
        expect(self.dialog.get_by_role("region", name="Wynik śpiewu")).to_have_count(0)

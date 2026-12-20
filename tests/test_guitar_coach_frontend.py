import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class GuitarCoachTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        p = self.page = browser.new_page()
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(bytes(8000 * 2 * 10))
        p.route("**/api/**", lambda r: r.fulfill(json=[]))
        p.route("**/api/projects", lambda r: r.fulfill(json=[
            {"id": "test", "name": "Gitara.wav", "status": "ready", "stem_count": 2, "mix": None}]))
        p.route("**/stems/*", lambda r: r.fulfill(body=data.getvalue(), content_type="audio/wav"))
        p.route("**/test/harmony", lambda r: r.fulfill(json={"key": "C", "changes": [
            {"time": 0, "chord": "C"}, {"time": 3.5, "chord": "G"},
            {"time": 5, "chord": ""}, {"time": 6.5, "chord": "Am7"}]}))
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        # 2–8 s, tempo 75%, +2 semitones: D → A → unmarked → Bm7.
        p.evaluate("""() => new Promise((resolve, reject) => {
          const req = indexedDB.open('song2me-takes', 1);
          req.onupgradeneeded = () => req.result.createObjectStore('takes');
          req.onsuccess = () => {
            const tx = req.result.transaction('takes','readwrite');
            for (const name of ['Dobrze','Późno','Pomyłka','Cisza','Solo','Fragment','Bas','Powrót','Długi']) {
              const samples = new Float32Array(44100*8);
              for (let i=0; i<samples.length; ++i) {
                const t = i/44100 + 0.3;
                if (name==='Cisza' || t>=8 || (name==='Fragment' && t>=2)) continue;
                if (name==='Bas') {
                  for(let k=1;k<=5;k++) samples[i]+=0.18*Math.sin(2*Math.PI*82.407*k*t)/Math.sqrt(k);
                  continue;
                }
                const notes = name==='Solo' ? [45] :
                  name==='Długi' ? (t<5?[50,57,62,66]:[45,52,57,61,64]) :
                  name==='Powrót' && t>=4 ? (t<4.85?[45,52,57,61,64]:[50,57,62,66]) :
                  t<(name==='Późno'?2.4:2) ? [50,57,62,66] :
                  t<4 ? (name==='Pomyłka'?[45,52,57,60,64]:[45,52,57,61,64]) :
                  t<6 ? [40,47,52,55,59,64] : [47,50,57,59,66];
                for (const n of notes) {
                  const phase=2*Math.PI*440*2**((n-69)/12)*t;
                  samples[i]+=0.09*(Math.sin(phase)+0.4*Math.sin(2*phase)+0.14*Math.sin(3*phase));
                }
              }
              tx.objectStore('takes').add({name,start:2,end:8,tempo:0.75,semitones:2,shift:300,
                gain:1,latency:0,samples,part:'guitar'},['test',name,name]);
            }
            tx.oncomplete=()=>{req.result.close();resolve()};tx.onabort=reject;
          };
        })""")
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        self.dialog = p.get_by_role("dialog", name="Nagraj partię")
        self.results = self.dialog.get_by_role("region", name="Wynik gry")

    def assess(self, name):
        self.dialog.get_by_role("button", name=name, exact=True).click()
        expect(self.dialog.get_by_label("Nazwa podejścia")).to_have_value(name)
        expect(self.results).to_have_count(0)
        button = self.dialog.get_by_role("button", name="Oceń grę")
        self.assertTrue(button.is_visible())
        button.click()

    def test_chords_shift_seventh_and_timing(self):
        self.assess("Dobrze")
        expect(self.results.get_by_label("Akordy", exact=True)).to_have_text("100%", timeout=15000)
        expect(self.results.get_by_label("Zmiany", exact=True)).to_have_text("100%")
        expect(self.results).to_contain_text("Bm7")
        self.assess("Późno")
        expect(self.results.get_by_label("Zmiany", exact=True)).to_have_text("0%")
        expect(self.results).to_contain_text("Za późno")
        expect(self.dialog.get_by_role("region", name="Historia postępów").get_by_role("listitem")).to_have_count(2)
        self.dialog.get_by_label("Korekta nagrania (ms)").fill("0")
        expect(self.results).to_have_count(0)

    def test_wrong_minor_and_practice(self):
        self.assess("Pomyłka")
        expect(self.results).to_contain_text("Zagrano Am zamiast A", timeout=15000)
        self.page.set_viewport_size({"width": 320, "height": 780})
        self.assertTrue(self.dialog.evaluate("el=>el.scrollWidth<=el.clientWidth"))
        self.results.get_by_role("button", name="Ćwicz w pętli").first.click()
        expect(self.dialog).to_have_count(0, timeout=15000)
        expect(self.page.locator(".loop button").last).to_have_attribute("aria-pressed", "true")
        self.assertTrue(2 <= float(self.page.get_by_label("Pozycja odtwarzania").input_value()) < 3.5)
        self.page.get_by_role("tab", name="Próba", exact=True).click()
        expect(self.page.get_by_label("Tempo ćwiczeń", exact=True)).to_have_value("0.75")
        expect(self.page.get_by_label("Transpozycja odsłuchu", exact=True)).to_have_value("2")

    def test_unknown_reference_and_missing_guitar(self):
        for name in ["Cisza", "Solo"]:
            self.assess(name)
            expect(self.dialog.get_by_text("Za mało rozpoznanych akordów", exact=False)).to_be_visible(timeout=15000)
            expect(self.results).to_have_count(0)
        self.assess("Fragment")
        expect(self.results).to_be_visible()
        self.assertLess(float(self.results.get_by_label("Pokrycie").inner_text().strip("%")), 40)
        self.page.route("**/test/harmony", lambda r: r.fulfill(body="null", content_type="application/json"))
        self.assess("Dobrze")
        expect(self.dialog.get_by_text("Zapisz akordy", exact=False)).to_be_visible()

    def test_single_low_string_with_harmonics(self):
        self.page.route("**/test/harmony", lambda r: r.fulfill(json={"changes": [{"time": 0, "chord": "D"}]}))
        self.assess("Bas")
        expect(self.dialog.get_by_text("Za mało rozpoznanych akordów", exact=False)).to_be_visible(timeout=5000)

    def test_late_return_counts_in_score(self):
        self.page.route("**/test/harmony", lambda r: r.fulfill(json={"changes": [
            {"time": 0, "chord": "C"}, {"time": 3.5, "chord": "G"}, {"time": 5, "chord": "C"}]}))
        self.assess("Powrót")
        expect(self.results.get_by_label("Zmiany", exact=True)).to_have_text("50%")
        expect(self.results).to_contain_text("Za późno")

    def test_loop_targets_mistake_inside_long_chord(self):
        self.page.route("**/test/harmony", lambda r: r.fulfill(json={"changes": [{"time": 0, "chord": "C"}]}))
        self.assess("Długi")
        expect(self.results).to_contain_text("Zagrano A zamiast D")
        self.results.get_by_role("button", name="Ćwicz w pętli").first.click()
        expect(self.dialog).to_have_count(0, timeout=15000)
        self.assertTrue(4.5 < float(self.page.get_by_label("Pozycja odtwarzania").input_value()) < 5.75)

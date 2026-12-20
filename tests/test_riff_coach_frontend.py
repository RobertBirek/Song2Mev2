import io
import json
import subprocess
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class RiffCoachTest(unittest.TestCase):
    def test_adaptive_tempo(self):
        output = subprocess.check_output(["node", "--input-type=module", "-e", """
            import { nextTempo } from './web/src/riffProgress.ts';
            const step = (pitch, rhythm, tempo = .8, signal = true) =>
              Math.round(100 * nextTempo(tempo, {pitch, rhythm, total:100}, signal));
            console.log(JSON.stringify([
              [step(69,100),step(100,70),step(90,95),step(99,91)],
              [step(0,0,.8,false),step(100,0,.6),step(100,100,1)]
            ]));
        """])
        tempos, limits = json.loads(output)
        self.assertEqual(tempos, [70, 80, 80, 90])
        self.assertEqual(limits, [80, 60, 100])

    def test_low_bass_wrong_pitch_missing_note_and_microphone_release(self):
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(bytes(8000 * 2 * 5))
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.add_init_script("""
              window.loops = [];
              const start = AudioBufferSourceNode.prototype.start;
              AudioBufferSourceNode.prototype.start = function(...args) {
                if (this.loop) {
                  const entry = {a: this.loopStart, b: this.loopEnd, ended: false};
                  this.addEventListener("ended", () => entry.ended = true);
                  loops.push(entry);
                }
                return start.apply(this, args);
              };
              window.AudioContext = class extends AudioContext {
                constructor(...args) { super(...args); window.audio = this; }
              };
              navigator.mediaDevices.getUserMedia = async () => {
                const out = audio.createMediaStreamDestination();
                for (const [time, hz] of [[0.38, 41.203], [1.32, 55]]) {
                  const tone = audio.createOscillator();
                  tone.frequency.value = hz;
                  tone.connect(out);
                  tone.start(audio.currentTime + time);
                  tone.stop(audio.currentTime + time + 0.32);
                }
                window.mic = out.stream.getAudioTracks()[0];
                return out.stream;
              };
            """)
            page.route("**/api/projects", lambda r: r.fulfill(json=[{
                "id": "test", "name": "Bas.wav", "status": "ready", "stem_count": 4,
            }]))
            page.route("**/stems/*", lambda r: r.fulfill(body=data.getvalue(), content_type="audio/wav"))
            page.route("**/fragments", lambda r: r.fulfill(json=[
                {"id": "riff", "name": "Zwrotka", "start": 1, "end": 4},
            ]))
            page.route("**/riffs/bass", lambda r: r.fulfill(json={"notes": [
                {"time": 1.32, "duration": 0.3, "pitch": 28, "string": 4, "fret": 0},
                {"time": 2.12, "duration": 0.3, "pitch": 35, "string": 3, "fret": 2},
                {"time": 3.2, "duration": 0.3, "pitch": 33, "string": 3, "fret": 0},
            ]}))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).click()
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_text("Zapisane fragmenty", exact=True).click()
            page.get_by_role("button", name="Zwrotka", exact=True).click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_role("button", name="Trener riffu", exact=True).click(timeout=4000)
            dialog = page.get_by_role("dialog", name="Trener riffu")
            self.assertTrue(page.evaluate("!window.mic"))
            start = dialog.get_by_role("button", name="Nagraj próbę")
            dialog.get_by_label("Dopasuj tempo do wyniku").check(timeout=2500)
            start.click()
            expect(dialog).to_contain_text("Trafione wysokości: 1 z 3", timeout=25000)
            expect(dialog).to_contain_text("2 półtony za nisko")
            expect(dialog).to_contain_text("Brak nuty")
            expect(dialog).to_contain_text("Kolejna próba: 90%")
            expect(dialog.get_by_role("button", name="Zatrzymaj pętlę")).to_be_visible(timeout=3000)
            loops = page.evaluate("loops")
            self.assertEqual(len(loops), 4)
            for loop in loops:
                self.assertLessEqual(1, loop["a"])
                self.assertLess(loop["a"], 2.12)
                self.assertGreater(loop["b"], 2.42)
                self.assertLess(loop["b"], 4)
            dialog.get_by_role("button", name="Zatrzymaj pętlę").click()
            page.wait_for_function("loops.every(l => l.ended)")
            dialog.get_by_role("button", name="Zapętl nutę 3").click()
            page.wait_for_function("loops.length === 8")
            self.assertEqual(page.evaluate("loops.at(-1).b"), 4)
            dialog.get_by_label("Korekta nagrania (ms)").fill("130")
            expect(dialog).to_contain_text("ms za późno")
            dialog.get_by_label("Korekta nagrania (ms)").fill("500")
            expect(dialog).to_contain_text("Trafione wysokości: 0 z 3")
            expect(dialog).to_contain_text("Kolejna próba: 90%")
            dialog.get_by_role("button", name="Powtórz tempo 100%").click()
            expect(dialog).to_contain_text("Kolejna próba: 100%")
            expect(dialog.get_by_role("button", name="Zatrzymaj pętlę")).to_have_count(0)
            self.assertEqual(page.evaluate("mic.readyState"), "ended")
            start.click()
            page.wait_for_function("mic.readyState === 'live'")
            page.keyboard.press("Escape")
            page.wait_for_function("mic.readyState === 'ended'")
            page.get_by_role("tab", name="Próba", exact=True).click()
            expect(page.get_by_label("Tempo ćwiczeń", exact=True)).to_have_value("1")
            page.reload()
            page.get_by_role("button", name="Otwórz", exact=True).click()
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_text("Zapisane fragmenty", exact=True).click()
            page.get_by_role("button", name="Zwrotka", exact=True).click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_role("button", name="Trener riffu", exact=True).click()
            page.set_viewport_size({"width": 568, "height": 320})
            self.assertIn(dialog.evaluate("e => getComputedStyle(e).overflowY"), ("scroll", "auto"))
            dialog.get_by_text("Historia prób (1)", exact=True).click()
            expect(dialog).to_contain_text("0/3")
            clear = dialog.get_by_role("button", name="Wyczyść historię")
            dialog.evaluate("e => e.scrollTop = e.scrollHeight")
            expect(clear).to_be_in_viewport(ratio=1)
            clear.click()
            expect(dialog).to_contain_text("Brak zapisanych wyników")
            dialog.get_by_label("Po próbie zapętl pierwszy błąd z podkładem").uncheck()
            start.click()
            expect(dialog).to_contain_text("Trafione wysokości: 1 z 3", timeout=25000)
            self.assertEqual(page.evaluate("loops.length"), 0)
            expect(dialog).to_contain_text("Historia prób (1)")
            browser.close()

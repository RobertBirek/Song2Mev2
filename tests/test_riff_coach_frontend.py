import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class RiffCoachTest(unittest.TestCase):
    def test_low_bass_wrong_pitch_missing_note_and_microphone_release(self):
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(bytes(8000 * 2 * 5))
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.add_init_script("""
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
            page.get_by_text("Zapisane fragmenty", exact=True).click()
            page.get_by_role("button", name="Zwrotka", exact=True).click()
            page.get_by_role("button", name="Nuty i tabulatura", exact=True).click()
            page.get_by_role("button", name="Trener riffu", exact=True).click(timeout=4000)
            dialog = page.get_by_role("dialog", name="Trener riffu")
            self.assertTrue(page.evaluate("!window.mic"))
            start = dialog.get_by_role("button", name="Nagraj próbę")
            start.click()
            expect(dialog).to_contain_text("Trafione wysokości: 1 z 3", timeout=25000)
            expect(dialog).to_contain_text("2 półtony za nisko")
            expect(dialog).to_contain_text("Brak nuty")
            dialog.get_by_label("Korekta nagrania (ms)").fill("130")
            expect(dialog).to_contain_text("ms za późno")
            dialog.get_by_label("Korekta nagrania (ms)").fill("500")
            expect(dialog).to_contain_text("Trafione wysokości: 0 z 3")
            self.assertEqual(page.evaluate("mic.readyState"), "ended")
            start.click()
            page.wait_for_function("mic.readyState === 'live'")
            page.keyboard.press("Escape")
            page.wait_for_function("mic.readyState === 'ended'")
            browser.close()

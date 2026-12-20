import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class PracticeTest(unittest.TestCase):
    def test_leaving_studio_cancels_pending_practice_start(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 2 * 4))

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.add_init_script("""
                const addModule = AudioWorklet.prototype.addModule;
                AudioWorklet.prototype.addModule = async function (...args) {
                    await new Promise(resolve => window.resumeAudioInit = resolve);
                    return addModule.apply(this, args);
                };
            """)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "stem_count": 4,
                "mix": {"start": 1, "end": 1.5, "tracks": {}},
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(
                body=audio.getvalue(), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_text("Drabinka tempa", exact=True).click()
            page.get_by_role("button", name="Rozpocznij ćwiczenie").click()
            page.wait_for_function("typeof window.resumeAudioInit === 'function'")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("button", name="Studio", exact=True).click()
            page.evaluate("window.resumeAudioInit()")
            expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_enabled(timeout=8000)
            browser.close()

    def test_karaoke_follows_a_scheduled_tempo_change_without_a_new_frame(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.goto("http://127.0.0.1:5173/?karaoke-display=practice-test")
            page.evaluate("""() => {
                const channel = new BroadcastChannel('song2me-karaoke-practice-test');
                const now = Date.now();
                Date.now = () => now;
                const clock = now - 3500;
                const send = () => channel.postMessage({
                    title: 'Ćwiczenie', duration: 10, position: 0, playing: true, sentAt: clock,
                    loop: [0, 1.5], tempo: 0.6,
                    practice: { clock, start: 0, end: 1.5, legs: [
                        { at: 0, position: 0, tempo: 0.6 },
                        { at: 2.5, position: 0, tempo: 1 },
                    ] },
                    words: [{ text: 'Stare', start: 0.5, end: 0.8, line: 0 },
                            { text: 'Zgodne', start: 0.87, end: 1.4, line: 0 }],
                });
                setTimeout(send, 100);
            }""")
            expect(page.locator(".karaoke-active")).to_have_text("Zgodne")
            browser.close()

    def test_tempo_steps_after_three_full_loops_without_counting_a_seek(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 2 * 4))

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(8000)
            page.add_init_script("""
                const start = OscillatorNode.prototype.start;
                window.countInClicks = [];
                OscillatorNode.prototype.start = function (at) {
                    window.countInClicks.push(at);
                    return start.call(this, at);
                };
            """)
            page.route("**/api/projects", lambda route: route.fulfill(json=[{
                "id": "test", "name": "Test.wav", "status": "ready", "stem_count": 4,
                "mix": {"start": 1, "end": 1.5, "tracks": {}},
            }]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(
                body=audio.getvalue(), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_text("Drabinka tempa", exact=True).click()
            expect(page.get_by_role("button", name="Rozpocznij ćwiczenie")).to_be_visible(timeout=2000)
            page.evaluate("""() => {
                const observer = new MutationObserver(() => {
                    if (document.querySelector('[aria-label="Postęp ćwiczenia"]')?.textContent.endsWith('Powtórki: 1')) {
                        observer.disconnect();
                        document.querySelector('button[aria-label="Pauza"]').click();
                    }
                });
                observer.observe(document.querySelector('main'), { subtree: true, childList: true, characterData: true });
            }""")
            page.get_by_role("button", name="Rozpocznij ćwiczenie").click()
            progress = page.get_by_role("status", name="Postęp ćwiczenia")
            expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_enabled(timeout=8000)
            expect(progress).to_contain_text("60%")
            expect(progress).to_contain_text("Powtórki: 1")
            page.get_by_label("Pozycja odtwarzania").fill("1.45")
            expect(progress).to_contain_text("Powtórki: 1")
            elapsed = page.evaluate("""() => new Promise(resolve => {
                const started = performance.now();
                const observer = new MutationObserver(() => {
                    if (document.querySelector('[aria-label="Postęp ćwiczenia"]')?.textContent.includes('60% · Powtórki: 2')) {
                        observer.disconnect();
                        clearTimeout(timeout);
                        resolve(performance.now() - started);
                    }
                });
                const timeout = setTimeout(() => { observer.disconnect(); resolve(-1); }, 8000);
                observer.observe(document.querySelector('main'), { subtree: true, childList: true, characterData: true });
                document.querySelector('button[aria-label="Odtwórz"]').click();
            })""")
            self.assertGreater(elapsed, 700)
            expect(progress).to_contain_text("65% · Powtórki: 3")
            page.get_by_label("Odlicz cztery uderzenia").check()
            page.get_by_role("button", name="Rozpocznij ćwiczenie").click()
            expect(progress).to_contain_text("Odliczanie")
            expect(page.get_by_label("Pozycja odtwarzania")).to_have_value("1")
            clicks = page.evaluate("window.countInClicks")
            self.assertEqual(len(clicks), 4)
            for left, right in zip(clicks, clicks[1:]):
                self.assertAlmostEqual(right - left, 60 / 120 / 0.6)
            expect(progress).not_to_contain_text("Odliczanie", timeout=15000)
            # The live playhead may still be within the 50 ms minimum loop length.
            page.get_by_role("button", name="Pauza", exact=True).click()
            page.get_by_label("Pozycja odtwarzania").fill("1.02")
            page.get_by_role("button", name="B 0:01", exact=True).click()
            expect(progress).to_be_visible()
            page.get_by_label("Pozycja odtwarzania").fill("1.25")
            page.get_by_role("button", name="B 0:01", exact=True).click()
            expect(progress).to_have_count(0)
            browser.close()

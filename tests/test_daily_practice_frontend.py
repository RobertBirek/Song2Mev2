import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class DailyPracticeTest(unittest.TestCase):
    def test_daily_plan(self):
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(bytes(8000 * 2 * 6))
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.route("**/api/projects", lambda r: r.fulfill(json=[{
                "id": "test", "name": "Solo.wav", "status": "ready", "stem_count": 6,
            }]))
            page.route("**/fragments", lambda r: r.fulfill(json=[
                {"id": "a", "name": "Intro", "start": 1, "end": 2},
                {"id": "b", "name": "Refren", "start": 2, "end": 3},
            ]))
            page.route("**/stems/*", lambda r: r.fulfill(body=data.getvalue(), content_type="audio/wav"))
            page.route("**/riffs/*", lambda r: r.fulfill(json={"notes": []}))
            page.goto("http://127.0.0.1:5173/")
            show = page.get_by_role("button", name="Ćwiczenia", exact=True)
            show.click()
            plan = page.get_by_role("region", name="Plan na 15 minut")
            expect(plan).to_contain_text("Trener riffu", timeout=3500)
            page.evaluate("""() => {
              for (const [id,start,pitch] of [['a',1,10], ['b',2,5], ['deleted',3,1]]) {
                localStorage.setItem(`song2me:riff-results:v1:test:${id}:bass:${start}:${start+1}`,
                  JSON.stringify([pitch,10,10].map((p,i) => ({id:String(i),date:100-i,tempo:.8,
                    semitones:0,total:10,pitch:p,rhythm:10}))));
              }
            }""")
            page.reload()
            page.evaluate("""() => {
              const original = window.fetch;
              window.loads = 0;
              window.fetch = async (...args) => {
                if (String(args[0]).endsWith('/fragments')) {
                  window.loads++;
                  await new Promise(resolve => window.finish = resolve);
                }
                return original(...args);
              };
            }""")
            show.click()
            page.wait_for_function("window.loads === 1", timeout=5000)
            with page.expect_response("**/api/projects"):
                page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            page.evaluate("window.finish()")
            items = plan.get_by_role("article")
            expect(items).to_have_count(2)
            self.assertEqual(page.evaluate("window.loads"), 1)
            expect(items.first).to_contain_text("Refren")
            expect(items.first).to_contain_text("Opanowane tempo: 80%")
            seconds = items.evaluate_all("rows => rows.map(row => Number(row.dataset.seconds))")
            self.assertEqual(sum(seconds), 900)
            items.first.get_by_role("button", name="Ćwicz").click()
            expect(page.get_by_role("combobox", name="Instrument", exact=True)).to_have_value("bass")
            expect(page.get_by_label("Pozycja odtwarzania", exact=True)).to_have_value("2")
            page.add_init_script("Object.defineProperty(window, 'localStorage', { get() {throw Error()} })")
            page.reload()
            show.click()
            expect(plan).to_contain_text("Trener riffu")
            browser.close()

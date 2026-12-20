import io
import json
import subprocess
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


def mock_studio(page, *, previous_project=False):
    data = io.BytesIO()
    with wave.open(data, "wb") as target:
        target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        target.writeframes(bytes(8000 * 2 * 6))
    page.route("**/api/**", lambda r: r.fulfill(json=[]))
    projects = [{"id": "test", "name": "Solo.wav", "status": "ready", "stem_count": 6}]
    if previous_project:
        projects.insert(0, {"id": "warmup", "name": "Rozgrzewka.wav", "status": "ready", "stem_count": 4})
    page.route("**/api/projects", lambda r: r.fulfill(json=projects))
    page.route("**/fragments", lambda r: r.fulfill(json=[
        {"id": "a", "name": "Intro", "start": 1, "end": 2},
        {"id": "b", "name": "Refren", "start": 2, "end": 3},
    ]))
    page.route("**/stems/*", lambda r: r.fulfill(body=data.getvalue(), content_type="audio/wav"))
    page.route("**/riffs/*", lambda r: r.fulfill(json={"notes": []}))


def open_delayed_loop(page, *, playing=False, previous_project=False):
    mock_studio(page, previous_project=previous_project)
    page.add_init_script("""
      localStorage.setItem("song2me:riff-results:v1:test:b:bass:2:3", JSON.stringify([
        {id:"x",date:1,tempo:.9,semitones:0,total:10,pitch:4,rhythm:9}
      ]));
      const addModule = AudioWorklet.prototype.addModule;
      AudioWorklet.prototype.addModule = async function(...args) {
        await new Promise((resolve, reject) => {
          window.resumeAudioInit = resolve;
          window.failAudioInit = () => reject(new Error("Błąd modułu tempa"));
        });
        return addModule.apply(this, args);
      };
    """)
    page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
    page.get_by_role("button", name="Otwórz", exact=True).first.click()
    page.get_by_role("button", name="Tryb sceniczny").wait_for()
    if previous_project:
        expect(page.get_by_role("heading", name="Rozgrzewka", exact=True)).to_be_visible()
    page.get_by_role("tab", name="Próba", exact=True).click()
    if playing:
        page.get_by_role("button", name="Odtwórz", exact=True).click()
    page.get_by_role("button", name="Ćwiczenia", exact=True).click()
    page.get_by_role("button", name="Ćwicz w pętli · 75%").click()
    page.wait_for_function("typeof window.resumeAudioInit === 'function'")


class DailyPracticeTest(unittest.TestCase):
    def test_open_plan_follows_another_tabs_attempts_and_clear(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context()
            page, other = context.new_page(), context.new_page()
            for tab in (page, other):
                mock_studio(tab)
                tab.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            add = """trial => {
              const key = "song2me:riff-results:v1:test:b:bass:2:3";
              localStorage.setItem(key, JSON.stringify([trial, ...JSON.parse(localStorage.getItem(key) || "[]")]));
            }"""
            attempt = dict(id="old", date=1, tempo=.9, semitones=0, total=10, pitch=4, rhythm=9)
            other.evaluate(add, attempt)
            page.get_by_role("button", name="Ćwiczenia", exact=True).click()
            plan = page.get_by_role("region", name="Plan na 15 minut")
            expect(plan).to_contain_text("Ćwicz w pętli · 75%")
            other.evaluate(add, dict(attempt, id="new", date=2, semitones=-2, pitch=8))
            expect(plan).to_contain_text("Transpozycja: -2")
            expect(plan).to_contain_text("Ćwicz w pętli · 90%")
            other.evaluate("localStorage.clear()")
            expect(plan).to_contain_text("Trener riffu")
            expect(plan.get_by_role("article")).to_have_count(0)
            browser.close()

    def test_only_reliable_attempts_and_confirmed_improvement_change_tempo(self):
        output = subprocess.check_output(["node", "--input-type=module", "-e", """
            import { dailyPlan, readResults } from './web/src/riffProgress.ts';
            const trial = {id:"a", date:20, tempo:.75, semitones:0, total:10, pitch:10, rhythm:10};
            const previous = {...trial, id:"b", date:10};
            function plan(...rows) {
              globalThis.localStorage = {getItem: () => JSON.stringify(rows)};
              const results = readResults("test");
              const block = dailyPlan([{results}])[0];
              return block ? [block.tempo, block.mastered, block.seconds] : null;
            }
            console.log(JSON.stringify([
              plan({...trial,total:0}, {...trial,tempo:2}, {...trial,pitch:11}, {...trial,rhythm:-1},
                {...trial, date:-1}, {...trial, total:1.5}, {...trial,semitones:7}, {...trial,pitch:0,rhythm:0}),
              plan(trial, trial),
              plan(trial, {...previous,semitones:2}),
              plan(trial, {...previous,total:9,pitch:9,rhythm:9}),
              plan(trial, {...previous,tempo:.8}),
              plan(trial, previous),
              plan(previous, {...trial,rhythm:6}),
              plan({...trial,tempo:.6,pitch:4}),
              plan({...trial,tempo:.7,rhythm:7}),
              plan({...trial,tempo:.9,pitch:9}, {...previous,tempo:.9}),
              plan({...trial,tempo:1}, {...previous,tempo:1})
            ]));
        """])
        self.assertEqual(json.loads(output), [
            None, [.75, 0, 900], [.75, 0, 900], [.75, 0, 900], [.75, 0, 900],
            [.9, .75, 900], [.6, 0, 900], [.6, 0, 900], [.6, 0, 900], [.9, 0, 900], [1, 1, 900],
        ])

    def test_trend_and_loop_follow_bass_guitar_bass_for_the_same_fragment(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 320, "height": 640})
            mock_studio(page)
            page.add_init_script("""
              const best = {date:5, id:"last", tempo:.9, semitones:2, total:10, pitch:9, rhythm:4};
              localStorage.setItem("song2me:riff-results:v1:test:b:guitar:2:3", JSON.stringify([
                best, {...best,id:"faster",date:4,tempo:1}, {...best,id:"other",date:3,semitones:1},
                {...best,id:"changed",date:2,total:12}, {...best,id:"old",date:1,pitch:8,rhythm:6}
              ]));
              localStorage.setItem("song2me:riff-results:v1:test:b:bass:2:3",
                JSON.stringify([{...best, tempo:1, semitones:-1, pitch:10, rhythm:10}]));
              window.beats = [];
              const click = OscillatorNode.prototype.start;
              OscillatorNode.prototype.start = function(at) {
                beats.push(at);
                return click.call(this, at);
              };
              window.loops = [];
              const start = AudioBufferSourceNode.prototype.start;
              AudioBufferSourceNode.prototype.start = function(...args) {
                if (this.loop) loops.push([this.loopStart,this.loopEnd,this.playbackRate.value,args[1]]);
                return start.apply(this,args);
              };
            """)
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Otwórz", exact=True).click()
            page.get_by_role("button", name="Tryb sceniczny").wait_for()
            page.get_by_role("button", name="Ćwiczenia", exact=True).click()
            items = page.get_by_role("region", name="Plan na 15 minut").get_by_role("article")
            expect(items).to_have_count(2)
            expect(items.first).to_contain_text("Gitara")
            expect(items.first).to_contain_text("Wysokość 90% (+10 p.p.)")
            expect(items.first).to_contain_text("Rytm 40% (−20 p.p.)")
            expect(items.first).to_contain_text("Popracuj nad rytmem")
            expect(items.last).to_contain_text("Brak porównywalnej próby")
            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
            for label, instrument, tempo, key in [
                ("Bas", "bass", 1, "-1"), ("Gitara", "guitar", .75, "2"), ("Bas", "bass", 1, "-1"),
            ]:
                item = items.filter(has_text=label)
                expect(item).to_contain_text("Refren")
                item.get_by_role("button", name=f"Ćwicz w pętli · {int(tempo * 100)}%").click()
                expect(page.get_by_role("tab", name="Nuty", exact=True)).to_have_attribute("aria-selected", "true")
                expect(page.get_by_role("combobox", name="Instrument", exact=True)).to_have_value(instrument)
                pause = page.get_by_role("button", name="Pauza", exact=True)
                expect(pause).to_be_focused()
                expect(pause).to_be_in_viewport(ratio=1)
                beats = page.evaluate("beats.splice(0)")
                self.assertEqual(len(beats), 4)
                self.assertAlmostEqual(beats[1] - beats[0], 60 / 120 / tempo)
                self.assertEqual(page.evaluate("loops.splice(0)"), [[2, 3, tempo, 2]] * 6)
                page.keyboard.press("Space")
                expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_focused()
                page.get_by_role("tab", name="Próba", exact=True).click()
                expect(page.get_by_label("Tempo ćwiczeń", exact=True)).to_have_value(str(tempo))
                expect(page.get_by_label("Transpozycja odsłuchu", exact=True)).to_have_value(key)
                page.get_by_text("Zapisane fragmenty", exact=True).click()
                page.get_by_role("button", name="Wznów ćwiczenie: Refren", exact=True).click()
                expect(page.get_by_role("combobox", name="Instrument", exact=True)).to_have_value(instrument)
                page.get_by_role("button", name="Ćwiczenia", exact=True).click()
            browser.close()

    def test_pause_during_tempo_preparation_prevents_a_late_restart(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            open_delayed_loop(page, playing=True)
            page.get_by_role("button", name="Pauza", exact=True).click()
            expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_enabled()
            page.evaluate("window.resumeAudioInit()")
            tempo = page.get_by_label("Tempo ćwiczeń", exact=True)
            expect(tempo).to_be_enabled()
            expect(page.get_by_role("tab", name="Próba", exact=True)).to_have_attribute("aria-selected", "true")
            expect(page.locator(".play-button")).to_have_attribute("aria-label", "Odtwórz")
            expect(tempo).to_have_value("1")
            expect(page.get_by_role("button", name="Pętla A–B", exact=True)).to_have_attribute("aria-pressed", "false")
            browser.close()

    def test_loaded_project_offers_cancellation_of_only_the_pending_loop(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            open_delayed_loop(page, previous_project=True)
            title = page.get_by_role("heading", name="Solo", exact=True)
            expect(title).to_be_visible()
            expect(page.get_by_role("button", name="Anuluj wczytywanie")).to_have_count(0)
            expect(page.get_by_role("progressbar", name="Wczytywanie ścieżek")).to_have_count(0)
            cancel = page.get_by_role("button", name="Anuluj przygotowanie ćwiczenia")
            cancel.click()
            expect(cancel).to_have_count(0)
            page.evaluate("window.resumeAudioInit()")
            expect(page.get_by_role("button", name="Tryb sceniczny", exact=True)).to_be_enabled()
            expect(page.get_by_role("tab", name="Miks", exact=True)).to_have_attribute("aria-selected", "true")
            page.get_by_role("tab", name="Próba", exact=True).click()
            tempo = page.get_by_label("Tempo ćwiczeń", exact=True)
            expect(tempo).to_be_enabled()
            expect(tempo).to_have_value("1")
            expect(title).to_be_visible()
            expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_enabled()
            expect(page.get_by_role("button", name="Pętla A–B", exact=True)).to_have_attribute("aria-pressed", "false")
            browser.close()

    def test_tempo_failure_is_shown_only_for_an_active_exercise(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for cancelled in (False, True):
                with self.subTest(cancelled=cancelled):
                    page = browser.new_page()
                    open_delayed_loop(page)
                    if cancelled:
                        page.get_by_role("button", name="Anuluj przygotowanie ćwiczenia").click()
                    page.evaluate("window.failAudioInit()")
                    expect(page.get_by_label("Tempo ćwiczeń", exact=True)).to_be_enabled()
                    expect(page.get_by_role("tab", name="Próba", exact=True)).to_have_attribute("aria-selected", "true")
                    expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_enabled()
                    alert = page.get_by_role("alert")
                    if cancelled:
                        expect(alert).to_have_count(0)
                    else:
                        expect(alert).to_contain_text("Błąd modułu tempa")
                    page.close()
            browser.close()

    def test_leaving_during_tempo_preparation_cancels_loop_start(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            open_delayed_loop(page)
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.evaluate("window.resumeAudioInit()")
            expect(page.get_by_role("heading", name="Twoje projekty")).to_be_visible()
            expect(page.get_by_label("Tempo ćwiczeń", exact=True)).to_have_count(0)
            page.get_by_role("button", name="Studio", exact=True).click()
            expect(page.get_by_label("Tempo ćwiczeń", exact=True)).to_be_enabled()
            expect(page.get_by_role("tab", name="Próba", exact=True)).to_have_attribute("aria-selected", "true")
            expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_enabled()
            expect(page.get_by_label("Tempo ćwiczeń", exact=True)).to_have_value("1")
            browser.close()

    def test_daily_plan(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            mock_studio(page)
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
            expect(items.first).to_contain_text("Popracuj nad wysokością")
            expect(items.last).to_contain_text("Ćwicz w pętli · 90%")
            seconds = items.evaluate_all("rows => rows.map(row => Number(row.dataset.seconds))")
            self.assertEqual(sum(seconds), 900)
            items.first.get_by_role("button", name="Ćwicz").click()
            expect(page.get_by_role("tab", name="Nuty", exact=True)).to_have_attribute("aria-selected", "true")
            expect(page.get_by_role("combobox", name="Instrument", exact=True)).to_have_value("bass")
            expect(page.get_by_label("Pozycja odtwarzania", exact=True)).to_have_value("2")
            page.get_by_role("tab", name="Próba", exact=True).click()
            expect(page.get_by_label("Tempo ćwiczeń", exact=True)).to_have_value("0.75")
            page.add_init_script("Object.defineProperty(window, 'localStorage', { get() {throw Error()} })")
            page.reload()
            show.click()
            expect(plan).to_contain_text("Trener riffu")
            browser.close()

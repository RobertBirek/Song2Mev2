import io
import math
import struct
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class RecordingTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        p = self.page = browser.new_page()
        p.add_init_script("""
          window.mics = [];
          window.AudioContext = class extends AudioContext {
            constructor(...args) { super(...args); window.audio = this; }
          };
          navigator.mediaDevices.getUserMedia = async () => {
            const osc = audio.createOscillator(), out = audio.createMediaStreamDestination();
            osc.frequency.value = 440;
            osc.connect(out);
            osc.start();
            mics.push(out.stream.getAudioTracks()[0]);
            return out.stream;
          };
        """)
        data = io.BytesIO()
        with wave.open(data, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(b"".join(struct.pack("<h", round(5000 * math.sin(math.tau * 220 * i / 8000)))
                                        for i in range(8000)) * 5)
        p.route("**/api/**", lambda r: r.fulfill(json=[]))
        p.route("**/api/projects", lambda r: r.fulfill(json=[{
            "id": "test", "name": "Próba.wav", "status": "ready", "stem_count": 2,
            "mix": {"start": 1, "end": 3, "tracks": {}},
        }]))
        p.route("**/api/projects/test/stems/*", lambda r: r.fulfill(body=data.getvalue(), content_type="audio/wav"))
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        self.open()

    def open(self):
        p = self.page
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        p.get_by_label("Wycisz: Wokal").wait_for()
        record = p.get_by_role("button", name="Nagraj partię", exact=True)
        self.assertTrue(record.is_visible())
        record.click()
        self.panel = p.get_by_role("dialog", name="Nagraj partię")
        self.start = self.panel.get_by_role("button", name="Rozpocznij nagrywanie")

    def test_fragment_capture_comparison_storage_and_download(self):
        p, d = self.page, self.panel
        self.assertEqual(p.evaluate("mics.length"), 0)
        d.get_by_label("Zakres nagrania").select_option("fragment")
        self.start.click()
        save = d.get_by_role("button", name="Zapisz podejście")
        expect(save).to_be_enabled(timeout=20000)
        self.assertEqual(p.evaluate("mics.map(m=>m.readyState)"), ["ended"])
        d.get_by_label("Nazwa podejścia").fill("Refren pierwszy")
        d.get_by_label("Korekta nagrania (ms)").fill("100")
        save.click()
        expect(d.get_by_text("Zapisano na tym urządzeniu.", exact=True)).to_be_visible()
        p.reload(wait_until="domcontentloaded")
        self.open()
        d = self.panel
        d.get_by_role("button", name="Refren pierwszy", exact=True).click()
        expect(d.get_by_label("Korekta nagrania (ms)")).to_have_value("100")
        with p.expect_download() as downloaded:
            d.get_by_role("button", name="Pobierz nagranie WAV").click()
        with wave.open(str(downloaded.value.path())) as output:
            self.assertEqual(output.getnframes(), 88200)
            samples = struct.unpack("<176400h", output.readframes(88200))[::2]
            self.assertEqual(max(map(abs, samples[:4300])), 0)
            tone = samples[22050:66150]
            self.assertAlmostEqual(sum(a < 0 <= b for a, b in zip(tone, tone[1:])), 440, delta=6)
        d.get_by_role("button", name="Odsłuchaj podejście").click()
        original = d.get_by_role("button", name="Partia oryginalna")
        original.click()
        expect(original).to_have_attribute("aria-pressed", "true")
        d.get_by_role("button", name="Moja partia").click()
        expect(original).to_have_attribute("aria-pressed", "false")
        self.assertEqual(p.evaluate("mics.length"), 0)

    def test_close_releases_late_permission(self):
        p = self.page
        p.evaluate("""() => {
          const mic = navigator.mediaDevices.getUserMedia;
          navigator.mediaDevices.getUserMedia = () => new Promise(resolve => window.allow = () => resolve(mic()));
        }""")
        self.start.click()
        p.wait_for_function("!!window.allow")
        self.panel.get_by_role("button", name="Zamknij nagrywanie").click()
        expect(self.panel).to_have_count(0)
        p.evaluate("allow()")
        p.wait_for_function("mics[0]?.readyState === 'ended'")
        expect(p.get_by_role("button", name="Odtwórz", exact=True)).to_be_enabled()

    def test_denial_can_retry_then_stop_early(self):
        p = self.page
        p.evaluate("""() => {
          const mic = navigator.mediaDevices.getUserMedia;
          navigator.mediaDevices.getUserMedia = async () => {
            navigator.mediaDevices.getUserMedia = mic;
            throw new DOMException('Denied','NotAllowedError');
          };
        }""")
        self.start.click()
        expect(self.panel.get_by_role("alert")).to_contain_text("mikrofon")
        self.start.click()
        p.wait_for_function("document.querySelector('dialog progress')?.value > 0.4")
        stop = self.panel.get_by_role("button", name="Zakończ nagrywanie")
        stop.click()
        expect(self.panel.get_by_role("button", name="Pobierz nagranie WAV")).to_be_enabled()
        self.assertEqual(p.evaluate("mics[0].readyState"), "ended")

    def test_microphone_is_released_if_page_is_hidden_by_navigation(self):
        self.start.click()
        self.page.wait_for_function("document.querySelector('dialog progress')?.value > 0.2")
        self.page.evaluate("window.dispatchEvent(new Event('pagehide'))")
        self.page.wait_for_function("mics[0].readyState === 'ended'")
        expect(self.start).to_be_enabled()

    def test_comparison_replaces_voice_even_with_soloed_backing(self):
        p = self.page
        self.panel.get_by_role("button", name="Zamknij nagrywanie").click()
        expect(self.panel).to_have_count(0)
        p.get_by_label("Solo: Podkład").click()
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        self.start.click()
        play = self.panel.get_by_role("button", name="Odsłuchaj podejście")
        expect(play).to_be_enabled(timeout=20000)
        p.evaluate("""() => {
            const connect = AudioNode.prototype.connect;
            window.outputs = [];
            AudioNode.prototype.connect = function(target, ...args) {
              if (this instanceof GainNode && target === window.audio.destination) {
                const analyser = audio.createAnalyser();
                connect.call(this, analyser);
                outputs.push(analyser);
              }
              return connect.call(this,target,...args);
            };
            window.peaks = () => outputs.map(node => {
              const samples = new Float32Array(node.fftSize);
              node.getFloatTimeDomainData(samples);
              return Math.max(...samples);
            });
        }""")
        play.click()
        p.wait_for_function("peaks().some(v => v > 0.7)")
        self.panel.get_by_role("button", name="Partia oryginalna").click()
        p.wait_for_function("Math.max(...peaks()) < 0.5")
        self.assertGreater(max(p.evaluate("peaks()")), 0.25)

    def test_notice_does_not_discard_recording(self):
        p = self.page
        p.add_init_script("""
          Object.defineProperty(document, 'hidden', { value: true });
          window.Notification = class {
            static permission = 'granted';
            static async requestPermission() { return 'granted'; }
            constructor() { window.notice = this; }
            close() {}
          };
        """)
        project = {"id": "test", "name": "Próba.wav", "status": "running", "stem_count": 2, "mix": None}
        p.route("**/api/projects", lambda r: r.fulfill(json=[project]))
        p.reload(wait_until="domcontentloaded")
        p.get_by_role("button", name="Projekty", exact=True).click()
        p.get_by_text("Separacja w toku", exact=True).wait_for()
        p.get_by_role("button", name="Włącz powiadomienia").click()
        project["status"] = "ready"
        p.wait_for_function("!!window.notice")
        self.open()
        self.start.click()
        p.wait_for_function("document.querySelector('dialog progress')?.value > 0.2")
        p.evaluate("window.notice.onclick()")
        expect(self.panel).to_be_visible(timeout=1500)

    def test_guitar_uses_separated_other_in_comparison_project(self):
        p = self.page
        p.route("**/api/projects", lambda r: r.fulfill(json=[{
            "id": "test", "name": "Próba.wav", "status": "ready", "stem_count": 16, "mix": None,
        }]))
        p.reload(wait_until="domcontentloaded")
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        self.panel.get_by_role("combobox", name="Partia", exact=True).select_option("guitar")
        p.evaluate("""() => {
          window.levels = [];
          const connect = AudioBufferSourceNode.prototype.connect;
          AudioBufferSourceNode.prototype.connect = function(target,...args) {
            if (target instanceof GainNode) levels.push(target.gain.value);
            return connect.call(this,target,...args);
          };
        }""")
        self.start.click()
        p.wait_for_function("levels.length===16")
        levels = p.evaluate("levels")
        self.assertEqual(levels[3], 0, "A Other contains the original guitar")
        self.assertEqual(levels[7], 0)
        self.assertEqual(levels[13:16], [0, 1, 1], "C Guitar off, Piano and Other on")

    def test_saved_names_stay_distinct_after_removal(self):
        p, d = self.page, self.panel
        d.get_by_label("Zakres nagrania").select_option("fragment")
        for i in [1, 2]:
            self.start.click()
            name = d.get_by_label("Nazwa podejścia")
            expect(name).to_have_value(f"Wokal {i}", timeout=15000)
            d.get_by_role("button", name="Zapisz podejście").click()
            d.get_by_role("button", name=f"Wokal {i}", exact=True).wait_for()
        p.once("dialog", lambda dialog: dialog.accept())
        d.get_by_label("Usuń podejście: Wokal 1").click()
        self.start.click()
        expect(d.get_by_label("Nazwa podejścia")).to_have_value("Wokal 1", timeout=10000)

    def test_slow_take_switch_accounts_for_correction_latency(self):
        p, d = self.page, self.panel
        d.get_by_role("button", name="Zamknij nagrywanie").click()
        p.get_by_label("Tempo ćwiczeń", exact=True).select_option("0.75")
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        d.get_by_label("Zakres nagrania").select_option("fragment")
        self.start.click()
        play = d.get_by_role("button", name="Odsłuchaj podejście")
        expect(play).to_be_enabled(timeout=20000)
        expect(d.get_by_role("heading", name="Wokal · od 0:01 · 2.7 s")).to_be_visible()
        play.click()
        original = d.get_by_role("button", name="Partia oryginalna")
        expect(original).to_be_enabled(timeout=15000)
        p.evaluate("""() => {
          window.fades = [];
          const set = AudioParam.prototype.setTargetAtTime;
          AudioParam.prototype.setTargetAtTime = function(value, at, speed) {
            fades.push(at);
            return set.call(this, value, at, speed);
          };
        }""")
        original.click()
        self.assertGreater(p.evaluate("Math.max(...fades)-Math.min(...fades)"), 0.09)

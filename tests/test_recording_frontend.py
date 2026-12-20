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
        p = self.page = browser.new_context().new_page()
        p.context.add_init_script("""
          window.addEventListener("storage", event => {
            if (window.delayStudio && event.key === "song2me-studio:test") event.stopImmediatePropagation();
          });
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
        self.projects = [{
            "id": "test", "name": "Próba.wav", "status": "ready", "stem_count": 2,
            "mix": {"start": 1, "end": 3, "tracks": {}},
        }]
        p.route("**/api/projects", lambda r: r.fulfill(json=self.projects))
        self.track = data.getvalue()
        p.route("**/api/projects/test/stems/*", lambda r: r.fulfill(body=self.track, content_type="audio/wav"))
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

    def test_offline_practice(self):
        p = self.page
        self.panel.get_by_label("Zamknij nagrywanie").click()
        p.get_by_role("tab", name="Eksport", exact=True).click()
        save = p.get_by_role("button", name="Zapisz do ćwiczeń offline")
        self.assertTrue(save.is_visible())
        save.click()
        expect(p.get_by_role("status").filter(has_text="Miks zapisany")).to_be_visible(timeout=20000)
        self.assertIn("song2me-player-v2", p.evaluate("caches.keys()"))
        p.context.set_offline(True)
        p.reload(wait_until="domcontentloaded")
        expect(p.get_by_role("heading", name="Ćwiczenia offline")).to_be_visible()
        expect(p.get_by_label("Zapisane miksy")).to_have_text("Próba.wav")
        p.set_viewport_size({"width": 320, "height": 720})
        self.assertTrue(p.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        p.locator("audio").evaluate("a=>a.play()")
        p.wait_for_function("document.querySelector('audio').currentTime > 0.1")
        p.get_by_label("Tempo").select_option("0.75")
        self.assertEqual(p.locator("audio").evaluate("a=>a.playbackRate"), 0.75)
        p.get_by_label("Powtarzaj A–B").check()
        p.wait_for_function("document.querySelector('audio').currentTime >= 1")
        p.locator("audio").evaluate("a=>a.currentTime=3.1")
        p.wait_for_function("document.querySelector('audio').currentTime < 2")
        p.on("dialog", lambda d: d.accept())
        p.get_by_role("button", name="Usuń z urządzenia").click()
        expect(p.get_by_text("Brak zapisanych miksów.")).to_be_visible()
        p.reload()
        expect(p.locator("audio")).to_have_count(0)

    def wait_for_studio(self, condition):
        # The controls update before the Web Lock is granted. Reloading while
        # the write is queued can accept the browser's discard warning.
        self.page.wait_for_function(f"""() => {{
          const mix = JSON.parse(localStorage.getItem('song2me-studio:test'));
          return mix && ({condition});
        }}""", timeout=5000)

    def wait_for_studio_writes(self):
        # Queue behind any pending saves before asserting that nothing changed.
        self.page.evaluate("""() => navigator.locks.request(
          'song2me-studio:test', {signal: AbortSignal.timeout(5000)}, () => {}
        )""")

    def studio(self, takes=None):
        p = self.page
        self.panel.get_by_label("Zamknij nagrywanie").click()
        takes = takes or [
            ["Głos", "vocals", 1, 1, 0, 440, 100], ["Rytm", "guitar", 2, .75, 2, 330*2**(2/12), 0],
        ]
        p.evaluate("""takes => new Promise((resolve,reject) => {
          const req=indexedDB.open('song2me-takes');
          req.onerror=()=>reject(req.error);
          req.onsuccess=()=>{
            const db=req.result, tx=db.transaction('takes','readwrite');
            for(const [name,part,start,tempo,semitones,hz,shift,level=.22,spike] of takes){
              const samples=Float32Array.from({length:44100/tempo},(_,i)=>level*Math.sin(2*Math.PI*hz*i/44100));
              if (spike !== undefined) samples[spike] = .98;
              tx.objectStore('takes').add({name,part,start,end:start+1,tempo,semitones,samples,shift,gain:1,latency:0},
                ['test',name,name]);
            }
            tx.oncomplete=()=>{db.close();resolve()};tx.onabort=reject;
          }
        })""", takes)
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        d = self.panel
        d.get_by_role("button", name="Głos", exact=True).wait_for()
        for name, *_ in takes:
            add = d.get_by_role("button", name=f"Dodaj do miksu: {name}")
            self.assertTrue(add.is_visible())
            add.click()
            expect(d.get_by_label(f"Usuń z miksu: {name}")).to_be_visible()
        self.wait_for_studio(f"mix.lanes.length === {len(takes)}")
        return d.get_by_role("region", name="Studio wielościeżkowe")

    def delete_project(self, page):
        def delete(route):
            self.assertEqual(route.request.method, "DELETE")
            self.projects.clear()
            route.fulfill(status=204)

        page.route("**/api/projects/test", delete)
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="Usuń Próba.wav").click()

    def other_tab(self):
        other = self.page.context.new_page()
        other.route("**/api/**", lambda r: r.fulfill(json=[]))
        other.route("**/api/projects", lambda r: r.fulfill(json=self.projects))
        other.goto(self.page.url, wait_until="domcontentloaded")
        return other

    def hold_next_open(self, page, skip=0):
        # Delay one transaction, without locking the other tab's DB.
        page.evaluate("""skip => {
          const open = indexedDB.open.bind(indexedDB);
          indexedDB.open = (...args) => {
            const req = open(...args);
            if (args[0] === 'song2me-takes' && skip-- === 0) {
              indexedDB.open = open;
              req.addEventListener('success', event => {
                event.stopImmediatePropagation();
                window.resumeOpen = () => req.onsuccess(event);
              });
            }
            return req;
          };
        }""", skip)

    keys = """() => new Promise((resolve, reject) => {
      const req = indexedDB.open('song2me-takes');
      req.onerror = () => reject(req.error);
      req.onsuccess = () => {
        const tx = req.result.transaction(['takes', 'scores']);
        const takes = tx.objectStore('takes').getAllKeys();
        const scores = tx.objectStore('scores').getAllKeys();
        tx.oncomplete = () => resolve([takes.result, scores.result]);
        tx.onabort = () => reject(tx.error);
        req.result.close();
      };
    })"""

    def keys_after_cleanup(self, page):
        # Playwright's wait_for_function treats a Promise as truthy even if it resolves to false.
        return page.evaluate(f"""async () => {{
          const read = {self.keys}, deadline = performance.now() + 5000;
          while (true) {{
            const keys = await read();
            if (!keys.flat().some(([project]) => project === 'test') || performance.now() >= deadline) return keys;
            await new Promise(requestAnimationFrame);
          }}
        }}""")

    def hold_save(self, after_write=False):
        p, d = self.page, self.panel
        d.get_by_role("button", name="Głos", exact=True).click()
        d.get_by_label("Nazwa podejścia").fill("Spóźnione")
        self.hold_next_open(p, skip=1 if after_write else 0)
        save = d.get_by_role("button", name="Zapisz podejście")
        save.click()
        p.wait_for_function("!!window.resumeOpen")
        return save

    def test_project_deletion_blocks_late_save_in_another_tab(self):
        p, d = self.page, self.panel
        self.studio()
        save = self.hold_save()
        p.context.add_init_script("delete window.BroadcastChannel")
        other = self.other_tab()
        self.delete_project(other)
        self.assertEqual(self.keys_after_cleanup(other), [[], []])
        p.evaluate("resumeOpen()")
        self.assertEqual(p.evaluate(self.keys), [[], []])
        self.assertIsNone(p.evaluate("localStorage.getItem('song2me-studio:test')"))
        expect(d.get_by_role("alert")).to_contain_text("usunię")
        expect(save).to_have_count(0)
        with p.expect_download() as downloaded:
            d.get_by_role("button", name="Pobierz nagranie WAV").click()
        with wave.open(str(downloaded.value.path())) as output:
            self.assertEqual(output.readframes(4410), bytes(4410 * 4))
        expect(d.get_by_role("button", name="Pobierz surowy WAV")).to_be_enabled()
        p.once("dialog", lambda dialog: dialog.accept())
        d.get_by_label("Zamknij nagrywanie").click()
        expect(p.get_by_role("button", name="Nagraj partię", exact=True)).to_have_count(0)

    def test_project_deletion_recovers_raw_pcm_from_muted_shifted_take(self):
        p, d = self.page, self.panel
        self.studio()
        d.get_by_role("button", name="Głos", exact=True).click()
        expect(d.get_by_label("Korekta nagrania (ms)")).to_have_value("100")
        d.get_by_label("Głośność nagrania").fill("0")
        self.delete_project(self.other_tab())
        expect(d.get_by_role("alert")).to_contain_text("usunię")
        with p.expect_download() as downloaded:
            d.get_by_role("button", name="Pobierz").click()
        with wave.open(str(downloaded.value.path())) as output:
            self.assertEqual((output.getnchannels(), output.getframerate(), output.getnframes()), (2, 44100, 44100))
            samples = struct.unpack("<88200h", output.readframes(44100))
        self.assertEqual(samples[::2], samples[1::2])
        # 440 Hz at gain .22, including both ends that a shift would cut off.
        for i in [25, 44100 - 25]:
            self.assertAlmostEqual(samples[2*i], .22 * 32768 * math.sin(math.tau * 440 * i / 44100), delta=1)

    def fill_storage(self, page):
        script = """
          Storage.prototype.setItem = () => { throw new DOMException('Full', 'QuotaExceededError'); };
        """
        page.add_init_script(script)
        page.evaluate("() => {" + script + "}")

    def test_project_deletion_stops_capture_even_when_local_storage_is_full(self):
        p, d = self.page, self.panel
        other = self.other_tab()
        self.fill_storage(other)
        self.start.click()
        p.wait_for_function("document.querySelector('dialog progress')?.value > 0.2")
        self.delete_project(other)
        expect(d.get_by_role("alert")).to_contain_text("usunię")
        expect(d.get_by_role("button", name="Pobierz nagranie WAV")).to_be_enabled()
        self.assertEqual(p.evaluate("mics[0].readyState"), "ended")
        self.assertEqual(p.evaluate(self.keys), [[], []])

    def test_project_deletion_waits_for_local_cleanup(self):
        p = self.page
        self.studio()
        self.panel.get_by_label("Zamknij nagrywanie").click()
        p.get_by_role("button", name="Projekty", exact=True).click()
        self.hold_next_open(p)
        self.delete_project(p)
        p.wait_for_function("!!window.resumeOpen")
        expect(p.get_by_role("button", name="Usuń Próba.wav")).to_have_count(0)
        expect(p.get_by_role("status").filter(has_text="Usuwanie")).to_be_visible()
        p.evaluate("resumeOpen()")
        expect(p.get_by_role("status").filter(has_text="Usuwanie")).to_have_count(0)
        self.assertEqual(p.evaluate(self.keys), [[], []])

    def test_project_deletion_during_refresh_keeps_updates_to_other_projects(self):
        p = self.page
        self.panel.get_by_label("Zamknij nagrywanie").click()
        p.get_by_role("button", name="Projekty", exact=True).click()
        # A restricted tab must still get the deletion through a storage event.
        p.context.add_init_script("""
          window.BroadcastChannel = class { constructor() { throw new DOMException('Denied', 'SecurityError'); } };
        """)
        other = self.other_tab()
        removed = other.get_by_role("button", name="Usuń Próba.wav")
        expect(removed).to_be_visible()
        response = self.projects + [dict(self.projects[0], id="second", name="Zostaje.wav")]
        held = []
        other.route("**/api/projects", lambda route: held.append(route))
        with other.expect_request("**/api/projects"):
            other.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        self.delete_project(p)
        expect(removed).to_have_count(0)
        held[0].fulfill(json=response)
        expect(other.get_by_role("button", name="Usuń Zostaje.wav")).to_be_visible()
        expect(removed).to_have_count(0)

    def add_other_project_and_scores(self):
        self.page.evaluate("""() => new Promise((resolve, reject) => {
          const req = indexedDB.open('song2me-takes');
          req.onsuccess = () => {
            const tx = req.result.transaction(['takes', 'scores'], 'readwrite');
            const key = ['test', 'Głos', 'Głos'], other = ['test2', 'Głos', 'Głos'];
            const takes = tx.objectStore('takes'), scores = tx.objectStore('scores');
            const get = takes.get(key);
            get.onsuccess = () => takes.add(get.result, other);
            scores.add({pitch: 92}, key);
            scores.add({pitch: 88}, other);
            tx.oncomplete = resolve;
            tx.onabort = () => reject(tx.error);
            req.result.close();
          };
        })""")

    def abort_cleanup(self, page):
        page.evaluate("""() => {
          const remove = IDBObjectStore.prototype.delete;
          IDBObjectStore.prototype.delete = function(key) {
            const result = remove.call(this, key);
            if (this.name === 'takes') this.transaction.abort();
            return result;
          };
        }""")

    def test_full_storage_and_aborted_cleanup_block_late_save_and_retry_on_reload(self):
        p, d = self.page, self.panel
        self.studio()
        self.add_other_project_and_scores()
        before = p.evaluate(self.keys)
        self.hold_save()

        other = self.other_tab()
        expect(other.get_by_role("button", name="Usuń Próba.wav")).to_be_visible()
        self.fill_storage(other)
        self.abort_cleanup(other)
        self.hold_next_open(other)
        self.delete_project(other)
        other.wait_for_function("!!window.resumeOpen")
        expect(d.get_by_role("alert")).to_contain_text("usunię")
        # Only the notification has reached this tab; even the marker write is held.
        p.evaluate("resumeOpen()")
        expect(d.get_by_role("button", name="Pobierz nagranie WAV")).to_be_enabled()
        with self.subTest("save blocked by notification"):
            self.assertEqual(p.evaluate(self.keys), before)
        other.evaluate("resumeOpen()")
        expect(other.get_by_role("button", name="Ponów usuwanie nagrań")).to_be_enabled()
        with self.subTest("cleanup rolled back"):
            self.assertEqual(other.evaluate(self.keys), before)

        p.close()
        other.reload(wait_until="domcontentloaded")
        expected = [["test2", "Głos", "Głos"]]
        self.assertEqual(self.keys_after_cleanup(other), [expected, expected])

    def test_aborted_cleanup_blocks_a_save_that_missed_the_broadcast(self):
        p, d = self.page, self.panel
        p.add_init_script("delete window.BroadcastChannel")
        p.reload(wait_until="domcontentloaded")
        self.open()
        self.studio()
        before = p.evaluate(self.keys)
        save = self.hold_save()
        other = self.other_tab()
        self.fill_storage(other)
        self.abort_cleanup(other)
        self.delete_project(other)
        expect(other.get_by_role("button", name="Ponów usuwanie nagrań")).to_be_enabled()
        p.evaluate("resumeOpen()")
        expect(d.get_by_role("button", name="Pobierz nagranie WAV")).to_be_enabled()
        self.assertEqual(p.evaluate(self.keys), before)
        expect(d.get_by_role("alert")).to_contain_text("usunię")
        expect(save).to_have_count(0)
        expect(self.start).to_have_count(0)
        expect(d.get_by_role("button", name="Pobierz surowy WAV")).to_be_enabled()

    def test_missed_broadcast_does_not_start_a_new_microphone_capture(self):
        p = self.page
        p.add_init_script("delete window.BroadcastChannel")
        p.reload(wait_until="domcontentloaded")
        self.open()
        other = self.other_tab()
        self.fill_storage(other)
        self.abort_cleanup(other)
        self.delete_project(other)
        expect(other.get_by_role("button", name="Ponów usuwanie nagrań")).to_be_enabled()
        self.start.click()
        expect(p.locator(".empty-studio")).to_be_visible(timeout=3500)
        self.assertEqual(p.evaluate("mics.length"), 0)

    def test_deleted_between_write_and_confirmation_keeps_unsaved_wav(self):
        p, d = self.page, self.panel
        p.add_init_script("delete window.BroadcastChannel")
        p.reload(wait_until="domcontentloaded")
        self.open()
        self.studio()
        self.hold_save(after_write=True)
        self.assertIn("Spóźnione", [k[2] for k in p.evaluate(self.keys)[0]])
        other = self.other_tab()
        self.fill_storage(other)
        self.delete_project(other)
        self.assertEqual(self.keys_after_cleanup(other), [[], []])
        p.evaluate("resumeOpen()")
        expect(d.get_by_role("alert")).to_contain_text("usunię", timeout=3000)
        expect(d.get_by_role("button", name="Pobierz surowy WAV")).to_be_enabled()
        expect(d.get_by_role("button", name="Zapisz podejście")).to_have_count(0)

    def test_missing_take_at_confirmation_can_be_saved_again_in_the_same_project(self):
        p, d = self.page, self.panel
        self.studio()
        save = self.hold_save(after_write=True)
        p.evaluate("""() => new Promise((resolve, reject) => {
          const req = indexedDB.open('song2me-takes');
          req.onsuccess = () => {
            const tx = req.result.transaction('takes', 'readwrite');
            const store = tx.objectStore('takes'), keys = store.getAllKeys();
            keys.onsuccess = () => store.delete(keys.result.find(key => key[2] === 'Spóźnione'));
            tx.oncomplete = resolve;
            tx.onabort = () => reject(tx.error);
            req.result.close();
          };
        })""")
        p.evaluate("resumeOpen()")
        expect(save).to_be_enabled()
        expect(d.get_by_role("alert")).to_contain_text("WAV")
        save.click()
        expect(d.get_by_role("button", name="Spóźnione", exact=True)).to_be_visible()

    def test_unavailable_indexeddb_still_allows_in_memory_recording_and_download(self):
        p = self.page
        p.add_init_script("""
          Object.defineProperty(window, 'indexedDB', {
            get() { throw new DOMException('Denied', 'SecurityError'); }
          });
        """)
        p.reload(wait_until="domcontentloaded")
        self.open()
        expect(self.panel.get_by_role("alert")).to_contain_text("WAV")
        self.panel.get_by_label("Zakres nagrania").select_option("fragment")
        self.start.click()
        save = self.panel.get_by_role("button", name="Zapisz podejście")
        expect(save).to_be_enabled(timeout=12000)
        save.click()
        expect(self.panel.get_by_role("alert")).to_contain_text("pamięci")
        with p.expect_download() as downloaded:
            self.panel.get_by_role("button", name="Pobierz nagranie WAV").click()
        with wave.open(str(downloaded.value.path())) as output:
            self.assertEqual(output.getnframes(), 88200)
            self.assertTrue(any(output.readframes(88200)))

    def test_restored_project_allows_new_recordings_but_not_an_old_tabs_save(self):
        old, recovery = self.page, self.panel
        old.add_init_script("delete window.BroadcastChannel")
        old.reload(wait_until="domcontentloaded")
        self.open()
        self.studio()
        self.hold_save()
        restored = self.projects[0]
        other = self.other_tab()
        self.fill_storage(other)
        self.delete_project(other)
        self.assertEqual(self.keys_after_cleanup(other), [[], []])
        self.projects.append(restored)
        self.page = self.other_tab()
        self.page.route("**/api/projects/test/stems/*", lambda r: r.fulfill(body=self.track, content_type="audio/wav"))
        self.open()
        self.panel.get_by_label("Zakres nagrania").select_option("fragment")
        self.start.click()
        save = self.panel.get_by_role("button", name="Zapisz podejście")
        expect(save).to_be_enabled(timeout=12000)
        save.click()
        expect(self.panel.get_by_text("Zapisano na tym urządzeniu.")).to_be_visible()
        self.panel.get_by_role("button", name="Dodaj do miksu: Wokal 1").click()
        expect(self.panel.get_by_label("Usuń z miksu: Wokal 1")).to_be_visible()
        self.wait_for_studio("mix.lanes[0]?.key[2] === 'Wokal 1'")
        session = self.page.evaluate("localStorage.getItem('song2me-studio:test')")
        self.assertIsNotNone(session)
        old.evaluate("resumeOpen()")
        expect(recovery.get_by_role("alert")).to_contain_text("usunię")
        expect(recovery.get_by_role("button", name="Pobierz surowy WAV")).to_be_enabled()
        self.assertEqual([k[2] for k in old.evaluate(self.keys)[0]], ["Wokal 1"])
        self.assertEqual(old.evaluate("localStorage.getItem('song2me-studio:test')"), session)

    def test_second_cleanup_failure_after_reload_still_offers_retry(self):
        p = self.page
        self.studio()
        other = self.other_tab()
        self.fill_storage(other)
        self.abort_cleanup(other)
        self.delete_project(other)
        retry = other.get_by_role("button", name="Ponów usuwanie nagrań")
        expect(retry).to_be_enabled()
        p.close()
        other.add_init_script("""
          const remove = IDBObjectStore.prototype.delete;
          IDBObjectStore.prototype.delete = function(key) {
            const result = remove.call(this, key);
            if (this.name === "takes") {
              IDBObjectStore.prototype.delete = remove;
              this.transaction.abort();
            }
            return result;
          };
        """)
        other.reload(wait_until="domcontentloaded")
        expect(retry).to_be_enabled(timeout=3500)
        retry.click()
        expect(retry).to_have_count(0)
        self.assertEqual(other.evaluate(self.keys), [[], []])

    def test_failed_cleanup_retries_on_reload_and_keeps_other_takes_and_offline_mix(self):
        p = self.page
        self.studio()
        self.panel.get_by_label("Zamknij nagrywanie").click()
        p.get_by_role("tab", name="Eksport", exact=True).click()
        p.get_by_role("button", name="Zapisz do ćwiczeń offline").click()
        expect(p.get_by_role("status").filter(has_text="Miks zapisany")).to_be_visible(timeout=20000)
        p.get_by_role("button", name="Projekty", exact=True).click()
        self.add_other_project_and_scores()
        before = p.evaluate(self.keys)
        self.abort_cleanup(p)
        self.delete_project(p)
        expect(p.get_by_role("alert")).to_contain_text("nagrań")
        self.assertEqual(p.evaluate(self.keys), before)
        p.reload(wait_until="domcontentloaded")
        expected = [["test2", "Głos", "Głos"]]
        self.assertEqual(self.keys_after_cleanup(p), [expected, expected])
        p.get_by_role("button", name="Offline", exact=True).click()
        expect(p.get_by_label("Zapisane miksy")).to_have_text("Próba.wav")

    def test_cancel_studio_export_stops_the_wav_encoder(self):
        studio = self.studio()
        self.page.evaluate("""() => {
          let now = 0;
          performance.now = () => now += 20;
          window.reads = 0;
          const copy = AudioBuffer.prototype.copyFromChannel;
          AudioBuffer.prototype.copyFromChannel = function(...args) {
            if (!window.reads++) {
              const cancel = [...document.querySelectorAll("dialog button")].find(b => b.textContent === "Anuluj");
              cancel.click();
              // Let two more encoding blocks run if cancellation was ignored.
              setTimeout(() => setTimeout(() => setTimeout(() => window.checked = true)), 0);
            }
            return copy.apply(this, args);
          };
        }""")
        export = studio.get_by_role("button", name="Pobierz wykonanie WAV")
        export.click()
        self.page.wait_for_function("window.checked")
        expect(export).to_be_enabled()
        self.assertEqual(self.page.evaluate("window.reads"), 2)

    def export_studio(self, studio):
        with self.page.expect_download(timeout=30000) as downloaded:
            studio.get_by_role("button", name="Pobierz wykonanie WAV").click()
        with wave.open(str(downloaded.value.path())) as output:
            self.assertEqual((output.getnchannels(), output.getframerate()), (2, 44100))
            n = output.getnframes()
            pcm = struct.unpack(f"<{2*n}h", output.readframes(n))
        return pcm[::2], pcm[1::2]

    def split_takes(self, takes):
        studio = self.studio(takes)
        self.panel.get_by_label("Zakres nagrania").select_option("fragment")
        studio.get_by_label("Dodaj podkład").uncheck()
        studio.get_by_label("Panorama: Głos").fill("-1")
        studio.get_by_label("Panorama: Rytm").fill("1")
        self.wait_for_studio("!mix.includeBacking && mix.lanes[0].pan === -1 && mix.lanes[1].pan === 1")
        return studio

    def other_studio(self):
        # A suspended tab may act before its queued storage notification.
        self.page.evaluate("window.delayStudio = true")
        other = self.other_tab()
        other.route("**/api/projects/test/stems/*", lambda r: r.fulfill(body=self.track, content_type="audio/wav"))
        other.get_by_role("button", name="Otwórz", exact=True).first.click()
        other.get_by_role("button", name="Nagraj partię", exact=True).click()
        return other.get_by_label("Koniec (s): Głos")

    def test_studio_stale_pan_does_not_restore_rejected_pcm(self):
        p = self.page
        s = self.split_takes([
            ["Głos", "vocals", 1, 1, 0, 440, 0], ["Rytm", "guitar", 2, 1, 0, 330, 0],
        ])
        end = self.other_studio()
        end.fill("1.5")
        end.press("Enter")
        end.page.wait_for_function("JSON.parse(localStorage['song2me-studio:test']).lanes[0].trim?.end === 1.5")
        saved = p.evaluate("localStorage['song2me-studio:test']")
        s.get_by_label("Panorama: Rytm").fill("0.5")
        self.assertEqual(p.evaluate("localStorage['song2me-studio:test']"), saved)
        expect(self.panel.get_by_role("alert")).to_contain_text("ponownie")
        expect(s.get_by_role("button", name="Pobierz wykonanie WAV")).to_be_disabled()
        self.panel.get_by_label("Zamknij nagrywanie").click()
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        left, right = self.export_studio(s)
        self.assertGreater(max(left[:22050]), 6000)
        self.assertFalse(any(left[22050:]))
        self.assertGreater(max(right[44100:]), 6000)

    def test_studio_stale_render_actions_check_storage_before_starting(self):
        p, s = self.page, self.studio()
        end = self.other_studio()
        downloads = []
        p.on("download", lambda item: downloads.append(item.suggested_filename))
        p.evaluate("""() => {
          window.renderCount = 0;
          const render = OfflineAudioContext.prototype.startRendering;
          OfflineAudioContext.prototype.startRendering = function() { renderCount++; return render.call(this); };
        }""")
        for i, name in enumerate(["Odsłuchaj miks", "Solo: Głos", "Dograj do miksu", "Pobierz wykonanie WAV"]):
            button = s.get_by_role("button", name=name)
            expect(button).to_be_enabled()
            end.fill(f"1.{i+5}")
            end.press("Enter")
            end.page.wait_for_function(
                "v => JSON.parse(localStorage['song2me-studio:test']).lanes[0].trim?.end === v", arg=float(f"1.{i+5}"))
            button.click()
            expect(self.panel.get_by_role("alert")).to_contain_text("ponownie")
            expect(button).to_be_disabled()
            self.panel.get_by_label("Zamknij nagrywanie").click()
            p.get_by_role("button", name="Nagraj partię", exact=True).click()
        self.assertEqual(p.evaluate("[renderCount, mics.length]"), [0, 0])
        self.assertEqual(downloads, [])

    def test_studio_changed_during_wav_encoding_does_not_download_old_mix(self):
        p, s = self.page, self.studio()
        end = self.other_studio()
        expect(end).to_be_visible()
        downloads = []
        p.on("download", lambda item: downloads.append(item.suggested_filename))
        # Pause the encoder at its first yield, after rendering is complete.
        p.evaluate("""() => {
          const copy = AudioBuffer.prototype.copyFromChannel, timeout = window.setTimeout;
          let now = 0;
          performance.now = () => now += 20;
          AudioBuffer.prototype.copyFromChannel = function(...args) {
            AudioBuffer.prototype.copyFromChannel = copy;
            window.setTimeout = (cb, delay, ...rest) => {
              if (delay !== 0) return timeout(cb, delay, ...rest);
              window.setTimeout = timeout;
              window.resumeEncoder = cb;
            };
            return copy.apply(this, args);
          };
        }""")
        s.get_by_role("button", name="Pobierz wykonanie WAV").click()
        p.wait_for_function("!!window.resumeEncoder")
        end.fill("1.5")
        end.press("Enter")
        end.page.wait_for_function("JSON.parse(localStorage['song2me-studio:test']).lanes[0].trim?.end === 1.5")
        p.evaluate("resumeEncoder()")
        expect(self.panel.get_by_text("Przygotowywanie dźwięku…")).to_have_count(0)
        self.assertEqual(downloads, [])
        expect(self.panel.get_by_role("alert")).to_contain_text("ponownie")

    def test_studio_queued_cut_is_saved_unless_closure_is_confirmed(self):
        p, s = self.page, self.studio()
        end = s.get_by_label("Koniec (s): Głos")
        blocked = "!dispatchEvent(new Event('beforeunload', {cancelable: true}))"
        for discard, value in [(False, "1.5"), (True, "1.25")]:
            p.evaluate("""() => new Promise((held, reject) => {
              const signal = AbortSignal.timeout(5000);
              navigator.locks.request('song2me-studio:test', {signal}, () => new Promise(release => {
                window.releaseStudio = release;
                held();
              })).catch(reject);
            })""")
            end.fill(value)
            end.press("Enter")
            self.assertTrue(p.evaluate(blocked))
            prompts = []
            p.once("dialog", lambda dialog: (prompts.append(dialog.type),
                                             dialog.accept() if discard else dialog.dismiss()))
            self.panel.get_by_label("Zamknij nagrywanie").click()
            self.assertEqual(prompts, ["confirm"])
            if discard:
                expect(self.panel).not_to_be_visible()
            else:
                expect(end).to_have_value(value)
            p.evaluate("releaseStudio()")
            self.wait_for_studio_writes()
            self.assertFalse(p.evaluate(blocked))
            p.reload(wait_until="domcontentloaded")
            self.open()
            expect(end).to_have_value("1.5")

    def test_studio_unsaved_cut_survives_preview_export_and_cancelled_close_until_retry(self):
        p = self.page
        s = self.split_takes([
            ["Głos", "vocals", 1, 1, 0, 440, 0], ["Rytm", "guitar", 2, 1, 0, 330, 0],
        ])
        p.evaluate("() => { window.originalSet = Storage.prototype.setItem; }")
        self.fill_storage(p)
        end = s.get_by_label("Koniec (s): Głos")
        end.fill("1.5")
        end.press("Enter")
        warning = self.panel.get_by_role("alert")
        expect(warning).to_be_visible()
        s.get_by_role("button", name="Odsłuchaj miks").click()
        s.get_by_role("button", name="Zatrzymaj miks").click()
        expect(warning).to_be_visible()
        left, _ = self.export_studio(s)
        self.assertGreater(max(left[:22050]), 6000)
        self.assertFalse(any(left[22050:]))
        expect(warning).to_contain_text("montaż")
        blocked = "!dispatchEvent(new Event('beforeunload', {cancelable: true}))"
        self.assertTrue(p.evaluate(blocked))
        prompts = []
        p.once("dialog", lambda dialog: (prompts.append(dialog.message), dialog.dismiss()))
        self.panel.get_by_label("Zamknij nagrywanie").click()
        self.assertIn("montaż", prompts[0])
        expect(end).to_have_value("1.5")
        p.evaluate("() => { Storage.prototype.setItem = originalSet; }")
        self.panel.get_by_role("button", name="Ponów zapis montażu").click()
        expect(warning).to_have_count(0)
        self.assertFalse(p.evaluate(blocked))
        self.panel.get_by_label("Zamknij nagrywanie").click()
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        expect(end).to_have_value("1.5")

    def test_studio_blocked_read_allows_memory_edits_until_another_tab_changes_the_mix(self):
        p, s = self.page, self.studio()
        end = self.other_studio()
        expect(end).to_be_visible()
        p.evaluate("""() => {
          window.delayStudio = false;
          const read = Storage.prototype.getItem;
          Storage.prototype.getItem = function(key) {
            if (key === 'song2me-studio:test') throw new DOMException('Denied', 'SecurityError');
            return read.call(this, key);
          };
        }""")
        s.get_by_label("Panorama: Rytm").fill("0.5")
        expect(self.panel.get_by_role("button", name="Ponów zapis montażu")).to_be_enabled()
        export = s.get_by_role("button", name="Pobierz wykonanie WAV")
        expect(export).to_be_enabled()
        end.fill("1.5")
        end.press("Enter")
        expect(export).to_be_disabled()
        expect(self.panel.get_by_role("alert").filter(has_text="ponownie")).to_be_visible()
        self.assertEqual(p.evaluate("JSON.parse(localStorage['song2me-studio:test']).lanes[1].pan"), 0)

    def test_studio_cuts_shifted_takes_in_song_time_and_resets_after_reload(self):
        p = self.page
        s = self.split_takes([
            ["Głos", "vocals", 1, 1, 0, 440, 137], ["Rytm", "vocals", 1, 1, 0, 330, -73],
        ])
        before = self.export_studio(s)
        self.assertEqual(len(before[0]), 88200)
        self.assertFalse(any(before[0][:6042]))
        self.assertFalse(any(before[1][40881:]))
        s.get_by_label("Początek (s): Głos").fill("1.25")
        s.get_by_label("Koniec (s): Głos").fill("1.5")
        s.get_by_label("Początek (s): Rytm").fill("1.5")
        s.get_by_label("Koniec (s): Rytm").fill("1.85")
        s.get_by_label("Koniec (s): Rytm").press("Enter")
        self.wait_for_studio("mix.lanes[1].trim?.end === 1.85")
        p.reload(wait_until="domcontentloaded")
        self.open()
        after = self.export_studio(s)
        expect(s.get_by_text("0:01,25 – 0:01,5", exact=True)).to_be_visible()
        for raw, cut, start, end in [(before[0], after[0], 11025, 22050), (before[1], after[1], 22050, 37485)]:
            self.assertGreater(max(raw[:start]), 6000)
            self.assertGreater(max(raw[end:]), 6000)
            self.assertFalse(any(cut[:start]))
            self.assertFalse(any(cut[end:]))
            self.assertGreater(max(cut[start:end]), 6000)
            self.assertLessEqual(max(abs(x-y) for x, y in zip(cut[start:end], raw[start:end])), 1)
        for name in ["Głos", "Rytm"]:
            s.get_by_role("button", name=f"Cofnij cięcie: {name}").click()
        self.assertTrue(self.export_studio(s) == before)

    def test_studio_intersects_saved_cuts_with_ab_and_stretches_preview_export_and_overdub(self):
        p, d = self.page, self.panel
        s = self.split_takes([
            ["Głos", "vocals", .75, 1, 0, 440, 0], ["Rytm", "vocals", 2.5, .75, 0, 330, 0],
        ])
        d.get_by_label("Zamknij nagrywanie").click()
        p.get_by_role("tab", name="Próba", exact=True).click()
        p.get_by_label("Tempo ćwiczeń", exact=True).select_option("0.75")
        p.evaluate("""() => {
          const key = "song2me-studio:test", studio = JSON.parse(localStorage.getItem(key));
          studio.lanes[0].trim = {start: .9, end: 1.375};
          studio.lanes[1].trim = {start: 2.625, end: 3.25};
          localStorage.setItem(key, JSON.stringify(studio));
          window.guides = [];
          const start = AudioBufferSourceNode.prototype.start;
          AudioBufferSourceNode.prototype.start = function(at, offset, ...args) {
            if (this.context === audio) {
              const peak = (ch, a, b) => this.buffer.getChannelData(ch)
                .subarray(offset*44100+a, offset*44100+b).reduce((m,x) => Math.max(m, Math.abs(x)), 0);
              guides.push([peak(0, 6000, 12000), peak(0, 22051, 117600),
                           peak(1, 0, 95549), peak(1, 100000, 110000)]);
            }
            return start.call(this, at, offset, ...args);
          };
        }""")
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        d.get_by_label("Zakres nagrania").select_option("fragment")
        left, right = self.export_studio(s)
        self.assertEqual(len(left), 117600)
        self.assertGreater(max(left[6000:12000]), 3000)
        self.assertFalse(any(left[22051:]))
        self.assertFalse(any(right[:95549]))
        self.assertGreater(max(right[100000:110000]), 3000)
        s.get_by_role("button", name="Odsłuchaj miks").click()
        s.get_by_role("button", name="Zatrzymaj miks").click()
        s.get_by_role("button", name="Dograj do miksu").click()
        expect(d.get_by_role("button", name="Zapisz podejście")).to_be_enabled(timeout=20000)
        guides = p.evaluate("guides")
        self.assertEqual(len(guides), 2)
        for first, gap_left, gap_right, last in guides:
            self.assertGreater(min(first, last), .09)
            self.assertLess(max(gap_left, gap_right), .00001)

    def test_studio_invalid_edit_does_not_replace_a_valid_cut_or_affect_another_take(self):
        p, d, s = self.page, self.panel, self.studio()
        end = s.get_by_label("Koniec (s): Głos")
        end.fill("1.45")
        end.press("Tab")
        self.wait_for_studio("mix.lanes[0].trim?.end === 1.45")
        saved = p.evaluate("localStorage.getItem('song2me-studio:test')")
        export = s.get_by_role("button", name="Pobierz wykonanie WAV")
        # "2" on its own would unintentionally restore the original end.
        end.select_text()
        end.press_sequentially("20")
        expect(export).to_be_disabled()
        self.assertEqual(p.evaluate("localStorage.getItem('song2me-studio:test')"), saved)
        for value in ["", "1", "0.5", "2.1", "1.99999"]:
            end.fill(value)
            expect(s.get_by_role("alert")).to_be_visible()
            expect(export).to_be_disabled()
            self.assertEqual(p.evaluate("localStorage.getItem('song2me-studio:test')"), saved)
        s.get_by_role("button", name="Usuń z miksu: Głos").hover()
        expect(d.get_by_role("tooltip")).to_be_visible()
        end.press("Escape")
        expect(end).to_have_value("1.45")
        expect(export).to_be_enabled()
        end.fill("0")
        d.get_by_label("Zamknij nagrywanie").click()
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        expect(end).to_have_value("1.45")
        expect(export).to_be_enabled()
        s.get_by_label("Początek (s): Głos").fill("1.45")
        expect(export).to_be_disabled()
        s.get_by_label("Początek (s): Głos").fill("1.1")
        s.get_by_label("Początek (s): Głos").press("Enter")
        expect(export).to_be_enabled()
        expect(s.get_by_label("Koniec (s): Rytm")).to_have_value("3")
        p.set_viewport_size({"width": 320, "height": 720})
        self.assertTrue(d.evaluate("el => el.scrollWidth <= el.clientWidth"))

    def test_studio_opens_legacy_mix_and_protects_bad_cuts_without_overwriting_raw_audio(self):
        p, d, s = self.page, self.panel, self.studio()
        d.get_by_label("Zamknij nagrywanie").click()
        archived = p.evaluate("""() => {
          const lane = (name, part, start, pan) => ({key: ["test", name, name], part, start, end: start+1,
            gain: .5, pan, mute: false, tone: 2, reverb: 0, compress: false});
          const mix = {lanes: [lane("Głos", "vocals", 1, -1), lane("Rytm", "guitar", 2, 1)],
            includeBacking: false, timeline: {start: 1, end: 3, tempo: 1, semitones: 0}};
          localStorage.setItem("song2me-studio:test", JSON.stringify(mix));
          return mix;
        }""")
        record = p.get_by_role("button", name="Nagraj partię", exact=True)
        record.click()
        left, right = self.export_studio(s)
        self.assertEqual(len(left), 88200)
        self.assertAlmostEqual(max(left[6000:20000]), 3600, delta=100)
        self.assertGreater(max(right[60000:75000]), 1500)
        expect(s.get_by_label("Początek (s): Głos")).to_have_value("1")
        expect(s.get_by_label("Koniec (s): Głos")).to_have_value("2")
        d.get_by_label("Zamknij nagrywanie").click()
        archived["lanes"][0]["trim"] = {"start": 1.8, "end": 1.1}
        p.evaluate("mix => localStorage.setItem('song2me-studio:test', JSON.stringify(mix))", archived)
        record.click()
        expect(s.get_by_label("Wycisz: Głos")).to_be_checked()
        expect(s.get_by_label("Wycisz: Rytm")).not_to_be_checked()
        left, right = self.export_studio(s)
        self.assertFalse(any(left))
        self.assertGreater(max(right[60000:75000]), 1500)
        self.assertEqual(p.evaluate("JSON.parse(localStorage.getItem('song2me-studio:test'))"), archived)

    def test_studio_damaged_cuts_block_solo_across_edits_until_explicit_recovery(self):
        p = self.page
        s = self.split_takes([
            ["Głos", "vocals", 1, 1, 0, 440, 0], ["Rytm", "guitar", 2, 1, 0, 330, 0],
            ["Rezerwa", "vocals", 1, 1, 0, 550, 0],
        ])
        s.get_by_label("Wycisz: Rezerwa").check()
        self.wait_for_studio("mix.lanes[2].mute")
        p.evaluate("""() => {
          const key = "song2me-studio:test", studio = JSON.parse(localStorage.getItem(key));
          studio.lanes[0].trim = {start: 1.8, end: 1.1};
          studio.lanes[2].trim = null;
          localStorage.setItem(key, JSON.stringify(studio));
        }""")
        for attempt in range(2):
            p.reload(wait_until="domcontentloaded")
            self.open()
            for name in ["Głos", "Rezerwa"]:
                expect(s.get_by_role("button", name=f"Solo: {name}")).to_be_disabled()
                expect(s.get_by_label(f"Wycisz: {name}")).to_be_disabled()
            if attempt == 0:
                # Re-saving another lane must not turn a bad cut into an untrimmed take.
                s.get_by_label("Głośność: Rytm").fill("0.5")
                self.wait_for_studio("mix.lanes[1].gain === 0.5")
        left, right = self.export_studio(s)
        self.assertFalse(any(left))
        self.assertAlmostEqual(max(right), 3604, delta=2)
        for name in ["Głos", "Rezerwa"]:
            s.get_by_role("button", name=f"Przywróć całe nagranie: {name}").click()
        self.wait_for_studio("mix.lanes.every(lane => lane.trim === undefined)")
        p.reload(wait_until="domcontentloaded")
        self.open()
        expect(s.get_by_role("button", name="Solo: Głos")).to_be_enabled()
        expect(s.get_by_role("button", name="Solo: Rezerwa")).to_be_enabled()
        expect(s.get_by_label("Wycisz: Głos")).not_to_be_checked()
        expect(s.get_by_label("Wycisz: Rezerwa")).to_be_checked()
        left, right = self.export_studio(s)
        self.assertAlmostEqual(max(left), 7209, delta=2)
        self.assertAlmostEqual(max(right), 3604, delta=2)

    def test_studio_cut_before_shifted_samples_keeps_the_original_vocal_in_backing(self):
        s = self.split_takes([
            ["Głos", "vocals", 1, .75, 0, 440, 200], ["Rytm", "guitar", 2, 1, 0, 330, 0],
        ])
        end = s.get_by_label("Koniec (s): Głos")
        end.fill("1.1")
        s.get_by_label("Dodaj podkład").check()
        left, right = self.export_studio(s)
        # Two identical 5000-peak stems should play until the valid guitar enters.
        self.assertAlmostEqual(max(left[12000:34000]), 10000, delta=150)
        self.assertGreater(max(right[55000:70000]), 11000)
        end.fill("1.6")
        left, _ = self.export_studio(s)
        # +200 ms at 75% puts the first vocal sample at 1.15 s of song time.
        self.assertAlmostEqual(max(left[:6000]), 5000, delta=100)
        self.assertGreater(max(left[10000:20000]), 7000)

    def test_studio_shifted_cuts_without_samples_reject_export_and_overdub(self):
        p, d = self.page, self.panel
        s = self.split_takes([
            ["Głos", "vocals", 1, .75, 0, 440, 200], ["Rytm", "guitar", 2, .75, 0, 330, -200],
        ])
        s.get_by_label("Koniec (s): Głos").fill("1.15")
        s.get_by_label("Początek (s): Rytm").fill("2.85")
        downloads = []
        p.on("download", lambda download: downloads.append(download.suggested_filename))
        for name in ["Pobierz wykonanie WAV", "Dograj do miksu", "Solo: Głos"]:
            button = s.get_by_role("button", name=name)
            button.click()
            expect(button).to_be_enabled()
            expect(d.get_by_role("alert")).to_contain_text("aktywnych nagrań")
        self.assertEqual(downloads, [])
        self.assertEqual(p.evaluate("mics.length"), 0)

    def test_studio_matches_retained_audio_and_restores_manual_gain(self):
        p = self.page
        s = self.split_takes([
            ["Głos", "vocals", 1, 1, 0, 440, 0, .2],
            ["Rytm", "vocals", 1, 1, 0, 330, 0, .04, 40000],
        ])
        s.get_by_label("Koniec (s): Rytm").fill("1.8")
        manual = s.get_by_label("Głośność: Rytm")
        manual.fill("0.5")
        before = self.export_studio(s)
        self.assertAlmostEqual(max(before[0]), 6554, delta=2)
        self.assertAlmostEqual(max(before[1]), 655, delta=2)
        auto = s.get_by_label("Wyrównaj głośność podejść")
        expect(auto).to_be_visible()
        auto.check()
        self.wait_for_studio("mix.matchLevel === true")
        p.reload(wait_until="domcontentloaded")
        self.open()
        expect(auto).to_be_checked()
        expect(manual).to_be_disabled()
        matched = self.export_studio(s)
        # A peak beyond the cut must not limit the quieter take.
        for channel in matched:
            self.assertAlmostEqual(max(channel[:35280]), 5834, delta=10)
        self.assertFalse(any(matched[1][35280:]))
        auto.uncheck()
        expect(manual).to_have_value("0.5")
        self.assertTrue(self.export_studio(s) == before)

    def test_studio_level_matching_limits_peaks_boost_and_silence(self):
        s = self.split_takes([
            ["Głos", "vocals", 1, 1, 0, 440, 0, .04, 20000],
            ["Rytm", "vocals", 1, 1, 0, 330, 0, .005],
            ["Cisza", "vocals", 2, 1, 0, 440, 0, 0],
        ])
        auto = s.get_by_label("Wyrównaj głośność podejść")
        expect(auto).to_be_visible()
        auto.check()
        left, right = self.export_studio(s)
        self.assertAlmostEqual(max(left), 29205, delta=2)  # −1 dBFS
        self.assertAlmostEqual(max(right), 1301, delta=2)  # +18 dB
        self.assertFalse(any(left[44100:]) or any(right[44100:]))
        s.get_by_label("Wycisz: Głos").check()
        s.get_by_label("Wycisz: Rytm").check()
        silent = self.export_studio(s)
        self.assertFalse(any(silent[0]) or any(silent[1]))

    def test_studio_solo_switches_clips_with_backing_without_editing_mix(self):
        p = self.page
        s = self.split_takes([
            ["Głos", "vocals", 1, 1, 0, 440, 0, .2], ["Rytm", "vocals", 1, 1, 0, 330, 0, .04],
        ])
        s.get_by_label("Początek (s): Głos").fill("1.2")
        s.get_by_label("Koniec (s): Rytm").fill("1.6")
        s.get_by_label("Wycisz: Rytm").check()
        s.get_by_label("Dodaj podkład").check()
        self.wait_for_studio("mix.includeBacking && mix.lanes[1].mute")
        saved = p.evaluate("localStorage.getItem('song2me-studio:test')")
        p.evaluate("""() => {
          window.solos = [];
          const start = AudioBufferSourceNode.prototype.start;
          AudioBufferSourceNode.prototype.start = function(at, offset, ...args) {
            if (this.context === audio) {
              const first = Math.round(offset * audio.sampleRate);
              const left = this.buffer.getChannelData(0), right = this.buffer.getChannelData(1);
              let l = 0, r = 0, diff = 0;
              for (let i=first+2000; i<first+16000; i++) {
                l = Math.max(l, Math.abs(left[i]));
                r = Math.max(r, Math.abs(right[i]));
                diff = Math.max(diff, Math.abs(left[i] - right[i]));
              }
              solos.push([left.length-first, l*32768, r*32768, diff*32768]);
            }
            return start.call(this, at, offset, ...args);
          };
        }""")
        first = s.get_by_role("button", name="Solo: Głos")
        expect(first).to_be_visible()
        first.click()
        p.wait_for_function("solos.length === 1")
        s.get_by_role("button", name="Solo: Rytm").click()
        p.wait_for_function("solos.length === 2")
        a, b = p.evaluate("solos")
        self.assertEqual([a[0], b[0]], [35280, 26460])
        self.assertAlmostEqual(a[2], 5000, delta=100)
        self.assertAlmostEqual(b[1], 5000, delta=100)
        self.assertAlmostEqual(a[3], 6554, delta=2)
        self.assertAlmostEqual(b[3], 1311, delta=2)
        self.assertEqual(p.evaluate("mics.length"), 0)
        self.wait_for_studio_writes()
        self.assertEqual(p.evaluate("localStorage.getItem('song2me-studio:test')"), saved)
        left, right = self.export_studio(s)
        self.assertAlmostEqual(max(right), 5000, delta=100)
        self.assertGreater(max(left), 8000)

    def test_studio_stereo_timeline_and_backing(self):
        s = self.studio()
        s.get_by_label("Panorama: Głos").fill("-1")
        s.get_by_label("Panorama: Rytm").fill("1")
        s.get_by_label("Dodaj podkład").uncheck()
        left, right = self.export_studio(s)
        self.assertEqual(len(left), 44100 * 5)
        self.assertEqual(max(map(abs, left[:48000])), 0)
        self.assertGreater(max(left[49000:54000]), 6000)
        self.assertEqual(max(map(abs, left[89000:])), 0)
        self.assertLess(max(map(abs, right[:86000])), 5)
        tone = right[99225:121275]
        self.assertGreater(max(tone), 3000)
        self.assertAlmostEqual(sum(a < 0 <= b for a, b in zip(tone, tone[1:])), 165, delta=5)
        s.get_by_label("Dodaj podkład").check()
        left, right = self.export_studio(s)
        # One 220 Hz backing stem, not the original voice as well.
        self.assertAlmostEqual(max(left[5000:12000]), 5000, delta=100)
        self.assertAlmostEqual(max(right[5000:12000]), 5000, delta=100)
        self.assertEqual(self.page.evaluate("mics.length"), 0)

    def test_studio_effects_fragment_and_persistence(self):
        p, d, s = self.page, self.panel, self.studio()
        d.get_by_label("Zakres nagrania").select_option("fragment")
        s.get_by_label("Dodaj podkład").uncheck()
        s.get_by_label("Wycisz: Rytm").check()
        s.get_by_text("Efekty: Głos").click()
        s.get_by_label("Pogłos: Głos").fill("0.5")
        s.get_by_label("Barwa: Głos").fill("4")
        s.get_by_label("Kompresor: Głos").check()
        left, right = self.export_studio(s)
        self.assertEqual(len(left), 88200)
        self.assertGreater(max(map(abs, left[46000:51000])), 50)
        p.set_viewport_size({"width": 320, "height": 780})
        self.assertTrue(d.evaluate("el=>el.scrollWidth<=el.clientWidth"))
        self.wait_for_studio("mix.lanes[0].compress")
        d.get_by_label("Zamknij nagrywanie").click()
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        expect(s.get_by_label("Wycisz: Rytm")).to_be_checked()
        expect(s.get_by_label("Pogłos: Głos")).to_have_value("0.5")
        restored, _ = self.export_studio(s)
        self.assertEqual(len(restored), 88200)
        s.get_by_label("Usuń z miksu: Głos").click()
        expect(d.get_by_role("button", name="Głos", exact=True)).to_be_visible()
        expect(s.get_by_label("Usuń z miksu: Głos")).to_have_count(0)

    def test_studio_solo_substitution(self):
        p = self.page
        self.studio()
        p.route("**/api/projects", lambda r: r.fulfill(json=[{
            "id": "test", "name": "Próba.wav", "status": "ready", "stem_count": 16,
            "mix": {"start": 1, "end": 3, "tracks": {"a_vocals": {"gain": 1, "solo": True, "mute": False}}},
        }]))
        silent = io.BytesIO()
        with wave.open(silent, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(bytes(80000))
        p.route("**/stems/*", lambda r: r.fallback() if "a_other" in r.request.url else
                r.fulfill(body=silent.getvalue(), content_type="audio/wav"))
        p.reload(wait_until="domcontentloaded")
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        s = self.panel.get_by_role("region", name="Studio wielościeżkowe")
        left, _ = self.export_studio(s)
        self.assertLess(max(map(abs, left[:44000])), 5)

    def guitar_solo(self, tracks=None):
        p = self.page
        self.projects[0].update(stem_count=16, mix={"start": 1, "end": 3, "tracks": tracks or {
            "other": {"gain": 1, "solo": False, "mute": True},
            "a_other": {"gain": 1, "solo": False, "mute": False},
            "b_guitar": {"gain": 1, "solo": True, "mute": False},
        }})

        def stem(route):
            name = route.request.url.rsplit("/", 1)[1]
            audio = io.BytesIO()
            with wave.open(audio, "wb") as target:
                target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                value = {"a_other": 4096, "c_guitar": 4096, "b_guitar": 2048}.get(name, 0)
                target.writeframes(struct.pack("<h", value) * 44100)
                target.writeframes(struct.pack("<h", 1024 if name == "c_piano" else 0) * (9 * 44100))
            route.fulfill(body=audio.getvalue(), content_type="audio/wav")

        p.route("**/stems/*", stem)
        p.reload(wait_until="domcontentloaded")
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        p.get_by_role("button", name="Nagraj partię", exact=True).click()

    def test_guitar_solo_studio_preview_and_export_replace_a_other(self):
        p = self.page
        studio = self.studio()
        self.guitar_solo()
        p.evaluate("""() => {
          const start = AudioBufferSourceNode.prototype.start;
          AudioBufferSourceNode.prototype.start = function(at, offset, ...args) {
            if (this.context === audio) {
              const samples = this.buffer.getChannelData(0), first = offset * audio.sampleRate;
              window.preview = [samples[first+11025], samples[first+33075]].map(x => Math.round(32768*x));
            }
            return start.call(this, at, offset, ...args);
          };
        }""")
        studio.get_by_role("button", name="Odsłuchaj miks").click()
        studio.get_by_role("button", name="Zatrzymaj miks").click()
        left, right = self.export_studio(studio)
        # No microphone until 1s: first half guitar only, second half C piano.
        self.assertEqual([p.evaluate("preview"), [left[11025], left[33075]],
                          [right[11025], right[33075]]], [[0, 1024]] * 3)

    def test_guitar_solo_capture_replaces_a_other(self):
        self.guitar_solo()
        self.check_guitar_capture()

    def test_original_guitar_keeps_its_gain_when_soloed_with_a_other(self):
        p, d = self.page, self.panel
        self.guitar_solo({
            "a_other": {"gain": 1, "solo": True, "mute": False},
            "c_guitar": {"gain": .25, "solo": True, "mute": False},
        })
        d.get_by_role("combobox", name="Partia", exact=True).select_option("guitar")
        self.start.click()
        play = d.get_by_role("button", name="Odsłuchaj podejście")
        expect(play).to_be_enabled(timeout=20000)
        p.evaluate("""() => {
          const connect = AudioBufferSourceNode.prototype.connect;
          window.levels = [];
          AudioBufferSourceNode.prototype.connect = function(target, ...args) {
            if (target instanceof GainNode && this.buffer.getChannelData(0)[0] === 4096/32768) {
              const gain = target.gain, index = levels.push(gain.value) - 1;
              const fade = gain.setTargetAtTime.bind(gain);
              gain.setTargetAtTime = (value, ...rest) => {
                levels[index] = value;
                return fade(value, ...rest);
              };
            }
            return connect.call(this, target, ...args);
          };
        }""")
        play.click()
        original = d.get_by_role("button", name="Partia oryginalna")
        expect(original).to_be_enabled()
        self.assertEqual(p.evaluate("levels"), [0, 0])
        original.click()
        self.assertEqual(p.evaluate("levels"), [0, .25], "A Other muted, C Guitar at its own level")
        d.get_by_role("button", name="Moja partia").click()
        self.assertEqual(p.evaluate("levels"), [0, 0])

    def test_studio_recall_transposed_slow_session(self):
        p, d = self.page, self.panel
        d.get_by_label("Zamknij nagrywanie").click()
        p.get_by_role("tab", name="Próba", exact=True).click()
        p.get_by_label("Tempo ćwiczeń", exact=True).select_option("0.75")
        p.get_by_label("Transpozycja odsłuchu", exact=True).select_option("2")
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        s = self.studio()
        s.get_by_label("Dodaj podkład").uncheck()
        self.wait_for_studio("mix.includeBacking === false")
        p.reload(wait_until="domcontentloaded")
        self.open()
        expect(s.get_by_label("Dodaj podkład")).not_to_be_checked()
        left, _ = self.export_studio(s)
        self.assertEqual(len(left), 294000)
        tone = left[73500:107310]
        self.assertAlmostEqual(sum(a < 0 <= b for a, b in zip(tone, tone[1:])), 379, delta=7)
        s.get_by_role("button", name="Użyj bieżącego zakresu", exact=False).click()
        expect(s).to_contain_text("100% tempa")

    def test_studio_preview_stop_and_overdub(self):
        p, d, s = self.page, self.panel, self.studio()
        d.get_by_label("Zakres nagrania").select_option("fragment")
        s.get_by_role("button", name="Odsłuchaj miks").click()
        stop = s.get_by_role("button", name="Zatrzymaj miks")
        expect(stop).to_be_visible(timeout=20000)
        # During playback the persistent control replaces Record with Stop.
        expect(self.start).to_have_count(0)
        footer_stop = d.get_by_role("button", name="Zatrzymaj odtwarzanie miksu")
        expect(footer_stop).to_be_in_viewport(ratio=1)
        footer_stop.click()
        expect(self.start).to_be_enabled()
        self.assertEqual(p.evaluate("mics.length"), 0)
        s.get_by_role("button", name="Dograj do miksu").click()
        expect(d.get_by_role("button", name="Zapisz podejście")).to_be_enabled(timeout=30000)
        self.assertEqual(p.evaluate("mics.map(t=>t.readyState)"), ["ended"])
        with p.expect_download() as downloaded:
            d.get_by_role("button", name="Pobierz nagranie WAV").click()
        with wave.open(str(downloaded.value.path())) as output:
            self.assertEqual(output.getnframes(), 88200)
            samples = struct.unpack("<176400h", output.readframes(88200))[::2]
            tone = samples[22050:66150]
            self.assertAlmostEqual(sum(a < 0 <= b for a, b in zip(tone, tone[1:])), 440, delta=6)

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

    def acoustic_path(self, measurements=1):
        # Simulate the acoustic path with a known delay, keeping the real
        # worklet and its timestamps. The next take gets a pulse at +300 ms.
        self.page.evaluate("""measurements => {
          const start = AudioBufferSourceNode.prototype.start;
          const path = new DelayNode(audio, {delayTime:.137});
          // getUserMedia in this fixture allocates a fresh synthetic stream
          // each time. Model two uses of the same physical microphone.
          const mic = navigator.mediaDevices.getUserMedia;
          navigator.mediaDevices.getUserMedia = async () => {
            const stream = await mic();
            stream.getAudioTracks()[0].getSettings = () => ({ deviceId: "test-mic" });
            return stream;
          };
          audio.createMediaStreamSource = () => path;
          AudioBufferSourceNode.prototype.start = function(at, ...args) {
            if (mics.length <= measurements) this.connect(path);
            if (mics.length === measurements + 1 && !window.pulsed) {
              window.pulsed = true;
              const pulse = audio.createBufferSource();
              pulse.buffer = audio.createBuffer(1, 200, audio.sampleRate);
              pulse.buffer.getChannelData(0).fill(.25);
              pulse.connect(path);
              start.call(pulse, at + .3);
            }
            return start.call(this, at, ...args);
          };
        }""", measurements)

    def test_device_change_after_two_completed_calibrations_resets_the_next_take(self):
        p, d = self.page, self.panel
        self.acoustic_path(measurements=2)
        p.evaluate("Object.defineProperties(audio, {baseLatency: {value: .012}, outputLatency: {value: .025}})")
        summary = d.locator(".take-calibration summary")
        summary.click()
        measure = d.get_by_role("button", name="Zmierz opóźnienie")
        for i in range(2):
            measure.click()
            p.wait_for_function("i => mics[i]?.readyState === 'ended'", arg=i, timeout=12000)
            expect(measure).to_be_enabled()
            expect(summary).to_contain_text("137 ms")
            expect(d.get_by_role("alert")).to_have_count(0)
        p.evaluate("navigator.mediaDevices.dispatchEvent(new Event('devicechange'))")
        expect(summary).to_contain_text("szacowane")
        d.get_by_label("Zakres nagrania").select_option("fragment")
        self.start.click()
        expect(d.get_by_text("szacowana kompensacja 37 ms", exact=False)).to_be_visible(timeout=12000)

    def test_device_change_during_calibration_invalidates_measurement(self):
        p, d = self.page, self.panel
        self.acoustic_path()
        summary = d.locator(".take-calibration summary")
        summary.click()
        measure = d.get_by_role("button", name="Zmierz opóźnienie")
        measure.click()
        p.wait_for_function("mics[0]?.readyState === 'live'")
        p.evaluate("navigator.mediaDevices.dispatchEvent(new Event('devicechange'))")
        expect(measure).to_be_enabled(timeout=12000)
        self.assertEqual(p.evaluate("mics[0].readyState"), "ended")
        expect(summary).to_contain_text("szacowane")
        d.get_by_label("Zamknij nagrywanie").click()
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        expect(summary).to_contain_text("szacowane")

    def test_device_change_after_two_signals_uses_estimated_delay_on_next_take(self):
        p, d = self.page, self.panel
        self.acoustic_path()
        p.evaluate("""() => {
          Object.defineProperties(audio, {baseLatency: {value: .012}, outputLatency: {value: .025}});
          // Trigger on the actual worklet blocks: two complete echoes can already give a valid estimate.
          window.echoes = 0;
          window.AudioWorkletNode = class extends AudioWorkletNode {
            constructor(...args) {
              super(...args);
              if (args[1] !== 'song2me-microphone' || mics.length !== 1) return;
              let sounding = false;
              this.port.addEventListener('message', ({data}) => {
                if (!data.samples) return;
                const loud = data.samples.some(v => Math.abs(v) > .01);
                if (sounding && !loud && ++echoes === 2)
                  navigator.mediaDevices.dispatchEvent(new Event('devicechange'));
                sounding = loud;
              });
            }
          };
        }""")
        summary = d.locator(".take-calibration summary")
        summary.click()
        measure = d.get_by_role("button", name="Zmierz opóźnienie")
        measure.click()
        expect(measure).to_be_enabled(timeout=12000)
        expect(summary).to_contain_text("szacowane")
        self.assertEqual(p.evaluate("[echoes, mics[0].readyState]"), [2, "ended"])
        d.get_by_label("Zakres nagrania").select_option("fragment")
        self.start.click()
        expect(d.get_by_text("szacowana kompensacja 37 ms", exact=False)).to_be_visible(timeout=12000)
        with p.expect_download() as downloaded:
            d.get_by_role("button", name="Pobierz nagranie WAV").click()
        with wave.open(str(downloaded.value.path())) as output:
            pcm = struct.iter_unpack("<hh", output.readframes(output.getnframes()))
            # 300 ms pulse + 137 ms acoustic delay - 37 ms estimated compensation.
            self.assertAlmostEqual(next(i for i, (left, _) in enumerate(pcm) if left) / output.getframerate(),
                                   .400, delta=.002)

    def test_measured_delay_is_applied_to_capture_and_can_be_reset(self):
        p, d = self.page, self.panel
        self.acoustic_path()
        summary = d.locator(".take-calibration summary")
        summary.click()
        d.get_by_role("button", name="Zmierz opóźnienie").click()
        expect(summary).to_contain_text("137 ms", timeout=12000)
        self.assertEqual(p.evaluate("mics[0].readyState"), "ended")
        d.get_by_label("Zakres nagrania").select_option("fragment")
        self.start.click()
        expect(d.get_by_text("zmierzona kompensacja 137 ms", exact=False)).to_be_visible(timeout=12000)
        with p.expect_download() as downloaded:
            d.get_by_role("button", name="Pobierz nagranie WAV").click()
        with wave.open(str(downloaded.value.path())) as output:
            left = [l for l, _ in struct.iter_unpack("<hh", output.readframes(output.getnframes()))]
            self.assertAlmostEqual(next(i for i, v in enumerate(left) if v) / output.getframerate(), .3, delta=.002)
        d.get_by_role("button", name="Wróć do oszacowania").click()
        expect(summary).to_contain_text("szacowane")
        self.assertEqual(p.evaluate("mics.map(t => t.readyState)"), ["ended", "ended"])

    def test_calibration_rejects_unrelated_audio_and_releases_on_cancel(self):
        p, d = self.page, self.panel
        summary = d.locator(".take-calibration summary")
        summary.click()
        measure = d.get_by_role("button", name="Zmierz opóźnienie")
        measure.click()
        expect(d.get_by_role("alert")).to_contain_text("Brak powtarzalnego", timeout=12000)
        expect(summary).to_contain_text("szacowane")
        measure.click()
        p.wait_for_function("mics.length === 2")
        d.get_by_role("button", name="Anuluj pomiar").click()
        p.wait_for_function("mics.every(m => m.readyState === 'ended')")
        expect(self.start).to_be_enabled()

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
        expect(stop).to_be_in_viewport(ratio=1)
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
        self.check_guitar_capture()

    def check_guitar_capture(self):
        p = self.page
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
        p.get_by_role("tab", name="Próba", exact=True).click()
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

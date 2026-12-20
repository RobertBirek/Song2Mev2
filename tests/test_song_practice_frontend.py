import unittest

from playwright.sync_api import expect, sync_playwright
from test_sections_frontend import audio


class SongPracticeTest(unittest.TestCase):
    def test_song_sequence(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.add_init_script("""
              window.activeTracks = new Set();
              const start = AudioBufferSourceNode.prototype.start;
              AudioBufferSourceNode.prototype.start = function(...args) {
                if (this.loop) {
                  activeTracks.add(this);
                  this.addEventListener("ended", () => activeTracks.delete(this));
                }
                return start.apply(this,args);
              };
            """)
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=[{
                "id": "test", "name": "Sesja.wav", "status": "ready", "stem_count": 4,
                "mix": {"start": 2, "end": 5, "tracks": {}},
            }]))
            page.route("**/stems/*", lambda r: r.fulfill(body=audio([2000, 8500, 2000]), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).click()
            page.get_by_role("tab", name="Próba", exact=True).click()
            page.get_by_text("Części utworu", exact=True).click()
            page.get_by_role("button", name="Rozpoznaj części").click()
            start = page.get_by_role("button", name="Ćwicz cały utwór")
            start.click(timeout=3500)
            view = page.get_by_role("dialog", name="Tryb nauki")
            slider = view.get_by_label("Pozycja w ćwiczeniu")
            expect(view.get_by_role("button", name="Pauza")).to_be_visible()
            expect(view.get_by_role("img", name="Gryf basu")).to_have_count(0)
            starts = []
            for index in range(4):
                expect(view).to_contain_text(f"Etap {index + 1} z 4")
                starts.append(float(slider.get_attribute("min")))
                if index == 1:
                    view.get_by_role("button", name="Powtórz część").click()
                    expect(view).to_contain_text("Etap 2 z 4")
                if index < 3:
                    view.get_by_role("button", name="Pomiń część").click()
            self.assertEqual(starts, [0, 8, 16, 0])
            expect(view).to_contain_text("Cały utwór")
            page.keyboard.press("Space")
            expect(view.get_by_role("button", name="Odtwórz", exact=True)).to_be_visible(timeout=2000)
            page.keyboard.press("Space")
            slider.fill("23.5")
            expect(view).to_have_count(0, timeout=8000)
            page.wait_for_function("activeTracks.size === 0", timeout=4000)
            expect(page.get_by_role("button", name="Odtwórz", exact=True)).to_be_visible()
            self.assertEqual(page.locator(".loop strong").all_text_contents(), ["0:02", "0:05"])
            start.click()
            page.wait_for_function("activeTracks.size === 4", timeout=4000)
            page.keyboard.press("Escape")
            expect(view).to_have_count(0)
            page.wait_for_function("activeTracks.size === 0", timeout=4000)
            self.assertEqual(page.locator(".loop strong").all_text_contents(), ["0:02", "0:05"])
            browser.close()


class PracticeTabsTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        page = self.page = browser.new_page()
        page.route("**/api/**", lambda r: r.fulfill(json=[]))
        page.route("**/api/projects", lambda r: r.fulfill(json=[{
            "id": "test", "name": "Sesja.wav", "status": "ready", "stem_count": 6,
        }]))
        page.route("**/stems/*", lambda r: r.fulfill(body=audio([2000, 8500, 2000]), content_type="audio/wav"))
        page.route("**/harmony", lambda r: r.fulfill(json={
            "key": "D", "uncertain": False, "changes": [{"time": 0, "chord": "D"}],
        }))
        page.goto("http://127.0.0.1:5173/")
        page.get_by_role("button", name="Otwórz", exact=True).click()
        page.get_by_role("tab", name="Próba", exact=True).click()
        page.get_by_text("Części utworu", exact=True).click()
        page.get_by_role("button", name="Rozpoznaj części").click()
        self.start = page.get_by_role("button", name="Ćwicz cały utwór")
        self.view = page.get_by_role("dialog", name="Tryb nauki")

    def start_paused(self, instrument):
        self.page.get_by_label("Partia do ćwiczenia").select_option(instrument)
        self.start.click()
        self.view.get_by_role("button", name="Pauza").click()
        self.view.get_by_label("Pozycja w ćwiczeniu").fill("0")

    def test_fragment_replaces_full_tab_only_within_its_bounds_in_both_passes(self):
        page = self.page

        def note(time, fret):
            return dict(time=time, duration=.2, pitch=64 + fret, string=1, fret=fret)

        page.route("**/tabs/guitar", lambda r: r.fulfill(json={"notes": [
            dict(time=.5, duration=1, pitch=59, string=2, fret=0),
            note(1, 1), note(1.5, 2), note(2, 5), note(3, 7), note(8, 8),
        ]}))
        page.route("**/fragments", lambda r: r.fulfill(json=[
            dict(id="absent", name="Wstęp", start=0, end=1),
            dict(id="riff", name="Riff", start=1, end=2),
            dict(id="copy", name="Kopia", start=1, end=2),
            dict(id="empty", name="Pusty", start=2, end=4),
        ]))
        page.route("**/fragments/absent/riffs/guitar", lambda r: r.fulfill(body="null", content_type="application/json"))
        page.route("**/fragments/empty/riffs/guitar", lambda r: r.fulfill(json={"notes": []}))
        for key in ("riff", "copy"):
            page.route(f"**/fragments/{key}/riffs/guitar", lambda r: r.fulfill(json={"notes": [note(1, 3)]}))
        self.start_paused("guitar")
        frets = self.view.locator(".learn-tab > b")
        expect(frets).to_have_text(["0", "3", "5", "7"])
        self.view.get_by_label("Pozycja w ćwiczeniu").fill("1.1")
        expect(self.view).to_contain_text("Teraz: struna 1 · próg 3")
        self.view.get_by_label("Pozycja w ćwiczeniu").fill("1.4")
        expect(self.view).to_contain_text("Teraz: —")
        skip = self.view.get_by_role("button", name="Pomiń część")
        skip.click()
        expect(frets).to_have_text(["8"])
        skip.click()
        skip.click()
        expect(self.view).to_contain_text("Cały utwór")
        self.view.get_by_role("button", name="Pauza").click()
        self.view.get_by_label("Pozycja w ćwiczeniu").fill("0")
        expect(frets).to_have_text(["0", "3", "5", "7"])

    def test_full_bass_tab_without_fragments_and_without_saved_notes(self):
        page = self.page
        page.route("**/tabs/bass", lambda r: r.fulfill(json={"notes": [
            dict(time=1, duration=.3, pitch=43, string=1, fret=0),
        ]}))
        self.start_paused("bass")
        expect(self.view).to_contain_text("Następna: struna 1 · próg 0")
        page.keyboard.press("Escape")
        page.route("**/tabs/bass", lambda r: r.fulfill(body="null", content_type="application/json"))
        self.start_paused("bass")
        expect(self.view.get_by_role("img", name="Gryf basu")).to_have_count(0)
        expect(self.view.get_by_role("status")).to_have_count(0)

    def test_fragment_boundaries_and_duplicates_at_150_bpm(self):
        page = self.page
        step = 60 / 150

        def note(time, fret):
            return dict(time=time, duration=.1, pitch=64 + fret, string=1, fret=fret)

        page.route("**/tabs/guitar", lambda r: r.fulfill(json={"notes": [note(4.8, 0), note(5.6, 5)]}))
        page.route("**/fragments", lambda r: r.fulfill(json=[
            dict(id="riff", name="Riff", start=12 * step, end=14 * step),
            dict(id="copy", name="Kopia", start=5, end=5.5),
        ]))
        page.route("**/riff/riffs/guitar", lambda r: r.fulfill(json={"notes": [
            note(12 * step, 3), note(5.2, 7),
        ]}))
        page.route("**/copy/riffs/guitar", lambda r: r.fulfill(json={"notes": [note(5.200000000000001, 7)]}))
        self.start_paused("guitar")
        slider = self.view.get_by_label("Pozycja w ćwiczeniu")
        slider.fill("4.8")
        expect(self.view.locator(".learn-tab > b")).to_have_text(["3", "7", "5"])
        expect(self.view).to_contain_text("Teraz: struna 1 · próg 3")
        slider.fill("5.6")
        expect(self.view).to_contain_text("Teraz: struna 1 · próg 5")

    def test_chord_and_later_attack_while_another_string_rings(self):
        self.page.route("**/tabs/guitar", lambda r: r.fulfill(json={"notes": [
            dict(time=.5, duration=1, pitch=64, string=1, fret=0),
            dict(time=.5, duration=.3, pitch=62, string=2, fret=3),
            dict(time=1, duration=.4, pitch=57, string=3, fret=2),
        ]}))
        self.start_paused("guitar")
        slider = self.view.get_by_label("Pozycja w ćwiczeniu")
        for at, string, fret in (("0.6", 2, 3), ("1.1", 3, 2)):
            slider.fill(at)
            expect(self.view.locator(".fretboard [data-now]")).to_have_count(2)
            expect(self.view.locator('[data-now="1:0"]')).to_be_visible()
            expect(self.view.locator(f'[data-now="{string}:{fret}"]')).to_be_visible()
            expect(self.view.locator(".learn-tab > b[aria-current=true]")).to_have_text(["0", str(fret)])
            expect(self.view).to_contain_text(f"Teraz: struna 1 · próg 0 / struna {string} · próg {fret}")

    def test_latest_fret_per_string_in_loop_and_song_practice(self):
        page = self.page
        page.route("**/tabs/guitar", lambda r: r.fulfill(body="null", content_type="application/json"))
        page.route("**/fragments", lambda r: r.fulfill(json=[
            dict(id="riff", name="Solo", start=1, end=3),
        ]))
        page.route("**/riff/riffs/guitar", lambda r: r.fulfill(json={"notes": [
            dict(time=1, duration=1.5, pitch=62, string=2, fret=3),
            dict(time=1.1, duration=1, pitch=64, string=1, fret=0),
            dict(time=1.5, duration=.3, pitch=69, string=1, fret=5),
        ]}))
        page.get_by_text("Zapisane fragmenty", exact=True).click()
        page.get_by_role("button", name="Solo", exact=True).click()
        for mode in ("A–B", "song"):
            if mode == "A–B":
                page.get_by_role("tab", name="Nuty", exact=True).click()
                page.get_by_role("button", name="Tryb nauki", exact=True).click()
            else:
                page.get_by_role("tab", name="Próba", exact=True).click()
                self.start_paused("guitar")
            with self.subTest(mode=mode):
                slider = self.view.get_by_label("Pozycja w ćwiczeniu")
                now = self.view.locator(".learn-tab > b[aria-current=true]")
                slider.fill("1.6")
                expect(now).to_have_text(["3", "5"])
                expect(self.view.locator('[data-now="1:5"]')).to_be_visible()
                expect(self.view.locator('[data-now="2:3"]')).to_be_visible()
                expect(self.view.get_by_text("Teraz:", exact=False)).to_have_text(
                    "Teraz: struna 2 · próg 3 / struna 1 · próg 5")
                slider.fill("1.9")
                expect(now).to_have_text(["3"])
                slider.fill("1.2")
                expect(now).to_have_text(["3", "0"])
            page.keyboard.press("Escape")
            expect(self.view).to_have_count(0)

    def test_held_note_crosses_section_without_seeking_outside_it(self):
        self.page.route("**/tabs/guitar", lambda r: r.fulfill(json={"notes": [
            dict(time=7.5, duration=.5, pitch=59, string=2, fret=0),
            dict(time=7.6, duration=.8, pitch=67, string=1, fret=3),
            dict(time=9, duration=.2, pitch=69, string=1, fret=5),
        ]}))
        self.start_paused("guitar")
        slider = self.view.get_by_label("Pozycja w ćwiczeniu")
        slider.fill("8")
        expect(self.view).to_contain_text("Etap 2 z 4")
        slider.fill("8.1")
        expect(self.view.locator(".learn-tab > b[aria-current=true]")).to_have_text(["3"])
        expect(self.view.locator('[data-now="1:3"]')).to_be_visible()
        expect(self.view).to_contain_text("Teraz: struna 1 · próg 3")
        expect(self.view).to_contain_text("Następna: struna 1 · próg 5")
        self.page.keyboard.press("PageUp")
        expect(slider).to_have_value("8")
        expect(self.view).to_contain_text("Etap 2 z 4")
        self.view.get_by_role("button", name="Następna nuta").click()
        expect(slider).to_have_value("9")
        self.page.keyboard.press("PageDown")
        expect(slider).to_have_value("8")
        expect(self.view).to_contain_text("Etap 2 z 4")
        slider.fill("8.4")
        expect(self.view).to_contain_text("Teraz: —")
        skip = self.view.get_by_role("button", name="Pomiń część")
        skip.click()
        skip.click()
        self.view.get_by_role("button", name="Pauza").click()
        slider.fill("8.1")
        expect(self.view).to_contain_text("Teraz: struna 1 · próg 3")
        self.page.keyboard.press("PageUp")
        expect(slider).to_have_value("7.6")

    def test_legacy_fragment_survives_missing_tab_and_unavailable_neighbour(self):
        page = self.page
        page.route("**/tabs/guitar", lambda r: r.fulfill(body="null", content_type="application/json"))
        page.route("**/fragments", lambda r: r.fulfill(json=[
            dict(id="bad", name="Brak", start=0, end=.5),
            dict(id="good", name="Solo", start=.5, end=2),
        ]))
        page.route("**/bad/riffs/guitar", lambda r: r.fulfill(status=503))
        page.route("**/good/riffs/guitar", lambda r: r.fulfill(json={"notes": [
            dict(time=1, duration=.3, pitch=67, string=None, fret=None),
        ]}))
        self.start_paused("guitar")
        expect(self.view).to_contain_text("Następna: MIDI 67")
        expect(self.view.get_by_role("status")).to_contain_text("Nie udało się wczytać wszystkich tabulatur")

    def test_practice_dialogs_release_all_songbook_microphone_tracks(self):
        page = self.page
        page.evaluate("""() => {
          window.streams = [];
          navigator.mediaDevices.getUserMedia = async () => {
            const out = new AudioContext().createMediaStreamDestination();
            out.stream.addTrack(out.stream.getAudioTracks()[0].clone());
            streams.push(out.stream);
            return out.stream;
          };
        }""")
        page.get_by_role("tab", name="Nuty", exact=True).click()
        page.get_by_role("button", name="Dodaj nutę").click()
        coach = page.get_by_role("button", name="Trener riffu", exact=True)
        text = page.get_by_role("tab", name="Tekst", exact=True)
        text.click()
        page.get_by_role("button", name="Śpiewnik", exact=True).click()
        for source in ("stroik", "trenera akordów"):
            for tab, button, name in (("Nuty", coach, "Trener riffu"), ("Próba", self.start, "Tryb nauki")):
                with self.subTest(source=source, dialog=name):
                    enable = page.get_by_role("button", name=f"Włącz {source}", exact=True)
                    enable.click()
                    page.wait_for_function("window.streams.at(-1)?.getTracks().every(t => t.readyState === 'live')")
                    page.get_by_role("tab", name=tab, exact=True).click()
                    button.click()
                    dialog = page.get_by_role("dialog", name=name)
                    expect(dialog).to_be_visible()
                    try:
                        self.assertEqual(page.evaluate("streams.at(-1).getTracks().map(t => t.readyState)"),
                                         ["ended", "ended"])
                    finally:
                        page.keyboard.press("Escape")
                        expect(dialog).to_have_count(0)
                        text.click()
                        # Clean up a still-live stream if the regression returns.
                        stop = page.get_by_role("button", name=f"Wyłącz {source}", exact=True)
                        if stop.is_visible():
                            stop.click()
                    expect(enable).to_be_visible()
        self.assertEqual(page.evaluate("streams.length"), 4)

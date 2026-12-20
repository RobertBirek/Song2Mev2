import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class StudioWorkspaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch()
        cls.addClassCleanup(cls.browser.close)
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(bytes(8000 * 2 * 30))
        cls.audio = audio.getvalue()

    def setUp(self):
        p = self.p = self.browser.new_page(has_touch=True, viewport={"width": 390, "height": 844})
        self.addCleanup(p.close)
        self.errors = []
        p.on("pageerror", lambda e: self.errors.append(str(e)))
        p.route("**/api/**", lambda r: r.fulfill(json=[]))
        p.route("**/api/projects", lambda r: r.fulfill(json=[
            {"id": "a", "name": "Pierwsze promienie słońca.wav", "status": "ready", "stem_count": 16,
             "mix": None, "lyrics": {"words": [{"text": "Dzień", "line": 0, "start": 0, "end": 1}]}},
            {"id": "b", "name": "Zmierzch i długa noc " * 7 + ".wav", "status": "ready", "stem_count": 4, "mix": None}]))
        p.route("**/api/setlists", lambda r: r.fulfill(json=[
            {"id": "s", "name": "Koncert", "revision": 1, "project_ids": ["a", "b"]}]))
        p.route("**/stems/*", lambda r: r.fulfill(body=self.audio, content_type="audio/wav"))
        p.route("**/harmony", lambda r: r.fulfill(json={"key": "D", "changes": [{"time": 0, "chord": "D"}]}))
        p.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        self.button("Otwórz").first.tap()
        self.button("Odtwórz").wait_for()
        p.evaluate("document.fonts.ready")

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def button(self, name):
        return self.p.get_by_role("button", name=name, exact=True)

    def tab(self, name):
        return self.p.get_by_role("tab", name=name, exact=True)

    def reachable(self, locator):
        expect(locator).to_be_in_viewport(ratio=1, timeout=2500)
        self.assertTrue(locator.evaluate("""e => {
          const r=e.getBoundingClientRect();
          return e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));
        }"""))

    def test_transport_stays_reachable_above_and_below_tracks_and_outside_studio(self):
        p = self.p
        for w, h in [(1440, 900), (320, 640), (390, 844), (667, 375), (768, 1024), (1366, 768)]:
            p.set_viewport_size({"width": w, "height": h})
            bar = p.locator(".transport")
            self.assertLessEqual(bar.bounding_box()["height"], 110 if w < 560 else 75)
            self.reachable(p.get_by_label("Głośność miksu", exact=True))
            self.assertEqual(bar.locator("button, input").evaluate_all("""controls => controls.filter(e =>
                Math.min(e.offsetWidth, e.offsetHeight) < 44).map(e => e.getAttribute('aria-label'))"""), [])
            self.assertEqual(p.locator(".track").evaluate_all("""tracks => tracks.flatMap(row => {
                const left = row.querySelector('.wave-area').getBoundingClientRect().left;
                return [...row.querySelectorAll('button, label, output')].filter(e =>
                    e.getBoundingClientRect().right > left).map(e => e.getAttribute('aria-label') || e.textContent);
            })"""), [], f"Kontrolki zachodzą na wykres przy szerokości {w} px")
            self.assertAlmostEqual(p.locator(".timeline-ruler").bounding_box()["x"],
                                   p.locator(".wave-area").first.bounding_box()["x"], delta=1)
            for index in (0, 15):
                mute = p.locator(".track-buttons").nth(index).locator("button").first
                mute.evaluate("e => e.scrollIntoView({block:'center'})")
                self.reachable(mute)
                self.reachable(self.button("Odtwórz"))
                self.reachable(p.get_by_label("Pozycja odtwarzania", exact=True))
                self.reachable(p.locator(".loop button").last)
                self.assertEqual(p.evaluate("document.documentElement.scrollWidth"), w)
                self.assertEqual(p.locator(".transport").evaluate("e => e.scrollWidth <= e.clientWidth"), True)
        self.button("Odtwórz").click()
        for name in ("Setlista", "Ćwiczenia", "Studio"):
            self.button(name).click()
            self.reachable(self.button("Pauza"))
        self.button("Pauza").click()
        self.assertGreater(float(p.locator(".transport input").first.input_value()), 0)
        self.button("Od początku").click()
        expect(p.get_by_label("Pozycja odtwarzania", exact=True)).to_have_value("0")
        self.button("Projekty").click()
        expect(p.locator(".transport")).to_have_count(0)

    def test_icon_tooltips_keyboard_space_and_slider(self):
        p = self.p
        play = self.button("Odtwórz")
        expect(play.locator("svg")).to_have_count(1)
        play.hover()
        tip = p.get_by_role("tooltip")
        expect(tip).to_contain_text("Odtwórz")
        self.reachable(tip)
        p.keyboard.press("Escape")
        expect(tip).to_have_count(0)
        p.mouse.move(1, 1)
        play.focus()
        p.keyboard.press("Tab")
        p.keyboard.press("Shift+Tab")
        expect(tip).to_contain_text("Odtwórz")
        p.keyboard.press("Space")
        expect(self.button("Pauza")).to_be_visible()
        p.get_by_label("Pozycja odtwarzania", exact=True).press("Space")
        expect(self.button("Pauza")).to_be_visible()
        p.evaluate("document.activeElement.blur()")
        p.keyboard.press("Space")
        expect(play).to_be_visible()

    def test_tab_keyboard_and_audio_continuity_preserve_edits(self):
        p = self.p
        expect(p.get_by_role("tab")).to_have_count(5)
        self.tab("Miks").focus()
        p.keyboard.press("ArrowRight")
        expect(self.tab("Próba")).to_be_focused()
        p.keyboard.press("End")
        p.keyboard.press("Enter")
        expect(self.button("Pobierz cały miks")).to_be_visible()
        self.tab("Próba").click()
        tempo = p.get_by_label("Tempo ćwiczeń", exact=True)
        tempo.select_option("0.75")
        expect(tempo).to_have_value("0.75")
        volume = p.get_by_label("Głośność miksu", exact=True)
        volume.fill("0.63")
        position = p.get_by_label("Pozycja odtwarzania", exact=True)
        position.fill("22")
        self.button("B 0:30").tap()
        position.fill("3")
        self.button("A 0:00").tap()
        self.button("Pętla A–B").tap()
        self.tab("Tekst").click()
        field = p.get_by_label("Słowo 1", exact=True)
        field.fill("Moja")
        field.press("Space")
        expect(field).to_have_value("Moja ")
        p.evaluate("""() => {
          window.played = [];
          const start = AudioBufferSourceNode.prototype.start;
          AudioBufferSourceNode.prototype.start = function (...args) {
            if (this.loop) {
              const entry = {a:this.loopStart, b:this.loopEnd, rate:this.playbackRate.value, ended:false};
              this.addEventListener('ended', () => entry.ended = true);
              played.push(entry);
            }
            return start.apply(this, args);
          };
        }""")
        self.button("Odtwórz").tap()
        for name in ("Miks", "Próba", "Nuty", "Eksport", "Tekst"):
            self.tab(name).tap()
            expect(self.tab(name)).to_have_attribute("aria-selected", "true")
            expect(p.get_by_role("tabpanel")).to_have_count(1)
            self.reachable(self.button("Pauza"))
        expect(field).to_have_value("Moja ")
        self.assertGreater(float(position.input_value()), 3)
        expect(volume).to_have_value("0.63")
        expect(self.button("Pętla A–B")).to_have_attribute("aria-pressed", "true")
        self.assertEqual(p.evaluate("played"), [{"a": 3, "b": 22, "rate": 0.75, "ended": False}] * 16)
        self.assertEqual(p.evaluate("performance.getEntriesByType('resource').filter(r=>r.name.includes('/stems/')).length"), 16)

    def test_waveforms_only_rescan_after_actual_resize(self):
        p = self.p
        p.evaluate("""() => {
          window.draws = [];
          const stroke = CanvasRenderingContext2D.prototype.stroke;
          CanvasRenderingContext2D.prototype.stroke = function (...args) {
            if (this.canvas.matches('.waveform')) draws.push(this.canvas.clientWidth);
            return stroke.apply(this, args);
          };
        }""")
        self.tab("Próba").tap()
        self.tab("Miks").tap()
        p.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))")
        self.assertEqual(p.evaluate("draws"), [])
        p.set_viewport_size({"width": 768, "height": 1024})
        p.wait_for_function("draws.length >= 16")
        self.assertEqual(p.evaluate("draws"), [p.locator(".waveform").first.evaluate("c => c.clientWidth")] * 16)

    def test_completed_line_timing_survives_switches_and_incomplete_timing_stops(self):
        p = self.p
        self.tab("Tekst").tap()
        tap = self.button("Wystukaj czasy wersów")
        tap.tap()
        self.tab("Miks").tap()
        p.evaluate("document.activeElement.blur()")
        p.keyboard.press("Space")
        expect(self.button("Pauza")).to_be_visible()
        self.button("Pauza").tap()
        self.tab("Tekst").tap()
        tap.tap()
        self.button("Zaznacz wejście").tap()
        apply = self.button("Zastosuj czasy")
        expect(apply).to_be_visible()
        self.tab("Miks").tap()
        self.tab("Tekst").tap()
        expect(apply).to_be_visible()
        self.button("Nagraj partię").tap()
        p.get_by_role("dialog").wait_for()
        p.keyboard.press("Escape")
        apply.tap(timeout=3000)
        expect(p.get_by_text("Zastosowano czasy wersów.", exact=False)).to_be_visible()

    def test_setlist_targets_visible_text_and_save_error_near_controls(self):
        self.button("Setlista").click()
        self.button("Uzupełnij tekst").click()
        self.reachable(self.button("Przygotuj tekst"))
        expect(self.tab("Tekst")).to_have_attribute("aria-selected", "true")
        expect(self.tab("Tekst")).to_be_focused()
        self.p.route("**/mix", lambda r: r.fulfill(status=503, json={"detail": "Błąd zapisu miksu"}), times=1)
        self.button("Zapisz miks").tap()
        self.reachable(self.p.get_by_text("Błąd zapisu miksu", exact=True))
        self.button("Zapisz miks").tap()
        self.reachable(self.p.get_by_text("Zapisano ustawienia miksu.", exact=True))

    def test_refine_guitar_link_switches_to_mix_and_focuses_action(self):
        self.button("Projekty").click()
        self.button("Otwórz").click()
        self.tab("Nuty").click()
        self.p.get_by_role("link", name="Przejdź do wydzielania gitary").click()
        expect(self.tab("Miks")).to_have_attribute("aria-selected", "true")
        refine = self.button("Wydziel gitarę i pianino")
        self.reachable(refine)
        expect(refine).to_be_focused()

    def test_bass_ladder_keeps_instrument_and_guide_after_reopening_notation(self):
        p = self.p
        self.button("Pętla A–B").tap()
        self.tab("Nuty").tap()
        instrument = p.get_by_role("combobox", name="Instrument", exact=True)
        expect(instrument).to_have_value("guitar")
        instrument.select_option("bass")
        self.button("Dodaj nutę").tap()
        guide = p.get_by_role("checkbox", name="Odtwarzaj nuty z tabulatury")
        guide.check()
        self.button("Drabinka 1+3: 60–100%").tap()
        expect(self.button("Pauza")).to_be_visible()
        scope = p.get_by_role("combobox", name="Zakres tabulatury", exact=True)
        expect(instrument).to_be_disabled()
        expect(scope).to_be_disabled()
        self.button("Tonacja i akordy").tap()
        self.button("Nuty i tabulatura").tap()
        expect(instrument).to_have_value("bass")
        expect(guide).to_be_checked()
        expect(guide).to_be_disabled()
        self.button("Pauza").tap()
        self.button("Setlista").tap()
        self.button("Studio").tap()
        expect(instrument).to_have_value("bass")
        expect(guide).to_be_checked()
        expect(p.get_by_role("img", name="Gryf basu")).to_be_visible()
        self.button("Pętla A–B").tap()
        expect(instrument).to_be_enabled()
        expect(scope).to_be_enabled()
        expect(guide).to_be_enabled()

    def test_book_preferences_survive_tab_switch(self):
        self.tab("Tekst").click()
        self.button("Śpiewnik").click()
        capo = self.p.get_by_role("combobox", name="Kapodaster", exact=True)
        capo.select_option("3")
        self.tab("Nuty").click()
        self.button("Tonacja i akordy").click()
        self.tab("Tekst").click()
        expect(capo).to_have_value("3")
        expect(self.p.get_by_role("region", name="Tonacja i akordy")).to_be_hidden()

    def test_source_can_be_closed_and_metadata_is_optional(self):
        self.button("Oryginał").click()
        preview = self.p.get_by_role("region", name="Oryginalny utwór")
        expect(preview).to_be_focused()
        self.reachable(preview.locator("audio"))
        title = preview.get_by_label("Tytuł", exact=True)
        expect(title).to_be_hidden()
        preview.get_by_text("Informacje o utworze", exact=True).click()
        expect(title).to_be_visible()
        self.button("Zamknij podgląd").click()
        expect(preview).to_have_count(0)

    def test_preview_keeps_metadata_if_save_fails(self):
        p = self.p
        pending = []
        p.route("**/projects/a/metadata", lambda route: pending.append(route))
        self.button("Oryginał").tap()
        p.get_by_text("Informacje o utworze", exact=True).tap()
        title = p.get_by_label("Tytuł", exact=True)
        title.fill("Nowy tytuł")
        with p.expect_request("**/projects/a/metadata"):
            self.button("Zapisz informacje").tap()
        close = self.button("Zamknij podgląd")
        expect(close).to_be_disabled(timeout=1500)
        self.button("Studio").tap()
        expect(self.button("Oryginał")).to_be_disabled()
        self.button("Projekty").tap()
        p.get_by_text("Informacje o utworze", exact=True).tap()
        pending[0].fulfill(status=503, json={"detail": "Zapis tytułu nie powiódł się"})
        expect(p.get_by_role("alert")).to_contain_text("Zapis tytułu nie powiódł się")
        expect(title).to_have_value("Nowy tytuł")
        expect(close).to_be_enabled()

    def test_loading_next_project_releases_songbook_mic_even_on_cancel(self):
        p = self.p
        pending = []
        p.route("**/api/projects/b/stems/*", lambda route: pending.append(route))
        p.evaluate("""() => {
          navigator.mediaDevices.getUserMedia = async () => {
            const stream = new AudioContext().createMediaStreamDestination().stream;
            window.mic = stream.getTracks()[0];
            return stream;
          };
        }""")
        self.tab("Tekst").tap()
        self.button("Śpiewnik").tap()
        self.button("Włącz stroik").tap()
        p.wait_for_function("window.mic?.readyState === 'live'")
        self.button("Następny").tap()
        self.button("Anuluj wczytywanie").wait_for()
        p.wait_for_function("mic.readyState === 'ended'", timeout=2500)
        self.button("Anuluj wczytywanie").tap()
        expect(self.button("Włącz stroik")).to_be_visible()
        self.assertEqual(p.evaluate("mic.readyState"), "ended")
        for route in pending:
            route.abort()

    def test_loading_keeps_focus_and_cancel_in_landscape(self):
        p = self.p
        self.button("Projekty").click()
        p.set_viewport_size({"width": 667, "height": 375})
        pending = []
        p.route("**/api/projects/b/stems/*", lambda r: pending.append(r))
        self.button("Otwórz").click()
        modal = p.get_by_role("dialog", name="Wczytywanie projektu")
        cancel = self.button("Anuluj wczytywanie")
        self.reachable(cancel)
        expect(cancel).to_be_focused()
        for key in ["Tab", "Tab", "Shift+Tab"]:
            p.keyboard.press(key)
            self.assertTrue(p.evaluate("document.activeElement === document.body || !!document.activeElement.closest('dialog')"))
        p.keyboard.press("Escape")
        expect(modal).to_have_count(0)
        for route in pending:
            route.abort()

    def test_stage_and_recording_return_focus_and_keep_controls_in_landscape(self):
        self.p.set_viewport_size({"width": 667, "height": 375})
        for button in ("Tryb sceniczny", "Nagraj partię"):
            trigger = self.button(button)
            trigger.press("Enter")
            modal = self.p.get_by_role("dialog")
            expect(modal).to_be_visible()
            if button == "Tryb sceniczny":
                self.reachable(self.button("Graj"))
                self.reachable(modal.get_by_role("button", name="Następny", exact=True))
                self.button("Widok uproszczony").click()
                self.reachable(modal.get_by_role("button", name="Następny", exact=True))
            else:
                self.p.locator(".take-calibration summary").click()
                self.reachable(self.button("Rozpocznij nagrywanie"))
            self.p.keyboard.press("Escape")
            expect(trigger).to_be_focused()

    def test_long_next_title_can_be_scrolled_without_changing_song(self):
        self.p.set_viewport_size({"width": 320, "height": 640})
        self.button("Tryb sceniczny").tap()
        upcoming = self.p.locator(".stage-next strong")
        upcoming.focus()
        expect(upcoming).to_be_focused()
        self.p.keyboard.press("PageDown")
        self.p.wait_for_function("document.querySelector('.stage-next strong')?.scrollTop > 0", timeout=2500)
        expect(self.p.locator(".stage h2")).to_contain_text("Pierwsze promienie")

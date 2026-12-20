import io
import json
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def open_song(page, project="a"):
    row = page.locator("li").filter(has_text=f"Projekt {project}.wav")
    button(row, "Otwórz").click()
    button(page, "Karaoke").wait_for()


def editors(page):
    for label in ("Karaoke", "Tonacja i akordy", "Nuty i tabulatura"):
        button(page, label).click()
    expect(page.get_by_label("Akord 1", exact=True)).to_be_visible()


def edit_all(page, word="Szkic"):
    page.get_by_label("Słowo 1", exact=True).fill(word)
    page.get_by_label("Akord 1", exact=True).select_option("Em")
    button(page, "Dodaj nutę").click()
    page.get_by_label("MIDI nuty 1", exact=True).fill("67")


def block_draft_writes(page):
    page.evaluate("""() => {
      const save = Storage.prototype.setItem;
      Storage.prototype.setItem = function(key, value) {
        if (key.startsWith('song2me:draft:')) throw new DOMException('Full', 'QuotaExceededError');
        save.call(this, key, value);
      };
    }""")


class DraftsTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        context = self.context = browser.new_context()
        self.puts = []
        context.on("request", lambda r: self.puts.append(r.url) if r.method == "PUT" else None)
        pcm = io.BytesIO()
        with wave.open(pcm, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(bytes(4 * 16000))
        self.songs = [
            {"id": key, "name": f"Projekt {key}.wav", "status": "ready", "stem_count": 6,
             "mix": {"start": 1, "end": 3, "tracks": {}},
             "lyrics": {"words": [{"text": key, "line": 0, "start": 0, "end": 1}]}}
            for key in ("a", "ab")
        ]
        context.route("**/api/**", lambda r: r.fulfill(json=[]))
        context.route("**/api/projects", lambda r: r.fulfill(json=self.songs))
        context.route("**/stems/*", lambda r: r.fulfill(body=pcm.getvalue(), content_type="audio/wav"))
        context.route("**/harmony", lambda r: r.fulfill(json={
            "key": "D", "uncertain": False, "changes": [{"time": 0, "chord": "D"}]}))
        for path in ("**/riffs/*", "**/tabs/*"):
            context.route(path, lambda r: r.fulfill(body="null", content_type="application/json"))

    def new_page(self, on_dialog=None):
        page = self.context.new_page()
        page.on("dialog", on_dialog or (lambda d: d.accept()))
        page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        return page

    def test_transcription_needs_consent_to_replace_manual_or_restored_lyrics(self):
        prompts = []

        def decide(dialog):
            if dialog.type == "confirm":
                prompts.append(dialog.message)
                if len(prompts) <= 2:
                    return dialog.dismiss()
            dialog.accept()

        p = self.new_page(decide)
        p.route("**/lyrics/transcription", lambda r: r.fulfill(json={
            "status": "ready", "error": None, "result": {"words": [
                {"text": "Propozycja", "line": 0, "start": 0, "end": 1}]}}))
        open_song(p)
        button(p, "Karaoke").click()
        load, word = button(p, "Wczytaj propozycję"), p.get_by_label("Słowo 1", exact=True)
        load.click()
        expect(word).to_have_value("Propozycja")
        self.assertEqual(prompts, [])
        word.fill("Ręcznie")
        load.click()
        self.assertEqual(len(prompts), 1)
        expect(word).to_have_value("Ręcznie")
        p.reload()
        open_song(p)
        button(p, "Karaoke").click()
        button(p, "Przywróć szkic tekstu").click()
        expect(word).to_have_value("Ręcznie")
        load.click()
        self.assertEqual(len(prompts), 2)
        expect(word).to_have_value("Ręcznie")
        load.click()
        expect(word).to_have_value("Propozycja")
        self.assertEqual(self.puts, [])

    def test_empty_transcription_cannot_erase_the_draft(self):
        p = self.new_page()
        p.route("**/lyrics/transcription", lambda r: r.fulfill(json={
            "status": "ready", "error": None, "result": {"words": []}}))
        open_song(p)
        button(p, "Karaoke").click()
        word = p.get_by_label("Słowo 1", exact=True)
        word.fill("Poprawiony")
        load = button(p, "Wczytaj propozycję")
        expect(load).to_be_disabled()
        expect(word).to_have_value("Poprawiony")
        p.reload()
        open_song(p)
        button(p, "Karaoke").click()
        button(p, "Przywróć szkic tekstu").click()
        expect(word).to_have_value("Poprawiony")
        self.assertEqual(self.puts, [])

    def test_reload_and_reopen_require_a_decision_for_each_editor(self):
        p = self.new_page()
        open_song(p)
        editors(p)
        edit_all(p)
        p.get_by_text("Siatka rytmiczna", exact=True).click()
        p.get_by_label("BPM siatki").fill("95")
        p.reload()
        open_song(p, "ab")
        editors(p)
        expect(p.get_by_label("Słowo 1", exact=True)).to_have_value("ab")
        expect(p.get_by_role("button", name="Przywróć szkic")).to_have_count(0)
        button(p, "Projekty").click()
        open_song(p)
        editors(p)
        expect(p.get_by_role("button", name="Przywróć szkic")).to_have_count(3)
        expect(p.get_by_label("Słowo 1", exact=True)).to_have_value("a")
        expect(p.get_by_label("Akord 1", exact=True)).to_have_value("D")
        expect(p.get_by_label("MIDI nuty 1")).to_have_count(0)
        p.close()

        p = self.new_page()
        open_song(p)
        editors(p)
        button(p, "Przywróć szkic tekstu").click()
        button(p, "Przywróć szkic akordów").click()
        button(p, "Przywróć szkic tabulatury").click()
        panel = button(p, "Nuty i tabulatura")
        panel.click()
        panel.click()
        expect(p.get_by_label("Słowo 1", exact=True)).to_have_value("Szkic")
        expect(p.get_by_label("Akord 1", exact=True)).to_have_value("Em")
        expect(p.get_by_label("MIDI nuty 1")).to_have_value("67")
        p.get_by_text("Siatka rytmiczna", exact=True).click()
        expect(p.get_by_label("BPM siatki")).to_have_value("95")
        self.assertEqual(self.puts, [])
        button(p, "Zapisz tekst").click()
        expect(p.get_by_text("Zapisano tekst karaoke.")).to_be_visible()
        button(p, "Zapisz akordy").click()
        expect(p.get_by_text("Zapisano tonację i akordy.")).to_be_visible()
        p.reload()
        open_song(p)
        editors(p)
        expect(p.get_by_role("button", name="Przywróć szkic")).to_have_count(1)
        button(p, "Odrzuć szkic tabulatury").click()
        p.reload()
        open_song(p)
        editors(p)
        expect(p.get_by_role("button", name="Przywróć szkic")).to_have_count(0)
        self.assertEqual(len(self.puts), 2)

    def test_riff_moves_to_named_fragment_and_stays_separate_from_full_song_and_bass(self):
        p = self.new_page()
        part = {"id": "part", "name": "Zwrotka", "start": 1, "end": 3}
        other = dict(part, id="other", name="Refren")
        fragments = [other]

        def fragment_route(route):
            if route.request.method == "POST":
                fragments.append(part)
                route.fulfill(json=part)
            else:
                route.fulfill(json=fragments)

        p.route("**/fragments", fragment_route)
        open_song(p)
        button(p, "Nuty i tabulatura").click()
        button(p, "Dodaj nutę").click()
        midi = p.get_by_label("MIDI nuty 1")
        midi.fill("66")
        p.get_by_text("Zapisane fragmenty", exact=True).click()
        p.get_by_label("Nazwa fragmentu").fill("Zwrotka")
        button(p, "Zapisz fragment A–B").click()
        expect(button(p, "Zapisz tabulaturę")).to_be_enabled()
        expect(midi).to_have_value("66")
        scope = p.get_by_label("Zakres tabulatury")
        scope.select_option("full")
        button(p, "Dodaj nutę").click()
        midi.fill("70")
        p.reload()
        open_song(p)
        button(p, "Nuty i tabulatura").click()
        restore = button(p, "Przywróć szkic tabulatury")
        expect(restore).to_have_count(0)
        p.get_by_text("Zapisane fragmenty", exact=True).click()
        button(p, "Refren").click()
        expect(button(p, "Zapisz tabulaturę")).to_be_enabled()
        expect(restore).to_have_count(0)
        button(p, "Zwrotka").click()
        expect(restore).to_be_visible()
        instrument = p.get_by_role("combobox", name="Instrument", exact=True)
        instrument.select_option("bass")
        expect(button(p, "Zapisz tabulaturę")).to_be_enabled()
        expect(restore).to_have_count(0)
        instrument.select_option("guitar")
        restore.click()
        expect(midi).to_have_value("66")
        button(p, "Zapisz tabulaturę").click()
        expect(p.get_by_text("Zapisano tabulaturę.")).to_be_visible()
        scope.select_option("full")
        restore.click()
        expect(midi).to_have_value("70")
        p.reload()
        open_song(p)
        p.get_by_text("Zapisane fragmenty", exact=True).click()
        button(p, "Zwrotka").click()
        button(p, "Nuty i tabulatura").click()
        expect(button(p, "Zapisz tabulaturę")).to_be_enabled()
        expect(restore).to_have_count(0)

    def test_deleted_fragment_in_another_tab_recovers_as_separate_ab_with_original_grid(self):
        bounds = {"start": 0.342345, "end": 2.254321}
        self.songs[0]["mix"].update(bounds)
        fragments = [dict(bounds, id="first", name="Zwrotka"), dict(bounds, id="later", name="Refren")]
        self.context.route("**/fragments", lambda route: route.fulfill(json=fragments))

        def delete(route):
            self.assertEqual(route.request.method, "DELETE")
            fragments.pop(0)
            route.fulfill(status=204)

        self.context.route("**/fragments/first", delete)
        p, other = self.new_page(), self.new_page()
        open_song(p)
        button(p, "Nuty i tabulatura").click()
        instrument = p.get_by_role("combobox", name="Instrument", exact=True)
        instrument.select_option("bass")
        button(p, "Dodaj nutę").click()
        midi = p.get_by_label("MIDI nuty 1")
        midi.fill("46")
        p.get_by_text("Zapisane fragmenty", exact=True).click()
        button(p, "Zwrotka").click()
        instrument.select_option("bass")
        button(p, "Dodaj nutę").click()
        midi.fill("48")
        p.get_by_text("Siatka rytmiczna", exact=True).click()
        p.get_by_label("BPM siatki").fill("95")
        time = p.get_by_label("Czas nuty 1")
        original = [time.get_attribute(attr) for attr in ("min", "max")]
        open_song(other)
        other.get_by_text("Zapisane fragmenty", exact=True).click()
        button(other, "Usuń fragment: Zwrotka").click()
        expect(button(other, "Zwrotka")).to_have_count(0)
        self.songs[0]["mix"].update(start=1, end=3)
        p.reload()
        open_song(p)
        p.get_by_text("Zapisane fragmenty", exact=True).click()
        button(p, "Refren").click()
        button(p, "Nuty i tabulatura").click()
        instrument.select_option("bass")
        expect(button(p, "Zapisz tabulaturę")).to_be_enabled()
        restore = button(p, "Przywróć szkic tabulatury")
        expect(restore).to_have_count(0)
        ranges = p.get_by_role("button", name="Wybierz zakres szkicu: Bas")
        expect(ranges).to_have_count(2)
        ranges.filter(has_text="z fragmentu").click()
        expect(instrument).to_have_value("bass")
        expect(button(p, "Zapisz tabulaturę")).to_be_disabled()
        expect(midi).to_have_count(0)
        restore.click()
        expect(midi).to_have_value("48")
        self.assertEqual([time.get_attribute(attr) for attr in ("min", "max")], original)
        p.get_by_text("Siatka rytmiczna", exact=True).click()
        expect(p.get_by_label("BPM siatki")).to_have_value("95")
        midi.fill("49")
        ranges.filter(has_not_text="z fragmentu").click()
        restore.click()
        expect(midi).to_have_value("46")
        self.assertEqual(self.puts, [])

    def test_naming_a_new_guitar_draft_after_recovering_bass_keeps_both_parts_separate(self):
        self.name_after_recovery("bass", "48", "guitar", "67")

    def test_naming_a_new_bass_draft_after_recovering_guitar_keeps_bass_selected(self):
        self.name_after_recovery("guitar", "67", "bass", "48")

    def test_naming_an_unnamed_bass_range_after_switching_to_guitar_keeps_guitar_selected(self):
        self.name_after_recovery("bass", "48", "guitar", "67", named=False)

    def name_after_recovery(self, original, original_pitch, editing, new_pitch, named=True):
        p = self.new_page()
        old = {"start": 1, "end": 3, "id": "removed", "name": "Stary fragment"}
        new = dict(old, id="added", name="Nowy fragment")
        fragments = [old] if named else []

        def fragment_route(route):
            if route.request.method == "POST":
                fragments.append(new)
                route.fulfill(json=new)
            else:
                route.fulfill(json=fragments)

        p.route("**/fragments", fragment_route)
        open_song(p)
        if named:
            p.get_by_text("Zapisane fragmenty", exact=True).click()
            button(p, "Stary fragment").click()
        button(p, "Nuty i tabulatura").click()
        instrument = p.get_by_role("combobox", name="Instrument", exact=True)
        instrument.select_option(original)
        button(p, "Dodaj nutę").click()
        midi = p.get_by_label("MIDI nuty 1")
        midi.fill(original_pitch)
        fragments.clear()
        p.reload()
        open_song(p)
        button(p, "Nuty i tabulatura").click()
        recovered = p.get_by_role("button", name="Wybierz zakres szkicu:")
        if named:
            recovered = recovered.filter(has_text="z fragmentu removed")
        recovered.click()
        restore = button(p, "Przywróć szkic tabulatury")
        restore.click()
        expect(midi).to_have_value(original_pitch)
        instrument.select_option(editing)
        button(p, "Dodaj nutę").click()
        midi.fill(new_pitch)
        instrument.select_option(original)
        expect(midi).to_have_value(original_pitch)
        instrument.select_option(editing)
        expect(midi).to_have_value(new_pitch)
        p.get_by_text("Zapisane fragmenty", exact=True).click()
        p.get_by_label("Nazwa fragmentu").fill("Nowy fragment")
        button(p, "Zapisz fragment A–B").click()
        expect(button(p, "Nowy fragment")).to_be_visible()
        expect(button(p, "Zapisz tabulaturę")).to_be_enabled()
        expect(instrument).to_have_value(editing)
        expect(midi).to_have_value(new_pitch)
        p.reload()
        open_song(p)
        p.get_by_text("Zapisane fragmenty", exact=True).click()
        button(p, "Nowy fragment").click()
        button(p, "Nuty i tabulatura").click()
        instrument.select_option(editing)
        restore.click()
        expect(midi).to_have_value(new_pitch)
        instrument.select_option(original)
        if named:
            expect(restore).to_have_count(0)
            recovered.click()
        restore.click()
        expect(midi).to_have_value(original_pitch)
        expect(button(p, "Zapisz tabulaturę")).to_be_enabled(enabled=not named)
        self.assertEqual(self.puts, [])

    def test_select_unsaved_playback_range_before_restoring_bass_draft(self):
        p = self.new_page()
        errors, posts = [], []
        p.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        p.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
        open_song(p)
        # Move the audio clock between frames to mark times the seek slider cannot reproduce.
        p.evaluate("""() => {
          window.audioNow = 0;
          Object.defineProperty(AudioContext.prototype, 'currentTime', {get: () => audioNow});
        }""")
        button(p, "Odtwórz").click()
        for index, timestamp in enumerate((0.342345, 2.254321)):
            p.evaluate("time => window.audioNow = time", timestamp)
            p.wait_for_function("min => document.querySelector('[aria-label=\"Pozycja odtwarzania\"]').valueAsNumber > min",
                                arg=timestamp - 0.2)
            p.locator(".loop button").nth(index).click()
        button(p, "Pauza").click()
        button(p, "Nuty i tabulatura").click()
        instrument = p.get_by_role("combobox", name="Instrument", exact=True)
        instrument.select_option("bass")
        button(p, "Dodaj nutę").click()
        midi = p.get_by_label("MIDI nuty 1")
        midi.fill("48")
        time = p.get_by_label("Czas nuty 1")
        bounds = [time.get_attribute(attr) for attr in ("min", "max")]
        for value in bounds:
            self.assertNotEqual(float(value), round(float(value), 2))
        p.reload()
        open_song(p, "ab")
        button(p, "Nuty i tabulatura").click()
        choose = p.get_by_role("button", name="Wybierz zakres szkicu")
        expect(choose).to_have_count(0)
        button(p, "Projekty").click()
        open_song(p)
        button(p, "Nuty i tabulatura").click()
        expect(p.locator(".riff-panel")).to_contain_text("1.00–3.00")
        restore = button(p, "Przywróć szkic tabulatury")
        expect(restore).to_have_count(0)
        expect(choose).to_contain_text("Bas")
        choose.click()
        expect(instrument).to_have_value("bass")
        expect(midi).to_have_count(0)
        restore.click()
        expect(midi).to_have_value("48")
        self.assertEqual([time.get_attribute(attr) for attr in ("min", "max")], bounds)
        expect(button(p, "Zapisz tabulaturę")).to_be_disabled()
        self.assertEqual(self.puts, [])
        self.assertEqual(posts, [])
        self.assertEqual(errors, [])

    def test_late_put_keeps_newer_lyrics_and_riff_after_reload(self):
        p = self.new_page()
        open_song(p)
        editors(p)
        field = p.get_by_label("Słowo 1", exact=True)
        midi = p.get_by_label("MIDI nuty 1")
        scope = p.get_by_label("Zakres tabulatury")
        scope.select_option("full")
        button(p, "Dodaj nutę").click()
        field.fill("Pierwsza")
        for path, action in (("lyrics", "Zapisz tekst"), ("tabs/guitar", "Zapisz tabulaturę")):
            url = f"**/api/projects/a/{path}"
            pending = []
            p.route(url, lambda route: pending.append(route), times=1)
            with p.expect_request(url):
                button(p, action).click()
            if path == "lyrics":
                field.fill("Nowsza")
            else:
                scope.select_option("fragment")
                scope.select_option("full")
                midi.fill("71")
            with p.expect_response(url):
                pending.pop().fulfill(status=204)
            expect(button(p, action)).to_be_enabled()
        p.reload()
        open_song(p)
        editors(p)
        button(p, "Przywróć szkic tekstu").click()
        expect(field).to_have_value("Nowsza")
        scope.select_option("full")
        button(p, "Przywróć szkic tabulatury").click()
        expect(midi).to_have_value("71")

    def test_concurrent_tabs_save_and_discard_only_their_own_version(self):
        first, second = self.new_page(), self.new_page()
        for page in (first, second):
            open_song(page)
            editors(page)
        edit_all(first, "Pierwsza")
        button(second, "Przywróć szkic tekstu").click()
        pending = []
        first.route("**/lyrics", lambda r: pending.append(r))
        with first.expect_request("**/lyrics"):
            button(first, "Zapisz tekst").click()
        second.get_by_label("Słowo 1", exact=True).fill("Druga")
        second.get_by_label("Akord 1", exact=True).select_option("G")
        button(second, "Dodaj nutę").click()
        second.get_by_label("MIDI nuty 1").fill("65")
        with first.expect_response("**/lyrics"):
            pending.pop().fulfill(status=204)
        button(first, "Zapisz akordy").click()
        expect(first.get_by_text("Zapisano tonację i akordy.")).to_be_visible()
        third = self.new_page()
        open_song(third)
        editors(third)
        button(third, "Przywróć szkic tekstu").click()
        expect(third.get_by_label("Słowo 1", exact=True)).to_have_value("Druga")
        button(third, "Przywróć szkic akordów").click()
        expect(third.get_by_label("Akord 1", exact=True)).to_have_value("G")
        discard = button(third, "Odrzuć szkic tabulatury")
        expect(discard).to_have_count(2)
        discard.last.click()
        button(third, "Przywróć szkic tabulatury").click()
        expect(third.get_by_label("MIDI nuty 1")).to_have_value("65")
        expect(first.get_by_label("MIDI nuty 1")).to_have_value("67")

    def test_storage_failure_is_visible_per_editor_and_preserves_tab_edits(self):
        p = self.new_page()
        p.evaluate("""() => {
          Storage.prototype.setItem = () => { throw new DOMException('Full', 'QuotaExceededError'); };
        }""")
        open_song(p)
        editors(p)
        edit_all(p)
        warning = p.get_by_role("alert").filter(has_text="tylko w tej karcie")
        expect(warning).to_have_count(3)
        button(p, "Projekty").click()
        open_song(p, "ab")
        editors(p)
        expect(warning).to_have_count(0)
        button(p, "Projekty").click()
        open_song(p)
        editors(p)
        expect(warning).to_have_count(3)
        expect(p.get_by_label("Słowo 1", exact=True)).to_have_value("Szkic")
        expect(p.get_by_label("Akord 1", exact=True)).to_have_value("Em")
        expect(p.get_by_label("MIDI nuty 1")).to_have_value("67")
        button(p, "Zapisz tekst").click()
        expect(p.get_by_text("Zapisano tekst karaoke.")).to_be_visible()
        expect(warning).to_have_count(2)

    def test_put_of_memory_only_edits_keeps_the_previous_durable_versions(self):
        first, second = self.new_page(), self.new_page()
        for page in (first, second):
            open_song(page)
            editors(page)
            page.get_by_label("Zakres tabulatury").select_option("full")
            expect(button(page, "Dodaj nutę")).to_be_enabled()
        edit_all(first, "Pierwsza")
        for area in ("tekstu", "akordów", "tabulatury"):
            button(second, f"Przywróć szkic {area}").click()
        block_draft_writes(first)
        first.get_by_label("Słowo 1", exact=True).fill("Druga")
        first.get_by_label("Akord 1", exact=True).select_option("G")
        first.get_by_label("MIDI nuty 1").fill("71")
        warning = first.get_by_role("alert").filter(has_text="tylko w tej karcie")
        expect(warning).to_have_count(3)
        for action, confirmation in (("Zapisz tekst", "Zapisano tekst karaoke."),
                                     ("Zapisz akordy", "Zapisano tonację i akordy."),
                                     ("Zapisz tabulaturę", "Zapisano tabulaturę.")):
            button(first, action).click()
            expect(first.get_by_text(confirmation)).to_be_visible()
        expect(warning).to_have_count(0)
        second.reload()
        open_song(second)
        editors(second)
        second.get_by_label("Zakres tabulatury").select_option("full")
        expect(second.get_by_role("button", name="Przywróć szkic")).to_have_count(3)
        for area in ("tekstu", "akordów", "tabulatury"):
            button(second, f"Przywróć szkic {area}").click()
        expect(second.get_by_label("Słowo 1", exact=True)).to_have_value("Pierwsza")
        expect(second.get_by_label("Akord 1", exact=True)).to_have_value("Em")
        expect(second.get_by_label("MIDI nuty 1")).to_have_value("67")
        self.assertEqual(len(self.puts), 3)

    def test_delayed_delete_only_clears_drafts_present_when_requested(self):
        first = self.new_page()
        open_song(first)
        editors(first)
        edit_all(first, "Stara")
        button(first, "Projekty").click()
        pending = []
        first.route("**/api/projects/a", lambda route: pending.append(route))
        with first.expect_request("**/api/projects/a"):
            button(first, "Usuń Projekt a.wav").click()
        # The server has already restored a backup with the same project ID.
        other = self.new_page()
        open_song(other)
        editors(other)
        edit_all(other, "Nowa")
        other.get_by_label("MIDI nuty 1").fill("71")
        other.get_by_label("Akord 1", exact=True).select_option("G")
        pending.pop().fulfill(status=204)
        expect(other.locator(".empty-studio")).to_be_visible()
        expect(button(other, "Pobierz szkice (JSON)")).to_have_count(0)
        other.reload()
        open_song(other)
        editors(other)
        expect(other.get_by_role("button", name="Przywróć szkic")).to_have_count(3)
        for area in ("tekstu", "akordów", "tabulatury"):
            button(other, f"Przywróć szkic {area}").click()
        expect(other.get_by_label("Słowo 1", exact=True)).to_have_value("Nowa")
        expect(other.get_by_label("Akord 1", exact=True)).to_have_value("G")
        expect(other.get_by_label("MIDI nuty 1")).to_have_value("71")

    def test_confirmed_absence_after_delete_allows_local_download_of_surviving_versions(self):
        first = self.new_page()
        open_song(first)
        editors(first)
        edit_all(first, "Sprzed usunięcia")
        button(first, "Projekty").click()
        pending = []
        first.route("**/api/projects/a", lambda route: pending.append(route))
        with first.expect_request("**/api/projects/a"):
            button(first, "Usuń Projekt a.wav").click()
        other = self.new_page()
        open_song(other)
        editors(other)
        edit_all(other, "Nowa")
        other.get_by_text("Siatka rytmiczna", exact=True).click()
        other.get_by_label("BPM siatki").fill("95")
        third = self.new_page()
        open_song(third)
        button(third, "Karaoke").click()
        third.get_by_label("Słowo 1", exact=True).fill("Równoległa")
        button(third, "Projekty").click()
        third.get_by_label("Szukaj projektów").fill("nie istnieje")
        label = "Pobierz lokalne szkice (JSON)"
        expect(button(third, label)).to_have_count(0)
        self.songs.pop(0)
        pending.pop().fulfill(status=204)
        expect(other.locator(".empty-studio")).to_be_visible()
        expect(button(first, label)).to_be_visible()
        other.evaluate("""() => {
          const prefix = 'song2me:draft:v1:a:';
          const value = [{text:'Uszkodzony', start:0, end:1, line:0}];
          for (const suffix of ['lyrics:bad','lyrics:'+crypto.randomUUID(),'harmony:'+crypto.randomUUID(),
              'riff:["ab",1,3,"guitar",null]:'+crypto.randomUUID()]) {
            const key = prefix + suffix;
            localStorage.setItem(key, JSON.stringify({
              key: suffix.startsWith('lyrics:') && !suffix.endsWith('bad') ? 'mismatch' : key,
              value: suffix.startsWith('riff:') ? {notes:[]} : value, updated:1
            }));
          }
        }""")
        read = "Object.entries(localStorage).filter(([k]) => k.startsWith('song2me:draft:')).sort()"
        original = other.evaluate(read)
        held = []
        other.route("**/api/projects", lambda route: held.append(route))
        with other.expect_request("**/api/projects"):
            other.reload(wait_until="domcontentloaded")
        button(other, "Projekty").click()
        download = button(other, label)
        expect(download).to_have_count(0)
        held.pop().fulfill(status=503, json={"detail": "Awaria biblioteki"})
        expect(other.get_by_text("Awaria biblioteki", exact=True)).to_be_visible()
        expect(download).to_have_count(0)
        other.unroute("**/api/projects")
        other.reload()
        button(other, "Projekty").click()
        expect(download).to_be_visible()
        with other.expect_download() as downloaded:
            download.click()
        data = json.loads(downloaded.value.path().read_text(encoding="utf-8"))
        self.assertEqual(data["projectId"], "a")
        self.assertCountEqual([copy["words"][0]["text"] for copy in data["lyrics"]], ["Nowa", "Równoległa"])
        self.assertEqual([copy["changes"][0]["chord"] for copy in data["harmony"]], ["Em"])
        self.assertEqual(len(data["tabs"]), 1)
        tab = data["tabs"][0]
        self.assertEqual((tab["start"], tab["end"], tab["instrument"], tab["fragmentId"]), (1, 3, "guitar", None))
        self.assertEqual((tab["notes"][0]["pitch"], tab["rhythm"]["bpm"]), (67, 95))
        self.assertEqual(other.evaluate(read), original)
        self.assertEqual(self.puts, [])

    def test_library_refresh_preserves_keyboard_focus_and_pauses_draft_downloads(self):
        p = self.new_page()
        open_song(p)
        button(p, "Karaoke").click()
        p.get_by_label("Słowo 1", exact=True).fill("Odzyskany")
        removed = self.songs.pop(0)
        p.reload()
        button(p, "Projekty").click()
        download = button(p, "Pobierz lokalne szkice (JSON)")
        download.focus()
        pending, files = [], []
        p.route("**/api/projects", lambda route: pending.append(route))
        p.on("download", lambda file: files.append(file))

        def refresh():
            with p.expect_request("**/api/projects"):
                p.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            expect(download).to_be_disabled()
            expect(download).to_be_focused()
            p.keyboard.press("Enter")

        refresh()
        pending.pop().fulfill(json=self.songs)
        expect(download).to_be_enabled()
        expect(download).to_be_focused()
        self.assertEqual(files, [])
        with p.expect_download() as downloaded:
            p.keyboard.press("Enter")
        copy = json.loads(downloaded.value.path().read_text(encoding="utf-8"))
        self.assertEqual(copy["lyrics"][0]["words"][0]["text"], "Odzyskany")
        refresh()
        pending.pop().fulfill(json=[removed, *self.songs])
        expect(download).to_have_count(0)
        self.assertEqual(len(files), 1)

    def test_returning_project_leaves_draft_list_while_recordings_of_another_are_being_removed(self):
        p = self.new_page()
        open_song(p)
        button(p, "Karaoke").click()
        p.get_by_label("Słowo 1", exact=True).fill("Odzyskany")
        returned = self.songs.pop(0)
        p.evaluate("localStorage.setItem('song2me:check-delete:ab', '[]')")
        p.reload()
        button(p, "Projekty").click()
        download = button(p, "Pobierz lokalne szkice (JSON)")
        expect(download).to_be_enabled()
        # Delay the opening of the takes database while cleanup for ab is pending.
        p.evaluate("""() => {
          const open = indexedDB.open.bind(indexedDB);
          indexedDB.open = (name, version) => {
            if (name !== 'song2me-takes') return open(name, version);
            const pending = {};
            window.finishCleanup = () => {
              indexedDB.open = open;
              const req = open(name, version);
              for (const key of ['onupgradeneeded', 'onsuccess', 'onerror', 'onblocked']) {
                req[key] = event => pending[key]?.(event);
              }
              Object.defineProperty(pending, 'result', {get: () => req.result});
            };
            return pending;
          };
        }""")
        self.songs = [returned]
        p.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        p.wait_for_function("() => typeof window.finishCleanup === 'function'")
        expect(p.locator("li").filter(has_text="Projekt a.wav")).to_be_visible()
        expect(download).to_have_count(0)
        p.evaluate("window.finishCleanup()")
        p.wait_for_function("() => !localStorage.getItem('song2me:pending-take-cleanup:ab')")
        expect(download).to_have_count(0)
        self.assertEqual(self.puts, [])

    def test_delayed_delete_offers_all_memory_only_edits_as_a_local_file(self):
        first = self.new_page()
        pending, confirmations, downloads = [], [], []
        first.route("**/api/projects/a", lambda route: pending.append(route))
        with first.expect_request("**/api/projects/a"):
            button(first, "Usuń Projekt a.wav").click()

        def confirm_discard(dialog):
            confirmations.append(dialog.message)
            if len(confirmations) == 1:
                dialog.dismiss()
            else:
                dialog.accept()

        other = self.new_page(confirm_discard)
        other.on("download", lambda item: downloads.append(item))
        open_song(other)
        editors(other)
        block_draft_writes(other)
        edit_all(other, "Po przywróceniu")
        other.get_by_label("Słowo 1", exact=True).fill("Najnowsza")
        other.get_by_label("Akord 1", exact=True).select_option("G")
        other.get_by_label("MIDI nuty 1").fill("71")
        other.get_by_text("Siatka rytmiczna", exact=True).click()
        other.get_by_label("BPM siatki").fill("95")
        expect(other.get_by_role("alert").filter(has_text="tylko w tej karcie")).to_have_count(3)
        other.get_by_role("combobox", name="Instrument", exact=True).select_option("bass")
        other.get_by_label("Zakres tabulatury").select_option("full")
        button(other, "Dodaj nutę").click()
        other.get_by_label("MIDI nuty 1").fill("46")
        pending.pop().fulfill(status=204)
        expect(other.locator(".empty-studio")).to_be_visible()
        notice = other.get_by_role("alert").filter(has_text="tylko w tej karcie")
        expect(notice).to_have_count(1)
        expect(notice).to_contain_text("Projekt a.wav")
        expect(button(first, "Pobierz szkice (JSON)")).to_have_count(0)
        button(other, "Projekty").click()
        expect(button(other, "Usuń Projekt a.wav")).to_have_count(0)
        self.assertEqual(downloads, [])
        self.assertEqual(confirmations, [])
        with other.expect_download() as downloaded:
            button(notice, "Pobierz szkice (JSON)").click()
        self.assertTrue(downloaded.value.suggested_filename.endswith(".json"))
        data = json.loads(downloaded.value.path().read_text(encoding="utf-8"))
        self.assertEqual(data["projectId"], "a")
        self.assertEqual(data["lyrics"]["words"], [{"text": "Najnowsza", "line": 0, "start": 0, "end": 1}])
        self.assertEqual(data["harmony"]["changes"], [{"time": 0, "chord": "G"}])
        self.assertEqual(len(data["tabs"]), 2)
        tabs = {tab["instrument"]: tab for tab in data["tabs"]}
        guitar, bass = tabs["guitar"], tabs["bass"]
        self.assertEqual((guitar["scope"], guitar["start"], guitar["end"]), ("fragment", 1, 3))
        self.assertIsNone(guitar["fragmentId"])
        self.assertEqual(guitar["notes"][0]["pitch"], 71)
        self.assertEqual(guitar["rhythm"]["bpm"], 95)
        self.assertEqual((bass["scope"], bass["notes"][0]["pitch"]), ("full", 46))
        discard = button(notice, "Odrzuć szkice z tej karty")
        discard.click()
        expect(notice).to_be_visible()
        self.assertIn("Projekt a.wav", confirmations[0])
        leaving = "window.dispatchEvent(new Event('beforeunload', {cancelable: true}))"
        self.assertFalse(other.evaluate(leaving))
        discard.click()
        expect(notice).to_have_count(0)
        self.assertEqual(len(confirmations), 2)
        self.assertTrue(other.evaluate(leaving))
        self.assertEqual(self.puts, [])

    def test_deleting_inactive_project_exports_only_its_memory_edits_and_keeps_durable_copies(self):
        first, other = self.new_page(), self.new_page()
        pending = []
        first.route("**/api/projects/a", lambda route: pending.append(route))
        with first.expect_request("**/api/projects/a"):
            button(first, "Usuń Projekt a.wav").click()
        open_song(other)
        editors(other)
        edit_all(other, "Trwała")
        block_draft_writes(other)
        other.get_by_label("Słowo 1", exact=True).fill("Tylko w karcie")
        button(other, "Projekty").click()
        open_song(other, "ab")
        editors(other)
        edit_all(other, "Inny projekt")
        pending.pop().fulfill(status=204)
        download = button(other, "Pobierz szkice (JSON)")
        expect(download).to_have_count(1)
        with other.expect_download() as downloaded:
            download.click()
        data = json.loads(downloaded.value.path().read_text(encoding="utf-8"))
        self.assertEqual(data["lyrics"]["words"][0]["text"], "Tylko w karcie")
        self.assertNotIn("harmony", data)
        self.assertEqual(data["tabs"], [])
        button(other, "Odrzuć szkice z tej karty").click()
        expect(other.get_by_label("Słowo 1", exact=True)).to_have_value("Inny projekt")
        other.reload()
        open_song(other)
        editors(other)
        expect(other.get_by_role("button", name="Przywróć szkic")).to_have_count(3)
        button(other, "Przywróć szkic tekstu").click()
        expect(other.get_by_label("Słowo 1", exact=True)).to_have_value("Trwała")
        self.assertEqual(self.puts, [])

    def test_lost_delete_reuses_original_draft_keys_after_reload(self):
        p = self.new_page()
        open_song(p)
        button(p, "Karaoke").click()
        p.get_by_label("Słowo 1", exact=True).fill("Stara")
        button(p, "Projekty").click()
        p.route("**/api/projects/a", lambda route: route.abort("connectionreset"))
        button(p, "Usuń Projekt a.wav").click()
        expect(p.get_by_role("alert")).to_be_visible()
        other = self.new_page()
        open_song(other)
        button(other, "Karaoke").click()
        expect(button(other, "Przywróć szkic tekstu")).to_be_visible()
        other.get_by_label("Słowo 1", exact=True).fill("Późniejsza")
        removed = self.songs.pop(0)
        p.reload()
        expect(other.locator(".empty-studio")).to_be_visible()
        self.songs.insert(0, removed)
        other.reload()
        open_song(other)
        button(other, "Karaoke").click()
        restore = button(other, "Przywróć szkic tekstu")
        expect(restore).to_have_count(1)
        restore.click()
        expect(other.get_by_label("Słowo 1", exact=True)).to_have_value("Późniejsza")

    def test_retrying_recording_cleanup_does_not_clear_new_drafts(self):
        p = self.new_page()
        open_song(p)
        button(p, "Karaoke").click()
        p.get_by_label("Słowo 1", exact=True).fill("Po przywróceniu")
        p.evaluate("localStorage.setItem('song2me:pending-take-cleanup:a', '1')")
        p.reload()
        p.wait_for_function("!localStorage.getItem('song2me:pending-take-cleanup:a')")
        open_song(p)
        button(p, "Karaoke").click()
        restore = button(p, "Przywróć szkic tekstu")
        expect(restore).to_be_visible()
        restore.click()
        expect(p.get_by_label("Słowo 1", exact=True)).to_have_value("Po przywróceniu")

    def test_lost_delete_keeps_the_library_check_if_draft_keys_do_not_fit(self):
        p = self.new_page()
        open_song(p)
        button(p, "Karaoke").click()
        p.get_by_label("Słowo 1", exact=True).fill("Ocalona")
        button(p, "Projekty").click()
        p.evaluate("""() => {
          localStorage.setItem('song2me-studio:a', 'settings');
          const save = Storage.prototype.setItem;
          Storage.prototype.setItem = function(key, value) {
            if (key.startsWith('song2me:check-delete:') && value.length > 1)
              throw new DOMException('Full', 'QuotaExceededError');
            save.call(this, key, value);
          };
        }""")
        p.route("**/api/projects/a", lambda route: route.abort("connectionreset"))
        button(p, "Usuń Projekt a.wav").click()
        expect(p.get_by_role("alert")).to_be_visible()
        removed = self.songs.pop(0)
        p.reload()
        expect(button(p, "Usuń Projekt ab.wav")).to_be_visible()
        self.assertIsNone(p.evaluate("localStorage.getItem('song2me-studio:a')"))
        self.songs.insert(0, removed)
        p.reload()
        open_song(p)
        button(p, "Karaoke").click()
        expect(button(p, "Przywróć szkic tekstu")).to_be_visible()

    def test_rejected_put_retains_draft_until_confirmed_project_deletion(self):
        p = self.new_page()
        open_song(p)
        editors(p)
        edit_all(p)
        p.route("**/lyrics", lambda route: route.fulfill(status=503, json={"detail": "Błąd zapisu"}))
        button(p, "Zapisz tekst").click()
        expect(p.get_by_text("Błąd zapisu")).to_be_visible()
        other = self.new_page()
        open_song(other, "ab")
        editors(other)
        edit_all(other, "Inny")
        p.reload()
        open_song(p)
        editors(p)
        expect(p.get_by_role("button", name="Przywróć szkic")).to_have_count(3)
        button(other, "Projekty").click()
        other.route("**/api/projects/a", lambda route: route.fulfill(status=204))
        button(other, "Usuń Projekt a.wav").click()
        expect(p.locator(".empty-studio")).to_be_visible()
        # Simulate a later restoration from backup with the same project ID.
        p.reload()
        open_song(p)
        editors(p)
        expect(p.get_by_role("button", name="Przywróć szkic")).to_have_count(0)
        button(p, "Projekty").click()
        open_song(p, "ab")
        editors(p)
        expect(p.get_by_role("button", name="Przywróć szkic")).to_have_count(3)
        button(p, "Przywróć szkic tekstu").click()
        expect(p.get_by_label("Słowo 1", exact=True)).to_have_value("Inny")

    def test_corrupt_storage_does_not_replace_server_data(self):
        p = self.new_page()
        open_song(p)
        editors(p)
        edit_all(p)
        changed = p.evaluate("""() => {
          const keys = Object.keys(localStorage).filter(key => key.startsWith('song2me:draft:'));
          for (const key of keys) {
            const draft = JSON.parse(localStorage.getItem(key));
            if (draft.value.notes) draft.value.notes[0].pitch = '67';
            else if (draft.value.changes) draft.value.changes[0].chord = {};
            else draft.value[0].text = null;
            localStorage.setItem(key, JSON.stringify(draft));
          }
          return keys.length;
        }""")
        self.assertEqual(changed, 3)
        p.reload()
        open_song(p)
        editors(p)
        expect(p.get_by_role("button", name="Przywróć szkic")).to_have_count(0)
        expect(p.get_by_label("Słowo 1", exact=True)).to_have_value("a")
        expect(p.get_by_label("Akord 1", exact=True)).to_have_value("D")
        expect(p.get_by_label("MIDI nuty 1")).to_have_count(0)

    def test_long_lyric_preview_fits_mobile_and_failed_cleanup_is_reported(self):
        p = self.new_page()
        open_song(p)
        button(p, "Karaoke").click()
        word = "Ł" * 100
        p.get_by_label("Słowo 1", exact=True).fill(word)
        p.set_viewport_size({"width": 360, "height": 800})
        p.reload()
        open_song(p)
        button(p, "Karaoke").click()
        restore = button(p, "Przywróć szkic tekstu")
        expect(restore).to_be_visible()
        with self.subTest("mobile"):
            self.assertEqual(p.evaluate("document.documentElement.scrollWidth"), 360)
        restore.click()
        expect(p.get_by_label("Słowo 1", exact=True)).to_have_value(word)
        p.evaluate("""() => {
          Storage.prototype.removeItem = () => { throw new DOMException('Denied', 'SecurityError'); };
        }""")
        button(p, "Zapisz tekst").click()
        expect(p.get_by_text("Zapisano tekst karaoke.")).to_be_visible()
        expect(p.get_by_role("alert").filter(has_text="usunąć")).to_be_visible()
        expect(restore).to_be_visible()

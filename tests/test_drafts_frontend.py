import io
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

    def new_page(self):
        page = self.context.new_page()
        page.on("dialog", lambda d: d.accept())
        page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
        return page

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

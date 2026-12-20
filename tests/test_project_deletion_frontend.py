import io
import unittest
import wave

from playwright.sync_api import expect, sync_playwright


class ProjectDeletionTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        p = self.page = browser.new_context().new_page()
        p.set_default_timeout(10000)
        self.library = [{"id": "test", "name": "Projekt.wav", "status": "ready", "stem_count": 2, "mix": None}]
        track = io.BytesIO()
        with wave.open(track, "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            target.writeframes(bytes(44100 * 4))

        def routes(page):
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=self.library))
            page.route("**/api/projects/test/stems/*", lambda r: r.fulfill(body=track.getvalue(), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Usuń Projekt.wav").wait_for()

        routes(p)
        self.second = p.context.new_page()
        routes(self.second)
        self.second.once("dialog", lambda dialog: dialog.accept())

    def test_confirm_lost_delete_response_against_the_current_library(self):
        p, other = self.page, self.second
        p.get_by_role("button", name="Otwórz", exact=True).first.click()
        p.get_by_role("button", name="Nagraj partię", exact=True).click()
        p.get_by_role("dialog").wait_for()
        other.evaluate("localStorage.setItem('song2me-studio:test', 'settings')")

        def lost_response(route):
            self.library.clear()
            route.abort("connectionreset")

        other.route("**/api/projects/test", lost_response)
        other.get_by_role("button", name="Usuń Projekt.wav").click()
        expect(other.get_by_role("button", name="Usuń Projekt.wav")).to_have_count(0)
        # This tab had no unsaved take, so the editor can close immediately.
        expect(p.get_by_role("dialog")).to_have_count(0)
        expect(p.locator(".empty-studio")).to_be_visible()
        self.assertIsNone(p.evaluate("localStorage.getItem('song2me-studio:test')"))

    def test_lost_response_cannot_remove_recordings_if_project_still_exists(self):
        other = self.second
        other.evaluate("localStorage.setItem('song2me-studio:test', 'settings')")
        other.route("**/api/projects/test", lambda r: r.abort("connectionreset"))
        other.get_by_role("button", name="Usuń Projekt.wav").click()
        expect(other.get_by_role("alert")).to_be_visible()
        expect(other.get_by_role("button", name="Usuń Projekt.wav")).to_be_enabled()
        self.assertEqual(other.evaluate("localStorage.getItem('song2me-studio:test')"), "settings")

    def test_explicit_delete_rejection_does_not_schedule_a_later_cleanup(self):
        other = self.second
        other.evaluate("localStorage.setItem('song2me-studio:test', 'settings')")
        other.route("**/api/projects/test", lambda r: r.fulfill(status=409, json={"detail": "Projekt jest zajęty."}))
        other.get_by_role("button", name="Usuń Projekt.wav").click()
        expect(other.get_by_role("alert")).to_contain_text("Projekt jest zajęty.")
        self.library[0] = dict(self.library[0], id="other", name="Drugi.wav")
        with other.expect_response("**/api/projects"):
            other.reload(wait_until="domcontentloaded")
        expect(other.get_by_role("button", name="Usuń Drugi.wav")).to_be_visible()
        self.assertEqual(other.evaluate("localStorage.getItem('song2me-studio:test')"), "settings")

    def test_wait_for_a_successful_refresh_before_cleanup_after_connection_loss(self):
        other = self.second
        other.evaluate("localStorage.setItem('song2me-studio:test', 'settings')")
        other.route("**/api/projects/test", lambda r: r.abort("connectionreset"))
        other.route("**/api/projects", lambda r: r.abort("connectionreset"), times=1)
        other.get_by_role("button", name="Usuń Projekt.wav").click()
        expect(other.get_by_role("alert")).to_be_visible()
        self.assertEqual(other.evaluate("localStorage.getItem('song2me-studio:test')"), "settings")
        self.library.clear()
        with other.expect_response("**/api/projects"):
            other.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        other.wait_for_function("!localStorage.getItem('song2me-studio:test')", timeout=3500)

    def test_library_can_still_contain_the_project_while_the_lost_delete_finishes(self):
        other = self.second
        other.evaluate("localStorage.setItem('song2me-studio:test', 'settings')")
        other.route("**/api/projects/test", lambda r: r.abort("connectionreset"))
        with other.expect_response("**/api/projects"):
            other.get_by_role("button", name="Usuń Projekt.wav").click()
        expect(other.get_by_role("alert")).to_be_visible()
        self.assertEqual(other.evaluate("localStorage.getItem('song2me-studio:test')"), "settings")
        self.library.clear()
        with other.expect_response("**/api/projects"):
            other.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(other.get_by_role("button", name="Usuń Projekt.wav")).to_have_count(0)
        self.assertIsNone(other.evaluate("localStorage.getItem('song2me-studio:test')"))

    def test_reload_rechecks_an_unconfirmed_delete_before_cleaning_up(self):
        other = self.second
        other.evaluate("localStorage.setItem('song2me-studio:test', 'settings')")
        other.route("**/api/projects/test", lambda r: r.abort("connectionreset"))
        other.route("**/api/projects", lambda r: r.abort("connectionreset"), times=2)
        other.get_by_role("button", name="Usuń Projekt.wav").click()
        expect(other.get_by_role("alert")).to_be_visible()
        self.library.clear()
        other.reload(wait_until="domcontentloaded")
        expect(other.get_by_role("alert")).to_be_visible()
        self.assertEqual(other.evaluate("localStorage.getItem('song2me-studio:test')"), "settings")
        with other.expect_response("**/api/projects"):
            other.reload(wait_until="domcontentloaded")
        other.wait_for_function("!localStorage.getItem('song2me-studio:test')", timeout=4000)
        self.assertTrue(other.evaluate("""() => new Promise(resolve => {
          const req = indexedDB.open('song2me-takes');
          req.onsuccess = () => {
            const db = req.result;
            if (!db.objectStoreNames.contains('deleted')) { db.close(); return resolve(false); }
            const check = db.transaction('deleted').objectStore('deleted').get('test');
            check.onsuccess = () => { db.close(); resolve(check.result); };
          };
        })"""))

    def test_delete_stops_loading_the_same_project_in_another_tab(self):
        p, other = self.page, self.second
        pending = []
        p.route("**/api/projects/test/stems/vocals", lambda r: pending.append(r))
        with p.expect_request("**/api/projects/test/stems/vocals"):
            p.get_by_role("button", name="Otwórz", exact=True).first.click()

        def delete(route):
            self.library.clear()
            route.fulfill(status=204)

        other.route("**/api/projects/test", delete)
        try:
            with p.expect_event("requestfailed", predicate=lambda req: req.url.endswith("/vocals"), timeout=4000):
                other.get_by_role("button", name="Usuń Projekt.wav").click()
            expect(p.get_by_role("progressbar", name="Wczytywanie ścieżek")).to_have_count(0)
            expect(p.get_by_role("button", name="Usuń Projekt.wav")).to_have_count(0)
            expect(p.get_by_role("alert")).to_have_count(0)
        finally:
            pending.pop().abort()

import base64
import io
import sqlite3
import tempfile
import unittest
import wave
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from measure_pipeline import local_app
from song2me.store import Store, STEMS


def login(page, password, remember=False):
    field = page.get_by_label("Hasło", exact=True)
    field.fill(password)
    page.get_by_label("Zapamiętaj mnie na 90 dni").set_checked(remember)
    field.press("Enter")
    expect(page.get_by_role("button", name="Projekty", exact=True)).to_be_visible()


class SessionBrowserTest(unittest.TestCase):
    def test_mobile_devices_and_resume(self):
        with tempfile.TemporaryDirectory() as temp, sync_playwright() as pw:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("Piano.wav")
            store.update(project, "ready")
            (root / project).mkdir(exist_ok=True)
            for name in STEMS:
                with wave.open(str(root / project / (name + ".wav")), "wb") as target:
                    target.setparams((2, 2, 44100, 0, "NONE", ""))
                    target.writeframes(bytes(44100 * 4 * 3))
            with local_app(root) as (origin, password):
                browser = pw.chromium.launch()
                page = browser.new_page(viewport={"width": 360, "height": 780})
                page.on("dialog", lambda d: d.accept())
                page.goto(origin)
                expect(page.get_by_text("Piano.wav")).to_have_count(0)
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                page.get_by_label("Hasło", exact=True).fill("wrong")
                page.get_by_role("button", name="Pokaż hasło").click()
                expect(page.get_by_label("Hasło", exact=True)).to_have_attribute("type", "text")
                page.get_by_role("button", name="Zaloguj się").click()
                expect(page.get_by_role("alert")).to_contain_text("Nieprawidłowe hasło")
                login(page, password, True)
                page.reload()
                page.get_by_role("button", name="Otwórz", exact=True).first.click()
                expect(page.get_by_role("tab", name="Miks")).to_be_visible()
                page.get_by_role("tab", name="Nuty").click()
                with sqlite3.connect(root / "sessions.sqlite3") as db:
                    db.execute("UPDATE sessions SET expires=0")
                page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                expect(page.get_by_role("dialog", name="Sesja wygasła")).to_be_visible()
                login(page, password)
                expect(page.get_by_role("tab", name="Nuty", exact=True)).to_have_attribute("aria-selected", "true")
                second = browser.new_page()
                second.goto(origin)
                login(second, password)
                page.get_by_role("button", name="Bezpieczeństwo").click()
                expect(page.locator(".device")).to_have_count(2)
                page.locator(".device").filter(has_not_text="To urządzenie").get_by_role("button").click()
                expect(page.locator(".device")).to_have_count(1)
                second.reload()
                expect(second.get_by_label("Hasło", exact=True)).to_be_visible()
                page.get_by_role("button", name="Wyloguj ze wszystkich urządzeń").click()
                expect(page.get_by_label("Hasło", exact=True)).to_be_visible()
                self.assertEqual(page.request.get(origin + "/api/projects").status, 401)
                browser.close()

    def test_logout_preserves_offline_player(self):
        with tempfile.TemporaryDirectory() as temp, local_app(Path(temp)) as (origin, password), sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_context().new_page()
            page.on("dialog", lambda d: d.accept())
            page.goto(origin)
            login(page, password)
            sibling = page.context.new_page()
            sibling.goto(origin)
            expect(sibling.get_by_role("button", name="Projekty", exact=True)).to_be_visible()
            audio = io.BytesIO()
            with wave.open(audio, "wb") as track:
                track.setparams((1, 2, 8000, 0, "NONE", ""))
                track.writeframes(bytes(16000))
            page.evaluate("""async data => {
                await navigator.serviceWorker.ready;
                await new Promise((resolve, reject) => {
                    const open = indexedDB.open('song2me-practice',1);
                    open.onupgradeneeded = () => open.result.createObjectStore('mixes');
                    open.onsuccess = () => {
                        const t = open.result.transaction('mixes','readwrite');
                        t.objectStore('mixes').put({name:'Próba',audio:new Blob([Uint8Array.from(atob(data),c=>c.charCodeAt(0))],{type:'audio/wav'}),words:[],
                            start:0,end:1,tempo:1,semitones:0},'track');
                        t.oncomplete=resolve; t.onerror=reject;
                    };
                });
            }""", base64.b64encode(audio.getvalue()).decode())
            page.get_by_role("button", name="Wyloguj", exact=True).click()
            expect(page.get_by_label("Hasło", exact=True)).to_be_visible()
            expect(sibling.get_by_label("Hasło", exact=True)).to_be_visible()
            page.context.set_offline(True)
            page.get_by_role("link", name="Ćwiczenia offline").click()
            expect(page.get_by_label("Zapisane miksy")).to_have_value("track")
            page.locator("audio").evaluate("a => a.play()")
            page.wait_for_function("document.querySelector('audio').currentTime > 0")
            browser.close()

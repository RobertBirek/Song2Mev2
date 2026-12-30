import io
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from playwright.sync_api import expect, sync_playwright


class PracticeTest(unittest.TestCase):
    def test_loop_downloads_offline_and_persistence(self):
        # Synthetic score, six short bars, one note per hand in each.
        score = dict(start=0, end=4, beats=2, bpm=240, anchor=0, changes=[], division=4,
                     notes=[dict(hand=h, pitch=p, time=i / 2, duration=.25)
                            for i in range(6) for h, p in ((1, 72), (2, 48))])
        wavefile = io.BytesIO()
        with wave.open(wavefile, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", ""))
            target.writeframes(bytes(64000))

        with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            errors = []
            writes = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("request", lambda r: writes.append(r.url) if r.method != "GET" and "piano" in r.url else None)
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=[
                dict(id="test", name="Keys </script><script>throw 1</script>.wav", status="ready", stem_count=6)]))
            page.route("**/stems/*", lambda r: r.fulfill(body=wavefile.getvalue(), content_type="audio/wav"))
            page.route("**/piano-score", lambda r: r.fulfill(json=score))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_role("button", name="Pianino", exact=True).click()
            panel = page.locator(".piano-panel")
            expect(panel.locator(".measure")).to_have_count(6, timeout=20000)
            panel.get_by_label("Partia", exact=True).select_option("2")
            start = panel.get_by_role("button", name="Ćwicz", exact=True)
            start.click()
            modal = page.get_by_role("dialog", name="Ćwiczenie na pianino")
            frame = modal.frame_locator("iframe")
            expect(frame.locator("#mobile .measure")).to_have_count(4, timeout=20000)
            expect(frame.locator(".meta")).to_contain_text("180 BPM")
            self.assertTrue(modal.evaluate("el => el.scrollWidth <= el.clientWidth + 2"))
            frame.locator("#play").click()
            expect(frame.locator("#message")).to_contain_text("W pętli", timeout=14000)
            frame.locator("#play").click()
            frame.locator("#mbar3 .area").click(force=True)
            expect(frame.locator("#bar")).to_have_text("Takt 3 / 4")
            frame.get_by_role("button", name="Prawa", exact=True).click()
            expect(frame.locator("#bar")).to_have_text("Takt 3 / 4")
            modal.get_by_role("button", name="Całość").click()
            expect(frame.locator("#desktop .measure")).to_have_count(6, timeout=20000)
            modal.get_by_label("Od taktu").fill("5")
            modal.get_by_label("Od taktu").press("Enter")
            modal.get_by_role("combobox", name="Tempo", exact=True).select_option("1")
            expect(frame.locator("#mbar5")).to_be_visible(timeout=20000)
            expect(frame.locator(".meta")).to_contain_text("240 BPM")
            modal.get_by_label("Format ćwiczenia").select_option("zip")
            with page.expect_download(timeout=40000) as dl:
                modal.get_by_role("button", name="Pobierz").click()
            with zipfile.ZipFile(dl.value.path()) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(len([s for s in archive.namelist() if s.endswith(".mp3")]), 4)
                base = "pianino-5-6-240bpm"
                self.assertGreater(len(archive.read(base + "-cwiczenie.mp3")), 80000)
                self.assertTrue(archive.read(base + ".pdf").startswith(b"%PDF"))
                self.assertTrue(archive.read(base + ".mid").startswith(b"MThd"))
                xml = ElementTree.fromstring(archive.read(base + ".musicxml"))
                self.assertEqual([x.get("number") for x in xml.iter("measure")], ["5", "6"])
                self.assertEqual(len(list(xml.iter("pitch"))), 4)
                offline = Path(tmp, "Start.html")
                offline.write_bytes(archive.read("Start.html"))
            modal.get_by_role("button", name="Zamknij ćwiczenie").click()
            start.click()
            expect(modal.get_by_label("Od taktu")).to_have_value("5")
            expect(modal.get_by_role("combobox", name="Tempo", exact=True)).to_have_value("1")
            modal.get_by_role("button", name="Zamknij ćwiczenie").click()
            expect(panel.get_by_label("Partia", exact=True)).to_have_value("2")
            self.assertFalse(writes)
            player = browser.new_page(offline=True)
            player.on("pageerror", lambda e: errors.append(str(e)))
            player.goto(offline.as_uri())
            expect(player.locator("#desktop .measure")).to_have_count(2)
            player.locator("#startBar").fill("6")
            player.locator("#loop").click()
            expect(player.locator("#bar")).to_have_text("Takt 6 / 6", timeout=10000)
            player.locator("#play").click()
            self.assertFalse(errors)
            browser.close()

import io
import unittest
import wave
from playwright.sync_api import expect, sync_playwright


class PianoFrontendTest(unittest.TestCase):
    def test_chord_hands_and_editor(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", ""))
            target.writeframes(bytes(4 * 16000))
        score = dict(start=0, end=4, beats=4, bpm=120, anchor=0, changes=[], division=4,
                     notes=[dict(hand=h, pitch=p, time=0, duration=d)
                            for h, p, d in [(1, 72, .5), (1, 76, .25), (2, 48, 3)]])
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=[
                dict(id="test", name="Keys.wav", status="ready", stem_count=6)]))
            page.route("**/stems/*", lambda r: r.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/piano-score", lambda r: r.fulfill(json=score))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_role("button", name="Pianino", exact=True).click()
            panel = page.locator(".piano-panel")
            expect(panel.locator(".measure")).to_have_count(2, timeout=15000)
            expect(panel.locator(".chord").first).to_be_visible()
            panel.get_by_label("Partia", exact=True).select_option("2")
            expect(panel.locator(".note")).to_have_count(2)
            panel.locator("summary").click()
            panel.get_by_label("Ręka nuty").select_option("2")
            page.on("dialog", lambda dialog: dialog.accept())
            with page.expect_request(lambda r: r.method == "PUT" and r.url.endswith("/piano-score")) as sent:
                panel.get_by_text("Zapisz partyturę").click()
            self.assertEqual(sent.value.post_data_json["notes"][0]["hand"], 2)
            browser.close()

    def test_analysis_versions_roll_and_practice(self):
        import math
        import struct
        audio = io.BytesIO()
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", ""))
            target.writeframes(b"".join(struct.pack("<h", int(math.sin(i*.2)*8000)) for i in range(32000)))
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            state = {}
            presses = [dict(pitch=p, time=.5, duration=.5, velocity=77, confidence=.92)
                       for p in (36, 48, 52, 60, 67, 72)]
            def route(r):
                kind = r.request.url.split("/piano/")[-1]
                method = r.request.method
                if kind == "analyses":
                    if method == "POST":
                        self.assertEqual(r.request.post_data_json, {"start": 0, "end": 4})
                        state["queued"] = True
                        r.fulfill(json={"id": "run"})
                    else:
                        jobs = []
                        if "queued" in state:
                            jobs.append(dict(id="run", status="ready" if state.get("seen") else "queued",
                                             engine="crnn", start=0, end=4, saved="medium" in state))
                            state["seen"] = True
                        r.fulfill(json=jobs)
                elif kind == "analyses/run":
                    r.fulfill(json={"notes": presses, "pedals": []})
                elif kind == "scores" and method == "POST":
                    state.update(r.request.post_data_json)
                    r.fulfill(json={"id": "run", "revision": 1})
                elif kind == "scores":
                    r.fulfill(json=[dict(analysis="run", variant=k, revision=1)
                                    for k in ("medium", "faithful", "easy") if k in state])
                elif method == "PUT":
                    state["edited"] = r.request.post_data_json
                    r.fulfill(json={"revision": 2})
                else:
                    r.fulfill(json={"revision": 1, "score": state[kind.split("/")[-1]]})
            page.route("**/api/**", lambda r: r.fulfill(json=[]))
            page.route("**/api/projects", lambda r: r.fulfill(json=[
                dict(id="test", name="Keys.wav", status="ready", stem_count=6)]))
            page.route("**/stems/*", lambda r: r.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/piano-score", lambda r: r.fulfill(body="null", content_type="application/json"))
            page.route("**/api/projects/test/piano/**", route)
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("tab", name="Nuty", exact=True).click()
            page.get_by_role("button", name="Pianino", exact=True).click()
            panel = page.locator(".piano-panel")
            panel.get_by_role("button", name="Generuj nuty na pianino").click()
            expect(panel.get_by_label("Poziom trudności")).to_have_value("medium", timeout=12000)
            self.assertEqual(len(state["faithful"]["notes"]), 6)
            self.assertLessEqual(len(state["easy"]["notes"]), 4)
            self.assertEqual(state["analysis"], "run")
            panel.get_by_label("Poziom trudności").select_option("easy")
            panel.get_by_role("button", name="Piano Roll").click()
            expect(panel.locator(".roll-key")).to_have_count(len(state["easy"]["notes"]))
            panel.get_by_role("button", name="Dodaj nutę").click()
            expect(panel.locator(".roll-key")).to_have_count(len(state["easy"]["notes"])+1)
            panel.get_by_role("button", name="Cofnij").click()
            expect(panel.locator(".roll-key")).to_have_count(len(state["easy"]["notes"]))
            panel.get_by_role("button", name="Ponów").click()
            with page.expect_request(lambda r: r.method == "PUT" and r.url.endswith("/scores/run/easy")):
                panel.get_by_role("button", name="Zapisz partyturę").click()
            expect(panel.locator("[role=status]")).to_contain_text("Zapisano")
            self.assertEqual(state["edited"]["revision"], 1)
            self.assertEqual(len(state["edited"]["score"]["notes"]), len(state["easy"]["notes"])+1)
            panel.get_by_label("Tempo ćwiczenia").select_option("0.75")
            panel.get_by_role("button", name="Nagranie pianina").click()
            expect(panel.locator("output")).to_contain_text("0:01", timeout=12000)
            panel.get_by_role("button", name="Stop", exact=True).click()
            self.assertTrue(panel.evaluate("el => el.scrollWidth <= el.clientWidth + 2"))
            self.assertEqual(errors, [])
            browser.close()

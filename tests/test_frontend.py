"""Przeglądarkowe testy interfejsu; wymagają uruchomionego Vite na porcie 5173."""
import io
import os
from pathlib import Path
import unittest
import wave

from playwright.sync_api import sync_playwright


class FrontendTest(unittest.TestCase):
    def test_comparison_loads_groups_on_demand(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 16}
            ]))
            fetched = []
            def stem(route):
                fetched.append(route.request.url.split("/")[-1])
                route.fulfill(body=audio.getvalue(), content_type="audio/wav")
            page.route("**/api/projects/test/stems/*", stem)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("button", name="B · 6 z oryginału").click()
            page.get_by_label("Wycisz: Gitara").wait_for()
            self.assertEqual(set(fetched), {"a_vocals", "a_bass", "a_drums", "a_other",
                                            "b_vocals", "b_bass", "b_drums", "b_guitar", "b_piano", "b_other"})
            self.assertTrue(page.get_by_role("button", name="C · 6 z pozostałych").is_visible())
            browser.close()

    def test_comparison_preserves_group_settings_when_switching_and_saving(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 16}
            ]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            saved = []
            def save(route):
                saved.append(route.request.post_data_json)
                route.fulfill(status=204)
            page.route("**/api/projects/test/mix", save)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_label("Wycisz: Wokal").click()
            page.get_by_role("button", name="B · 6 z oryginału").click()
            page.get_by_label("Wycisz: Gitara").wait_for()
            page.get_by_label("Wycisz: Gitara").click()
            page.get_by_role("button", name="A · 4 z oryginału").click()
            page.get_by_label("Wycisz: Gitara").wait_for(state="hidden")
            self.assertEqual(page.get_by_label("Wycisz: Wokal").get_attribute("aria-pressed"), "true")
            page.get_by_role("button", name="Zapisz miks").click()
            page.get_by_text("Zapisano ustawienia miksu.").wait_for()
            self.assertEqual(len(saved[0]["tracks"]), 16)
            self.assertTrue(saved[0]["tracks"]["a_vocals"]["mute"])
            self.assertTrue(saved[0]["tracks"]["b_guitar"]["mute"])
            self.assertFalse(saved[0]["tracks"]["c_piano"]["mute"])
            browser.close()

    def test_comparison_export_uses_only_selected_group(self):
        def audio(sample):
            stream = io.BytesIO()
            with wave.open(stream, "wb") as wav:
                wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                wav.writeframes(sample.to_bytes(2, "little", signed=True) * 2 * 44100)
            return stream.getvalue()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(accept_downloads=True)
            page.set_default_timeout(5000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 16}
            ]))
            page.route("**/api/projects/test/stems/*", lambda route: route.fulfill(
                body=audio(1000 if "/b_" in route.request.url else 0), content_type="audio/wav"))
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz", exact=True).first.click()
            page.get_by_role("button", name="B · 6 z oryginału").click()
            page.get_by_label("Wycisz: Gitara").wait_for()
            with page.expect_download() as result:
                page.get_by_role("button", name="Pobierz cały miks").click()
            with wave.open(str(result.value.path()), "rb") as wav:
                first = int.from_bytes(wav.readframes(1)[:2], "little", signed=True)
                self.assertGreater(first, 5000)
            browser.close()

    def test_comparison_selection_sends_three_pass_mode(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(4000)
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "uploaded", "error": None, "mix": None, "stem_count": 4}
            ]))
            choices = []
            def submit(route):
                choices.append(route.request.post_data_json)
                route.fulfill(status=202, json={"id": "test"})
            page.route("**/api/projects/test/separate", submit)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("button", name="Oryginał").click()
            page.get_by_label("Test Demucs — porównaj 3 przebiegi").check()
            page.get_by_role("button", name="Rozdziel ścieżki").click()
            page.get_by_text("Utwór został dodany do kolejki separacji.").wait_for()
            self.assertEqual(choices, [{"stem_count": 16, "model": "demucs"}])
            browser.close()

    def test_karaoke_two_tracks_save_and_export(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Karaoke.wav", "status": "ready", "error": None, "mix": None, "stem_count": 2}
            ]))
            fetched = []
            def stem(route):
                fetched.append(route.request.url.split("/")[-1])
                route.fulfill(body=audio.getvalue(), content_type="audio/wav")
            page.route("**/api/projects/test/stems/*", stem)
            saved = []
            def save(route):
                saved.append(route.request.post_data_json)
                route.fulfill(status=204, body="")
            page.route("**/api/projects/test/mix", save)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz").first.click()
            page.get_by_role("button", name="Wycisz: Wokal").wait_for()
            self.assertEqual(fetched, ["vocals", "instrumental"])
            self.assertEqual(page.locator("canvas.waveform").count(), 2)
            page.get_by_role("button", name="Wycisz: Wokal").click()
            page.get_by_role("button", name="Zapisz miks").click()
            page.get_by_text("Zapisano ustawienia miksu.").wait_for()
            self.assertEqual(set(saved[0]["tracks"]), {"vocals", "instrumental"})
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="Pobierz cały miks").click()
            with wave.open(str(downloaded.value.path())) as output:
                self.assertEqual(output.getnframes(), 44100)
            browser.close()

    def test_karaoke_mode_is_visible_and_requested(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            project = {"id": "test", "name": "Test.wav", "status": "uploaded", "error": None, "mix": None, "stem_count": 4}
            page.route("**/api/projects", lambda route: route.fulfill(json=[project]))
            page.route("**/api/projects/test/original", lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            choices = []
            def submit(route):
                choices.append(route.request.post_data_json)
                route.fulfill(status=202, json={"id": "test"})
            page.route("**/api/projects/test/separate", submit)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("button", name="Oryginał").click()
            page.get_by_label("Karaoke — wokal i podkład").check()
            page.get_by_label("Mel-Band — wolniejsze").check()
            page.get_by_role("button", name="Rozdziel ścieżki").click()
            page.get_by_text("Utwór został dodany do kolejki separacji.").wait_for()
            self.assertEqual(choices, [{"stem_count": 2, "model": "melband"}])
            browser.close()

    def test_select_demucs_karaoke(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "uploaded", "error": None, "mix": None, "stem_count": 4}
            ]))
            choices = []
            def submit(route):
                choices.append(route.request.post_data_json)
                route.fulfill(status=202, json={"id": "test"})
            page.route("**/api/projects/test/separate", submit)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("button", name="Oryginał").click()
            page.get_by_label("Karaoke — wokal i podkład").check()
            page.get_by_label("Demucs — szybsze").check()
            page.get_by_role("button", name="Rozdziel ścieżki").click()
            page.get_by_text("Utwór został dodany do kolejki separacji.").wait_for()
            self.assertEqual(choices, [{"stem_count": 2, "model": "demucs"}])
            browser.close()

    def test_progress_counts_four_and_six_loaded_tracks(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for count in (4, 6):
                page = browser.new_page(viewport={"width": 390, "height": 844})
                page.route("**/api/projects", lambda route: route.fulfill(json=[
                    {"id": "test", "name": "Test.wav", "status": "ready", "error": None,
                     "mix": None, "stem_count": count}
                ]))
                seen = []
                def stem(route):
                    progress = page.get_by_role("progressbar", name="Wczytywanie ścieżek")
                    seen.append((progress.get_attribute("value"), progress.get_attribute("max")))
                    route.fulfill(body=audio.getvalue(), content_type="audio/wav")
                page.route("**/api/projects/test/stems/*", stem)
                page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
                page.get_by_role("button", name="Otwórz").first.click()
                page.get_by_role("button", name="Wycisz: Bas").wait_for(timeout=5000)
                self.assertEqual(seen, [(str(index), str(count)) for index in range(count)])
                self.assertEqual(page.get_by_role("progressbar", name="Wczytywanie ścieżek").count(), 0)
                page.close()
            browser.close()

    def test_open_project_displays_truthful_progress_and_recovers_on_error(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None, "stem_count": 4}
            ]))
            seen = []
            def stem(route):
                progress = page.get_by_role("progressbar", name="Wczytywanie ścieżek")
                seen.append((progress.get_attribute("value"), page.get_by_text("Wczytywanie projektu").is_visible()))
                if len(seen) == 2:
                    route.fulfill(status=500, json={"detail": "Nie udało się pobrać ścieżki."})
                else:
                    route.fulfill(body=audio.getvalue(), content_type="audio/wav")
            page.route("**/api/projects/test/stems/*", stem)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz").first.click()
            page.get_by_role("alert").get_by_text("Nie udało się pobrać ścieżki.").wait_for(timeout=5000)
            self.assertEqual(seen, [("0", True), ("1", True)])
            self.assertEqual(page.get_by_role("progressbar", name="Wczytywanie ścieżek").count(), 0)
            self.assertTrue(page.get_by_role("button", name="Otwórz").first.is_enabled())
            browser.close()

    def test_preview_before_explicit_separation(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            state = {"uploaded": False, "queued": False, "choice": None}

            def projects(route):
                if route.request.method == "POST":
                    state["uploaded"] = True
                    route.fulfill(status=202, json={"id": "test"})
                else:
                    row = {"id": "test", "name": "Test.wav", "status": "queued" if state["queued"] else "uploaded",
                           "error": None, "mix": None, "stem_count": 4}
                    route.fulfill(json=[row] if state["uploaded"] else [])

            def separate(route):
                state["choice"] = route.request.post_data_json["stem_count"]
                state["queued"] = True
                route.fulfill(status=202, json={"id": "test"})

            page.route("**/api/projects", projects)
            page.route("**/api/projects/test/original",
                       lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/separate", separate)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.locator("input[type=file]").set_input_files(
                {"name": "Test.wav", "mimeType": "audio/wav", "buffer": audio.getvalue()})
            page.get_by_text("ORYGINALNY UTWÓR").wait_for()
            self.assertFalse(state["queued"])
            self.assertTrue(page.locator("audio").is_visible())
            page.get_by_label("6 ścieżek").check()
            page.get_by_role("button", name="Rozdziel ścieżki").click()
            page.get_by_text("W kolejce", exact=True).wait_for()
            self.assertEqual(state["choice"], 6)
            browser.close()

    def test_six_stem_project_opens_saves_and_exports(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            project = {"id": "test", "name": "Test.wav", "status": "ready", "error": None,
                       "mix": None, "stem_count": 6}
            page.route("**/api/projects", lambda route: route.fulfill(json=[project]))
            page.route("**/api/projects/test/stems/*",
                       lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            saved = []
            def save(route):
                saved.append(route.request.post_data_json)
                route.fulfill(status=204, body="")
            page.route("**/api/projects/test/mix", save)
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz").first.click()
            page.get_by_role("button", name="Wycisz: Gitara").wait_for()
            self.assertEqual(page.locator("canvas.waveform").count(), 6)
            page.get_by_role("button", name="Wycisz: Gitara").click()
            page.get_by_role("button", name="Zapisz miks").click()
            page.get_by_text("Zapisano ustawienia miksu.").wait_for()
            self.assertEqual(set(saved[0]["tracks"]), {"vocals", "bass", "drums", "guitar", "piano", "other"})
            self.assertTrue(saved[0]["tracks"]["guitar"]["mute"])
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="Pobierz cały miks").click()
            with wave.open(str(downloaded.value.path())) as output:
                self.assertEqual(output.getnframes(), 44100)
            browser.close()

    def test_mobile_and_keyboard_full_workflow(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4 * 3))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for keyboard in (False, True):
                options = {"viewport": {"width": 390, "height": 844}, "has_touch": not keyboard}
                if password_file := os.environ.get("SONG2ME_TEST_PASSWORD_FILE"):
                    options["http_credentials"] = {"username": "song2me",
                                                   "password": Path(password_file).read_text().strip()}
                page = browser.new_page(**options)
                project = {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None}
                state = {"uploaded": False, "mix": None}

                def projects(route):
                    if route.request.method == "POST":
                        state["uploaded"] = True
                        route.fulfill(status=202, json={"id": "test"})
                    else:
                        route.fulfill(json=[project] if state["uploaded"] else [])

                def save(route):
                    state["mix"] = route.request.post_data_json
                    route.fulfill(status=204, body="")

                page.route("**/api/projects", projects)
                page.route("**/api/projects/test/stems/*",
                           lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
                page.route("**/api/projects/test/mix", save)
                page.goto(os.environ.get("SONG2ME_TEST_URL", "http://127.0.0.1:5173/"),
                          wait_until="networkidle")

                def focus_by_tab(locator):
                    for _ in range(60):
                        if locator.evaluate("(element) => element === document.activeElement"):
                            return
                        page.keyboard.press("Tab")
                    self.fail("Nie można przejść klawiszem Tab do elementu")

                def activate(locator):
                    if keyboard:
                        focus_by_tab(locator)
                        page.keyboard.press("Enter")
                    else:
                        locator.tap()

                activate(page.get_by_role("button", name="Projekty", exact=True))
                chooser = page.locator("input[type=file]")
                with page.expect_file_chooser() as picker:
                    activate(chooser)
                with page.expect_response(lambda response: response.url.endswith("/api/projects")
                                          and response.request.method == "POST"):
                    picker.value.set_files({"name": "Test.wav", "mimeType": "audio/wav",
                                            "buffer": audio.getvalue()})
                activate(page.get_by_role("button", name="Otwórz").first)
                mute = page.get_by_role("button", name="Wycisz: Bas")
                mute.wait_for()
                for button in page.locator(".track-buttons button").all():
                    bounds = button.bounding_box()
                    self.assertGreaterEqual(bounds["width"], 44)
                    self.assertGreaterEqual(bounds["height"], 44)
                activate(mute)
                self.assertEqual(mute.get_attribute("aria-pressed"), "true")
                slider = page.get_by_role("slider", name="Pozycja odtwarzania")
                if keyboard:
                    focus_by_tab(slider)
                    page.keyboard.press("End")
                    for _ in range(100):
                        page.keyboard.press("ArrowLeft")
                else:
                    slider.fill("1")
                activate(page.get_by_role("button", name="A 0:00"))
                activate(page.get_by_role("button", name="↻ A–B"))
                self.assertEqual(page.get_by_role("button", name="↻ A–B").get_attribute("aria-pressed"), "true")
                activate(page.get_by_role("button", name="Zapisz miks"))
                page.get_by_text("Zapisano ustawienia miksu.").wait_for()
                self.assertTrue(state["mix"]["tracks"]["bass"]["mute"])
                with page.expect_download() as downloaded:
                    activate(page.get_by_role("button", name="Pobierz A–B"))
                with wave.open(str(downloaded.value.path())) as output:
                    self.assertGreater(output.getnframes(), 0)
                    self.assertLess(output.getnframes(), 44100 * 3)
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
                page.close()
            browser.close()

    def test_studio_and_future_navigation(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(44100 * 4 * 3))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.route("**/api/projects", lambda route: route.fulfill(json=[
                {"id": "test", "name": "Test.wav", "status": "ready", "error": None, "mix": None}
            ]))
            page.route("**/api/projects/test/stems/*",
                       lambda route: route.fulfill(body=audio.getvalue(), content_type="audio/wav"))
            page.route("**/api/projects/test/mix", lambda route: route.fulfill(status=204, body=""))
            page.goto("http://127.0.0.1:5173/", wait_until="networkidle")
            page.get_by_role("button", name="Otwórz").first.click()
            page.get_by_role("button", name="Wycisz: Bas").click()
            self.assertEqual(page.get_by_role("button", name="Wycisz: Bas").get_attribute("aria-pressed"), "true")
            self.assertEqual(page.locator("canvas.waveform").count(), 4)
            slider = page.get_by_role("slider", name="Pozycja odtwarzania")
            self.assertTrue(slider.get_attribute("aria-valuetext"))
            slider.fill("1")
            page.get_by_role("button", name="A 0:00").click()
            page.get_by_role("button", name="↻ A–B").click()
            self.assertEqual(page.get_by_role("button", name="↻ A–B").get_attribute("aria-pressed"), "true")
            page.get_by_role("button", name="Zapisz miks").click()
            page.get_by_text("Zapisano ustawienia miksu.").wait_for()
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="Pobierz A–B").click()
            with wave.open(str(downloaded.value.path())) as output:
                self.assertEqual(output.getnframes(), 88200)
            page.get_by_role("button", name="Ćwiczenia", exact=True).click()
            self.assertTrue(page.get_by_text("Tempo bez zmiany tonacji").is_visible())
            self.assertGreater(page.get_by_text("W planach", exact=True).count(), 0)
            for width in (320, 390, 768, 1920):
                page.set_viewport_size({"width": width, "height": 844})
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                self.assertTrue(page.get_by_text("Tempo bez zmiany tonacji").is_visible())
            page.get_by_role("button", name="Projekty", exact=True).click()
            page.get_by_role("textbox", name="Szukaj projektów").fill("brak")
            self.assertTrue(page.get_by_text("Nie znaleziono pasujących projektów.").is_visible())
            browser.close()


if __name__ == "__main__":
    unittest.main()

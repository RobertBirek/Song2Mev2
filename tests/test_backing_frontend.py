import json
import subprocess
import unittest

from playwright.sync_api import expect, sync_playwright


class BackingTest(unittest.TestCase):
    def test_builds_midi_from_an_exact_tempo_and_chord_for_each_bar(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(accept_downloads=True)
            page.route("**/api/projects", lambda route: route.fulfill(json=[]))
            page.route("**/api/setlists", lambda route: route.fulfill(json=[]))
            page.goto("http://127.0.0.1:5173/")
            page.get_by_role("button", name="Ćwiczenia", exact=True).click()
            expect(page.get_by_role("heading", name="Zagraj moje akordy")).to_be_visible(timeout=3000)
            page.get_by_label("BPM podkładu").fill("96")
            page.get_by_label("Metrum").select_option("3")
            page.get_by_label("Akordy podkładu").fill("Am | G7")
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="Pobierz podkład MIDI").click()
            file = downloaded.value.path()
            result = subprocess.check_output([
                "node", "-e", """
                const { Midi } = require('@tonejs/midi');
                const midi = new Midi(require('node:fs').readFileSync(process.argv[1]));
                console.log(JSON.stringify({
                  bpm: midi.header.tempos[0].bpm, meter: midi.header.timeSignatures[0].timeSignature,
                  notes: midi.tracks[0].notes.map(n => [n.ticks / midi.header.ppq, n.midi]),
                }));
                """, str(file),
            ], cwd="web", text=True)
            self.assertEqual(json.loads(result), {
                "bpm": 96, "meter": [3, 4], "notes": [[0, 57], [0, 60], [0, 64],
                                                     [3, 55], [3, 59], [3, 62], [3, 65]],
            })
            browser.close()

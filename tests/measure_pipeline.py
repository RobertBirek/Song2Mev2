"""Opt-in, local OnAir import → Demucs → browser → WAV check. No queue worker."""
import argparse
import json
import os
import secrets
import socket
import subprocess
import tempfile
import threading
import time
import wave
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from measure_separation import RATE, lag_frames, onair, power, read
from song2me.audio_validation import validate_tracks
from song2me.store import STEMS, Store

LAG_TOLERANCE_FRAMES = RATE // 1000  # 1 ms


@contextmanager
def local_app(root):
    import uvicorn

    # Importing song2me.api in the production environment constructs an app
    # for /data. Only load it after checking the environment in main.
    from song2me.api import create_app

    password = secrets.token_urlsafe()
    site = Path(__file__).resolve().parents[1] / "web/dist"
    server = uvicorn.Server(uvicorn.Config(create_app(root, password, site), log_level="error"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{sock.getsockname()[1]}", password
        finally:
            server.should_exit = True
            thread.join(timeout=10)


def process(folder, model, image):
    # Only the temporary project's directory is writable. The image contains
    # the exact FFmpeg + Demucs entry point invoked by the production worker.
    uid = os.getuid() or 10001
    if not os.getuid():
        os.chown(folder, uid, -1)
        os.chown(folder / "original", uid, -1)
    stats = """
import json, resource, sys, time
from pathlib import Path
from song2me.separate import decode, separate
folder = Path('/measure')
started = time.monotonic()
pcm = decode(folder)
decoded = time.monotonic()
separate(folder, pcm, 4, sys.argv[1])
usage = resource.getrusage(resource.RUSAGE_SELF)
print(json.dumps(dict(decode_s=round(decoded-started, 3),
                      separation_s=round(time.monotonic()-decoded, 3),
                      cpu_s=round(usage.ru_utime+usage.ru_stime, 3),
                      peak_rss_mib=round(usage.ru_maxrss/1024, 1))))
"""
    out = subprocess.check_output([
        "docker", "run", "--rm", "--pull=never", "--network=none", "--cap-drop=ALL",
        "--cpus=2", "--memory=5g", "--memory-swap=5g", "--user", str(uid),
        "-e", "HF_HUB_OFFLINE=1",
        "--mount", "type=volume,source=song2me_models,target=/home/app/.cache,readonly",
        "--mount", f"type=bind,source={folder},target=/measure",
        "--entrypoint", "timeout", image, "-k", "10", "3600", "python", "-B", "-c", stats, model,
    ], text=True, timeout=3660)
    return json.loads(out.splitlines()[-1])


def check_stems(folder, mix, refs):
    total = np.zeros(mix.shape, dtype=np.int32)
    sdr = {}
    lags = {}
    for name in STEMS:
        track = read(folder / f"{name}.wav", None)
        total += track
        lag = lag_frames(refs[name], track)
        if lag is None:
            raise AssertionError(f"{name}: no usable signal for lag measurement")
        if abs(lag) > LAG_TOLERANCE_FRAMES:
            raise AssertionError(f"{name}: lag {lag:+d} frames vs reference (limit ±{LAG_TOLERANCE_FRAMES})")
        lags[name] = lag
        sdr[name] = round(10 * np.log10(power(mix - refs[name]) / power(track - refs[name])), 2)
    np.testing.assert_array_equal(total, mix)
    return dict(sdr_improvement_db=sdr, lag_frames=lags, stem_sum_errors=0)


def check_browser(page, root, source, model, image, mix, refs):
    store = Store(root)
    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    button("Projekty").click()
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/projects")) as upload:
        page.locator("input[type=file]").set_input_files(source)
    assert upload.value.status == 202
    # Chrome's network inspector evicts large uploads before the test can
    # request the response body. Check the actual committed row instead.
    imported, = store.list()
    assert imported["status"] == "uploaded"
    project = imported["id"]
    if model == "demucs_6s":
        page.get_by_label("Alternatywna separacja wokalu", exact=False).check()
    button("Rozdziel ścieżki").click()
    page.get_by_text("W kolejce", exact=True).wait_for()
    assert store.claim() == project
    folder = root / project
    assert store.find(project)["model"] == model
    assert (folder / "original").read_bytes() == source.read_bytes()
    print(f"Imported {len(mix)} stereo frames, queued {model}.", flush=True)
    result = process(folder, model, image)
    validate_tracks(folder, STEMS, len(mix))
    store.update(project, "ready")
    result.update(check_stems(folder, mix, refs), frames=len(mix), model=model)
    print(json.dumps(result), flush=True)

    button("Otwórz mikser").wait_for()
    start = time.monotonic()
    button("Otwórz mikser").click()
    page.locator("#gain-other").wait_for()
    result["load_s"] = round(time.monotonic() - start, 3)
    assert page.locator("canvas.waveform").count() == 4
    button("Odtwórz").click()
    page.wait_for_function("""() => document.querySelector('[aria-label="Pozycja odtwarzania"]').valueAsNumber > 0.3""")
    button("Pauza").click()
    page.get_by_role("tab", name="Eksport", exact=True).click()
    started = time.monotonic()
    with page.expect_download() as download:
        button("Pobierz cały miks").click()
    np.testing.assert_array_equal(read(download.value.path(), None), mix)
    result["export_and_check_s"] = round(time.monotonic() - started, 3)
    page.get_by_role("tab", name="Miks", exact=True).click()
    button("Wycisz: Wokal").click()
    slider = page.get_by_label("Pozycja odtwarzania", exact=True)
    slider.fill("48")
    page.locator(".loop button").nth(0).click()
    slider.fill("60")
    page.locator(".loop button").nth(1).click()
    button("Zapisz miks").click()
    page.get_by_text("Zapisano ustawienia miksu.").wait_for()
    saved = json.loads(store.find(project)["mix"])
    assert saved["tracks"]["vocals"]["mute"] and (saved["start"], saved["end"]) == (48, 60)
    page.get_by_role("tab", name="Eksport", exact=True).click()
    with page.expect_download() as excerpt:
        button("Pobierz A–B").click()
    expected = mix[48 * RATE:60 * RATE] - read(folder / "vocals.wav", 12, 48)
    np.testing.assert_array_equal(read(excerpt.value.path(), 12), expected)
    return dict(result, wav_errors=0, muted_clip_errors=0, checked_pcm_values=mix.size + expected.size)


def run(stems, model, image, width):
    from playwright.sync_api import sync_playwright

    mix, refs = onair(stems, 0, seconds=None)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp) / "projects"
        source = Path(temp) / "OnAir.wav"
        with wave.open(str(source), "wb") as target:
            target.setparams((2, 2, RATE, 0, "NONE", ""))
            target.writeframes(mix.tobytes())
        with local_app(root) as (origin, password), sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": width, "height": 844}, service_workers="block")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(origin + "/") else r.abort())
                page.set_default_timeout(90000)
                page.goto(origin, wait_until="networkidle")
                page.get_by_label("Hasło", exact=True).fill(password)
                page.get_by_role("button", name="Zaloguj się").click()
                page.get_by_role("button", name="Projekty", exact=True).wait_for()
                result = check_browser(page, root, source, model, image, mix, refs)
                assert not errors, errors
                print(json.dumps(dict(result, width=width, page_errors=0)), flush=True)
            finally:
                browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--onair", required=True, type=Path, help="Set Me Free or Under My Skin stem directory")
    parser.add_argument("--image", required=True, help="Local Song2Me worker image with cached Demucs models")
    parser.add_argument("--model", default="demucs", choices=("demucs", "demucs_6s"))
    parser.add_argument("--width", default=390, type=int)
    args = parser.parse_args()
    if not __debug__ or os.environ.get("SONG2ME_PASSWORD_FILE"):
        parser.error("Use an isolated environment with assertions enabled")
    run(args.onair, args.model, args.image, args.width)

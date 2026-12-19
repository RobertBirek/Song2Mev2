import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from song2me.store import Store


class MetadataStoreTest(unittest.TestCase):
    def test_acr_skips_empty_samples_and_uses_the_duration_of_the_first_stream(self):
        from song2me.metadata import audio_duration, recognize, recognize_candidates

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "short-long.m4a"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1",
                            "-f", "lavfi", "-i", "anullsrc=d=30", "-map", "0:a", "-map", "1:a", str(path)], check=True)
            self.assertAlmostEqual(audio_duration(path), 30, delta=.1)  # Upload limits apply to the container.
            credentials = {"host": "unused.invalid", "access_key": "", "access_secret": ""}
            with patch("song2me.metadata.send_acr_request", return_value={"status": {"code": 1001}}) as send:
                self.assertEqual(recognize_candidates(path, credentials), [])
                with self.subTest("first audio stream"):
                    self.assertEqual(send.call_count, 1)
                    self.assertGreater(len(send.call_args.args[3]), 1000)
                send.reset_mock()
                with self.subTest("empty sample"):
                    self.assertIsNone(recognize(path, credentials, start=25))
                    send.assert_not_called()

    def test_acr_sample_uses_first_audio_and_omits_private_tags_and_chapters(self):
        from song2me.metadata import recognize

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "original.m4a"
            tags = Path(temp) / "chapters.txt"
            tags.write_text(";FFMETADATA1\ntitle=Private song\nartist=Private artist\ncomment=Private note\n"
                            "[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=Private chapter\n")
            # Only the first track has a signal. Automatic stream selection prefers the silent one.
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1",
                            "-f", "lavfi", "-i", "anullsrc=d=1", "-i", str(tags),
                            "-map", "0:a", "-map", "1:a", "-map_metadata", "2", "-map_chapters", "2",
                            "-disposition:a:0", "0", "-disposition:a:1", "default", str(path)], check=True)
            with patch("song2me.metadata.send_acr_request", return_value={"status": {"code": 1001}}) as send:
                recognize(path, {"host": "unused.invalid", "access_key": "", "access_secret": ""})
            sample = send.call_args.args[3]
        info = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-show_format", "-show_streams",
                               "-of", "json", "pipe:0"], input=sample, capture_output=True, check=True).stdout
        stream, = json.loads(info)["streams"]
        self.assertEqual((stream["channels"], stream["sample_rate"]), (1, "16000"))
        with self.subTest("privacy"):
            self.assertNotIn(b"Private", info)
            self.assertFalse(json.loads(info)["chapters"])
        pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "s16le", "pipe:1"],
                             input=sample, capture_output=True, check=True).stdout
        self.assertGreater(max(memoryview(pcm).cast("h")), 1000)

    def test_spotify_link_lookup_returns_fresh_metadata_without_using_audio(self):
        from song2me.metadata import lookup_spotify_link
        response = {"data": [{"name": "Somewhere Only We Know", "artists": [{"name": "Keane"}],
                              "album": {"name": "Hopes And Fears", "cover": "https://i.scdn.co/image/abc"},
                              "release_date": "2004", "genres": ["Rock"], "isrc": "US1234567890"}]}
        with patch("song2me.metadata.acr_metadata_request", return_value=response) as request:
            result = lookup_spotify_link("https://open.spotify.com/track/0ll8uFnc0nANY35E0Lfxvg?si=abc", "token")
        request.assert_called_once_with("https://open.spotify.com/track/0ll8uFnc0nANY35E0Lfxvg", "token", kind="source_url")
        self.assertEqual((result["title"], result["artist"], result["album"]), ("Somewhere Only We Know", "Keane", "Hopes And Fears"))
        self.assertEqual(result["cover_url"], "https://i.scdn.co/image/abc")
        self.assertEqual(result["spotify_id"], "0ll8uFnc0nANY35E0Lfxvg")

    def test_spotify_link_rejects_other_hosts_and_non_tracks(self):
        from song2me.metadata import lookup_spotify_link
        for url in ("https://open.spotify.com.evil.example/track/0ll8uFnc0nANY35E0Lfxvg",
                    "https://open.spotify.com/album/0ll8uFnc0nANY35E0Lfxvg",
                    "http://open.spotify.com/track/0ll8uFnc0nANY35E0Lfxvg"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                lookup_spotify_link(url, "token")

    def test_multiple_fragments_keep_distinct_cover_performers(self):
        from song2me.metadata import recognize_candidates
        wrong = {"title": "Somewhere Only We Know", "artist": "Clever Lopez"}
        correct = {"title": "Somewhere Only We Know", "artist": "Keane"}
        with patch("song2me.metadata.audio_duration", return_value=120), \
             patch("song2me.metadata.recognize", side_effect=[wrong, correct, correct]) as recognize:
            results = recognize_candidates(Path("original"), {})
        self.assertEqual([result["artist"] for result in results], ["Clever Lopez", "Keane"])
        self.assertEqual([call.kwargs["start"] for call in recognize.call_args_list], [0, 55, 110])

    def test_short_audio_uses_one_sample(self):
        from song2me.metadata import recognize_candidates
        with patch("song2me.metadata.audio_duration", return_value=8), \
             patch("song2me.metadata.recognize", return_value=None) as recognize:
            self.assertEqual(recognize_candidates(Path("original"), {}), [])
            self.assertEqual(recognize.call_count, 1)

    def test_metadata_lookup_prefers_spotify_for_nonpremium_accounts(self):
        from song2me.metadata import lookup_acr_metadata
        response = {"data": [{"album": {"cover": "https://i.scdn.co/image/abc"}}]}
        with patch("song2me.metadata.acr_metadata_request", return_value=response) as request:
            result = lookup_acr_metadata("123abc", "token", spotify_id="0123456789ABCDEFGHIJKL")
        request.assert_called_once_with("https://open.spotify.com/track/0123456789ABCDEFGHIJKL", "token", kind="source_url")
        self.assertEqual(result["cover_url"], "https://i.scdn.co/image/abc")

    def test_metadata_api_extracts_extended_fields_for_acr_id(self):
        from song2me.metadata import lookup_acr_metadata
        data = {"data": [{"name": "Tytuł", "isrc": "US1234567890", "genres": ["Rock"],
                          "album": {"label": "Wytwórnia", "cover": "https://is3-ssl.mzstatic.com/image/test.jpg"}}]}
        with patch("song2me.metadata.acr_metadata_request", return_value=data) as request:
            result = lookup_acr_metadata("123abc", "token")
        request.assert_called_once_with("123abc", "token")
        self.assertEqual(result["genres"], "Rock")
        self.assertEqual(result["label"], "Wytwórnia")
        self.assertEqual(result["cover_url"], "https://is3-ssl.mzstatic.com/image/test.jpg")

    def test_spotify_cover_lookup_validates_track_and_uses_returned_image(self):
        from song2me.metadata import spotify_cover
        token = {"access_token": "temporary"}
        track = {"album": {"images": [{"url": "https://i.scdn.co/image/abc123"}]}}
        with patch("song2me.metadata.spotify_request", side_effect=[token, track]):
            self.assertEqual(spotify_cover("0123456789ABCDEFGHIJKL", "client", "secret"), "https://i.scdn.co/image/abc123")
        with self.assertRaises(ValueError):
            spotify_cover("../invalid", "client", "secret")

    def test_recognition_preserves_optional_extended_metadata(self):
        from song2me.metadata import recognize
        response = {"status": {"code": 0}, "metadata": {"music": [{
            "title": "Tytuł", "artists": [{"name": "Artysta"}],
            "album": {"name": "Album"}, "genres": [{"name": "Rock"}],
            "label": "Wytwórnia", "external_ids": {"isrc": "US1234567890"},
            "external_metadata": {"spotify": {"track": {"id": "0123456789ABCDEFGHIJKL"}}}
        }]}}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "original.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", str(path)], check=True)
            with patch("song2me.metadata.send_acr_request", return_value=response):
                result = recognize(path, {"host": "identify-eu-west-1.acrcloud.com", "access_key": "test", "access_secret": "test"})
            self.assertEqual(result["genres"], "Rock")
            self.assertEqual(result["label"], "Wytwórnia")
            self.assertEqual(result["isrc"], "US1234567890")
            self.assertEqual(result["spotify_id"], "0123456789ABCDEFGHIJKL")

    def test_acrcloud_host_cannot_target_other_services(self):
        from song2me.metadata import send_acr_request
        with self.assertRaises(ValueError):
            send_acr_request("example.com", "key", "secret", b"sample")

    def test_acrcloud_service_error_is_not_reported_as_no_match(self):
        from song2me.metadata import recognize
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "original.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", str(path)], check=True)
            with patch("song2me.metadata.send_acr_request", return_value={"status": {"code": 3000}}):
                with self.assertRaises(RuntimeError):
                    recognize(path, {"host": "identify-eu-west-1.acrcloud.com", "access_key": "test", "access_secret": "test"})

    def test_reads_embedded_album_cover_without_modifying_original(self):
        from song2me.metadata import read_cover
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / "cover.jpg"
            original = root / "original.mp3"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x64",
                            "-frames:v", "1", "-threads", "1", str(image)], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1",
                            "-i", str(image), "-map", "0:a", "-map", "1:v", "-c:a", "libmp3lame",
                            "-c:v", "copy", "-disposition:v", "attached_pic", str(original)], check=True)
            before = original.read_bytes()
            cover = read_cover(original)
            self.assertTrue(cover.startswith(b"\xff\xd8"))
            self.assertEqual(original.read_bytes(), before)

    def test_acrcloud_recognition_returns_suggestion_without_saving(self):
        from song2me.metadata import recognize
        response = {"status": {"code": 0}, "metadata": {"music": [{
            "title": "Rozpoznany", "artists": [{"name": "Artysta"}],
            "album": {"name": "Album"}, "release_date": "2020-01-01"
        }]}}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "original.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", str(path)], check=True)
            before = path.read_bytes()
            with patch("song2me.metadata.send_acr_request", return_value=response):
                result = recognize(path, {"host": "identify-eu-west-1.acrcloud.com", "access_key": "test", "access_secret": "test"})
            self.assertEqual((result["title"], result["artist"]), ("Rozpoznany", "Artysta"))
            self.assertEqual(path.read_bytes(), before)

    def test_import_reads_embedded_tags_without_modifying_file(self):
        from song2me.metadata import read_tags
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "original.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1",
                            "-metadata", "title=Moja piosenka", "-metadata", "artist=Artysta",
                            "-metadata", "album=Album", str(path)], check=True)
            before = path.read_bytes()
            result = read_tags(path)
            self.assertEqual((result["title"], result["artist"], result["album"]), ("Moja piosenka", "Artysta", "Album"))
            self.assertEqual(path.read_bytes(), before)

    def test_metadata_is_saved_without_changing_original_or_other_projects(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.mp3")
            other = store.reserve("other.mp3")
            (root / project).mkdir()
            original = root / project / "original"
            original.write_bytes(b"untouched")
            store.update(project, "uploaded")
            data = {"title": "Tytuł", "artist": "Artysta", "album": "", "release_date": "", "cover_url": ""}
            self.assertTrue(store.save_metadata(project, json.dumps(data)))
            self.assertEqual(json.loads(store.find(project)["metadata"]), data)
            self.assertIsNone(store.find(other)["metadata"])
            self.assertEqual(original.read_bytes(), b"untouched")

    def test_metadata_cannot_be_saved_on_deleted_project(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertFalse(Store(Path(temp)).save_metadata("missing", "{}"))

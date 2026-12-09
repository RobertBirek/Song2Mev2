import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

class YouTubeTest(unittest.TestCase):
    def test_extracts_only_a_single_youtube_video_id(self):
        from song2me.youtube import video_id

        ident = "abcd1234_EF"
        for url in (
            f"https://www.youtube.com/watch?v={ident}&list=PLabc&t=40",
            f"https://youtu.be/{ident}?si=tracking",
            f"https://m.youtube.com/shorts/{ident}",
        ):
            self.assertEqual(video_id(url), ident)
        for url in (
            "https://www.youtube.com/playlist?list=PLabc",
            f"https://youtube.com.example.org/watch?v={ident}",
            f"https://www.youtube.com@127.0.0.1/watch?v={ident}",
            f"https://www.youtube.com/watch?v={ident}&v=efgh5678_IJ",
            f"http://youtu.be/{ident}",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                video_id(url)

    def test_metadata_lookup_does_not_guess_artists_from_channel_name(self):
        from song2me.youtube import metadata_from_video, song_metadata

        payload = {"title": "Występ na żywo", "author_name": "Nazwa kanału"}
        with patch("song2me.youtube.urlopen", return_value=io.BytesIO(json.dumps(payload).encode())) as fetch, \
                patch("song2me.youtube.lookup_recording", return_value={}) as lookup:
            actual = metadata_from_video("abcd1234_EF")
            self.assertEqual(actual, {"title": "Występ na żywo"})
            self.assertTrue(fetch.call_args.args[0].startswith("https://www.youtube.com/oembed?"))
            lookup.assert_not_called()
        with patch("song2me.youtube.lookup_recording", return_value={"title": "Piosenka", "artist": "Artysta", "album": "Płyta"}) as lookup:
            self.assertEqual(song_metadata("Artysta – Piosenka (Official Video)"),
                             {"title": "Piosenka", "artist": "Artysta", "album": "Płyta"})
            lookup.assert_called_once_with("Piosenka", "Artysta")

    def test_metadata_lookup_keeps_exact_match_and_omits_ambiguous_release_date(self):
        from song2me.youtube import lookup_recording

        payload = {"recordings": [
            {"title": title, "artist-credit": [{"name": "Artysta"}], "score": 100, "first-release-date": date}
            for title, date in (("Tytuł Utworu", "2005"), ("Tytuł utworu", "2010"))
        ]}
        with patch("song2me.youtube.urlopen", return_value=io.BytesIO(json.dumps(payload).encode())):
            self.assertEqual(lookup_recording("Tytuł utworu", "Artysta"),
                             {"title": "Tytuł Utworu", "artist": "Artysta"})

    def test_musicbrainz_retries_once_when_asked_to_wait_briefly(self):
        from song2me.youtube import lookup_recording

        busy = HTTPError("https://musicbrainz.org", 503, "Busy", {"Retry-After": "1"}, None)
        with patch("song2me.youtube.urlopen", side_effect=[busy, io.BytesIO(b'{"recordings":[]}')]) as fetch, \
                patch("time.sleep") as wait:
            self.assertEqual(lookup_recording("Tytuł", "Artysta"), {})
            wait.assert_called_once_with(1)
            self.assertEqual(fetch.call_count, 2)

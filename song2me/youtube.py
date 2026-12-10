import json
import re
import time
import unicodedata
from http.client import HTTPSConnection, HTTPException
from subprocess import SubprocessError
from urllib.error import HTTPError
from urllib.parse import parse_qs, unquote, urlencode, urlsplit
from urllib.request import Request, urlopen

from .metadata import audio_duration
from .store import MAX_SECONDS, UPLOAD_BYTES

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}


def video_id(url):
    link = urlsplit(url.strip())
    host = link.netloc.lower()
    parts = link.path.strip("/").split("/")
    identifier = ""
    if link.scheme == "https":
        if host == "youtu.be" and len(parts) == 1:
            identifier = parts[0]
        elif host in YOUTUBE_HOSTS:
            if link.path == "/watch":
                values = parse_qs(link.query, keep_blank_values=True).get("v", [])
                if len(values) == 1:
                    identifier = values[0]
            elif len(parts) == 2 and parts[0] in {"shorts", "live", "embed"}:
                identifier = parts[1]
    if not VIDEO_ID.fullmatch(identifier):
        raise ValueError("Wklej adres HTTPS pojedynczego filmu z YouTube.")
    return identifier


def metadata_from_video(identifier):
    if not VIDEO_ID.fullmatch(identifier):
        raise ValueError("Niepoprawny identyfikator filmu.")
    query = urlencode({"url": f"https://www.youtube.com/watch?v={identifier}", "format": "json"})
    with urlopen(f"https://www.youtube.com/oembed?{query}", timeout=5) as response:
        info = json.loads(response.read(64 * 1024))
    title = clean(info.get("title")) if isinstance(info, dict) else ""
    if not title:
        raise ValueError("Brak tytułu filmu.")
    return song_metadata(title)


class YouTubeImportError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def download_mp3(identifier, destination):
    if not VIDEO_ID.fullmatch(identifier):
        raise ValueError("Niepoprawny identyfikator filmu.")
    body = json.dumps({
        "url": f"https://www.youtube.com/watch?v={identifier}", "format": "mp3", "response": "file",
    })
    connection = HTTPSConnection("api.samplecut.app", timeout=210)
    deadline = time.monotonic() + 220
    try:
        connection.request("POST", "/v1/downloads", body, {
            "Content-Type": "application/json", "X-Client-Name": "Song2Me", "Accept": "audio/mpeg",
        })
        with connection.getresponse() as response:
            if response.status == 429:
                raise YouTubeImportError(429, "Usługa importu osiągnęła limit. Spróbuj później.")
            if response.status == 422:
                raise YouTubeImportError(422, "Usługa nie może pobrać audio z tego filmu.")
            if response.status != 200 or response.headers.get_content_type() != "audio/mpeg":
                raise YouTubeImportError(502, "Usługa importu jest niedostępna. Spróbuj później.")
            if float(response.getheader("X-Samplecut-Track-Duration-Sec", "0")) > MAX_SECONDS:
                raise YouTubeImportError(422, "Film przekracza limit 10 minut.")
            title = clean(unquote(response.getheader("X-Samplecut-Title", "")))
            size = 0
            with destination.open("xb") as target:
                while True:
                    chunk = response.read1(128 * 1024)
                    if not chunk:
                        break
                    if time.monotonic() >= deadline:
                        raise TimeoutError
                    size += len(chunk)
                    if size > UPLOAD_BYTES:
                        raise YouTubeImportError(413, "Plik przekracza limit 100 MiB.")
                    target.write(chunk)
            declared = response.getheader("Content-Length")
            if not size or (declared and int(declared) != size):
                raise YouTubeImportError(502, "Usługa zwróciła niekompletny plik MP3.")
        if audio_duration(destination, formats="mp3") > MAX_SECONDS + 0.1:  # MP3 encoder padding
            raise YouTubeImportError(422, "Film przekracza limit 10 minut.")
        return title or f"YouTube {identifier}"
    except YouTubeImportError:
        raise
    except (OSError, ValueError, HTTPException, SubprocessError) as error:
        raise YouTubeImportError(502, "Nie udało się pobrać kompletnego pliku MP3. Spróbuj później.") from error
    finally:
        connection.close()


def clean(value, limit=255):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def lookup_recording(title, artist):
    def phrase(text):
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def normalize(text):
        return unicodedata.normalize("NFC", clean(text)).casefold()

    query = urlencode({"query": f"recording:{phrase(title)} AND artist:{phrase(artist)}", "fmt": "json", "limit": 10})
    request = Request(f"https://musicbrainz.org/ws/2/recording?{query}",
                      headers={"User-Agent": "Song2Me/1.0 (https://song2me.birek.online)"})
    try:
        response = urlopen(request, timeout=5)
    except HTTPError as error:
        delay = error.headers.get("Retry-After")
        error.close()
        if error.code not in {429, 503} or delay not in {"1", "2"}:
            raise
        time.sleep(int(delay))
        response = urlopen(request, timeout=5)
    with response:
        payload = json.loads(response.read(512 * 1024))
    matches = []
    for recording in payload["recordings"]:
        credit = "".join(entry.get("name", "") + entry.get("joinphrase", "") for entry in recording.get("artist-credit", []))
        if (recording.get("score", 0) >= 95 and normalize(recording.get("title")) == normalize(title)
                and normalize(credit) == normalize(artist)):
            albums = {clean(release.get("title")) for release in recording.get("releases", [])
                      if release.get("status") == "Official" and release.get("release-group", {}).get("primary-type") == "Album"}
            albums.discard("")
            matches.append({"title": clean(recording["title"]), "artist": clean(credit),
                            "album": next(iter(albums)) if len(albums) == 1 else "",
                            "release_date": clean(recording.get("first-release-date"), 64)})
    if not matches:
        return {}
    best = matches[0]
    return {field: value for field, value in best.items()
            if value and (field in {"title", "artist"} or all(match[field] == value for match in matches))}


def song_metadata(video_title):
    parts = re.split(r"\s+[-–—]\s+", video_title, maxsplit=1)
    if len(parts) != 2:
        return {"title": video_title}
    artist, title = parts
    title = re.sub(r"\s*[\[(](?:official|music video|lyric|audio)[^\])]*[\])]\s*$", "",
                   title, flags=re.IGNORECASE).strip()
    if artist and title:
        try:
            match = lookup_recording(title, artist)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            match = {}
        return {"title": video_title, **match}
    return {"title": video_title}

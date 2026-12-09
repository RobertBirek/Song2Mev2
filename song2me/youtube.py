import json
import re
import time
import unicodedata
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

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

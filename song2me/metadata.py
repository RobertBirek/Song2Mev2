import base64
import hashlib
import hmac
import json
import math
import re
import secrets
import subprocess
import time
import urllib.request
import urllib.parse


def probe_upload(path):
    # Inspect the container once. Only request tags that Song2Me actually imports.
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
         "-format_whitelist", "wav,mp3,flac,mov", "-show_entries",
         "stream=codec_type,index:stream_disposition=attached_pic:format=duration:format_tags=title,artist,album,date",
         "-of", "json", str(path)],
        check=True, capture_output=True, timeout=15,
    )
    info = json.loads(result.stdout)
    if not any(s.get("codec_type") == "audio" for s in info.get("streams", [])):
        raise ValueError("Brak ścieżki audio.")
    return checked_duration(info.get("format", {}).get("duration", 0)), info


def read_tags(path, *, probe=None):
    if probe is None:
        _, probe = probe_upload(path)
    tags = {key.lower(): str(value) for key, value in probe.get("format", {}).get("tags", {}).items()}
    return {
        "title": tags.get("title", "")[:255],
        "artist": tags.get("artist", "")[:255],
        "album": tags.get("album", "")[:255],
        "release_date": tags.get("date", "")[:64],
        "cover_url": "",
    }


def read_cover(path, *, probe=None):
    if probe is None:
        _, probe = probe_upload(path)
    stream = next((item for item in probe.get("streams", []) if item.get("codec_type") == "video"
                   and item.get("disposition", {}).get("attached_pic") == 1), None)
    if stream is None:
        return None
    image = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-threads", "1",
         "-protocol_whitelist", "file", "-format_whitelist", "wav,mp3,flac,mov",
         "-i", str(path), "-map", f"0:{int(stream['index'])}", "-frames:v", "1",
         "-vf", "scale=512:512:force_original_aspect_ratio=decrease",
         "-threads", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
        check=True, capture_output=True, timeout=15,
    ).stdout
    return image if image and len(image) <= 2 * 1024 * 1024 else None


def send_acr_request(host, access_key, access_secret, sample):
    if not re.fullmatch(r"identify-[a-z0-9-]+\.acrcloud\.com", host):
        raise ValueError("Niepoprawny adres ACRCloud.")
    timestamp = str(int(time.time()))
    message = f"POST\n/v1/identify\n{access_key}\naudio\n1\n{timestamp}"
    signature = base64.b64encode(hmac.new(access_secret.encode(), message.encode(), hashlib.sha1).digest()).decode()
    fields = {"access_key": access_key, "sample_bytes": str(len(sample)), "timestamp": timestamp,
              "signature": signature, "data_type": "audio", "signature_version": "1"}
    boundary = "song2me" + secrets.token_hex(16)
    parts = []
    for key, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="sample"; filename="sample.mp3"\r\nContent-Type: audio/mpeg\r\n\r\n'.encode())
    parts.extend((sample, f"\r\n--{boundary}--\r\n".encode()))
    request = urllib.request.Request(f"https://{host}/v1/identify", data=b"".join(parts),
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read(1024 * 1024))


def spotify_request(request):
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read(1024 * 1024))


def acr_metadata_request(identifier, token, *, kind="acr_id"):
    query = urllib.parse.urlencode({kind: identifier, "platforms": "spotify,applemusic,deezer"})
    request = urllib.request.Request(f"https://eu-api-v2.acrcloud.com/api/external-metadata/tracks?{query}",
                                     headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read(1024 * 1024))


def lookup_acr_metadata(acr_id, token, *, spotify_id=""):
    if not re.fullmatch(r"[a-zA-Z0-9]{1,128}", acr_id):
        raise ValueError("Niepoprawny identyfikator ACRCloud.")
    if re.fullmatch(r"[a-zA-Z0-9]{22}", spotify_id):
        response = acr_metadata_request(f"https://open.spotify.com/track/{spotify_id}", token, kind="source_url")
    else:
        response = acr_metadata_request(acr_id, token)
    records = response.get("data") or []
    if not records:
        return {}
    record = records[0]
    album = record.get("album") or {}
    cover = album.get("covers", {}).get("medium") or album.get("cover") or ""
    parsed = urllib.parse.urlparse(cover)
    if parsed.scheme != "https" or not parsed.hostname or not (
        parsed.hostname.endswith(".mzstatic.com") or parsed.hostname == "i.scdn.co"
    ):
        cover = ""
    return {
        "genres": ", ".join(str(item) for item in (record.get("genres") or []))[:255],
        "label": str(album.get("label") or "")[:255],
        "isrc": str(record.get("isrc") or "")[:64],
        "cover_url": cover[:2048],
    }


def lookup_spotify_link(url, token):
    match = re.fullmatch(r"https://open\.spotify\.com/(?:intl-[a-zA-Z-]+/)?track/([a-zA-Z0-9]{22})/?(?:\?[^#]*)?(?:#[^ ]*)?", url.strip())
    if not match:
        raise ValueError("Podaj prawidłowy link do utworu Spotify.")
    track_id = match.group(1)
    response = acr_metadata_request(f"https://open.spotify.com/track/{track_id}", token, kind="source_url")
    records = response.get("data") or []
    if not records:
        return None
    track = records[0]
    album = track.get("album") or {}
    cover = (album.get("covers") or {}).get("medium") or album.get("cover") or ""
    parsed = urllib.parse.urlparse(cover)
    if parsed.scheme != "https" or not parsed.hostname or not (
        parsed.hostname.endswith(".mzstatic.com") or parsed.hostname == "i.scdn.co"
    ):
        cover = ""
    return {
        "title": str(track.get("name") or "")[:255],
        "artist": ", ".join(str(item.get("name") or "") for item in (track.get("artists") or []))[:255],
        "album": str(album.get("name") or "")[:255],
        "release_date": str(track.get("release_date") or album.get("release_date") or "")[:64],
        "cover_url": cover[:2048],
        "genres": ", ".join(str(item) for item in (track.get("genres") or []))[:255],
        "label": str(album.get("label") or "")[:255],
        "isrc": str(track.get("isrc") or "")[:64],
        "spotify_id": track_id,
        "acr_id": "",
    }


def spotify_cover(track_id, client_id, client_secret):
    if not re.fullmatch(r"[a-zA-Z0-9]{22}", track_id):
        raise ValueError("Niepoprawny identyfikator Spotify.")
    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    token_request = urllib.request.Request(
        "https://accounts.spotify.com/api/token",
        data=urllib.parse.urlencode({"grant_type": "client_credentials"}).encode(),
        headers={"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"},
    )
    token = spotify_request(token_request)["access_token"]
    track_request = urllib.request.Request(f"https://api.spotify.com/v1/tracks/{track_id}",
                                           headers={"Authorization": f"Bearer {token}"})
    result = spotify_request(track_request)
    for image in result.get("album", {}).get("images", []):
        url = image.get("url", "")
        if re.fullmatch(r"https://i\.scdn\.co/image/[a-zA-Z0-9]+", url):
            return url
    return ""


def audio_duration(path, *, formats="wav,mp3,flac,mov", first_stream=False):
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
         "-format_whitelist", formats, "-select_streams", "a:0",
         "-show_entries", "stream=index,duration:format=duration",
         "-of", "json", str(path)], check=True, capture_output=True, timeout=15,
    )
    info = json.loads(probe.stdout)
    if not info.get("streams"):
        raise ValueError("Brak ścieżki audio.")
    duration = info.get("format", {}).get("duration", 0)
    # Upload limits apply to the entire container. Recognition seeks on a:0.
    if first_stream and "duration" in info["streams"][0]:
        duration = info["streams"][0]["duration"]
    return checked_duration(duration)


def checked_duration(value):
    duration = float(value)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Niepoprawna długość nagrania.")
    return duration


def recognize_candidates(path, credentials):
    duration = audio_duration(path, first_stream=True)
    last = max(0, duration - 10)
    starts = [0] if last == 0 else [0, last] if last < 10 else [0, last / 2, last]
    unique = {}
    for start in starts:
        result = recognize(path, credentials, start=start)
        if result:
            identity = (result.get("title", "").strip().casefold(), result.get("artist", "").strip().casefold())
            unique.setdefault(identity, result)
    return list(unique.values())


def recognize(path, credentials, *, start=0):
    sample = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-threads", "1",
         "-protocol_whitelist", "file", "-format_whitelist", "wav,mp3,flac,mov",
         "-ss", str(start), "-i", str(path), "-map", "0:a:0", "-map_metadata", "-1", "-map_chapters", "-1",
         "-t", "10", "-ac", "1", "-ar", "16000",
         "-codec:a", "libmp3lame", "-f", "mp3", "-id3v2_version", "0", "-write_xing", "0", "pipe:1"],
        check=True, capture_output=True, timeout=30,
    ).stdout
    # With both MP3 headers disabled a seek past the last frame produces no bytes.
    if not sample:
        return None
    result = send_acr_request(credentials["host"], credentials["access_key"], credentials["access_secret"], sample)
    code = result.get("status", {}).get("code")
    if code not in (0, 1001):
        raise RuntimeError("ACRCloud zwrócił błąd.")
    matches = result.get("metadata", {}).get("music", [])
    if not matches:
        return None
    match = matches[0]
    return {
        "title": str(match.get("title", ""))[:255],
        "artist": ", ".join(str(item.get("name", "")) for item in match.get("artists", []))[:255],
        "album": str(match.get("album", {}).get("name", ""))[:255],
        "release_date": str(match.get("release_date", ""))[:64],
        "cover_url": "",
        "genres": ", ".join(str(item.get("name", "")) for item in (match.get("genres") or []))[:255],
        "label": str(match.get("label") or "")[:255],
        "isrc": str((match.get("external_ids") or {}).get("isrc") or "")[:64],
        "spotify_id": str((((match.get("external_metadata") or {}).get("spotify") or {}).get("track") or {}).get("id") or "")[:64],
        "acr_id": str(match.get("acrid") or "")[:128],
    }

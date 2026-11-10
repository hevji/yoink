"""URL validation and classification."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from urllib.parse import parse_qs, urlparse


class Source(str, Enum):
    YOUTUBE = "youtube"
    YOUTUBE_MUSIC = "youtube_music"
    SPOTIFY = "spotify"
    GENERIC = "generic"


@dataclass(frozen=True, slots=True)
class UrlInfo:
    source: Source
    raw: str
    kind: str  # track, album, playlist, artist, video, channel, other
    entity_id: str | None = None
    is_playlist: bool = False

    @property
    def platform_name(self) -> str:
        return {
            Source.YOUTUBE: "YouTube",
            Source.YOUTUBE_MUSIC: "YouTube Music",
            Source.SPOTIFY: "Spotify",
            Source.GENERIC: "the web",
        }[self.source]


_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_URL_RE = re.compile(
    r"^(?:https?://)?(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?::\d+)?(?:[/?#]\S*)?$",
    re.IGNORECASE,
)


def _normalize(raw: str) -> str:
    value = raw.strip().strip('"').strip("'")
    if value.startswith("spotify:"):
        return value
    if not _SCHEME_RE.match(value):
        value = "https://" + value
    return value


def looks_like_url(raw: str) -> bool:
    """Loose sanity check that accepts bare hosts and spotify: URIs."""
    value = raw.strip().strip('"').strip("'")
    if value.startswith("spotify:"):
        parts = value.split(":")
        return len(parts) >= 3 and parts[1] in {
            "track",
            "album",
            "playlist",
            "artist",
            "episode",
            "show",
        }
    return bool(_URL_RE.match(value))


def _spotify_kind(segments: list[str]) -> tuple[str, str | None]:
    if not segments:
        return "other", None
    kind = segments[0]
    entity_id = segments[1] if len(segments) > 1 else None
    if kind not in {"track", "album", "playlist", "artist", "episode", "show"}:
        return "other", None
    return kind, entity_id


def classify(raw: str) -> UrlInfo:
    """Work out which service and entity a URL points at."""
    text = _normalize(raw)

    if text.startswith("spotify:"):
        parts = text.split(":")
        kind = parts[1] if len(parts) > 1 else "other"
        entity_id = parts[2] if len(parts) > 2 else None
        return UrlInfo(Source.SPOTIFY, text, kind, entity_id, kind in {"album", "playlist"})

    parsed = urlparse(text)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path or "/"
    query = parse_qs(parsed.query)

    if host.endswith("spotify.com"):
        segments = [
            part
            for part in path.split("/")
            if part and not part.startswith("intl-") and part != "embed"
        ]
        kind, entity_id = _spotify_kind(segments)
        return UrlInfo(
            Source.SPOTIFY,
            text,
            kind,
            entity_id,
            kind in {"album", "playlist"},
        )

    if host == "youtu.be":
        video_id = path.strip("/").split("/")[0] or None
        return UrlInfo(Source.YOUTUBE, text, "video", video_id)

    if host.endswith("youtube.com"):
        music = host.startswith("music.")
        source = Source.YOUTUBE_MUSIC if music else Source.YOUTUBE
        video_id = (query.get("v") or [None])[0]
        list_id = (query.get("list") or [None])[0]

        if path.startswith("/playlist"):
            return UrlInfo(
                source, text, "playlist", list_id, is_playlist=True
            )

        if path.startswith("/browse/"):
            browse_id = path.rstrip("/").rsplit("/", 1)[-1] or None
            if browse_id and browse_id.startswith("MPREb"):
                return UrlInfo(
                    source, text, "album", browse_id, is_playlist=True
                )
            return UrlInfo(source, text, "other", browse_id)

        if path.startswith("/watch"):
            if music:
                if list_id and not list_id.startswith("RD"):
                    return UrlInfo(
                        source, text, "playlist", list_id, is_playlist=True
                    )
                return UrlInfo(source, text, "video", video_id)
            if list_id:
                return UrlInfo(
                    source, text, "playlist", list_id, is_playlist=True
                )
            return UrlInfo(source, text, "video", video_id)

        if path.startswith(("/channel/", "/c/", "/@")):
            return UrlInfo(source, text, "channel", path.strip("/").split("/")[-1])

        return UrlInfo(source, text, "other")

    return UrlInfo(Source.GENERIC, text, "other")

"""Spotify metadata support, powered by the spotifyscraper package."""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import Track


class SpotifyError(RuntimeError):
    """A clean, user-facing Spotify error."""


@dataclass(slots=True)
class Collection:
    name: str
    kind: str
    tracks: list[Track] = field(default_factory=list)


def _artist_names(artists) -> str:
    names = []
    for artist in artists or ():
        name = getattr(artist, "name", None) or (
            artist.get("name") if isinstance(artist, dict) else None
        )
        if name:
            names.append(str(name))
    return ", ".join(names)


def _album_name(track) -> str | None:
    album = getattr(track, "album", None)
    if album is None:
        return None
    name = getattr(album, "name", None)
    if name:
        return str(name)
    if isinstance(album, dict):
        return album.get("name")
    return None


def _to_track(track) -> Track:
    duration_ms = getattr(track, "duration_ms", None) or 0
    isrc = getattr(track, "isrc", None) or (
        track.get("isrc") if isinstance(track, dict) else None
    )
    return Track(
        title=getattr(track, "name", None) or "Unknown track",
        artist=_artist_names(getattr(track, "artists", ())),
        duration=duration_ms // 1000 if duration_ms else None,
        album=_album_name(track),
        source="spotify",
        isrc=isrc,
    )


def _friendly_error(exc: Exception) -> str:
    name = type(exc).__name__
    if name == "NotFoundError":
        return "Spotify could not find that item (it may be private or deleted)."
    if "RateLimit" in name:
        return "Spotify is rate limiting requests. Wait a moment and try again."
    if "Network" in name:
        return f"Network error while contacting Spotify: {exc}"
    if name == "URLError":
        return f"That does not look like a valid Spotify link: {exc}"
    if "Session" in name or "Token" in name:
        return "Could not start a Spotify session. Try again in a moment."
    return f"Could not read Spotify metadata: {exc}"


def resolve(url: str, limit: int | None = None) -> Collection:
    """Fetch a Spotify track, album, playlist or artist's top tracks."""
    try:
        from spotify_scraper import SpotifyClient
        from spotify_scraper import urls as spotify_urls
    except ImportError as exc:  # pragma: no cover - guarded by deps.ensure
        raise SpotifyError(
            "The spotifyscraper package is not installed. "
            "Run: pip install spotifyscraper"
        ) from exc

    try:
        kind, entity_id = spotify_urls.parse(url)
    except Exception as exc:
        raise SpotifyError(_friendly_error(exc)) from exc

    if kind in {"episode", "show"}:
        raise SpotifyError("Spotify podcasts are not supported.")
    if kind not in {"track", "album", "playlist", "artist"}:
        raise SpotifyError(f"Unsupported Spotify link type: {kind}")

    try:
        client = SpotifyClient()
    except Exception as exc:
        raise SpotifyError(_friendly_error(exc)) from exc

    try:
        if kind == "track":
            track = client.get_track(entity_id)
            converted = _to_track(track)
            tracks = [converted]
            name = converted.display
        elif kind == "album":
            album = client.get_album(entity_id)
            tracks = [_to_track(item) for item in album.tracks]
            name = album.name or "Spotify album"
        elif kind == "playlist":
            playlist = client.get_playlist(entity_id, max_tracks=limit)
            tracks = [_to_track(entry.track) for entry in playlist.tracks]
            name = playlist.name or "Spotify playlist"
        else:  # artist
            artist = client.get_artist(entity_id)
            tracks = [_to_track(item) for item in artist.top_tracks]
            name = artist.name or "Spotify artist"
    except Exception as exc:
        raise SpotifyError(_friendly_error(exc)) from exc
    finally:
        try:
            client.close()
        except Exception:
            pass

    if limit is not None and limit > 0:
        tracks = tracks[:limit]

    # Playlist entries can occasionally be unavailable / None.
    tracks = [track for track in tracks if track.title and track.title != "Unknown track"]
    if not tracks:
        raise SpotifyError("No playable tracks were found at that Spotify link.")

    return Collection(name=name, kind=kind, tracks=tracks)

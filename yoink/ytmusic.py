"""YouTube Music support, powered by ytmusicapi."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from .models import Track
from .urls import UrlInfo


class YTMusicError(RuntimeError):
    """A clean, user-facing YouTube Music error."""

# Below this, a candidate is treated as a mismatch rather than downloading
# something unrelated.
_MIN_MATCH_SCORE = 0.75


@dataclass(slots=True)
class Collection:
    name: str
    kind: str
    tracks: list[Track] = field(default_factory=list)


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = value.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _artist_names(artists) -> str:
    names = []
    for artist in artists or ():
        if isinstance(artist, dict):
            name = artist.get("name")
        else:
            name = str(artist)
        if name:
            names.append(name)
    return ", ".join(names)


def _to_track(item: dict) -> Track:
    album = item.get("album")
    album_name = album.get("name") if isinstance(album, dict) else None
    duration = item.get("duration_seconds")
    return Track(
        title=item.get("title") or "Unknown track",
        artist=_artist_names(item.get("artists")),
        duration=int(duration) if duration else None,
        video_id=item.get("videoId"),
        album=album_name,
        source="youtube_music",
    )


def _score(expected: Track, candidate: dict) -> float:
    title = candidate.get("title") or ""
    artist = _artist_names(candidate.get("artists"))
    expected_title = _normalize(expected.title)
    candidate_title = _normalize(title)
    candidate_artist = _normalize(artist)

    score = SequenceMatcher(
        None,
        _normalize(f"{expected.title} {expected.artist}"),
        f"{candidate_title} {candidate_artist}",
    ).ratio()

    if expected_title and candidate_title == expected_title:
        score += 0.35
    elif expected_title and expected_title in candidate_title:
        score += 0.12

    expected_artist = _normalize(expected.artist)
    if expected_artist and expected_artist in candidate_artist:
        score += 0.25

    duration = candidate.get("duration_seconds")
    if expected.duration and duration:
        difference = abs(int(duration) - expected.duration)
        if difference <= 2:
            score += 0.2
        elif difference <= 5:
            score += 0.1
        elif difference > 30:
            score -= 0.1

    return score


class YTMusicSource:
    """Thin wrapper around a lazily created ytmusicapi client."""

    def __init__(self) -> None:
        try:
            from ytmusicapi import YTMusic
        except ImportError as exc:  # pragma: no cover - guarded by deps.ensure
            raise YTMusicError(
                "The ytmusicapi package is not installed. Run: pip install ytmusicapi"
            ) from exc

        try:
            self._api = YTMusic()
        except Exception as exc:
            raise YTMusicError(f"Could not start YouTube Music: {exc}") from exc

    @staticmethod
    def _clean_query(query: str) -> str:
        # Punctuation like ", -" (common in phonk artist names) derails the
        # YouTube Music search, so it never sees the real song.
        return " ".join(re.sub(r"[^\w\s]+", " ", query).split())

    def resolve(self, info: UrlInfo, limit: int | None = None) -> Collection:
        try:
            if info.kind == "playlist":
                data = self._api.get_playlist(
                    info.entity_id, limit=limit, related=False
                )
                entries = data.get("tracks") or []
                name = data.get("title") or "YouTube Music playlist"
            elif info.kind == "album":
                data = self._api.get_album(info.entity_id)
                entries = data.get("tracks") or []
                name = data.get("title") or "YouTube Music album"
            else:
                raise YTMusicError("That YouTube Music link is not a playlist or album.")
        except YTMusicError:
            raise
        except Exception as exc:
            raise YTMusicError(f"Could not read YouTube Music metadata: {exc}") from exc

        tracks = [
            _to_track(item)
            for item in entries
            if isinstance(item, dict) and item.get("videoId")
        ]
        if limit is not None and limit > 0:
            tracks = tracks[:limit]
        if not tracks:
            raise YTMusicError("No playable tracks were found at that link.")

        return Collection(name=name, kind=info.kind, tracks=tracks)

    def search_track(self, track: Track) -> Track | None:
        """Find the best matching song on YouTube Music."""
        query = self._clean_query(track.search_query)
        best = None
        try:
            results = self._api.search(query, filter="songs", limit=5)
            candidates = self._candidates(results)
            if candidates:
                best = max(candidates, key=lambda item: _score(track, item))
        except Exception as exc:
            raise YTMusicError(f"YouTube Music search failed: {exc}") from exc

        if best is None or _score(track, best) < _MIN_MATCH_SCORE:
            # Nothing solid from the songs filter; try unfiltered results too.
            try:
                results = self._api.search(query, filter=None, limit=5)
            except Exception as exc:
                raise YTMusicError(f"YouTube Music search failed: {exc}") from exc
            candidates = self._candidates(results)
            if candidates:
                best = max(candidates, key=lambda item: _score(track, item))

        if best is None or _score(track, best) < _MIN_MATCH_SCORE:
            # Better to refuse than download the wrong song.
            return None
        return _to_track(best)

    @staticmethod
    def _candidates(results: list[dict]) -> list[dict]:
        return [
            item
            for item in results or ()
            if isinstance(item, dict)
            and item.get("videoId")
            and item.get("resultType") in {"song", "video"}
        ]

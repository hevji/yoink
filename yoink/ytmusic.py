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
        """Find the best matching song on YouTube Music.

        Priority:
        1. ISRC exact match (if track has ISRC from Spotify)
        2. Cleaned query search on YTMusic "songs" filter
        3. Cleaned query search on YTMusic unfiltered
        4. yt-dlp generic search as last resort
        """
        # 1. ISRC exact match - highest confidence
        if track.isrc:
            match = self._search_by_isrc(track.isrc, track)
            if match:
                return match

        # 2-3. Standard YTMusic search (cleaned query)
        query = self._clean_query(track.search_query)
        best = self._search_ytmusic(query, track)
        if best is not None:
            return best

        # 4. yt-dlp fallback search
        return self._search_ytdlp(track)

    def _search_by_isrc(self, isrc: str, track: Track) -> Track | None:
        """Search YTMusic by ISRC - exact recording match."""
        try:
            results = self._api.search(isrc, filter="songs", limit=5)
            candidates = self._candidates(results)
            for c in candidates:
                # Verify the candidate actually matches our expected track
                if _score(track, c) >= _MIN_MATCH_SCORE:
                    return _to_track(c)
        except Exception:
            pass  # fall through to query search
        return None

    def _search_ytmusic(self, query: str, track: Track) -> Track | None:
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
            return None
        return _to_track(best)

    def _search_ytdlp(self, track: Track) -> Track | None:
        """Last resort: use yt-dlp's generic search to find the video."""
        try:
            import yt_dlp
        except ImportError:
            return None

        query = self._clean_query(track.search_query)
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "extract_flat": "in_playlist",
            "default_search": "ytsearch5",
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(query, download=False)
        except Exception:
            return None

        entries = info.get("entries") or []
        candidates = [
            e for e in entries
            if isinstance(e, dict) and e.get("id") and e.get("title")
        ]
        if not candidates:
            return None

        # Score using our existing _score (adapt candidate format)
        def adapt(c: dict) -> dict:
            return {
                "title": c.get("title"),
                "artists": [{"name": c.get("uploader") or c.get("channel") or ""}],
                "duration_seconds": c.get("duration"),
                "videoId": c.get("id"),
                "resultType": "video",
            }

        adapted = [adapt(c) for c in candidates]
        best = max(adapted, key=lambda item: _score(track, item))
        if _score(track, best) < _MIN_MATCH_SCORE:
            return None

        return Track(
            title=best.get("title") or "Unknown track",
            artist=best.get("artists", [{}])[0].get("name", ""),
            duration=best.get("duration_seconds"),
            video_id=best.get("videoId"),
            source="youtube_music",
        )

    @staticmethod
    def _candidates(results: list[dict]) -> list[dict]:
        return [
            item
            for item in results or ()
            if isinstance(item, dict)
            and item.get("videoId")
            and item.get("resultType") in {"song", "video"}
        ]
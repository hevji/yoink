"""Shared data models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class Track:
    """A single song, regardless of where its metadata came from."""

    title: str
    artist: str = ""
    duration: int | None = None  # seconds
    video_id: str | None = None
    album: str | None = None
    source: str = ""
    isrc: str | None = None  # International Standard Recording Code

    @property
    def display(self) -> str:
        if self.artist:
            return f"{self.artist} - {self.title}"
        return self.title

    @property
    def search_query(self) -> str:
        return f"{self.title} {self.artist}".strip()

    @property
    def url(self) -> str | None:
        if self.video_id:
            return f"https://music.youtube.com/watch?v={self.video_id}"
        return None

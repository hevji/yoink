"""yt-dlp wrapper with quiet logging, parallel playlist downloads, and resume."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .console import Console

REPO_URL = "https://github.com/hevji/yoink"

# Comment tag stamped onto every download that gets tags written.
# ID3v1 (read by Windows Explorer) limits comments to 28 chars.
_DOWNLOAD_COMMENT = "Yoink: github.com/hevji/yoink"

# Extra yt-dlp info fields that yt-dlp itself does not write into the file.
# Each entry is a tag name mapped to the yt-dlp template producing its value;
# empty results are skipped, missing fields never end up as "NA" in tags.
_EXTRA_TAG_TEMPLATES = {
    "publisher": "%(uploader,channel|)s",
    "views": "%(view_count|)s",
    "likes": "%(like_count|)s",
    "language": "%(language|)s",
    "copyright": "%(license|)s",
}

_POSTPROCESSOR_LABELS = {
    "FFmpegExtractAudio": "Converting audio",
    "FFmpegMetadata": "Writing tags",
    "MetadataParser": "Reading metadata",
    "EmbedThumbnail": "Embedding cover art",
    "SponsorBlock": "Removing segments",
    "FFmpegVideoConvertor": "Converting video",
    "FFmpegVideoRemuxer": "Remuxing video",
    "FFmpegMerger": "Merging streams",
    "MoveFiles": "Moving files",
}


class DownloadErrorKind:
    """Categorised download failures for friendly messages and exit codes."""
    PRIVATE = "private"
    UNAVAILABLE = "unavailable"
    GEO_BLOCKED = "geo_blocked"
    AGE_GATED = "age_gated"
    UNSUPPORTED = "unsupported"
    NO_FORMATS = "no_formats"
    NETWORK = "network"
    UNKNOWN = "unknown"


# Error classification patterns (longest match wins)
_ERROR_PATTERNS = (
    ("private video", DownloadErrorKind.PRIVATE, "This video is private and cannot be downloaded."),
    ("video unavailable", DownloadErrorKind.UNAVAILABLE, "This video is unavailable (deleted, region-locked or removed)."),
    ("this video is not available", DownloadErrorKind.GEO_BLOCKED, "This video is not available in your region."),
    ("sign in", DownloadErrorKind.AGE_GATED, "This video requires sign-in or age verification."),
    ("age-restricted", DownloadErrorKind.AGE_GATED, "This video requires sign-in or age verification."),
    ("age restricted", DownloadErrorKind.AGE_GATED, "This video requires sign-in or age verification."),
    ("confirm your age", DownloadErrorKind.AGE_GATED, "This video requires sign-in or age verification."),
    ("premieres in", DownloadErrorKind.UNAVAILABLE, "This video has not premiered yet."),
    ("upcoming", DownloadErrorKind.UNAVAILABLE, "This video has not premiered yet."),
    ("unsupported url", DownloadErrorKind.UNSUPPORTED, "That URL is not supported."),
    ("no video formats", DownloadErrorKind.NO_FORMATS, "No downloadable formats were found for that URL."),
    (
        "requested format is not available",
        DownloadErrorKind.NO_FORMATS,
        "No downloadable format matched. If ffmpeg is missing, install it so "
        "separate video and audio streams can be merged.",
    ),
)


@dataclass(slots=True)
class DownloadProgress:
    """Persisted playlist download progress for resume capability."""
    url: str
    folder: str
    completed: list[str]  # video IDs or URLs already downloaded
    total: int
    failed: list[str]

    @staticmethod
    def path(folder: Path) -> Path:
        return folder / ".yoink-progress.json"

    def save(self, folder: Path) -> None:
        try:
            with open(self.path(folder), "w", encoding="utf-8") as f:
                json.dump({
                    "url": self.url,
                    "folder": str(folder),
                    "completed": self.completed,
                    "total": self.total,
                    "failed": self.failed,
                }, f)
        except OSError:
            pass  # best effort

    @classmethod
    def load(cls, folder: Path, url: str) -> "DownloadProgress | None":
        p = cls.path(folder)
        if not p.exists():
            return None
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("url") != url:
                return None
            return cls(
                url=data["url"],
                folder=data["folder"],
                completed=data.get("completed", []),
                total=data.get("total", 0),
                failed=data.get("failed", []),
            )
        except (OSError, json.JSONDecodeError, KeyError):
            return None

    def clear(self, folder: Path) -> None:
        with suppress(OSError):
            self.path(folder).unlink(missing_ok=True)


class DownloadErrorKind:
    """Categorised download failures for friendly messages and exit codes."""
    PRIVATE = "private"
    UNAVAILABLE = "unavailable"
    GEO_BLOCKED = "geo_blocked"
    AGE_GATED = "age_gated"
    UNSUPPORTED = "unsupported"
    NO_FORMATS = "no_formats"
    NETWORK = "network"
    UNKNOWN = "unknown"


class DownloadFailed(RuntimeError):
    """A download error whose message is safe to show to the user."""
    def __init__(self, message: str, kind: str = DownloadErrorKind.UNKNOWN) -> None:
        super().__init__(message)
        self.kind = kind


class _QuietLogger:
    """Swallow yt-dlp's console output; keep errors for friendly reporting."""

    def __init__(self, verbose: bool = False) -> None:
        self.verbose = verbose
        self.errors: list[str] = []

    def debug(self, message: str) -> None:
        if self.verbose:
            print(message, flush=True)

    def info(self, message: str) -> None:
        self.debug(message)

    def warning(self, message: str) -> None:
        if self.verbose:
            print(message, flush=True)

    def error(self, message: str) -> None:
        self.errors.append(message)
        if self.verbose:
            print(message, flush=True)


class _DownloadUI:
    """Translate yt-dlp progress hooks into our own progress bar."""

    def __init__(self, console: Console) -> None:
        self.console = console
        self.bar = None
        self.title: str | None = None
        self.filename: str | None = None
        self.failed = False
        self.files: set[Path] = set()

    def _record(self, info: dict[str, Any], filename: str | None) -> None:
        for candidate in (info.get("filepath"), info.get("_filename"), filename):
            if isinstance(candidate, str) and candidate:
                self.files.add(Path(candidate))

    def downloaded_files(self) -> list[Path]:
        """Return the files yt-dlp produced and that still exist."""
        found: set[Path] = set()
        for path in self.files:
            try:
                if path.is_file():
                    found.add(path.resolve())
            except OSError:
                continue
        return sorted(found)

    def _close_bar(self, *, success: bool = True) -> None:
        if self.bar is None:
            return
        self.bar.finish()
        if success and self.title:
            self.console.success(f"Downloaded: {self.title}")
        self.bar = None

    def _start(self, info: dict[str, Any], filename: str | None) -> None:
        self._close_bar(success=not self.failed)
        self.failed = False
        self.title = info.get("title") or "media"
        self.filename = filename
        self._record(info, filename)

        index = info.get("playlist_index")
        total = info.get("n_entries")
        prefix = f"[{index}/{total}] " if index and total else ""
        self.bar = self.console.progress(f"{prefix}{self.title}")

    def hook(self, data: dict[str, Any]) -> None:
        status = data.get("status")
        info = data.get("info_dict") or {}
        filename = data.get("filename")

        if status == "downloading":
            if self.bar is None or filename != self.filename:
                self._start(info, filename)
            total = data.get("total_bytes") or data.get("total_bytes_estimate")
            self.bar.update(
                downloaded=data.get("downloaded_bytes") or 0,
                total=total,
                speed=data.get("speed"),
                eta=data.get("eta"),
                note="",
            )
        elif status == "finished":
            self._record(info, filename)
            if self.bar is not None:
                self.bar.update(
                    downloaded=self.bar.downloaded,
                    total=self.bar.total,
                    speed=None,
                    eta=None,
                    note="Finalizing",
                    force=True,
                )
        elif status == "error":
            self.failed = True
            if self.bar is not None:
                self.bar.fail()
                self.bar = None

    def postprocessor_hook(self, data: dict[str, Any]) -> None:
        status = data.get("status")
        if status == "finished":
            self._record(data.get("info_dict") or {}, data.get("filename"))
        if self.bar is None:
            return
        name = data.get("postprocessor") or ""
        label = _POSTPROCESSOR_LABELS.get(name, "Processing")
        if status == "started":
            self.bar.update(note=label + "...", force=True)
        elif status == "finished":
            self.bar.update(note="", force=True)

    def abort(self) -> None:
        self.failed = True
        if self.bar is not None:
            self.bar.fail()
            self.bar = None

    def close(self) -> None:
        self._close_bar(success=not self.failed)


class _YTDLPOptionsBuilder:
    """Build yt-dlp option dicts from config, separating option logic from Downloader."""

    def __init__(self, config: dict[str, Any], logger: _QuietLogger, ui: _DownloadUI, folder: Path) -> None:
        self.config = config
        self.logger = logger
        self.ui = ui
        self.folder = folder
        self.ffmpeg_ready = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))

    def build(self, audio: bool, noplaylist: bool, tags: dict[str, str] | None,
              sponsorblock: list[str] | None = None) -> dict[str, Any]:
        options = self._base_options(audio, noplaylist)
        if self.ffmpeg_ready:
            self._add_postprocessors(options, audio, tags, sponsorblock)
        self._set_format(options, audio)
        return options

    def _base_options(self, audio: bool, noplaylist: bool) -> dict[str, Any]:
        return {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "logger": self.logger,
            "outtmpl": str(self.folder / "%(title).150B.%(ext)s"),
            "windowsfilenames": os.name == "nt",
            "noplaylist": noplaylist,
            "continuedl": True,
            "overwrites": False,
            "ignoreerrors": False,
            "retries": 10,
            "fragment_retries": 10,
            # Chunked HTTP downloads avoid YouTube dropping long connections
            # with HTTP 403 halfway through a large video stream.
            "http_chunk_size": 10 * 1024 * 1024,
            "concurrent_fragment_downloads": 4,
            "progress_hooks": [self.ui.hook],
            "postprocessor_hooks": [self.ui.postprocessor_hook],
        }

    def _set_format(self, options: dict[str, Any], audio: bool) -> None:
        if audio:
            if self.ffmpeg_ready:
                options["format"] = "bestaudio/best"
            else:
                options["format"] = "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio"
        else:
            if self.ffmpeg_ready:
                # Prefer H.264/AVC1 over AV1: AV1 plays as a black screen in
                # many players, even when the MP4 itself is valid.
                options["format"] = (
                    "bestvideo[ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a]/"
                    "bestvideo[ext=mp4][vcodec!^=av01]+bestaudio[ext=m4a]/"
                    "bestvideo[ext=mp4]+bestaudio[ext=m4a]/"
                    "best[ext=mp4]/best"
                )
                options["merge_output_format"] = "mp4"
            else:
                options["format"] = (
                    "best[acodec!=none][vcodec!=none][ext=mp4]/best[acodec!=none][vcodec!=none]"
                )

    def _add_postprocessors(self, options: dict[str, Any], audio: bool,
                            tags: dict[str, str] | None,
                            sponsorblock: list[str] | None) -> None:
        from yt_dlp.postprocessor.metadataparser import MetadataParserPP

        embed_metadata = bool(self.config.get("embed_metadata", True))
        embed_thumbnail = bool(self.config.get("embed_thumbnail", True))
        extra_tags = self.config.get("extra_metadata")
        extra_tags = True if extra_tags is None else bool(extra_tags)

        postprocessors: list[dict[str, Any]] = []

        if audio:
            audio_format = str(self.config.get("audio_format") or "mp3")
            quality = str(self.config.get("audio_quality") or "192")
            postprocessors.append({
                "key": "FFmpegExtractAudio",
                "preferredcodec": audio_format,
                "preferredquality": quality,
            })

        if sponsorblock:
            postprocessors.append({
                "key": "SponsorBlock",
                "categories": sponsorblock,
            })

        if embed_metadata or tags:
            postprocessors.append({"key": "FFmpegMetadata", "add_metadata": True})
            postprocessors.append({
                "key": "MetadataParser",
                "when": "pre_process",
                "actions": _metadata_actions(extra_tags, tags),
            })

        if embed_thumbnail:
            options["writethumbnail"] = True
            postprocessors.append({"key": "EmbedThumbnail"})

        if postprocessors:
            options["postprocessors"] = postprocessors


def _outtmpl_literal(text: str) -> str:
    """Escape text so it survives as a literal yt-dlp output template."""
    return text.replace("%", "%%")


def _metadata_actions(extra: bool, tags: dict[str, str] | None) -> list[tuple[Any, str, str]]:
    """Parse-metadata actions that surface extra yt-dlp fields as file tags.

    Values written into ``meta_*`` info fields are picked up by yt-dlp's
    FFmpegMetadata postprocessor and written into the container (ID3 in MP3,
    MP4 atoms in video), after its own defaults so they are not overwritten.
    """
    from yt_dlp.postprocessor.metadataparser import MetadataParserPP

    interpret = MetadataParserPP.Actions.INTERPRET
    actions: list[tuple[Any, str, str]] = [
        (interpret, _DOWNLOAD_COMMENT, "meta_comment"),
    ]
    if extra:
        actions.extend(
            (interpret, template, f"meta_{tag}")
            for tag, template in _EXTRA_TAG_TEMPLATES.items()
        )
    for tag, value in (tags or {}).items():
        if value:
            actions.append((interpret, _outtmpl_literal(str(value)), f"meta_{tag}"))
    return actions


def _friendly_error(exc: Exception, logger: _QuietLogger) -> tuple[str, str]:
    """Return (friendly_message, error_kind)."""
    message = str(exc).strip()
    message = re.sub(r"^ERROR:\s*", "", message, flags=re.IGNORECASE)
    if not message and logger.errors:
        message = logger.errors[-1]
        message = re.sub(r"^ERROR:\s*", "", message, flags=re.IGNORECASE)
    lowered = message.lower()

    for needle, kind, friendly in _ERROR_PATTERNS:
        if needle in lowered:
            return friendly, kind

    # Network-ish heuristics
    if any(w in lowered for w in ("timeout", "connection", "network", "dns", "resolve")):
        return f"Network error: {message.splitlines()[0][:200]}", DownloadErrorKind.NETWORK

    return message.splitlines()[0][:300] if message else "The download failed.", DownloadErrorKind.UNKNOWN


# Async worker for parallel playlist downloads
async def _download_one(url: str, options: dict[str, Any], semaphore: asyncio.Semaphore) -> tuple[str, Exception | None]:
    """Download a single URL with semaphore limiting. Returns (url, exception_or_None)."""
    import yt_dlp
    async with semaphore:
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([url])
            return url, None
        except yt_dlp.utils.DownloadError as exc:
            return url, exc
        except Exception as exc:
            return url, exc


class Downloader:
    """Download media with yt-dlp, without exposing yt-dlp's own output."""

    def __init__(self, console: Console, config: dict[str, Any], *, verbose: bool = False) -> None:
        self.console = console
        self.config = config
        self.verbose = verbose
        self._logger = _QuietLogger(verbose)

    def download(
        self,
        url: str,
        folder: Path,
        *,
        audio: bool,
        noplaylist: bool = False,
        limit: int | None = None,
        tags: dict[str, str] | None = None,
        sponsorblock: list[str] | None = None,
        parallel: int = 1,
    ) -> list[Path]:
        """Download ``url`` into ``folder`` and return the files produced.

        ``tags`` optionally injects known metadata (such as the artist, album
        and track number resolved from Spotify or YouTube Music) into the file.
        ``sponsorblock`` lists segment categories to remove (e.g. ["sponsor", "intro"]).
        ``parallel`` > 1 enables concurrent playlist item downloads.
        """
        import yt_dlp

        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise DownloadFailed(f"Cannot write to {folder}: {exc}") from exc
        self._logger.errors.clear()
        ui = _DownloadUI(self.console)

        builder = _YTDLPOptionsBuilder(self.config, self._logger, ui, folder)
        options = builder.build(audio, noplaylist, tags, sponsorblock)

        if noplaylist:
            options["playlist_items"] = "1"
        elif limit:
            options["playlist_items"] = f"1:{limit}"

        # Resume support: load progress, skip completed
        progress = DownloadProgress.load(folder, url)
        if progress:
            self.console.info(f"Resuming: {len(progress.completed)}/{progress.total} already downloaded")

        try:
            if parallel > 1 and not noplaylist:
                # Need to extract playlist entries first
                with yt_dlp.YoutubeDL({**options, "extract_flat": "in_playlist"}) as ydl:
                    info = ydl.extract_info(url, download=False)
                entries = info.get("entries") or []
                if limit:
                    entries = entries[:limit]

                completed = set(progress.completed) if progress else set()
                todo = [e["url"] for e in entries if e.get("url") and e["url"] not in completed]
                if not todo:
                    self.console.success("Nothing left to download.")
                    return ui.downloaded_files()

                self.console.title(f"Downloading {len(todo)} items (parallel={parallel})")

                semaphore = asyncio.Semaphore(parallel)
                async def run_all():
                    return await asyncio.gather(*[_download_one(u, options, semaphore) for u in todo])

                results = asyncio.run(run_all())

                ok = failed = 0
                failures: list[str] = []
                for u, exc in results:
                    if exc is None:
                        ok += 1
                    else:
                        failed += 1
                        friendly, kind = _friendly_error(exc, self._logger)
                        self.console.error(f"{u}: {friendly}")
                        failures.append(u)

                if progress:
                    progress.completed.extend([u for u, e in results if e is None])
                    progress.failed.extend(failures)
                    progress.save(folder)
                    if not failures:
                        progress.clear(folder)

                self._summary(ok, failures)
                return ui.downloaded_files()
            else:
                # Single-item or sequential playlist
                try:
                    with yt_dlp.YoutubeDL(options) as ydl:
                        ydl.download([url])
                except yt_dlp.utils.DownloadError as exc:
                    ui.abort()
                    friendly, kind = _friendly_error(exc, self._logger)
                    raise DownloadFailed(friendly, kind) from exc

                if progress:
                    progress.clear(folder)
                return ui.downloaded_files()

        except KeyboardInterrupt:
            ui.abort()
            if progress:
                progress.save(folder)
            raise
        except Exception as exc:
            ui.abort()
            if not isinstance(exc, DownloadFailed):
                raise DownloadFailed(f"Unexpected download error: {exc}") from exc
            raise
        finally:
            ui.close()

    def _summary(self, ok: int, failures: list[str]) -> None:
        if failures:
            self.console.warn(f"{len(failures)} track(s) failed:")
            for name in failures[:10]:
                self.console.detail(name)
            if len(failures) > 10:
                self.console.detail(f"... and {len(failures) - 10} more")

        if ok:
            suffix = f", {len(failures)} failed" if failures else ""
            self.console.success(f"Done: {ok} track(s) downloaded{suffix}.")
        else:
            self.console.error("Nothing was downloaded.")
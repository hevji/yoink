"""yt-dlp wrapper with quiet logging and an integrated progress bar."""

from __future__ import annotations

import re
import shutil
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
    "FFmpegVideoConvertor": "Converting video",
    "FFmpegVideoRemuxer": "Remuxing video",
    "FFmpegMerger": "Merging streams",
    "MoveFiles": "Moving files",
}


class DownloadFailed(RuntimeError):
    """A download error whose message is safe to show to the user."""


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
        if self.bar is None:
            return
        name = data.get("postprocessor") or ""
        label = _POSTPROCESSOR_LABELS.get(name, "Processing")
        if data.get("status") == "started":
            self.bar.update(note=label + "...", force=True)
        elif data.get("status") == "finished":
            self.bar.update(note="", force=True)

    def abort(self) -> None:
        self.failed = True
        if self.bar is not None:
            self.bar.fail()
            self.bar = None

    def close(self) -> None:
        self._close_bar(success=not self.failed)


def _friendly_error(exc: Exception, logger: _QuietLogger) -> str:
    message = str(exc).strip()
    message = re.sub(r"^ERROR:\s*", "", message, flags=re.IGNORECASE)
    if not message and logger.errors:
        message = logger.errors[-1]
        message = re.sub(r"^ERROR:\s*", "", message, flags=re.IGNORECASE)
    lowered = message.lower()

    replacements = (
        ("private video", "This video is private and cannot be downloaded."),
        ("video unavailable", "This video is unavailable (deleted, region-locked or removed)."),
        ("this video is not available", "This video is not available in your region."),
        ("sign in", "This video requires sign-in or age verification."),
        ("age-restricted", "This video requires sign-in or age verification."),
        ("age restricted", "This video requires sign-in or age verification."),
        ("confirm your age", "This video requires sign-in or age verification."),
        ("premieres in", "This video has not premiered yet."),
        ("upcoming", "This video has not premiered yet."),
        ("unsupported url", "That URL is not supported."),
        ("no video formats", "No downloadable formats were found for that URL."),
        (
            "requested format is not available",
            "No downloadable format matched. If ffmpeg is missing, install it so "
            "separate video and audio streams can be merged.",
        ),
    )
    for needle, friendly in replacements:
        if needle in lowered:
            return friendly

    return message.splitlines()[0][:300] if message else "The download failed."


class Downloader:
    """Download media with yt-dlp, without exposing yt-dlp's own output."""

    def __init__(self, console: Console, config: dict[str, Any], *, verbose: bool = False) -> None:
        self.console = console
        self.config = config
        self.verbose = verbose
        self._logger = _QuietLogger(verbose)

    def _options(
        self,
        folder: Path,
        audio: bool,
        noplaylist: bool,
        ui: _DownloadUI,
        tags: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        logger = self._logger
        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "logger": logger,
            "outtmpl": str(folder / "%(title).150B.%(ext)s"),
            "windowsfilenames": True,
            "noplaylist": noplaylist,
            "continuedl": True,
            "overwrites": False,
            "ignoreerrors": False,
            "retries": 5,
            "fragment_retries": 5,
            "concurrent_fragment_downloads": 4,
            "progress_hooks": [ui.hook],
            "postprocessor_hooks": [ui.postprocessor_hook],
        }

        embed_metadata = bool(self.config.get("embed_metadata", True))
        embed_thumbnail = bool(self.config.get("embed_thumbnail", False))
        ffmpeg_ready = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
        postprocessors: list[dict[str, Any]] = []

        if audio:
            audio_format = str(self.config.get("audio_format") or "mp3")
            quality = str(self.config.get("audio_quality") or "192")
            if ffmpeg_ready:
                options["format"] = "bestaudio/best"
                postprocessors.append(
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": audio_format,
                        "preferredquality": quality,
                    }
                )
            else:
                # No ffmpeg: keep the original audio stream instead of
                # downloading and then failing during conversion.
                options["format"] = "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio"
        else:
            if ffmpeg_ready:
                options["format"] = (
                    "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
                )
                options["merge_output_format"] = "mp4"
            else:
                # Only pre-merged streams can be saved without ffmpeg.
                options["format"] = (
                    "best[acodec!=none][vcodec!=none][ext=mp4]"
                    "/best[acodec!=none][vcodec!=none]"
                )

        if ffmpeg_ready:
            extra_tags = self.config.get("extra_metadata")
            extra_tags = True if extra_tags is None else bool(extra_tags)
            if embed_metadata or tags:
                postprocessors.append({"key": "FFmpegMetadata", "add_metadata": True})
                postprocessors.append(
                    {
                        "key": "MetadataParser",
                        "when": "pre_process",
                        "actions": _metadata_actions(extra_tags, tags),
                    }
                )
            if embed_thumbnail:
                options["writethumbnail"] = True
                postprocessors.append({"key": "EmbedThumbnail"})

        if postprocessors:
            options["postprocessors"] = postprocessors
        return options

    def download(
        self,
        url: str,
        folder: Path,
        *,
        audio: bool,
        noplaylist: bool = False,
        limit: int | None = None,
        tags: dict[str, str] | None = None,
    ) -> None:
        """Download ``url`` into ``folder``.

        ``tags`` optionally injects known metadata (such as the artist, album
        and track number resolved from Spotify or YouTube Music) into the file.
        """
        import yt_dlp

        folder.mkdir(parents=True, exist_ok=True)
        self._logger.errors.clear()
        ui = _DownloadUI(self.console)
        options = self._options(folder, audio, noplaylist, ui, tags=tags)
        if noplaylist:
            # ``noplaylist`` alone does not stop yt-dlp from downloading a
            # playlist URL; restrict it to the first entry as well.
            options["playlist_items"] = "1"
        elif limit:
            options["playlist_items"] = f"1:{limit}"

        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([url])
        except yt_dlp.utils.DownloadError as exc:
            ui.abort()
            raise DownloadFailed(_friendly_error(exc, self._logger)) from exc
        except KeyboardInterrupt:
            ui.abort()
            raise
        except Exception as exc:
            ui.abort()
            raise DownloadFailed(f"Unexpected download error: {exc}") from exc
        finally:
            ui.close()

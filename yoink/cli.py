"""Command-line interface and application flow."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import (
    APP_DIR,
    default_folder,
    load_config,
    reset_default_folder,
    set_default_folder,
)
from .console import console
from .deps import check_ffmpeg, ensure_spotify, ensure_yt_dlp, ensure_ytmusic
from .downloader import Downloader, DownloadFailed
from .models import Track
from .updater import maybe_check_for_update
from .urls import Source, UrlInfo, classify, looks_like_url
from .vpn import detect_vpn

_VIDEO_FOLDER = "Movies" if sys.platform == "darwin" else "Videos"

COMMON_FOLDERS = {
    "1": Path.home() / "Downloads",
    "2": Path.home() / _VIDEO_FOLDER,
    "3": Path.home() / "Music",
    "4": APP_DIR / "Downloads",
}


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a whole number") from exc
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yoink",
        description=(
            "Download video and audio from YouTube and YouTube Music, "
            "or turn Spotify tracks and playlists into audio files."
        ),
        epilog=(
            "examples:\n"
            "  yoink https://youtu.be/dQw4w9WgXcQ\n"
            "  yoink https://youtu.be/dQw4w9WgXcQ --audio\n"
            "  yoink https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT\n"
            "  yoink https://open.spotify.com/playlist/... --limit 10\n"
            "  yoink https://music.youtube.com/playlist?list=...\n"
            "  yoink https://youtube.com/playlist?list=... --audio --yes\n"
            "  yoink --reset"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("url", nargs="?", help="link to a video, track, album or playlist")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("-a", "--audio", action="store_true", help="download audio only")
    mode.add_argument(
        "--video",
        action="store_true",
        help="download video even when the link is from a music service",
    )
    parser.add_argument(
        "-f",
        "--folder",
        metavar="PATH",
        help="save here instead of the configured default folder",
    )
    parser.add_argument(
        "--limit",
        type=_positive_int,
        metavar="N",
        help="maximum number of tracks to take from a playlist or album",
    )
    parser.add_argument(
        "--no-playlist",
        action="store_true",
        help="only download the first item when a link points at a playlist",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="do not ask before downloading a whole playlist",
    )
    parser.add_argument(
        "--quality",
        choices=("128", "192", "256", "320"),
        metavar="KBPS",
        help="audio bitrate (default: from config, normally 192)",
    )
    parser.add_argument(
        "--sponsorblock",
        metavar="CATS",
        help="comma-separated SponsorBlock categories to remove (e.g. sponsor,intro,outro)",
    )
    parser.add_argument(
        "--parallel",
        type=_positive_int,
        default=1,
        metavar="N",
        help="concurrent playlist downloads (default: 1, max: 4)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="show yt-dlp output (useful for debugging)",
    )
    parser.add_argument(
        "--no-update-check",
        action="store_true",
        help="skip the automatic check for a newer version",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="forget the saved default folder",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"yoink {__version__}",
    )
    return parser


def _print_usage() -> None:
    console.write()
    console.write("  Usage: yoink <url> [options]")
    console.blank()
    console.write("  Examples:")
    console.detail("yoink https://youtu.be/dQw4w9WgXcQ")
    console.detail("yoink https://youtu.be/dQw4w9WgXcQ --audio")
    console.detail("yoink https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT")
    console.detail("yoink https://open.spotify.com/playlist/... --limit 10")
    console.detail("yoink https://music.youtube.com/playlist?list=...")
    console.detail("yoink --reset")
    console.blank()
    console.write("  Run 'yoink --help' for all options.")
    console.write()


def _resolve_folder(override: str | None, config: dict) -> Path:
    if override:
        return Path(override).expanduser()

    saved = default_folder(config)
    if saved:
        console.info(f"Using saved folder: {saved}")
        return saved

    if not sys.stdin.isatty():
        folder = COMMON_FOLDERS["1"]
        console.warn(f"No saved folder; using {folder}")
        return folder

    console.title("Where should downloads go?")
    for key, path in COMMON_FOLDERS.items():
        console.info(f"[{key}] {path}")
    console.info("[5] Enter a custom path")
    console.blank()

    while True:
        choice = console.ask("Choose (1-5): ")
        if choice is None:
            folder = COMMON_FOLDERS["1"]
            console.warn(f"No input received; using {folder}")
            break
        if choice in COMMON_FOLDERS:
            folder = COMMON_FOLDERS[choice]
            break
        if choice == "5":
            raw = console.ask("Enter full path: ")
            if raw is None or not raw.strip().strip('"'):
                console.warn("No path entered. Try again.")
                continue
            folder = Path(raw.strip().strip('"')).expanduser()
            break
        console.warn("Invalid choice. Try again.")

    if not folder.is_absolute():
        folder = folder.resolve()

    if console.confirm("Save this as your default folder?", default=False):
        if set_default_folder(folder):
            console.success("Default folder saved.")
        else:
            console.warn("Could not save the default folder.")
    return folder


def _confirm_collection(tracks: list[Track], args: argparse.Namespace) -> bool:
    if len(tracks) <= 1 or args.yes:
        return True
    return console.confirm(f"Download all {len(tracks)} tracks?", default=True)


def _warn_about_vpn() -> None:
    label = detect_vpn()
    if not label:
        return
    console.warn(f"{label} appears to be active.")
    console.detail("YouTube Music can block or throttle VPN traffic.")
    console.detail("If matching or downloads fail, try again with it switched off.")


def _summary(ok: int, failures: list[str]) -> int:
    if failures:
        console.warn(f"{len(failures)} track(s) failed:")
        for name in failures[:10]:
            console.detail(name)
        if len(failures) > 10:
            console.detail(f"... and {len(failures) - 10} more")

    if ok:
        suffix = f", {len(failures)} failed" if failures else ""
        console.success(f"Done: {ok} track(s) downloaded{suffix}.")
        return 0 if not failures else 1

    console.error("Nothing was downloaded.")
    return 1


def _download_spotify(
    info: UrlInfo,
    args: argparse.Namespace,
    folder: Path,
    downloader: Downloader,
) -> int:
    from . import spotify
    from .spotify import SpotifyError
    from .ytmusic import YTMusicError, YTMusicSource

    if not ensure_spotify() or not ensure_ytmusic():
        return 1
    if args.video:
        console.warn("Spotify only provides audio; downloading audio instead.")

    limit = 1 if args.no_playlist else args.limit
    try:
        with console.spinner("Reading Spotify metadata..."):
            collection = spotify.resolve(info.raw, limit=limit)
    except SpotifyError as exc:
        console.error(str(exc))
        return 1

    console.title(collection.name)
    console.info(f"{len(collection.tracks)} track(s) from Spotify")
    if not _confirm_collection(collection.tracks, args):
        console.warn("Cancelled.")
        return 0

    try:
        source = YTMusicSource()
    except YTMusicError as exc:
        console.error(str(exc))
        return 1

    sponsorblock = _parse_sponsorblock(args.sponsorblock)
    parallel = min(args.parallel, 4) if hasattr(args, "parallel") else 1

    ok = 0
    failures: list[str] = []
    total = len(collection.tracks)

    for index, track in enumerate(collection.tracks, start=1):
        console.step(f"[{index}/{total}] {track.display}")
        try:
            with console.spinner("Matching on YouTube Music..."):
                match = source.search_track(track)
        except YTMusicError as exc:
            console.warn(str(exc))
            failures.append(track.display)
            continue

        if match is None or not match.video_id:
            console.warn("No match found on YouTube Music.")
            failures.append(track.display)
            continue

        console.detail(f"YouTube Music: {match.display}")
        tags = {
            "artist": match.artist or track.artist,
            "album": match.album or track.album,
            "track": str(index),
        }
        tags = {name: value for name, value in tags.items() if value}
        try:
            downloader.download(
                match.url, folder, audio=True, noplaylist=True,
                tags=tags, sponsorblock=sponsorblock, parallel=parallel
            )
        except DownloadFailed as exc:
            console.error(str(exc))
            failures.append(track.display)
            continue

        ok += 1

    return _summary(ok, failures)


def _parse_sponsorblock(value: str | None) -> list[str] | None:
    if not value:
        return None
    cats = [c.strip() for c in value.split(",") if c.strip()]
    return cats or None


def _download_ytmusic(
    info: UrlInfo,
    args: argparse.Namespace,
    folder: Path,
    downloader: Downloader,
) -> int:
    from .ytmusic import YTMusicError, YTMusicSource

    audio = not args.video
    sponsorblock = _parse_sponsorblock(args.sponsorblock)
    parallel = min(args.parallel, 4) if hasattr(args, "parallel") else 1

    if info.kind not in {"playlist", "album"}:
        # A single song, channel or anything else yt-dlp understands.
        if info.is_playlist and not args.no_playlist and not args.yes:
            if not console.confirm("Download all items in this playlist?", default=True):
                console.warn("Cancelled.")
                return 0
        try:
            downloader.download(
                info.raw,
                folder,
                audio=audio,
                noplaylist=True if info.kind == "video" else args.no_playlist,
                limit=args.limit,
                sponsorblock=sponsorblock,
                parallel=parallel,
            )
        except DownloadFailed as exc:
            console.error(str(exc))
            return 1
        return 0

    if not ensure_ytmusic():
        return 1

    limit = 1 if args.no_playlist else args.limit
    try:
        source = YTMusicSource()
        with console.spinner("Reading YouTube Music metadata..."):
            collection = source.resolve(info, limit=limit)
    except YTMusicError as exc:
        console.error(str(exc))
        return 1

    console.title(collection.name)
    console.info(f"{len(collection.tracks)} track(s) from YouTube Music")
    if not _confirm_collection(collection.tracks, args):
        console.warn("Cancelled.")
        return 0

    ok = 0
    failures: list[str] = []
    total = len(collection.tracks)

    for index, track in enumerate(collection.tracks, start=1):
        console.step(f"[{index}/{total}] {track.display}")
        if not track.url:
            console.warn("Track has no playable video ID.")
            failures.append(track.display)
            continue
        tags = {
            "artist": track.artist,
            "album": track.album,
            "track": str(index),
        }
        tags = {name: value for name, value in tags.items() if value}
        try:
            downloader.download(
                track.url, folder, audio=audio, noplaylist=True,
                tags=tags, sponsorblock=sponsorblock, parallel=parallel
            )
        except DownloadFailed as exc:
            console.error(str(exc))
            failures.append(track.display)
            continue
        ok += 1

    return _summary(ok, failures)


def _download_direct(
    info: UrlInfo,
    args: argparse.Namespace,
    folder: Path,
    downloader: Downloader,
) -> int:
    if info.is_playlist and not args.no_playlist and not args.yes:
        if not console.confirm("This looks like a playlist. Download all items?", default=True):
            console.warn("Cancelled.")
            return 0

    sponsorblock = _parse_sponsorblock(args.sponsorblock)
    parallel = min(args.parallel, 4) if hasattr(args, "parallel") else 1

    try:
        downloader.download(
            info.raw,
            folder,
            audio=args.audio,
            noplaylist=args.no_playlist,
            limit=args.limit,
            sponsorblock=sponsorblock,
            parallel=parallel,
        )
    except DownloadFailed as exc:
        console.error(str(exc))
        return 1
    return 0


def _run(argv: list[str] | None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.reset:
        if reset_default_folder():
            console.success("Saved default folder cleared.")
            return 0
        console.error("Could not update the config file.")
        return 1

    if not args.url:
        _print_usage()
        return 0

    if not looks_like_url(args.url):
        console.error(f"'{args.url}' does not look like a valid URL.")
        console.detail("Include the full link, for example https://...")
        return 2

    info = classify(args.url)

    config = load_config()
    if args.quality:
        config["audio_quality"] = args.quality

    if not args.no_update_check:
        maybe_check_for_update(console, config)

    if not ensure_yt_dlp():
        return 1

    check_ffmpeg()

    if info.source in {Source.SPOTIFY, Source.YOUTUBE_MUSIC}:
        _warn_about_vpn()

    folder = _resolve_folder(args.folder, config)
    downloader = Downloader(console, config, verbose=args.verbose)

    if info.source == Source.SPOTIFY:
        return _download_spotify(info, args, folder, downloader)
    if info.source == Source.YOUTUBE_MUSIC:
        return _download_ytmusic(info, args, folder, downloader)
    return _download_direct(info, args, folder, downloader)


def main(argv: list[str] | None = None) -> int:
    console.write()
    try:
        return _run(argv)
    except KeyboardInterrupt:
        console.write()
        console.warn("Cancelled.")
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

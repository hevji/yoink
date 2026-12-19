"""Dependency checks and (when possible) automatic installation."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys

from .console import console

_FFMPEG_WARNED = False


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def ensure(module: str, package: str | None = None) -> bool:
    """Make sure ``module`` can be imported, installing ``package`` if needed."""
    if has_module(module):
        return True

    package = package or module
    if _is_frozen() or os.environ.get("YOINK_NO_INSTALL"):
        console.error(f"Missing dependency: {package}")
        console.detail(f"Install it with: pip install {package}")
        return False

    console.step(f"Installing missing dependency: {package}")
    try:
        with console.spinner(f"Installing {package}..."):
            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--quiet", package],
                capture_output=True,
                text=True,
            )
    except OSError as exc:
        console.error(f"Could not run pip: {exc}")
        return False

    if result.returncode == 0 and has_module(module):
        console.success(f"Installed {package}.")
        return True

    console.error(f"Could not install {package}.")
    detail = (result.stderr or result.stdout or "").strip().splitlines()
    if detail:
        console.detail(detail[-1])
    console.detail(f"Try manually: {sys.executable} -m pip install {package}")
    if os.name != "nt":
        console.detail("If pip refuses, use a virtual environment or pipx.")
    return False


def ensure_yt_dlp() -> bool:
    return ensure("yt_dlp", "yt-dlp")


def ensure_spotify() -> bool:
    return ensure("spotify_scraper", "spotifyscraper")


def ensure_ytmusic() -> bool:
    return ensure("ytmusicapi", "ytmusicapi")


def _ffmpeg_install_hint() -> str:
    if os.environ.get("TERMUX_VERSION") or "com.termux" in os.environ.get("PREFIX", ""):
        return "Install it in Termux with: pkg install ffmpeg"
    if sys.platform == "darwin":
        return "Install it with: brew install ffmpeg"
    if os.name == "nt":
        return "Install it from https://ffmpeg.org/download.html"
    return "Install it with your package manager (for example: sudo apt install ffmpeg)"


def check_ffmpeg() -> bool:
    """Warn once if ffmpeg/ffprobe are missing; needed for audio conversion and merging."""
    global _FFMPEG_WARNED
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return True
    if not _FFMPEG_WARNED:
        _FFMPEG_WARNED = True
        console.warn("ffmpeg/ffprobe were not found on PATH.")
        console.detail("Audio will be saved in its original format (no MP3 conversion).")
        console.detail("Video will use a pre-merged MP4 when one is available.")
        console.detail(_ffmpeg_install_hint())
    return False

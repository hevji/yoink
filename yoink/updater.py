"""Self-update support: check ``version.txt`` and replace the installed scripts."""

from __future__ import annotations

import base64
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import __version__
from .config import APP_DIR, save_config
from .console import Console

REPO = "hevji/yoink"
BRANCH = "main"
VERSION_URL = (
    f"https://api.github.com/repos/{REPO}/contents/version.txt?ref={BRANCH}"
)
RAW_BASE = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}"
MANIFEST_URL = f"{RAW_BASE}/manifest.txt"
TIMEOUT = 10
CHECK_INTERVAL = 24 * 60 * 60
_USER_AGENT = f"yoink/{__version__}"
_VERSION_RE = re.compile(r"^\d+(?:\.\d+)*$")
_REQUIRED_ENTRIES = {"yoink.py", "version.txt", "requirements.txt"}


def parse_version(value: str) -> tuple[int, ...] | None:
    """Return a numeric version tuple, or None for anything malformed."""
    text = (value or "").strip()
    if text.startswith("v"):
        text = text[1:]
    if not _VERSION_RE.match(text):
        return None
    return tuple(int(part) for part in text.split("."))


def is_newer(remote: str, local: str) -> bool:
    """Return True when ``remote`` is strictly newer than ``local``."""
    remote_parts = parse_version(remote)
    local_parts = parse_version(local)
    if remote_parts is None or local_parts is None:
        return False
    length = max(len(remote_parts), len(local_parts))
    remote_parts += (0,) * (length - len(remote_parts))
    local_parts += (0,) * (length - len(local_parts))
    return remote_parts > local_parts


def parse_manifest(text: str) -> list[str] | None:
    """Parse the plain-text file list, refusing absolute or escaping paths."""
    entries: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        entry = line.replace("\\", "/")
        if entry.startswith("/") or re.match(r"^[A-Za-z]:", entry):
            return None
        if ".." in entry.split("/"):
            return None
        entries.append(entry)
    if not _REQUIRED_ENTRIES.issubset(entries):
        return None
    return entries


def _headers() -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "User-Agent": _USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    }


def fetch_remote_version(timeout: float = TIMEOUT) -> str | None:
    """Read the latest version from ``version.txt`` through the GitHub API."""
    request = urllib.request.Request(VERSION_URL, headers=_headers())
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.load(response)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None

    if not isinstance(payload, dict) or payload.get("encoding") != "base64":
        return None
    content = payload.get("content")
    if not isinstance(content, str):
        return None
    try:
        decoded = base64.b64decode("".join(content.split()), validate=True)
        version = decoded.decode("utf-8").strip()
    except (ValueError, UnicodeDecodeError):
        return None
    return version if parse_version(version) is not None else None


def _download_text(url: str, timeout: float = TIMEOUT) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read()
    return data.decode("utf-8")


def fetch_manifest(timeout: float = TIMEOUT) -> list[str] | None:
    try:
        return parse_manifest(_download_text(MANIFEST_URL, timeout))
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError):
        return None


def _validate_staging(
    staging: Path, entries: list[str], expected_version: str
) -> bool:
    for relative in entries:
        path = staging / relative
        if not path.is_file() or path.stat().st_size == 0:
            return False
        if path.suffix == ".py":
            try:
                py_compile.compile(str(path), doraise=True)
            except (py_compile.PyCompileError, OSError):
                return False

    version_path = staging / "version.txt"
    try:
        version = version_path.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return version == expected_version


def _install_requirements(staging: Path, console: Console) -> bool:
    if os.environ.get("YOINK_SKIP_DEPS"):
        return True
    requirements = staging / "requirements.txt"
    if not requirements.is_file():
        return True
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "-r", str(requirements)],
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        console.error(f"Could not run pip: {exc}")
        return False
    if result.returncode != 0:
        console.error("Could not install the updated dependencies.")
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        if detail:
            console.detail(detail[-1])
        return False
    return True


def _restore(backup: Path, destination: Path, replaced: list[str]) -> None:
    for relative in replaced:
        target = destination / relative
        saved = backup / relative
        try:
            if saved.is_file():
                temporary = target.with_name(target.name + ".yoink-restore")
                shutil.copy2(saved, temporary)
                os.replace(temporary, target)
            else:
                target.unlink(missing_ok=True)
        except OSError:
            pass


def _replace_files(
    staging: Path, entries: list[str], destination: Path, console: Console
) -> bool:
    backup = Path(tempfile.mkdtemp(prefix="yoink-backup-"))
    replaced: list[str] = []
    try:
        for relative in entries:
            source = staging / relative
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file():
                saved = backup / relative
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, saved)
            temporary = target.with_name(target.name + ".yoink-new")
            shutil.copy2(source, temporary)
            os.replace(temporary, target)
            replaced.append(relative)
    except OSError as exc:
        console.error(f"Update failed while writing files: {exc}")
        _restore(backup, destination, replaced)
        return False
    finally:
        shutil.rmtree(backup, ignore_errors=True)
    return True


def install_update(
    remote_version: str, console: Console, timeout: float = TIMEOUT
) -> bool:
    """Download, validate and install the files for ``remote_version``."""
    entries = fetch_manifest(timeout)
    if entries is None:
        console.warn("Could not read the update manifest.")
        return False

    with tempfile.TemporaryDirectory(prefix="yoink-update-") as temporary:
        staging = Path(temporary)
        try:
            for relative in entries:
                target = staging / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    _download_text(f"{RAW_BASE}/{relative}", timeout),
                    encoding="utf-8",
                )
        except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError) as exc:
            console.error(f"Could not download the update: {exc}")
            return False

        if not _validate_staging(staging, entries, remote_version):
            console.error("The downloaded update was incomplete or invalid.")
            return False

        if not _install_requirements(staging, console):
            return False

        if not _replace_files(staging, entries, APP_DIR, console):
            return False

    return True


def maybe_check_for_update(console: Console, config: dict[str, Any]) -> None:
    """Check at most once per day and offer to install a newer version."""
    if os.environ.get("YOINK_NO_UPDATE_CHECK"):
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return

    now = time.time()
    last_check = config.get("last_update_check")
    if isinstance(last_check, (int, float)) and now - last_check < CHECK_INTERVAL:
        return

    remote = fetch_remote_version()
    config["last_update_check"] = int(now)
    save_config(config)
    if remote is None or not is_newer(remote, __version__):
        return
    if config.get("skipped_update_version") == remote:
        return

    console.title("Update available")
    console.info(f"Installed: {__version__}    Latest: {remote}")
    if not console.confirm(f"Update to {remote}?", default=True):
        console.info("Continuing with the current version.")
        config["skipped_update_version"] = remote
        save_config(config)
        return

    console.step("Downloading update...")
    if install_update(remote, console):
        console.success(f"Updated to {remote}. Restart Yoink to use it.")
        config["skipped_update_version"] = None
        save_config(config)
    else:
        console.warn("Update failed; continuing with the current version.")

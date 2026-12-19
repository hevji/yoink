"""Android/Termux integration.

Termux keeps its home directory private, so files written there are invisible
to Android's music apps and galleries. This module finds the shared storage
(``/storage/emulated/0``), maps the standard media folders, asks Android's
media scanner to index new files, and offers a short-lived local HTTP server
so a browser can save files into its own Downloads folder when Termux does not
have storage permission.
"""

from __future__ import annotations

import html
import mimetypes
import os
import secrets
import shutil
import subprocess
import sys
import threading
import urllib.parse
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .console import Console

_PUBLIC_FOLDERS = {
    "music": "Music",
    "movies": "Movies",
    "download": "Download",
    "downloads": "Download",
    "pictures": "Pictures",
    "dcim": "DCIM",
    "documents": "Documents",
}


def is_termux() -> bool:
    """Return True when running inside Termux on Android."""
    if os.environ.get("TERMUX_VERSION"):
        return True
    return "com.termux" in os.environ.get("PREFIX", "")


def _storage_root() -> Path | None:
    """Return Android shared storage when it is readable and writable."""
    for candidate in (
        Path.home() / "storage" / "shared",
        Path("/storage/emulated/0"),
    ):
        try:
            with os.scandir(candidate) as entries:
                next(entries, None)
        except OSError:
            continue
        if not os.access(candidate, os.W_OK):
            continue
        try:
            return candidate.resolve()
        except OSError:
            return candidate
    return None


def shared_root() -> Path | None:
    """Return the shared storage root on Termux, or None elsewhere."""
    if not is_termux():
        return None
    return _storage_root()


def public_folder(name: str) -> Path | None:
    """Map a friendly media name to its Android shared folder.

    ``public_folder("Music")`` returns ``/storage/emulated/0/Music`` (usually
    reached through ``~/storage/shared/Music``). The folder is not created
    here; the downloader creates it when it is actually needed.
    """
    root = shared_root()
    if root is None:
        return None
    return root / _PUBLIC_FOLDERS.get(name.lower(), name)


def is_public_path(path: Path) -> bool:
    """Return True when ``path`` lives on Android shared storage."""
    root = shared_root()
    if root is None:
        return False
    try:
        Path(path).expanduser().resolve().relative_to(root)
    except (OSError, ValueError):
        return False
    return True


def can_write(path: Path) -> bool:
    """Best-effort check that ``path`` (or its nearest parent) is writable."""
    candidate = Path(path).expanduser()
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    try:
        return candidate.is_dir() and os.access(candidate, os.W_OK)
    except OSError:
        return False


def _android_user_id() -> str:
    value = os.environ.get("TERMUX__USER_ID", "0")
    if not value.isdigit() or (len(value) > 1 and value.startswith("0")):
        return "0"
    return value


def scan_media(paths: Iterable[Path]) -> list[Path]:
    """Ask Android's media scanner to index files on shared storage.

    Uses ``termux-media-scan`` when available and falls back to the
    ``MEDIA_SCANNER_SCAN_FILE`` broadcast. Files outside shared storage are
    ignored, since Android cannot see them anyway.
    """
    if not is_termux() or shared_root() is None:
        return []

    scanner = shutil.which("termux-media-scan")
    am = shutil.which("am")
    if scanner is None and am is None:
        return []

    scanned: list[Path] = []
    for raw in paths:
        try:
            path = Path(raw).expanduser()
            if not path.is_file() or not is_public_path(path):
                continue
            path = path.resolve()
        except OSError:
            continue

        if scanner is not None:
            command = [scanner, str(path)]
        else:
            command = [
                am,
                "broadcast",
                "--user",
                _android_user_id(),
                "-a",
                "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
                "-d",
                path.as_uri(),
            ]
        try:
            subprocess.run(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        scanned.append(path)
    return scanned


def open_url(url: str) -> bool:
    """Open ``url`` in the platform browser (Termux uses termux-open-url)."""
    if is_termux():
        opener = shutil.which("termux-open-url")
        if opener is not None:
            try:
                result = subprocess.run(
                    [opener, url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=15,
                )
            except (OSError, subprocess.SubprocessError):
                pass
            else:
                if result.returncode == 0:
                    return True
    try:
        import webbrowser

        return bool(webbrowser.open(url))
    except Exception:
        return False


def serve_files(
    files: Iterable[Path], console: "Console", *, timeout: float = 120.0
) -> bool:
    """Serve ``files`` over a local link and open the browser.

    This is the fallback for Termux installations without shared-storage
    permission: the browser downloads the files itself, so they end up in
    Android's Downloads folder where other apps can see them.
    """
    paths: list[Path] = []
    for raw in files:
        try:
            path = Path(raw).expanduser()
            if path.is_file():
                paths.append(path.resolve())
        except OSError:
            continue
    if not paths:
        console.warn("There are no files to serve.")
        return False
    return _LocalFileServer(paths, console, timeout).run()


def _human_size(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if amount < 1024 or unit == "GiB":
            if unit == "B":
                return f"{amount:.0f} B"
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} GiB"


class _LocalFileServer:
    """A tiny, short-lived HTTP server that hands files to the browser."""

    def __init__(self, files: list[Path], console: "Console", timeout: float) -> None:
        self.files = files
        self.console = console
        self.timeout = timeout
        self.token = secrets.token_urlsafe(12)
        self.served: set[int] = set()
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._index_served = threading.Event()
        self._server = None
        self._thread: threading.Thread | None = None

    def run(self) -> bool:
        import http.server

        try:
            self._server = http.server.ThreadingHTTPServer(
                ("127.0.0.1", 0), self._make_handler()
            )
        except OSError as exc:
            self.console.error(f"Could not start the local download link: {exc}")
            return False

        self._server.daemon_threads = True
        port = self._server.server_address[1]
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="yoink-browser-link",
            daemon=True,
        )
        self._thread.start()
        url = f"http://127.0.0.1:{port}/{self.token}/"

        self.console.title("Browser download")
        self.console.info(f"Local link: {url}")
        self.console.detail("The browser saves the file(s) into its Downloads folder.")
        if not open_url(url):
            self.console.warn("Could not open a browser automatically.")
            self.console.detail(f"Open this link manually: {url}")

        try:
            if sys.stdin.isatty():
                # Give the browser a moment to request the index first.
                self._index_served.wait(2.0)
                self.console.ask(
                    "Download the file(s) in the browser, "
                    "then press Enter to close the link."
                )
            else:
                self.console.detail(
                    f"Waiting for the browser (up to {int(self.timeout)} seconds)..."
                )
                self._done.wait(self.timeout)
        finally:
            self._stop()

        if len(self.served) >= len(self.files):
            self.console.success("Browser download finished.")
        elif self.served:
            self.console.info(
                f"{len(self.served)} of {len(self.files)} file(s) were fetched."
            )
        else:
            self.console.warn(
                "The local link was closed before anything was downloaded."
            )
        return bool(self.served)

    def _stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _make_handler(self):
        import http.server

        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            server_version = "YoinkShare/1.0"

            def log_message(self, fmt, *args):  # noqa: A002 - stdlib signature
                return

            def do_HEAD(self) -> None:  # noqa: N802 - stdlib signature
                outer._dispatch(self, head=True)

            def do_GET(self) -> None:  # noqa: N802 - stdlib signature
                outer._dispatch(self, head=False)

        return Handler

    def _dispatch(self, handler, *, head: bool) -> None:
        parsed = urllib.parse.urlparse(handler.path)
        prefix = f"/{self.token}"
        if parsed.path in (prefix, prefix + "/"):
            self._send_index(handler, head=head)
            return
        if parsed.path.startswith(prefix + "/file/"):
            try:
                index = int(parsed.path.rsplit("/", 1)[1])
            except ValueError:
                handler.send_error(400)
                return
            self._send_file(handler, index, head=head)
            return
        handler.send_error(404)

    def _send_index(self, handler, *, head: bool) -> None:
        items = []
        for index, path in enumerate(self.files):
            try:
                size = _human_size(path.stat().st_size)
            except OSError:
                size = "?"
            href = f"/{self.token}/file/{index}"
            items.append(
                f'<li><a href="{href}" download>{html.escape(path.name)}</a>'
                f"<small>{size}</small></li>"
            )

        body = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Yoink downloads</title>
<style>
:root {{ color-scheme: light dark; }}
body {{ font-family: system-ui, sans-serif; margin: 0; padding: 1.25rem; line-height: 1.4; }}
h1 {{ font-size: 1.25rem; margin: 0 0 .25rem; }}
p {{ margin: 0 0 1rem; opacity: .75; }}
ul {{ list-style: none; margin: 0; padding: 0; }}
li {{ display: flex; justify-content: space-between; gap: 1rem; padding: .8rem 0;
      border-bottom: 1px solid #8884; }}
a {{ color: #2563eb; text-decoration: none; word-break: break-word; }}
small {{ opacity: .6; white-space: nowrap; }}
</style>
</head>
<body>
<h1>Yoink downloads</h1>
<p>Tap a file to save it to your Downloads folder.</p>
<ul>
{''.join(items)}
</ul>
</body>
</html>
"""
        data = body.encode("utf-8")
        self._index_served.set()
        handler.send_response(200)
        handler.send_header("Content-Type", "text/html; charset=utf-8")
        handler.send_header("Content-Length", str(len(data)))
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        if not head:
            try:
                handler.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _send_file(self, handler, index: int, *, head: bool) -> None:
        if index < 0 or index >= len(self.files):
            handler.send_error(404)
            return

        path = self.files[index]
        try:
            stat = path.stat()
        except OSError:
            handler.send_error(404)
            return

        content_type = (
            mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        )
        start = 0
        end = stat.st_size - 1
        status = 200

        range_header = handler.headers.get("Range", "")
        if range_header.startswith("bytes=") and stat.st_size > 0:
            try:
                value = range_header.split("=", 1)[1].split(",", 1)[0].strip()
                first, _, last = value.partition("-")
                if first:
                    start = int(first)
                    if last:
                        end = min(int(last), stat.st_size - 1)
                elif last:
                    length = int(last)
                    start = max(0, stat.st_size - length)
                if start > end or start >= stat.st_size:
                    handler.send_response(416)
                    handler.send_header(
                        "Content-Range", f"bytes */{stat.st_size}"
                    )
                    handler.end_headers()
                    return
                status = 206
            except (ValueError, TypeError):
                start, end, status = 0, stat.st_size - 1, 200

        handler.send_response(status)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(end - start + 1))
        handler.send_header("Accept-Ranges", "bytes")
        handler.send_header(
            "Content-Disposition",
            "attachment; filename*=UTF-8''"
            + urllib.parse.quote(path.name, safe=""),
        )
        handler.send_header("Cache-Control", "no-store")
        if status == 206:
            handler.send_header(
                "Content-Range", f"bytes {start}-{end}/{stat.st_size}"
            )
        handler.end_headers()
        if head:
            return

        try:
            with open(path, "rb") as handle:
                handle.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    chunk = handle.read(min(64 * 1024, remaining))
                    if not chunk:
                        break
                    handler.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

        # Only a transfer of the whole file counts as downloaded; browsers may
        # probe with partial range requests before starting the real download.
        if start == 0 and end == stat.st_size - 1:
            with self._lock:
                self.served.add(index)
                if len(self.served) >= len(self.files):
                    self._done.set()

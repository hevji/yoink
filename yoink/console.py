"""Terminal output helpers: colours, prompts, spinners and progress bars."""

from __future__ import annotations

import os
import re
import shutil
import sys
import threading
import time

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_UNSET = object()

_RESET = "\x1b[0m"
_BOLD = "\x1b[1m"
_DIM = "\x1b[2m"
_RED = "\x1b[31m"
_GREEN = "\x1b[32m"
_YELLOW = "\x1b[33m"
_CYAN = "\x1b[36m"


def _enable_windows_ansi() -> bool:
    """Turn on virtual-terminal processing so ANSI colours work on Windows."""
    if os.name != "nt":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.GetStdHandle.restype = ctypes.c_void_p
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
            return True
    except Exception:
        pass
    return False


def _supports_unicode(stream) -> bool:
    encoding = getattr(stream, "encoding", None) or ""
    try:
        "█✓→".encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def format_bytes(value: float | None) -> str:
    """Format a byte count as a short human-readable string."""
    if value is None or value < 0:
        return "?"
    value = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            if unit == "B":
                return f"{value:.0f} B"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TiB"


def format_eta(seconds: float | None) -> str:
    """Format seconds as a clock-style ETA."""
    if seconds is None or seconds < 0:
        return "--:--"
    seconds = int(seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _visible_len(text: str) -> int:
    return len(_ANSI_RE.sub("", text))


class Console:
    """Small wrapper around stdout/stderr used by the whole application."""

    def __init__(self) -> None:
        self.color = _enable_windows_ansi() and "NO_COLOR" not in os.environ
        self.unicode = _supports_unicode(sys.stdout)

    # -- low level ---------------------------------------------------------
    def _paint(self, code: str, text: str) -> str:
        if not self.color:
            return text
        return f"{code}{text}{_RESET}"

    def write(self, text: str = "") -> None:
        print(text, flush=True)

    # -- symbols -----------------------------------------------------------
    def title(self, text: str) -> None:
        self.write(f"\n  {self._paint(_BOLD, text)}")

    def info(self, text: str) -> None:
        self.write(f"  {self._paint(_DIM, '•')} {text}")

    def step(self, text: str) -> None:
        arrow = "→" if self.unicode else ">"
        self.write(f"  {self._paint(_CYAN, arrow)} {text}")

    def success(self, text: str) -> None:
        mark = "✓" if self.unicode else "+"
        self.write(f"  {self._paint(_GREEN, mark)} {text}")

    def warn(self, text: str) -> None:
        self.write(f"  {self._paint(_YELLOW, '!')} {text}")

    def error(self, text: str) -> None:
        mark = "✗" if self.unicode else "x"
        self.write(f"  {self._paint(_RED, mark)} {text}")

    def detail(self, text: str) -> None:
        self.write(f"    {self._paint(_DIM, text)}")

    def blank(self) -> None:
        self.write()

    # -- interaction -------------------------------------------------------
    def ask(self, prompt: str) -> str | None:
        try:
            return input(f"  {prompt}").strip()
        except EOFError:
            return None

    def confirm(self, prompt: str, *, default: bool = True) -> bool:
        suffix = " [Y/n] " if default else " [y/N] "
        answer = self.ask(f"{prompt}{suffix}")
        if answer is None or not answer:
            return default
        return answer.lower() in {"y", "yes"}

    # -- widgets -----------------------------------------------------------
    def progress(self, label: str = "") -> "ProgressBar":
        return ProgressBar(self, label)

    def spinner(self, text: str) -> "Spinner":
        return Spinner(self, text)


class ProgressBar:
    """A single-line progress bar rendered to stderr."""

    def __init__(self, console: Console, label: str = "") -> None:
        self.console = console
        self.label = label
        self.total: float | None = None
        self.downloaded: float = 0
        self.speed: float | None = None
        self.eta: float | None = None
        self.note: str = ""
        self.width = 22
        self._stream = sys.stderr
        self._tty = self._stream.isatty()
        self._unicode = _supports_unicode(self._stream)
        self._last_render = 0.0
        self._last_plain_bucket = -1
        self._closed = False

    # -- rendering ---------------------------------------------------------
    def _meter(self, fraction: float | None, width: int | None = None) -> str:
        width = width or self.width
        fill = "█" if self._unicode else "#"
        empty = "░" if self._unicode else "-"
        if fraction is None:
            if not self._unicode:
                return empty * width
            block = 8
            span = max(1, width - block)
            pos = int((time.monotonic() * 12) % (span * 2))
            pos = pos if pos <= span else span * 2 - pos
            return empty * pos + fill * block + empty * (width - pos - block)
        filled = int(round(width * fraction))
        return fill * filled + empty * (width - filled)

    def _stats(self, fraction: float | None) -> str:
        parts: list[str] = []
        if fraction is not None:
            parts.append(f"{fraction * 100:5.1f}%")
        if self.total:
            parts.append(f"{format_bytes(self.downloaded)}/{format_bytes(self.total)}")
        elif self.downloaded:
            parts.append(format_bytes(self.downloaded))
        if self.speed:
            parts.append(f"{format_bytes(self.speed)}/s")
        if self.eta is not None and self.eta >= 0:
            parts.append(f"ETA {format_eta(self.eta)}")
        if self.note:
            parts.append(self.note)
        return "  " + "  ".join(parts)

    def _line(self, force_full: bool = False) -> str:
        fraction = None
        if force_full:
            fraction = 1.0
        elif self.total and self.total > 0:
            fraction = min(1.0, self.downloaded / self.total)

        stats = self._stats(fraction)
        columns = shutil.get_terminal_size((100, 24)).columns
        stats_width = _visible_len(stats)

        # Shrink the bar on narrow terminals so the whole line still fits.
        width = self.width
        max_width = columns - stats_width - 5 - 12
        if max_width < width:
            width = max(8, max_width)

        label_room = columns - stats_width - width - 5
        label = self.label
        if label_room < 10:
            label_room = 10
        if len(label) > label_room:
            label = label[: max(1, label_room - 3)] + "..."

        return f"  {label} [{self._meter(fraction, width)}]{stats}"

    def _plain_line(self, force_full: bool = False) -> str:
        fraction = 1.0 if force_full else (
            min(1.0, self.downloaded / self.total) if self.total else None
        )
        percent = f" {fraction * 100:.0f}%" if fraction is not None else ""
        if self.total:
            size = f"{format_bytes(self.downloaded)}/{format_bytes(self.total)}"
        else:
            size = format_bytes(self.downloaded)
        return f"  {self.label}:{percent} ({size})"

    # -- public API --------------------------------------------------------
    def update(
        self,
        *,
        downloaded: float | None = None,
        total=_UNSET,
        speed=_UNSET,
        eta=_UNSET,
        note=_UNSET,
        force: bool = False,
    ) -> None:
        if self._closed:
            return
        if downloaded is not None:
            self.downloaded = downloaded
        if total is not _UNSET:
            self.total = total
        if speed is not _UNSET:
            self.speed = speed
        if eta is not _UNSET:
            self.eta = eta
        if note is not _UNSET:
            self.note = note

        if self._tty:
            now = time.monotonic()
            if not force and now - self._last_render < 0.05:
                return
            self._last_render = now
            self._stream.write("\r" + self._line() + "\x1b[K")
            self._stream.flush()
        else:
            fraction = (
                min(1.0, self.downloaded / self.total) if self.total else None
            )
            if fraction is None:
                return
            # When output is redirected, print a few quiet milestones instead
            # of a line per progress update.
            bucket = min(4, int(fraction * 4))
            if bucket == 0 or bucket == self._last_plain_bucket:
                return
            self._last_plain_bucket = bucket
            self._stream.write(self._plain_line() + "\n")
            self._stream.flush()

    def finish(self) -> None:
        if self._closed:
            return
        if self._tty:
            self._stream.write("\r" + self._line(force_full=True) + "\x1b[K\n")
        elif self._last_plain_bucket < 4:
            self._stream.write(self._plain_line(force_full=True) + "\n")
        self._stream.flush()
        self._closed = True

    def fail(self) -> None:
        if self._closed:
            return
        if self._tty:
            self._stream.write("\r\x1b[K")
            self._stream.flush()
        self._closed = True

    def clear(self) -> None:
        if self._tty and not self._closed:
            self._stream.write("\r\x1b[K")
            self._stream.flush()


class Spinner:
    """A tiny animated indicator for network calls and other short waits."""

    _FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    _ASCII_FRAMES = "|/-\\"

    def __init__(self, console: Console, text: str) -> None:
        self.console = console
        self.text = text
        self._stream = sys.stderr
        self._tty = self._stream.isatty()
        self._unicode = _supports_unicode(self._stream)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> "Spinner":
        if self._tty:
            self._thread = threading.Thread(target=self._spin, daemon=True)
            self._thread.start()
        return self

    def _spin(self) -> None:
        frames = self._FRAMES if self._unicode else self._ASCII_FRAMES
        index = 0
        while not self._stop.wait(0.09):
            frame = frames[index % len(frames)]
            index += 1
            self._stream.write(f"\r  {frame} {self.text}\x1b[K")
            self._stream.flush()

    def update(self, text: str) -> None:
        self.text = text

    def __exit__(self, exc_type, exc, tb) -> bool:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=0.5)
        if self._tty:
            self._stream.write("\r\x1b[K")
            self._stream.flush()
        return False


console = Console()

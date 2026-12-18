"""Terminal plumbing for the human keyboard loop.

This module owns everything that touches the real terminal: size detection,
raw/cbreak mode, key decoding and screen painting.  It contains no game logic,
so the loop in :mod:`game.controller` stays a thin adapter.

Every function degrades gracefully: when stdin/stdout are not a TTY (pipes,
CI, ``pytest``) the helpers fall back to no-ops instead of raising.
"""

from __future__ import annotations

import os
import select
import shutil
import sys
import time
from contextlib import contextmanager
from typing import Final, Iterator

try:  # POSIX only; the game still imports (without raw mode) elsewhere.
    import termios
    import tty
except ImportError:  # pragma: no cover - non-POSIX platforms
    termios = None  # type: ignore[assignment]
    tty = None  # type: ignore[assignment]

ALT_SCREEN_ON: Final[str] = "\x1b[?1049h"
ALT_SCREEN_OFF: Final[str] = "\x1b[?1049l"
CURSOR_HIDE: Final[str] = "\x1b[?25l"
CURSOR_SHOW: Final[str] = "\x1b[?25h"
CURSOR_HOME: Final[str] = "\x1b[H"
CLEAR_SCREEN: Final[str] = "\x1b[2J"
RESET: Final[str] = "\x1b[0m"

#: Escape sequences for the arrow keys (normal and application modes).
ESCAPE_KEYS: Final[dict[str, str]] = {
    "[A": "UP",
    "[B": "DOWN",
    "[C": "RIGHT",
    "[D": "LEFT",
    "OA": "UP",
    "OB": "DOWN",
    "OC": "RIGHT",
    "OD": "LEFT",
    "[H": "HOME",
    "[F": "END",
    "[Z": "TAB",
}

#: Control characters that are worth naming.
CONTROL_KEYS: Final[dict[str, str]] = {
    "\x03": "CTRL_C",
    "\x04": "CTRL_D",
    "\r": "ENTER",
    "\n": "ENTER",
    "\t": "TAB",
    "\x7f": "BACKSPACE",
    " ": "SPACE",
}


def terminal_size(fallback: tuple[int, int] = (80, 24)) -> tuple[int, int]:
    """Actual terminal size in cells.

    The OS window size of the controlling terminal wins (so a live resize is
    picked up), then ``COLUMNS``/``LINES`` for non-TTY contexts, then the
    documented default of 80x24.
    """
    for stream in (sys.__stdout__, sys.__stderr__, sys.__stdin__):
        try:
            fd = stream.fileno()  # type: ignore[union-attr]
        except (AttributeError, OSError, ValueError):
            continue
        try:
            size = os.get_terminal_size(fd)
        except OSError:
            continue
        if size.columns > 0 and size.lines > 0:
            return int(size.columns), int(size.lines)
    try:
        size = shutil.get_terminal_size(fallback=fallback)
    except (OSError, ValueError):  # pragma: no cover - defensive
        return fallback
    columns = size.columns if size.columns > 0 else fallback[0]
    lines = size.lines if size.lines > 0 else fallback[1]
    return int(columns), int(lines)


def _encoding(stream: object) -> str:
    return (getattr(stream, "encoding", None) or "").lower()


def supports_unicode(stream: object = None) -> bool:
    """Can this stream show box-drawing and runic glyphs?"""
    if os.environ.get("FLAPPSY_ASCII", "") not in ("", "0"):
        return False
    stream = sys.stdout if stream is None else stream
    encoding = _encoding(stream)
    if not encoding:
        return False
    normalised = encoding.replace("_", "-")
    return normalised in ("utf-8", "utf8") or normalised.startswith("utf")


def supports_color(stream: object = None) -> bool:
    """Should the loop emit ANSI colour?"""
    if os.environ.get("NO_COLOR", "") != "":
        return False
    stream = sys.stdout if stream is None else stream
    if not bool(getattr(stream, "isatty", lambda: False)()):
        return False
    return os.environ.get("TERM", "") not in ("", "dumb")


def decode_keys(data: bytes) -> list[str]:
    """Decode a chunk of raw input into named keys.

    ``b"\\x1b[A"`` becomes ``["UP"]``; ``b" q"`` becomes ``["SPACE", "q"]``.
    Unknown printables are returned lower-cased so callers can compare simply.
    """
    if not data:
        return []
    text = data.decode("utf-8", "ignore")
    keys: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "\x1b":
            sequence = text[index + 1:index + 3]
            name = ESCAPE_KEYS.get(sequence)
            if name is not None:
                keys.append(name)
                index += 3
                continue
            keys.append("ESC")
            index += 1
            continue
        name = CONTROL_KEYS.get(char)
        if name is not None:
            keys.append(name)
        elif char.isprintable():
            keys.append(char.lower())
        index += 1
    return keys


class KeyReader:
    """Non-blocking key source for stdin (or any file descriptor)."""

    def __init__(self, stream: object = None) -> None:
        self.stream = sys.stdin if stream is None else stream
        try:
            self.fd: int | None = self.stream.fileno()  # type: ignore[attr-defined]
        except (AttributeError, OSError, ValueError):
            self.fd = None
        self.closed = self.fd is None

    def read(self, timeout: float = 0.0) -> list[str]:
        """Wait up to ``timeout`` seconds, then return whatever keys arrived."""
        timeout = max(0.0, float(timeout))
        if self.closed or self.fd is None:
            time.sleep(timeout)
            return []
        try:
            ready, _, _ = select.select([self.fd], [], [], timeout)
        except (OSError, ValueError):  # pragma: no cover - defensive
            self.closed = True
            time.sleep(timeout)
            return []
        if not ready:
            return []
        try:
            data = os.read(self.fd, 64)
        except OSError:  # pragma: no cover - defensive
            self.closed = True
            return []
        if not data:  # EOF: stop polling so the loop cannot spin
            self.closed = True
            return []
        return decode_keys(data)


@contextmanager
def raw_mode(stream: object = None) -> Iterator[bool]:
    """Put the terminal into cbreak mode; always restore the old settings."""
    stream = sys.stdin if stream is None else stream
    fd: int | None
    try:
        fd = stream.fileno()  # type: ignore[attr-defined]
    except (AttributeError, OSError, ValueError):
        fd = None
    if fd is None or not os.isatty(fd) or termios is None or tty is None:
        yield False
        return
    try:
        previous = termios.tcgetattr(fd)
    except termios.error:  # pragma: no cover - defensive
        yield False
        return
    try:
        tty.setcbreak(fd)
        yield True
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, previous)
        except termios.error:  # pragma: no cover - defensive
            pass


class Screen:
    """Cursor-addressed frame painter.

    Uses the alternate screen buffer when the stream is a TTY so frames never
    stack or scroll: every frame is painted at the home position with
    ``\\r\\n`` separators and no trailing newline.
    """

    def __init__(self, stream: object = None, alternate: bool = True) -> None:
        self.stream = sys.stdout if stream is None else stream
        self.alternate = bool(alternate)
        self._interactive = bool(getattr(self.stream, "isatty", lambda: False)())
        self._closed = False

    # -- lifecycle ---------------------------------------------------------
    def __enter__(self) -> "Screen":
        if self._interactive:
            self._write(ALT_SCREEN_ON + CLEAR_SCREEN + CURSOR_HOME + CURSOR_HIDE)
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._interactive:
            self._write(RESET + CURSOR_SHOW + ALT_SCREEN_OFF)
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.stream.flush()  # type: ignore[attr-defined]
        except (AttributeError, OSError, ValueError):  # pragma: no cover
            pass

    # -- painting ----------------------------------------------------------
    def _write(self, text: str) -> None:
        try:
            self.stream.write(text)  # type: ignore[attr-defined]
            self.stream.flush()  # type: ignore[attr-defined]
        except (BrokenPipeError, OSError, ValueError):  # pragma: no cover
            self._closed = True

    def draw(self, frame: str) -> None:
        """Paint one whole frame without stacking or scrolling.

        On a TTY every row is addressed absolutely (``ESC[r;1H``) instead of
        relying on newline translation, so output post-processing (ONLCR),
        auto-wrap in the bottom-right cell and partial-line scrolls cannot
        corrupt the frame.
        """
        if not self._interactive:
            self._write(frame + "\n")
            return
        rows = frame.split("\n")
        parts = [CURSOR_HOME]
        for index, row in enumerate(rows):
            if index:
                parts.append(f"\x1b[{index + 1};1H")
            parts.append(row)
        parts.append(RESET)
        self._write("".join(parts))

    def bell(self) -> None:
        """Terminal BEL fallback for the optional audio cues."""
        self._write("\a")

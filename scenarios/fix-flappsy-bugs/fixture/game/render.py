"""Deterministic ASCII rendering for Flappsy.

:func:`render_state` is a pure function of the state dict produced by
``GameController.state()``: the same state always renders to the same string,
character for character.  There is no I/O here and no ANSI colour unless the
caller explicitly asks for it.

Frame geometry
--------------
A frame is exactly ``height`` lines of exactly ``width`` characters:

* row ``0``                     — header (``FLAPPSY | <level> | score <n>``)
* rows ``1 .. height - 3``      — playfield (dots, pipes, bird, fireworks)
* rows ``height - 2 .. -1``     — ground
* row ``height - 1``            — footer (flavour message, tick, status)

World ``y`` maps 1:1 onto terminal rows, so the ground rows are exactly the
rows the collision test calls lethal (``y >= height - 2``).
"""

from __future__ import annotations

from math import ceil
from typing import Final

from . import core

#: Glyph sets.  Unicode is the default; ASCII is the fallback for terminals
#: that cannot display the box-drawing / runic cells.
GLYPHS: Final[dict[bool, dict[str, str]]] = {
    True: {
        "bg": "\u00b7",
        "ground": "\u2584",
        "edge": "\u2588",
        "fill": "\u2593",
        "rise": "\u15e7",
        "fall": "\u15e4",
    },
    False: {
        "bg": ".",
        "ground": "_",
        "edge": "|",
        "fill": "=",
        "rise": "^",
        "fall": "v",
    },
}

#: ANSI foreground codes for the per-level palette (reference.md section 6).
PALETTE_CODES: Final[dict[str, int]] = {
    "cyan": 36,
    "green": 32,
    "red": 31,
    "magenta": 35,
}

RESET: Final[str] = "\x1b[0m"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _blank_row(width: int, fill: str) -> list[str]:
    return [fill] * width


def _put(row: list[str], col: int, text: str) -> None:
    """Write ``text`` into ``row`` at ``col``, clipping at both edges."""
    if not text:
        return
    width = len(row)
    for offset, char in enumerate(text):
        index = col + offset
        if 0 <= index < width:
            row[index] = char


def _put_centered(row: list[str], text: str) -> None:
    _put(row, (len(row) - len(text)) // 2, text)


def _put_right(row: list[str], text: str) -> None:
    _put(row, len(row) - len(text), text)


def _level_of(state: dict) -> core.Level:
    index = _safe_int(state.get("level"), 0)
    if not 0 <= index < len(core.LEVELS):
        index = 0
    return core.LEVELS[index]


def header_text(state: dict) -> str:
    """The header line: ``FLAPPSY | <level name> | score <n>``."""
    return "FLAPPSY | {} | score {}".format(_level_of(state).name, state.get("score", 0))


def footer_text(state: dict) -> tuple[str, str]:
    """Flavour message plus tick and status, as shown on the bottom row.

    The message is a pure function of the tick counter (reference.md 6.1).
    """
    message = core.message_for_tick(_safe_int(state.get("tick"), 0))
    meta = "t{} {}".format(state.get("tick", 0), state.get("status", ""))
    return message, meta


def _safe_int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _safe_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Playfield painting
# ---------------------------------------------------------------------------


def _paint_background(grid: list[list[str]], glyphs: dict[str, str]) -> None:
    """Sparse dot field: deterministic, no RNG involved."""
    for row_index, row in enumerate(grid):
        for col in range(len(row)):
            if (col * 3 + row_index * 5) % 13 == 0:
                row[col] = glyphs["bg"]


def _paint_ground(grid: list[list[str]], glyphs: dict[str, str]) -> None:
    for row_index in range(max(0, len(grid) - core.GROUND_MARGIN), len(grid)):
        grid[row_index] = _blank_row(len(grid[row_index]), glyphs["ground"])


def _gap_rows(pipe: dict, gap: int, height: int) -> tuple[int, int]:
    """Rows that are *entirely* inside the pipe's gap band.

    The collision band is the continuous interval ``[gap_y - g//2,
    gap_y + g//2]``; a row ``r`` covers ``y in [r, r + 1)``.  Drawing only the
    rows that are fully safe means a cell that looks open can never kill the
    bird, even when ``gap_y`` is fractional.
    """
    half = gap // 2
    gap_y = _safe_float(pipe.get("gap_y"), 0.0)
    top = int(ceil(gap_y - half))
    bottom = int(ceil(gap_y + half)) - 1
    return max(0, top), min(height - 1, bottom)


def _paint_pipes(grid: list[list[str]], pipes: list, gap: int,
                 glyphs: dict[str, str]) -> None:
    height = len(grid)
    width = len(grid[0]) if grid else 0
    play_rows = max(0, height - core.GROUND_MARGIN)
    for pipe in pipes:
        try:
            left = int(_safe_float(pipe.get("x"), 0.0))
        except AttributeError:  # tolerate plain sequences of dicts only
            continue
        if left >= width or left + core.PIPE_WIDTH <= 0:
            continue
        top, bottom = _gap_rows(pipe, gap, height)
        for col in range(left, left + core.PIPE_WIDTH):
            if not 0 <= col < width:
                continue
            edge = col in (left, left + core.PIPE_WIDTH - 1)
            glyph = glyphs["edge"] if edge else glyphs["fill"]
            for row_index in range(play_rows):
                if top <= row_index <= bottom:
                    continue
                grid[row_index][col] = glyph


def _paint_fireworks(grid: list[list[str]], state: dict) -> None:
    if state.get("status") not in (core.LEVEL_COMPLETE, core.WON):
        return
    width = len(grid[0]) if grid else 0
    height = len(grid)
    if width < 2 or height < 2:
        return
    for x, y, glyph in core.fireworks_for_tick(_safe_int(state.get("tick"), 0),
                                               width, height):
        if 0 <= y < height and 0 <= x < len(grid[y]):
            grid[y][x] = glyph[:1]


def _paint_bird(grid: list[list[str]], state: dict, glyphs: dict[str, str]) -> None:
    bird = state.get("bird") or {}
    bird_y = _safe_float(bird.get("y"), 0.0)
    velocity = _safe_float(bird.get("velocity"), 0.0)
    row_index = int(bird_y)  # floor: matches "cell the bird is in"
    if not 0 <= row_index < len(grid):
        return
    col = core.BIRD_X
    if not 0 <= col < len(grid[row_index]):
        return
    grid[row_index][col] = glyphs["rise"] if velocity < 0 else glyphs["fall"]


# ---------------------------------------------------------------------------
# Overlays
# ---------------------------------------------------------------------------

OVERLAYS: Final[dict[str, tuple[str, str]]] = {
    core.PAUSED: ("PAUSED", "press P to resume"),
    core.GAME_OVER: ("GAME OVER", "press R to restart"),
    core.LEVEL_COMPLETE: ("LEVEL COMPLETE", "press Enter for next level"),
    core.WON: ("YOU WIN", "all four levels cleared"),
}


def _paint_overlay(grid: list[list[str]], state: dict, glyphs: dict[str, str]) -> None:
    status = state.get("status")
    if status not in OVERLAYS:
        return
    title, hint = OVERLAYS[status]
    lines = [title, "score {}".format(state.get("score", 0)), hint]
    inner = max(len(line) for line in lines) + 2
    box_width = inner + 2
    box_height = len(lines) + 2
    width = len(grid[0]) if grid else 0
    height = len(grid)
    if width < 4 or height < 4:
        return
    box_width = min(box_width, width - 2)
    box_height = min(box_height, height - 2)
    left = max(0, (width - box_width) // 2)
    top = max(1, (height - box_height) // 2)
    border = "+" + "-" * max(0, box_width - 2) + "+"
    _put(grid[top], left, border)
    for offset, line in enumerate(lines):
        row_index = top + 1 + offset
        if row_index >= min(height, top + box_height - 1):
            break
        text = "|" + line.center(max(0, box_width - 2)) + "|"
        _put(grid[row_index], left, text)
    bottom_row = min(height - 1, top + box_height - 1)
    if bottom_row > top:
        _put(grid[bottom_row], left, border)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def render_state(state: dict, *, unicode: bool = True, color: bool = False,
                 width: int | None = None, height: int | None = None) -> str:
    """Render ``state`` to a frame of stable width and height.

    Parameters
    ----------
    state:
        A state dict as returned by ``GameController.state()``.
    unicode:
        Use box-drawing/runic glyphs; ``False`` selects the ASCII fallback.
    color:
        Wrap each line in the level palette's ANSI foreground colour.
    width, height:
        Optional explicit frame size.  Defaults to the world size carried by
        the state; smaller values crop, larger values pad.
    """
    if not isinstance(state, dict):
        raise TypeError("render_state() expects a state dict")

    world_width = max(1, _safe_int(state.get("width"), core.DEFAULT_WIDTH))
    world_height = max(1, _safe_int(state.get("height"), core.DEFAULT_HEIGHT))
    frame_width = world_width if width is None else max(1, int(width))
    frame_height = world_height if height is None else max(1, int(height))
    glyphs = GLYPHS[bool(unicode)]

    grid = [_blank_row(frame_width, " ") for _ in range(frame_height)]
    _paint_background(grid, glyphs)
    _paint_ground(grid, glyphs)

    level = _level_of(state)
    pipes = state.get("pipes") or ()
    if isinstance(pipes, (list, tuple)):
        _paint_pipes(grid, list(pipes), level.gap, glyphs)

    _paint_fireworks(grid, state)
    _paint_bird(grid, state, glyphs)
    _paint_overlay(grid, state, glyphs)

    # Header on row 0, footer on the bottom row (both clipped to the frame).
    if frame_height >= 1:
        _put(grid[0], 0, header_text(state))
    if frame_height >= 2:
        message, meta = footer_text(state)
        footer = grid[frame_height - 1]
        message_start = (frame_width - len(message)) // 2
        meta_start = frame_width - len(meta)
        message_fits = (
            bool(message)
            and len(message) <= frame_width
            and message_start + len(message) < meta_start
        )
        if message_fits:
            _put_centered(footer, message)
        if len(meta) <= frame_width:
            _put_right(footer, meta)
        elif message:
            _put_centered(footer, message[:frame_width])

    lines = ["".join(row) for row in grid]
    if color:
        code = PALETTE_CODES.get(level.palette, 37)
        lines = [f"\x1b[{code}m{line}{RESET}" for line in lines]
    return "\n".join(lines)


#: Convenience alias — "render a frame" reads better at some call sites.
render_frame = render_state

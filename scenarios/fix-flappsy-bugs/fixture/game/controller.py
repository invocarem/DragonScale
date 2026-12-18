"""``GameController`` — the single API surface for Flappsy.

Tests, automation and the human keyboard loop all drive this one object:

    ctl = GameController()
    ctl.reset(level=0, seed=42)
    while ctl.state()["status"] == "RUNNING":
        ctl.step("FLAP")
        print(ctl.render())

The controller owns an immutable :class:`game.core.World` value and replaces it
on every tick.  It never mutates state in place, never touches the global
``random`` module, and never lets pacing (``set_speed``) leak into physics.
"""

from __future__ import annotations

import sys
import time
from typing import Final

from . import autopilot, core, render, terminal

DEFAULT_SEED: Final[int] = core.DEFAULT_SEED

#: Beam width used by ``play(demo=True)``: small enough to stay real-time.
DEMO_BEAM: Final[int] = 32


def _stream_is_tty(stream: object) -> bool:
    try:
        return bool(stream.isatty())  # type: ignore[attr-defined]
    except (AttributeError, OSError, ValueError):
        return False


class GameController:
    """Deterministic flappy-bird world + the human keyboard loop."""

    #: Catch-up limit when the loop is starved (never lets a stall snowball).
    MAX_CATCHUP_TICKS: Final[int] = 5
    MIN_SPEED: Final[float] = 0.1
    MAX_SPEED: Final[float] = 20.0

    def __init__(
        self,
        level: int = 0,
        seed: int | None = None,
        width: int | None = None,
        height: int | None = None,
        *,
        detect_size: bool = True,
        unicode: bool = True,
        color: bool = False,
        muted: bool = True,
    ) -> None:
        if width is None or height is None:
            if detect_size and _stream_is_tty(sys.stdout):
                detected_w, detected_h = terminal.terminal_size()
            else:
                detected_w, detected_h = core.DEFAULT_WIDTH, core.DEFAULT_HEIGHT
            width = detected_w if width is None else width
            height = detected_h if height is None else height
        self._width = core.clamp_width(int(width))
        self._height = core.clamp_height(int(height))
        self._speed = 1.0
        self._unicode = bool(unicode)
        self._color = bool(color)
        self._muted = bool(muted)
        self._world = core.make_world(0, DEFAULT_SEED, self._width, self._height)
        self.reset(level, seed)

    # ------------------------------------------------------------------
    # World lifecycle
    # ------------------------------------------------------------------
    def reset(self, level: int = 0, seed: int | None = None) -> None:
        """Start a fresh world.  Same ``(level, seed)`` -> identical world."""
        self._world = core.make_world(level, seed, self._width, self._height)

    def restart(self) -> dict:
        """Restart the current level with the same seed."""
        self.reset(self._world.level, self._world.seed)
        return self.state()

    def next_level(self) -> dict:
        """Advance after a completed level (Enter in the keyboard loop)."""
        status = self._world.status
        if status == core.LEVEL_COMPLETE:
            upcoming = self._world.level + 1
            if upcoming < len(core.LEVELS):
                self.reset(upcoming, self._world.seed)
        elif status == core.WON:
            self.reset(0, self._world.seed)
        return self.state()

    def resize(self, width: int, height: int) -> None:
        """Adopt a new viewport size, restarting the level at that size.

        The world's floor and usable height are functions of ``height``, so a
        resize rebuilds the world rather than desynchronising physics from
        what is on screen.
        """
        new_width = core.clamp_width(width)
        new_height = core.clamp_height(height)
        if (new_width, new_height) == (self._width, self._height):
            return
        self._width, self._height = new_width, new_height
        self.reset(self._world.level, self._world.seed)

    # ------------------------------------------------------------------
    # Contract API
    # ------------------------------------------------------------------
    def step(self, action: str = "NONE") -> dict:
        """Advance exactly one physics tick (``dt = 1/TICK_RATE``)."""
        self._world = core.step_world(self._world, action)
        return self.state()

    def state(self) -> dict:
        """Current state as a fresh dict (mutating it cannot hurt the game)."""
        return core.state_dict(self._world)

    def render(self) -> str:
        """Deterministic ASCII frame of the current state."""
        return self.frame()

    def set_speed(self, factor: float) -> None:
        """Debug/automation playback pacing.  Never affects physics."""
        try:
            value = float(factor)
        except (TypeError, ValueError):
            return
        if value != value:  # NaN
            return
        self._speed = min(self.MAX_SPEED, max(self.MIN_SPEED, value))

    def play(self, demo: bool = False) -> None:
        """Human keyboard mode; blocks until the player quits.

        Space/W/Up flap, P pauses, R restarts, Enter advances a completed
        level, M mutes, Q (or Ctrl-C) quits.  Time advances at ``TICK_RATE``
        whether or not a key is pressed.

        With ``demo=True`` the autopilot steers instead of the keyboard (the
        keyboard still works: pause/restart/quit stay live).
        """
        reader = terminal.KeyReader(sys.stdin)
        screen = terminal.Screen(sys.stdout, alternate=_stream_is_tty(sys.stdout))
        unicode_ok = terminal.supports_unicode(sys.stdout)
        color_ok = terminal.supports_color(sys.stdout)
        with terminal.raw_mode(sys.stdin), screen:
            try:
                self._play_loop(reader, screen, unicode_ok, color_ok, demo=demo)
            except KeyboardInterrupt:  # pragma: no cover - interactive only
                pass

    # ------------------------------------------------------------------
    # Introspection helpers (not part of the contract)
    # ------------------------------------------------------------------
    @property
    def world(self) -> core.World:
        return self._world

    @property
    def level(self) -> int:
        return self._world.level

    @property
    def seed(self) -> int:
        return self._world.seed

    @property
    def size(self) -> tuple[int, int]:
        return self._width, self._height

    @property
    def speed(self) -> float:
        return self._speed

    @property
    def muted(self) -> bool:
        return self._muted

    def toggle_mute(self) -> bool:
        self._muted = not self._muted
        return self._muted

    def message(self) -> str:
        """Flavour message for the current tick (rotates every 17 ticks)."""
        return core.message_for_tick(self._world.tick)

    def fireworks(self) -> list[dict]:
        """Sparks emitted by the current state (empty unless the level ended)."""
        return [
            {"x": x, "y": y, "glyph": glyph}
            for x, y, glyph in self._world.fireworks
        ]

    def frame(self, width: int | None = None, height: int | None = None, *,
              unicode: bool | None = None, color: bool | None = None) -> str:
        """Render the current state, optionally into an explicit frame size."""
        return render.render_state(
            self.state(),
            unicode=self._unicode if unicode is None else bool(unicode),
            color=self._color if color is None else bool(color),
            width=width,
            height=height,
        )

    # ------------------------------------------------------------------
    # Keyboard loop internals
    # ------------------------------------------------------------------
    def _fit(self, term_width: int, term_height: int) -> None:
        """Match the world to the terminal size, restarting if it changed."""
        self.resize(term_width, term_height)

    def _action_for_keys(self, keys: list[str]) -> tuple[str, bool]:
        """Translate one frame's worth of keys into (action, should_quit)."""
        action = core.NONE
        quit_now = False
        for key in keys:
            if key in ("q", "CTRL_C", "CTRL_D"):
                quit_now = True
            elif key == "r":
                action = core.RESTART
            elif key == "p":
                action = core.PAUSE
            elif key in ("SPACE", "w", "UP"):
                action = core.FLAP
            elif key == "ENTER":
                self.next_level()
            elif key == "m":
                self.toggle_mute()
            elif key == "a":
                self._unicode = not self._unicode
        return action, quit_now

    def _play_loop(self, reader: terminal.KeyReader, screen: terminal.Screen,
                   unicode_ok: bool, color_ok: bool, demo: bool = False) -> None:
        term_width, term_height = terminal.terminal_size()
        self._fit(term_width, term_height)
        next_tick = time.monotonic() + self._interval()
        pending = core.NONE

        while True:
            interval = self._interval()
            now = time.monotonic()
            wait = min(interval, max(0.0, next_tick - now))
            keys = reader.read(wait)
            action, quit_now = self._action_for_keys(keys)
            if quit_now:
                return
            if action != core.NONE:
                # A key that arrives between ticks is sampled at the next one;
                # it is never dropped just because the tick is not due yet.
                pending = action

            size = terminal.terminal_size()
            if size != (term_width, term_height):
                term_width, term_height = size
                self._fit(term_width, term_height)
                next_tick = max(next_tick, time.monotonic())

            if demo:
                if self._world.status == core.WON:
                    return
                if self._world.status == core.LEVEL_COMPLETE:
                    self.next_level()
                    pending = core.NONE
                elif self._world.status == core.GAME_OVER:
                    # Keep the showcase alive: the demo restarts itself.
                    self.reset(self._world.level, self._world.seed)
                    pending = core.NONE
                if pending == core.NONE and self._world.status == core.RUNNING:
                    pending = autopilot.choose_action(self.state(), beam=DEMO_BEAM)

            previous = self._world
            steps = 0
            now = time.monotonic()
            while now >= next_tick and steps < self.MAX_CATCHUP_TICKS:
                act = pending if steps == 0 else core.NONE
                if steps == 0:
                    pending = core.NONE
                self._world = core.step_world(self._world, act)
                next_tick += interval
                steps += 1
                now = time.monotonic()
            if steps and now >= next_tick:
                # A long stall: resynchronise instead of sprinting.
                next_tick = now + interval

            self._audio(previous, self._world, screen)
            screen.draw(self.frame(width=term_width, height=term_height,
                                   unicode=unicode_ok, color=color_ok))

    def _interval(self) -> float:
        return 1.0 / (core.TICK_RATE * self._speed)

    def _audio(self, previous: core.World, current: core.World,
               screen: terminal.Screen) -> None:
        """Cosmetic BEL cues.  Never affects physics; never raises."""
        if self._muted or current is previous:
            return
        if current.status == core.GAME_OVER and previous.status != core.GAME_OVER:
            screen.bell()
        elif current.score > previous.score:
            screen.bell()
        elif current.status in (core.LEVEL_COMPLETE, core.WON) and \
                previous.status not in (core.LEVEL_COMPLETE, core.WON):
            screen.bell()
        elif current.tick == 1 and previous.tick != 1:
            screen.bell()

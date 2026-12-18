"""A small deterministic autopilot for Flappsy.

The autopilot only uses the public controller API (``state()`` and ``step()``)
plus the level constants, so it doubles as the API-driven completion proof in
the test suite and as the ``--demo`` mode of ``python3 -m game``.

Policy
------
The bird is only in danger while a pipe occupies its column, i.e. while
``7 <= pipe.x < 11`` (``BIRD_X - PIPE_WIDTH + 1`` .. ``BIRD_X``), so the pipes
already on the board fully describe the next few seconds.  ``choose_action``
therefore runs a tiny deterministic **beam search** over flap sequences for the
next ``horizon`` ticks:

* each simulated tick is checked against the pipe bands that are live on that
  tick (plus ceiling and floor);
* surviving plans are preferred, then plans that keep the bird near the centre
  of the nearest gap;
* the first action of the best plan is played, and the search repeats next
  tick (a model-predictive controller).

``choose_action_heuristic`` keeps the cheap bang-bang rule ("flap when the bird
is about to sink below its parking point inside the current gap") which is
enough for levels 0-2 and doubles as a fallback when no pipes are on the board.
"""

from __future__ import annotations

from typing import Callable, Final

from . import core

#: Cells kept clear of the pipe walls at the top/bottom of a gap.
DEFAULT_MARGIN: Final[float] = 0.5

#: Extra clearance kept between the top of an oscillation and the pipe wall.
STOP_MARGIN: Final[float] = 0.6

#: Give up on a level after this many ticks (20 ticks/s -> 5 minutes).
DEFAULT_MAX_TICKS: Final[int] = core.TICK_RATE * 300

#: Pipe columns that constrain the bird: ``BIRD_X - PIPE_WIDTH + 1 <= x < BIRD_X + 1``.
WINDOW_LEFT: Final[int] = core.BIRD_X - core.PIPE_WIDTH + 1
WINDOW_RIGHT: Final[int] = core.BIRD_X + 1

#: Beam search tuning (deterministic: no RNG, fixed tie-breaking by cost).
DEFAULT_HORIZON: Final[int] = 45
DEFAULT_BEAM: Final[int] = 128
VIOLATION_PENALTY: Final[float] = 1000.0
CENTRE_WEIGHT: Final[float] = 0.02
TERMINAL_WEIGHT: Final[float] = 2.0
COST_DISCOUNT: Final[float] = 0.98
SAFETY_EPS: Final[float] = 0.15


def flap_rise(flap_velocity: float, gravity: float, dt: float = core.DT) -> float:
    """Total climb (negative dy) produced by one flap from rest."""
    velocity = flap_velocity
    total = 0.0
    while velocity < 0:
        total += velocity * dt
        velocity += gravity * dt
    return total


def _band(pipe: dict, gap: int, margin: float) -> tuple[float, float]:
    half = gap // 2
    centre = float(pipe["gap_y"])
    return centre - half + margin, centre + half - margin


def band_list(state: dict, margin: float = DEFAULT_MARGIN
              ) -> list[tuple[tuple[float, float], bool]]:
    """Bands of every pipe that has not passed the bird, nearest first.

    The second element of each entry says whether that pipe constrains the
    bird right now (its column overlaps ``BIRD_X``).
    """
    level = core.LEVELS[int(state["level"])]
    pipes = sorted(state.get("pipes") or (), key=lambda pipe: pipe["x"])
    bands: list[tuple[tuple[float, float], bool]] = []
    for pipe in pipes:
        x = float(pipe["x"])
        if x < WINDOW_LEFT:
            continue  # already behind the bird
        bands.append((_band(pipe, level.gap, margin), x < WINDOW_RIGHT))
    return bands


def parking_point(state: dict, margin: float = DEFAULT_MARGIN,
                  stop_margin: float = STOP_MARGIN) -> tuple[float, float]:
    """``(parking_y, band_low)`` for the current tick.

    ``parking_y`` is the y the bird should not sink below; ``band_low`` is the
    top of the gap band the bird must stay inside when it flaps.

    The parking point is the spot inside the nearest gap band that sits as
    close as possible to the *following* gap, so the bird is already drifting
    towards its next target while it threads the current one.
    """
    level = core.LEVELS[int(state["level"])]
    height = int(state["height"])
    rise = abs(flap_rise(level.flap_velocity, level.gravity))
    ceiling = core.CEILING_Y + margin
    floor = float(height - core.GROUND_MARGIN - margin)

    bands = band_list(state, margin)
    if not bands:
        return (ceiling + floor) / 2.0, ceiling

    (band_low, band_high), _live = bands[0]
    # A full oscillation spans ``rise`` cells above the parking point, so the
    # highest safe parking point keeps that whole span under ``band_low``.
    park_low = band_low + rise + stop_margin
    park_high = band_high
    if park_low > park_high:  # very narrow gap: aim for the centre
        park_low = park_high = (band_low + band_high) / 2.0

    # Aim the middle of the oscillation at the following gap when there is one.
    desired = (band_low + band_high) / 2.0 + rise / 2.0
    if len(bands) > 1:
        next_low, next_high = bands[1][0]
        desired = (next_low + next_high) / 2.0 + rise / 2.0

    parking = min(max(desired, park_low), park_high)
    parking = min(max(parking, ceiling), floor)
    return parking, max(band_low, ceiling)


def choose_action_heuristic(state: dict, margin: float = DEFAULT_MARGIN) -> str:
    """Cheap bang-bang rule: flap before sinking out of the parking band."""
    if state.get("status") != core.RUNNING:
        return core.NONE
    level = core.LEVELS[int(state["level"])]
    bird = state["bird"]
    y = float(bird["y"])
    velocity = float(bird["velocity"])

    parking, band_low = parking_point(state, margin)
    rise = flap_rise(level.flap_velocity, level.gravity)  # negative

    # Sinking below the parking point (now or after this tick): flap.
    if y > parking or y + velocity * core.DT > parking:
        # Refuse a flap that would overshoot into the pipe above / the ceiling.
        if y + rise < band_low:
            return core.NONE
        if y + rise < core.CEILING_Y + margin:
            return core.NONE
        return core.FLAP
    return core.NONE


# ---------------------------------------------------------------------------
# Model-predictive planner
# ---------------------------------------------------------------------------


def _pipe_windows(state: dict, horizon: int) -> list[tuple[int, int, float, float]]:
    """``(first_tick, last_tick, band_low, band_high)`` for every visible pipe.

    Ticks are 1-based offsets from the current state.  A pipe constrains the
    bird while ``WINDOW_LEFT <= x - speed * t < WINDOW_RIGHT``.
    """
    level = core.LEVELS[int(state["level"])]
    half = level.gap // 2
    windows: list[tuple[int, int, float, float]] = []
    for pipe in state.get("pipes") or ():
        x = float(pipe["x"])
        gap_y = float(pipe["gap_y"])
        low, high = gap_y - half + SAFETY_EPS, gap_y + half - SAFETY_EPS
        first = None
        last = None
        for tick in range(1, horizon + 1):
            position = x - level.speed * tick
            if WINDOW_LEFT - SAFETY_EPS <= position < WINDOW_RIGHT + SAFETY_EPS:
                if first is None:
                    first = tick
                last = tick
        if first is not None and last is not None:
            windows.append((first, last, low, high))
    return windows


def _tick_bands(state: dict, horizon: int) -> list[tuple[float, float]]:
    """Allowed ``(low, high)`` y for ticks ``0..horizon`` (0 = right now)."""
    height = int(state["height"])
    ceiling = core.CEILING_Y + SAFETY_EPS
    floor = float(height - core.GROUND_MARGIN - SAFETY_EPS)
    bands = [(ceiling, floor)] * (horizon + 1)
    for first, last, low, high in _pipe_windows(state, horizon):
        for tick in range(max(1, first), min(horizon, last) + 1):
            band_low, band_high = bands[tick]
            bands[tick] = (max(band_low, low), min(band_high, high))
    return bands


def _tick_targets(state: dict, horizon: int) -> list[float]:
    """Preferred y for ticks ``0..horizon``: the centre of the nearest gap."""
    height = int(state["height"])
    middle = (core.CEILING_Y + height - core.GROUND_MARGIN) / 2.0
    level = core.LEVELS[int(state["level"])]
    half = level.gap // 2
    pipes = sorted(state.get("pipes") or (), key=lambda pipe: pipe["x"])
    centres = [(float(pipe["x"]), float(pipe["gap_y"])) for pipe in pipes]
    targets: list[float] = []
    for tick in range(horizon + 1):
        target = middle
        for x, gap_y in centres:
            position = x - level.speed * tick
            if position + core.PIPE_WIDTH - 1 >= core.BIRD_X:
                target = gap_y
                break
        targets.append(target)
    return targets


def plan_action(state: dict, horizon: int = DEFAULT_HORIZON,
                beam: int = DEFAULT_BEAM) -> str:
    """Pick an action with a deterministic beam search over flap sequences."""
    if state.get("status") != core.RUNNING:
        return core.NONE
    level = core.LEVELS[int(state["level"])]
    bird = state["bird"]
    bands = _tick_bands(state, horizon)
    targets = _tick_targets(state, horizon)

    # (cost, y, velocity, first_action)
    frontier: list[tuple[float, float, float, str]] = [
        (0.0, float(bird["y"]), float(bird["velocity"]), "")
    ]
    for tick in range(1, horizon + 1):
        low, high = bands[tick]
        target = targets[tick]
        candidates: list[tuple[float, float, float, str]] = []
        for cost, y, velocity, first in frontier:
            for action in (core.NONE, core.FLAP):
                start_velocity = level.flap_velocity if action == core.FLAP else velocity
                new_y = y + start_velocity * core.DT
                new_velocity = start_velocity + level.gravity * core.DT
                penalty = 0.0
                if new_y < low:
                    penalty += VIOLATION_PENALTY + (low - new_y)
                elif new_y > high:
                    penalty += VIOLATION_PENALTY + (new_y - high)
                penalty += CENTRE_WEIGHT * abs(new_y - target)
                candidates.append((
                    cost * COST_DISCOUNT + penalty,
                    new_y,
                    new_velocity,
                    first or action,
                ))
        candidates.sort(key=lambda item: (item[0], item[3]))
        frontier = candidates[:max(1, beam)]

    if not frontier:
        return choose_action_heuristic(state)
    # Prefer plans that end up well positioned for the gap that comes next.
    target = targets[horizon]
    frontier.sort(key=lambda item: (item[0] + TERMINAL_WEIGHT * abs(item[1] - target),
                                    item[3]))
    return frontier[0][3] or core.NONE


def choose_action(state: dict, margin: float = DEFAULT_MARGIN,
                  horizon: int = DEFAULT_HORIZON,
                  beam: int = DEFAULT_BEAM) -> str:
    """Return ``"FLAP"`` or ``"NONE"`` for the given controller state."""
    if state.get("status") != core.RUNNING:
        return core.NONE
    if not state.get("pipes"):
        return choose_action_heuristic(state, margin)
    return plan_action(state, horizon, beam)


def fly(controller, level: int = 0, seed: int | None = None,
        max_ticks: int = DEFAULT_MAX_TICKS,
        margin: float = DEFAULT_MARGIN,
        horizon: int = DEFAULT_HORIZON,
        beam: int = DEFAULT_BEAM,
        on_tick: Callable[[dict], None] | None = None) -> dict:
    """Drive one level to a terminal status and return the final state."""
    controller.reset(level=level, seed=seed)
    while True:
        state = controller.state()
        if on_tick is not None:
            on_tick(state)
        if state["status"] != core.RUNNING or state["tick"] >= max_ticks:
            return state
        controller.step(choose_action(state, margin, horizon, beam))


def fly_all(controller, seed: int | None = None,
            max_ticks: int = DEFAULT_MAX_TICKS) -> list[dict]:
    """Play every level in order, returning one final state per level."""
    results: list[dict] = []
    for level in range(len(core.LEVELS)):
        results.append(fly(controller, level, seed, max_ticks))
        if results[-1]["status"] != core.LEVEL_COMPLETE and \
                results[-1]["status"] != core.WON:
            break
    return results

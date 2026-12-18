"""Pure game logic for Flappsy.

Everything in this module is a pure function of its arguments: no I/O, no
rendering, no global RNG.  The world is an immutable :class:`World` value and
:func:`step_world` returns the next world instead of mutating one.

All constants come from ``reference.md`` section 4 ("Current Tuning"), which is
the authoritative part of the design document.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from typing import Final

# ---------------------------------------------------------------------------
# World constants (reference.md 4.1)
# ---------------------------------------------------------------------------

BIRD_X: Final[int] = 10
"""Bird's fixed horizontal position (0-based column)."""

PIPE_WIDTH: Final[int] = 4
"""Pipe thickness in columns."""

TICK_RATE: Final[int] = 20
"""Physics ticks per second."""

DT: Final[float] = 1.0 / TICK_RATE
"""Seconds per tick (derived from TICK_RATE)."""

DEFAULT_WIDTH: Final[int] = 80
DEFAULT_HEIGHT: Final[int] = 24
MIN_WIDTH: Final[int] = 50
MIN_HEIGHT: Final[int] = 18

PIPE_MARGIN: Final[int] = 3
"""Minimum cells between a pipe gap and the top/bottom of the usable area."""

SPAWN_OFFSET: Final[int] = 8
"""New pipes are born ``width + SPAWN_OFFSET`` columns off-screen right."""

INITIAL_PIPES: Final[int] = 3
FIRST_PIPE_X_MIN: Final[int] = 40
PIPE_DESPAWN_X: Final[float] = -4.0
CEILING_Y: Final[float] = 1.5
GROUND_MARGIN: Final[int] = 2
"""The floor sits this many rows above the bottom edge."""

DEFAULT_SEED: Final[int] = 0
FIREWORK_SPARKS: Final[int] = 90
FIREWORK_GLYPHS: Final[str] = "*+x\u2022\u2726\u2739@"
MESSAGE_ROTATION_TICKS: Final[int] = 17

# Seed salts, reference.md 4.5 (exact - changing them changes the world).
INITIAL_GAP_SALT: Final[int] = 997
RESPAWN_GAP_SALT: Final[int] = 1009

# ---------------------------------------------------------------------------
# Statuses
# ---------------------------------------------------------------------------

RUNNING: Final[str] = "RUNNING"
PAUSED: Final[str] = "PAUSED"
LEVEL_COMPLETE: Final[str] = "LEVEL_COMPLETE"
GAME_OVER: Final[str] = "GAME_OVER"
WON: Final[str] = "WON"

STATUSES: Final[tuple[str, ...]] = (RUNNING, PAUSED, LEVEL_COMPLETE, GAME_OVER, WON)
"""Frozen worlds: everything except RUNNING and PAUSED stops the clock."""

FROZEN_STATUSES: Final[tuple[str, ...]] = (LEVEL_COMPLETE, GAME_OVER, WON)

# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

FLAP: Final[str] = "FLAP"
NONE: Final[str] = "NONE"
PAUSE: Final[str] = "PAUSE"
RESTART: Final[str] = "RESTART"

ACTIONS: Final[tuple[str, ...]] = (FLAP, NONE, PAUSE, RESTART)


# ---------------------------------------------------------------------------
# Levels (reference.md 4.2)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Level:
    """One level definition.  Values are attributes, never dict keys."""

    name: str
    speed: float
    gravity: float
    flap_velocity: float
    gap: int
    pipe_spacing: int
    pipes_to_clear: int

    @property
    def palette(self) -> str:
        return _PALETTES[LEVELS.index(self)]


_PALETTES: Final[tuple[str, ...]] = ("cyan", "green", "red", "magenta")


LEVELS: Final[tuple[Level, ...]] = (
    Level(
        name="Tutorial Puddle",
        speed=0.72,
        gravity=12.0,
        flap_velocity=-10.0,
        gap=12,
        pipe_spacing=30,
        pipes_to_clear=5,
    ),
    Level(
        name="Suburban Wind Tunnel",
        speed=1.05,
        gravity=18.0,
        flap_velocity=-9.8,
        gap=9,
        pipe_spacing=27,
        pipes_to_clear=7,
    ),
    Level(
        name="Volcano Tax Audit",
        speed=1.35,
        gravity=22.0,
        flap_velocity=-10.8,
        gap=8,
        pipe_spacing=24,
        pipes_to_clear=9,
    ),
    Level(
        name="Neon Bankruptcy",
        speed=1.70,
        gravity=26.0,
        flap_velocity=-11.8,
        gap=7,
        pipe_spacing=21,
        pipes_to_clear=11,
    ),
)


# ---------------------------------------------------------------------------
# Immutable world value objects
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Bird:
    y: float
    velocity: float


@dataclass(frozen=True, slots=True)
class Pipe:
    x: float
    gap_y: float
    scored: bool = False


@dataclass(frozen=True, slots=True)
class World:
    level: int
    seed: int
    tick: int
    bird: Bird
    pipes: tuple[Pipe, ...]
    score: int
    status: str
    width: int
    height: int
    fireworks: tuple[tuple[int, int, str], ...] = ()

    @property
    def definition(self) -> Level:
        return LEVELS[self.level]


# ---------------------------------------------------------------------------
# Size helpers
# ---------------------------------------------------------------------------


def clamp_width(width: int) -> int:
    """Clamp a width to the supported minimum (terminals below it are cropped)."""
    return max(MIN_WIDTH, int(width))


def clamp_height(height: int) -> int:
    return max(MIN_HEIGHT, int(height))


def usable_height(height: int) -> int:
    """Vertical room available for pipes (reference.md 4.1)."""
    return max(10, int(height) - 4)


def gap_bounds(level: Level, height: int) -> tuple[float, float]:
    """Inclusive bounds for a pipe gap centre (reference.md 4.5)."""
    usable = usable_height(height)
    half = level.gap // 2
    low = 3 + half
    high = max(low, usable - PIPE_MARGIN - half)
    return float(low), float(high)


# ---------------------------------------------------------------------------
# World generation (reference.md 4.5)
# ---------------------------------------------------------------------------


def _initial_gap(level_index: int, pipe_index: int, rng: random.Random,
                 level: Level, height: int) -> float:
    """Gap centre for one of the opening pipes.

    Level 0 hand-places the first two pipes ("a fixed rule, not random"), so
    those two never consume a draw from the seeded stream.
    """
    if level_index == 0 and pipe_index == 0:
        return float(usable_height(height) // 2)
    if level_index == 0 and pipe_index == 1:
        return float(2 - usable_height(height) // 2)
    return rng.uniform(*gap_bounds(level, height))


def initial_pipes(level_index: int, seed: int, width: int, height: int) -> tuple[Pipe, ...]:
    """Exactly three opening pipes, the first a runway away from the bird."""
    level = LEVELS[level_index]
    rng = random.Random(seed + level_index * INITIAL_GAP_SALT)
    first_x = float(max(FIRST_PIPE_X_MIN, int(width * 0.60)))
    return tuple(
        Pipe(
            x=first_x + index * level.pipe_spacing,
            gap_y=_initial_gap(level_index, index, rng, level, height),
            scored=False,
        )
        for index in range(INITIAL_PIPES)
    )


def respawn_pipe(level_index: int, seed: int, tick: int, height: int, x: float) -> Pipe:
    """A replacement pipe: gap RNG is seeded per tick (reference.md 4.5)."""
    level = LEVELS[level_index]
    rng = random.Random(level_index * RESPAWN_GAP_SALT + tick)
    return Pipe(x=x, gap_y=rng.uniform(*gap_bounds(level, height)), scored=False)


def make_world(level: int = 0, seed: int | None = None,
               width: int = DEFAULT_WIDTH, height: int = DEFAULT_HEIGHT) -> World:
    """Build a fresh, fully seeded world."""
    level_index = int(level)
    if not 0 <= level_index < len(LEVELS):
        raise ValueError(f"unknown level {level!r}; expected 0..{len(LEVELS) - 1}")
    world_seed = DEFAULT_SEED if seed is None else int(seed)
    width = clamp_width(width)
    height = clamp_height(height)
    return World(
        level=level_index,
        seed=world_seed,
        tick=0,
        bird=Bird(y=height / 2, velocity=0.0),
        pipes=initial_pipes(level_index, world_seed, width, height),
        score=0,
        status=RUNNING,
        width=width,
        height=height,
    )


# ---------------------------------------------------------------------------
# Physics (reference.md 4.3 / 4.4)
# ---------------------------------------------------------------------------


def normalize_action(action: object) -> str:
    """Unknown actions are treated as NONE."""
    if isinstance(action, str):
        candidate = action.strip().upper()
        if candidate in ACTIONS:
            return candidate
    return NONE


def pipe_band(pipe: Pipe, level: Level) -> tuple[float, float]:
    """The vertical band the bird must be inside to pass through a pipe."""
    half = level.gap // 2
    return pipe.gap_y - half, pipe.gap_y + half


def pipe_hits_bird(pipe: Pipe, bird_y: float, level: Level) -> bool:
    """True when the pipe occupies the bird's column and the bird is in the wall."""
    left = int(pipe.x)
    if not left <= BIRD_X <= left + PIPE_WIDTH - 1:
        return False
    low, high = pipe_band(pipe, level)
    return not low <= bird_y <= high


def collides(bird_y: float, pipes: tuple[Pipe, ...], level: Level, height: int) -> bool:
    """Exact collision rules from reference.md 4.4."""
    if bird_y < CEILING_Y:  # ceiling
        return True
    if bird_y >= height - GROUND_MARGIN:  # ground
        return True
    return any(pipe_hits_bird(pipe, bird_y, level) for pipe in pipes)


def fireworks_for_tick(tick: int, width: int, height: int) -> tuple[tuple[int, int, str], ...]:
    """90 spark positions, seeded from the current tick (reference.md 4.5)."""
    rng = random.Random(tick)
    sparks: list[tuple[int, int, str]] = []
    span_x = max(1, int(width) - 2)
    span_y = max(1, int(height) - 4)
    for _ in range(FIREWORK_SPARKS):
        x = 1 + rng.randrange(span_x)
        y = 1 + rng.randrange(span_y)
        sparks.append((x, y, rng.choice(FIREWORK_GLYPHS)))
    return tuple(sparks)


def step_world(world: World, action: str = NONE) -> World:
    """Advance ``world`` by exactly one tick (dt = 1/TICK_RATE).

    Pure: the input world is never mutated.  The tick order matches
    reference.md 4.3 exactly.
    """
    act = normalize_action(action)

    if act == RESTART:
        return make_world(world.level, world.seed, world.width, world.height)

    if act == PAUSE:
        if world.status == RUNNING:
            return replace(world, status=PAUSED)
        if world.status == PAUSED:
            return replace(world, status=RUNNING)
        return world

    if world.status != RUNNING:
        # Frozen worlds never advance: pause and terminal states hold still.
        return world

    level = world.definition

    # 1. Flap is an instantaneous velocity change.
    velocity = level.flap_velocity if act == FLAP else world.bird.velocity

    # 2. Integrate the bird.
    bird_y = world.bird.y + velocity * DT
    velocity = velocity + level.gravity * DT

    tick = world.tick + 1

    # 3. Advance every pipe left.
    moved = [replace(pipe, x=pipe.x - level.speed) for pipe in world.pipes]

    # 4. Replace pipes that have left the board.
    max_x = max((pipe.x for pipe in moved), default=float(world.width + SPAWN_OFFSET))
    pipes: list[Pipe] = []
    replaced = 0
    for pipe in moved:
        if pipe.x < PIPE_DESPAWN_X:
            spawn_x = max(float(world.width + SPAWN_OFFSET),
                          max_x + replaced * level.pipe_spacing)
            pipes.append(respawn_pipe(world.level, world.seed, tick, world.height, spawn_x))
            replaced += 1
        else:
            pipes.append(pipe)

    # 5. Score pipes whose right edge has fully passed the bird.
    score = world.score
    scored: list[Pipe] = []
    for pipe in pipes:
        if not pipe.scored and pipe.x + PIPE_WIDTH - 1 <= BIRD_X:
            pipe = replace(pipe, scored=True)
            score += 1
        scored.append(pipe)
    pipes_tuple = tuple(scored)

    # 6. Collisions.
    status = RUNNING
    if collides(bird_y, pipes_tuple, level, world.height):
        status = GAME_OVER
    # 7. Level completion (only if still alive).
    elif score >= level.pipes_to_clear:
        status = WON if world.level == len(LEVELS) - 1 else LEVEL_COMPLETE

    fireworks: tuple[tuple[int, int, str], ...] = ()
    if status in (LEVEL_COMPLETE, WON):
        fireworks = fireworks_for_tick(tick, world.width, world.height)

    return World(
        level=world.level,
        seed=world.seed,
        tick=tick,
        bird=Bird(y=bird_y, velocity=velocity),
        pipes=pipes_tuple,
        score=score,
        status=status,
        width=world.width,
        height=world.height,
        fireworks=fireworks,
    )


# ---------------------------------------------------------------------------
# Flavour messages (reference.md 6.1)
# ---------------------------------------------------------------------------

MESSAGES: Final[tuple[str, ...]] = (
    "Flap like you mean it.",
    "Gravity is not a suggestion.",
    "That pipe has a family.",
    "Physics: undefeated since forever.",
    "Your wings are made of hope.",
    "Ceilings are for buildings.",
    "One more flap. Famous last words.",
    "The gap is a rumour.",
    "Momentum is a cruel friend.",
    "Blame the wind tunnel.",
    "The tax man audits your flaps.",
    "Bankruptcy is neon this season.",
    "Somewhere, a bird is laughing.",
    "Threading needles is a hobby.",
    "Down is the default.",
    "Commitment issues, vertically.",
    "The floor is very patient.",
    "Timing is everything, they said.",
    "This is fine. Probably.",
    "Wings: optional. Nerve: required.",
)


def message_for_tick(tick: int) -> str:
    """Message rotation: a new message every 17 ticks, cycling through 20."""
    return MESSAGES[(max(0, int(tick)) // MESSAGE_ROTATION_TICKS) % len(MESSAGES)]


# ---------------------------------------------------------------------------
# State projection
# ---------------------------------------------------------------------------


def state_dict(world: World) -> dict:
    """Public, plain-dict projection of a world — exactly the contract shape.

    ``{"bird": {"y", "velocity"}, "pipes": [{"x", "gap_y", "scored"}],
    "score", "status", "tick", "level", "width", "height"}``

    Fresh containers every call: callers may mutate the result without
    touching the game state.  Derived extras (flavour message, fireworks,
    level name) are available from the controller and are recomputable from
    ``tick`` / ``level`` / ``status`` alone.
    """
    return {
        "bird": {"y": world.bird.y, "velocity": world.bird.velocity},
        "pipes": [
            {"x": pipe.x, "gap_y": pipe.gap_y, "scored": pipe.scored}
            for pipe in world.pipes
        ],
        "score": world.score,
        "status": world.status,
        "tick": world.tick,
        "level": world.level,
        "width": world.width,
        "height": world.height,
    }

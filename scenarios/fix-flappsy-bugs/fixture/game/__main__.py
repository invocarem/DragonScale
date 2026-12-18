"""``python3 -m game`` — Flappsy's entry point.

Two modes:

* interactive (default): a keyboard session on the real terminal, driven by
  :class:`game.controller.GameController` — the same object tests and the
  autopilot use;
* ``--demo``: the autopilot plays (watch it thread the pipes);
* ``--headless --ticks N``: no terminal needed, prints frames for automation.

Controls (interactive/demo):
    Space / W / Up    flap
    P                 pause / resume
    R                 restart current level
    Enter             advance after a completed level
    M                 mute (BEL cues)
    A                 toggle ASCII/Unicode glyphs
    Q / Ctrl-C        quit
"""

from __future__ import annotations

import argparse
import sys
from typing import Sequence

from . import autopilot, core, terminal
from .controller import DEMO_BEAM, GameController


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m game",
        description="Flappsy - a deterministic terminal flappy-bird.",
        epilog="Controls: Space/W/Up flap | P pause | R restart | "
               "Enter next level | M mute | A ascii | Q quit",
    )
    parser.add_argument("--level", type=int, default=0,
                        choices=range(len(core.LEVELS)),
                        help="starting level (0-3, default 0)")
    parser.add_argument("--seed", type=int, default=core.DEFAULT_SEED,
                        help="world seed (same seed -> identical world)")
    parser.add_argument("--speed", type=float, default=1.0,
                        help="playback pacing factor (never changes physics)")
    parser.add_argument("--demo", action="store_true",
                        help="let the autopilot play")
    parser.add_argument("--ascii", action="store_true",
                        help="force the ASCII glyph fallback")
    parser.add_argument("--no-color", action="store_true",
                        help="disable ANSI colour")
    parser.add_argument("--sound", action="store_true",
                        help="enable BEL audio cues (off by default)")
    parser.add_argument("--headless", action="store_true",
                        help="print frames instead of driving a terminal")
    parser.add_argument("--ticks", type=int, default=0,
                        help="with --headless: number of ticks to simulate")
    parser.add_argument("--every", type=int, default=1,
                        help="with --headless: print every Nth frame")
    parser.add_argument("--width", type=int, default=None,
                        help="override the viewport width (default: terminal)")
    parser.add_argument("--height", type=int, default=None,
                        help="override the viewport height (default: terminal)")
    return parser


def make_controller(args: argparse.Namespace) -> GameController:
    width, height = args.width, args.height
    if width is None or height is None:
        detected_w, detected_h = terminal.terminal_size()
        width = detected_w if width is None else width
        height = detected_h if height is None else height
    return GameController(
        level=args.level,
        seed=args.seed,
        width=width,
        height=height,
        unicode=not args.ascii,
        color=not args.no_color and terminal.supports_color(sys.stdout),
        muted=not args.sound,
    )


def run_headless(controller: GameController, ticks: int, every: int = 1,
                 autopilot_mode: bool = False) -> int:
    """Advance ``ticks`` ticks with no keyboard and print frames.

    Time is driven purely by ``step()``, so this doubles as proof that the
    world advances without a key press.  With ``autopilot_mode`` the demo
    driver picks the actions instead of the (absent) keyboard.
    """
    every = max(1, int(every))
    print(controller.render())
    for tick in range(1, max(0, int(ticks)) + 1):
        state = controller.state()
        action = core.NONE
        if autopilot_mode:
            if state["status"] == core.LEVEL_COMPLETE:
                controller.next_level()
                state = controller.state()
            if state["status"] == core.RUNNING:
                action = autopilot.choose_action(state, beam=DEMO_BEAM)
        controller.step(action)
        if tick % every == 0:
            print(controller.render())
    final = controller.state()
    print("# status={status} tick={tick} score={score} y={y:.3f}".format(
        status=final["status"], tick=final["tick"], score=final["score"],
        y=final["bird"]["y"]))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    controller = make_controller(args)
    controller.set_speed(args.speed)

    if args.headless:
        ticks = args.ticks or core.TICK_RATE * 5
        return run_headless(controller, ticks, args.every,
                            autopilot_mode=args.demo)

    if args.demo:
        controller.play(demo=True)
    else:
        controller.play()
    return 0


if __name__ == "__main__":  # pragma: no cover - module entry point
    sys.exit(main())

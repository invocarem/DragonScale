"""Flappsy — a deterministic terminal flappy-bird game."""

from __future__ import annotations

from .controller import GameController
from .core import LEVELS, World

__version__ = "2.4.0"

__all__ = ["core", "controller", "render", "GameController", "LEVELS", "World",
           "__version__"]

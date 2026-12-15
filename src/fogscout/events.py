"""Names of the events the game fires by itself.

The list follows the "Predefined events" sections of the EventWML page on
the Wesnoth wiki and the names the engine fires in its source code. Any
other name is a custom event, which only runs when something fires it with
``[fire_event]`` or from Lua.
"""

from __future__ import annotations

import difflib
import re
from typing import Iterable, Optional, Set

#: Fixed names, written with underscores (the game treats spaces and
#: underscores in event names as the same).
BUILTIN = frozenset({
    # Without filters
    "preload", "prestart", "start", "new_turn", "turn_end", "side_turn",
    "ai_turn", "turn_refresh", "side_turn_end", "time_over",
    "enemies_defeated", "local_victory", "local_defeat", "victory", "defeat",
    "scenario_end",
    # With filters
    "moveto", "sighted", "enter_hex", "exit_hex", "pre_attack", "attack",
    "attack_end", "attacker_hits", "attacker_misses", "defender_hits",
    "defender_misses", "unit_hits", "unit_misses", "petrified",
    "last_breath", "die", "capture", "recruit", "prerecruit", "recall",
    "prerecall", "advance", "pre_advance", "post_advance", "select",
    "unit_placed",
})

#: Names with a side or turn number in them, and "menu item <id>".
_PATTERNS = [
    re.compile(r"^turn_\d+(_end|_refresh)?$"),
    re.compile(r"^side_\d+_turn(_\d+)?(_end|_refresh)?$"),
    re.compile(r"^side_turn_\d+(_end|_refresh)?$"),
    re.compile(r"^menu_item_.+$"),
]


def standardize(name: str) -> str:
    """The game's own normalisation: trim, then spaces become underscores."""
    return name.strip().replace(" ", "_")


def is_builtin(name: str) -> bool:
    name = standardize(name)
    return name in BUILTIN or any(p.match(name) for p in _PATTERNS)


def split_names(value: str) -> Iterable[str]:
    for part in value.split(","):
        part = part.strip()
        if part:
            yield part


def suggestion(name: str, custom: Set[str]) -> Optional[str]:
    """The built-in name ``name`` was probably meant to be, if any."""
    std = standardize(name)
    # Wrong case is a typo the game won't forgive: "Start", "Die".
    if std.lower() in BUILTIN and std not in BUILTIN:
        return std.lower()
    # "turn2", "side2 turn", "turn_2_ends"...
    collapsed = re.sub(r"(\d+)", r"_\1_", std.lower()).replace("__", "_").strip("_")
    if collapsed != std and is_builtin(collapsed):
        return collapsed
    match = difflib.get_close_matches(std, sorted(BUILTIN), n=1, cutoff=0.8)
    if match and match[0] not in custom:
        return match[0]
    return None

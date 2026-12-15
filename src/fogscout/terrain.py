"""Terrain definitions, read from a Wesnoth install at run time.

fogscout ships no game data. To check terrain codes it reads
``data/core/terrain.cfg`` from the user's own copy of Wesnoth, plus any
``[terrain_type]`` an add-on defines itself.
"""

from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Set

from . import wml

_COMMON_DATA_DIRS = [
    "/usr/share/wesnoth/data",
    "/usr/share/games/wesnoth/*/data",
    "/usr/share/games/wesnoth/data",
    "/usr/local/share/wesnoth/data",
    "/usr/local/share/games/wesnoth/*/data",
    "/app/share/wesnoth/data",  # inside the Flatpak
    "/var/lib/flatpak/app/org.wesnoth.Wesnoth/current/active/files/share/wesnoth/data",
    "~/.local/share/flatpak/app/org.wesnoth.Wesnoth/current/active/files/share/wesnoth/data",
    "~/.local/share/Steam/steamapps/common/wesnoth/data",
    "~/.steam/steam/steamapps/common/wesnoth/data",
    "/Applications/Wesnoth*.app/Contents/Resources/data",
    "~/Library/Application Support/Steam/steamapps/common/wesnoth/"
    "The Battle for Wesnoth.app/Contents/Resources/data",
    "C:/Program Files/Wesnoth*/data",
    "C:/Program Files (x86)/Wesnoth*/data",
    "C:/Program Files (x86)/Steam/steamapps/common/wesnoth/data",
]


def is_data_dir(path: str) -> bool:
    return os.path.isfile(os.path.join(path, "core", "terrain.cfg"))


def data_dir_above(path: str) -> Optional[str]:
    """If ``path`` is inside a Wesnoth data directory (as with mainline
    content), return that directory."""
    current = os.path.abspath(path)
    while True:
        if os.path.basename(current) == "data" and is_data_dir(current):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent


def find_data_dir(explicit: Optional[str], scanned: Iterable[str]) -> Optional[str]:
    """Find the Wesnoth data directory: the one given, then $WESNOTH_DATA_DIR,
    then one the scanned files are inside, then common install places."""
    candidates: List[str] = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("WESNOTH_DATA_DIR")
    if env:
        candidates.append(env)
    for path in candidates:
        for option in (path, os.path.join(path, "data")):
            if is_data_dir(option):
                return os.path.abspath(option)
    if explicit or env:
        return None
    for path in scanned:
        found = data_dir_above(path)
        if found:
            return found
    for pattern in _COMMON_DATA_DIRS:
        for option in sorted(glob.glob(os.path.expanduser(pattern)), reverse=True):
            if is_data_dir(option):
                return os.path.abspath(option)
    return None


@dataclass
class TerrainSet:
    codes: Set[str] = field(default_factory=set)
    keeps: Set[str] = field(default_factory=set)  # recruit_from=yes
    castles: Set[str] = field(default_factory=set)  # recruit_onto=yes
    # Codes built by a macro, such as "^Vj{ID}": any text can stand for the
    # macro part.
    patterns: List["re.Pattern[str]"] = field(default_factory=list)

    def add_from(self, document: wml.Document) -> None:
        nodes = list(document.root.walk())
        for body in document.macros.values():
            nodes.extend(body.walk())
        for node in nodes:
            if node.tag != "terrain_type":
                continue
            value = node.get("string")
            if value is None:
                continue
            code = value.text.strip()
            if "{" in code:
                parts = re.split(r"\{[^{}]*\}", code)
                if any(parts):
                    self.patterns.append(re.compile(
                        "^" + ".+".join(re.escape(p) for p in parts) + "$"))
                continue
            if value.dynamic:
                continue
            self.codes.add(code)
            if node.text("recruit_from") in ("yes", "true"):
                self.keeps.add(code)
            if node.text("recruit_onto") in ("yes", "true"):
                self.castles.add(code)

    def _defined(self, code: str) -> bool:
        return code in self.codes or any(p.match(code) for p in self.patterns)

    def known(self, code: str) -> bool:
        """Whether the game would accept this code: defined as a whole, or
        as a defined base plus a defined overlay."""
        if self._defined(code):
            return True
        if "^" in code:
            base, overlay = code.split("^", 1)
            return self._defined(base) and self._defined("^" + overlay)
        return False

    def _layer_set(self, code: str, layers: Set[str]) -> bool:
        if code in layers:
            return True
        base, _, overlay = code.partition("^")
        return base in layers or (overlay != "" and "^" + overlay in layers)

    def is_keep(self, code: str) -> bool:
        return self._layer_set(code, self.keeps)

    def is_castle(self, code: str) -> bool:
        return self._layer_set(code, self.castles)


def load(data_dir: str) -> TerrainSet:
    """Read the terrain types the game always loads: data/core/terrain.cfg
    and the internal add-ons under data/internal/."""
    terrain = TerrainSet()
    terrain.add_from(wml.parse_file(os.path.join(data_dir, "core", "terrain.cfg")))
    internal = os.path.join(data_dir, "internal")
    for dirpath, _dirs, files in os.walk(internal):
        for name in sorted(files):
            if name.endswith(".cfg"):
                try:
                    terrain.add_from(wml.parse_file(os.path.join(dirpath, name)))
                except (OSError, wml.WMLError):
                    continue
    return terrain


def guess_is_keep(code: str) -> bool:
    """Without game data: keeps' base codes start with K (Kh, Ke, Kud...)."""
    return code.split("^", 1)[0][:1] == "K" or "^K" in code


def guess_is_castle(code: str) -> bool:
    return guess_is_keep(code) or code.split("^", 1)[0][:1] == "C" or "^C" in code

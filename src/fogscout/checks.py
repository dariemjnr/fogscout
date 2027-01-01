"""The checks, and the code that runs them over a set of files."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple

from . import events, maps, terrain, wml

SCENARIO_TAGS = ("scenario", "multiplayer", "test", "tutorial")


@dataclass(frozen=True)
class Check:
    name: str
    severity: str  # "error" (the game fails) or "warning" (likely a mistake)
    summary: str


CHECKS = [
    Check("wml-syntax", "error",
          "A .cfg file whose tags don't balance or whose strings aren't closed."),
    Check("map-not-rectangular", "error",
          "A map whose rows have different numbers of hexes. The game refuses to load it."),
    Check("bad-terrain-code", "error",
          "A hex with an empty or malformed terrain code."),
    Check("unknown-terrain", "error",
          "A terrain code the game doesn't define (needs the game's data). "
          "The game refuses to load the map."),
    Check("duplicate-start", "warning",
          "The same starting position is placed on two hexes. The game keeps only one."),
    Check("keep-without-castle", "warning",
          "A starting position on a keep with no castle hex next to it, so "
          "that leader can't recruit there."),
    Check("missing-map-file", "error",
          "map_file= names a map that can't be found."),
    Check("side-order", "error",
          "A [side] whose side= doesn't match its place in the scenario. "
          "The game refuses to load it (\"Invalid side definition\")."),
    Check("side-without-start", "warning",
          "A side with a leader but no place to put it: no x,y and no matching "
          "starting position on the map. The leader ends up on the recall list."),
    Check("unknown-event", "warning",
          "An [event] name the game never fires and nothing here fires, that "
          "looks like a misspelled built-in event."),
    Check("fired-event-without-handler", "warning",
          "A [fire_event] name with no matching [event] handler and no built-in "
          "event of that name."),
]
CHECKS_BY_NAME = {c.name: c for c in CHECKS}


@dataclass
class Finding:
    path: str
    line: int
    column: int
    check: str
    message: str

    @property
    def severity(self) -> str:
        return CHECKS_BY_NAME[self.check].severity

    def sort_key(self) -> Tuple[str, int, int, str]:
        return (self.path, self.line, self.column, self.check)


@dataclass
class Options:
    data_dir: Optional[str] = None
    disabled: Set[str] = field(default_factory=set)


_LUA_FIRE = [
    re.compile(r"""(?:fire_event|game_events\.fire|wesnoth\.fire)\s*\(\s*["']([^"'\n]+)["']"""),
    re.compile(r"""fire_event["']?\s*[,\]]?\s*\{[^}]*?\bname\s*=\s*["']([^"'\n]+)["']"""),
]
_LUA_ADD_EVENT = re.compile(r"""(?:game_events\.add|add_event_handler)\b""")
_WML_FIRE_BLOCK = re.compile(r"\[fire_event\](.*?)\[/fire_event\]", re.S)
_WML_NAME = re.compile(r"""^[ \t]*name[ \t]*=[ \t]*_?[ \t]*"?([^"\n#]+)""", re.M)


def find_files(paths: Iterable[str]) -> Tuple[List[str], List[str], List[str]]:
    """Return (.cfg files, .map files, .lua files) under the given paths."""
    cfgs: List[str] = []
    map_files: List[str] = []
    luas: List[str] = []
    for path in paths:
        if os.path.isfile(path):
            _sort_file(path, cfgs, map_files, luas, explicit=True)
            continue
        for dirpath, dirnames, filenames in os.walk(path):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            for name in sorted(filenames):
                _sort_file(os.path.join(dirpath, name), cfgs, map_files, luas, explicit=False)
    return cfgs, map_files, luas


def _sort_file(path: str, cfgs: List[str], map_files: List[str], luas: List[str],
               explicit: bool) -> None:
    lower = path.lower()
    if lower.endswith(".cfg"):
        cfgs.append(path)
    elif lower.endswith(".map"):
        map_files.append(path)
    elif lower.endswith(".lua"):
        luas.append(path)
    elif explicit:
        cfgs.append(path)


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace", newline="") as handle:
        return handle.read().replace("\r\n", "\n")


class Project:
    """All the files being checked, and what they say about each other."""

    def __init__(self, paths: List[str], options: Options):
        self.options = options
        self.findings: List[Finding] = []
        self.cfg_paths, self.map_paths, self.lua_paths = find_files(paths)
        self.data_dir = terrain.find_data_dir(options.data_dir, paths)
        self.terrain: Optional[terrain.TerrainSet] = None
        if self.data_dir:
            try:
                self.terrain = terrain.load(self.data_dir)
            except (OSError, wml.WMLError):
                self.terrain = None
        self.documents: Dict[str, wml.Document] = {}
        self.texts: Dict[str, str] = {}
        self.map_cache: Dict[str, maps.GameMap] = {}
        self.binary_paths: List[str] = []
        self.addon_dirs: Dict[str, str] = {}
        self.fired: Set[str] = set()
        self.event_handlers: Set[str] = set()
        self.lua_defines_events: bool = False
        # macro name -> index of the argument that is an event name it fires
        self.firing_macros: Dict[str, int] = {"CALL_FUNCTION": 0}

    # -- loading -----------------------------------------------------------

    def load(self) -> None:
        for path in self.cfg_paths:
            text = _read(path)
            self.texts[path] = text
            try:
                self.documents[path] = wml.parse(text, path)
            except wml.WMLError as error:
                self.report(path, error.line, error.column, "wml-syntax", error.message)
        for path in self.lua_paths:
            self.texts[path] = _read(path)
        for path in list(self.cfg_paths) + list(self.map_paths):
            self._note_addon_dirs(path)
        if self.data_dir:
            self._load_core_macros()
        for document in self.documents.values():
            self._collect(document)
        for text in self.texts.values():
            self._collect_fired(text)

    def _note_addon_dirs(self, path: str) -> None:
        current = os.path.dirname(os.path.abspath(path))
        while True:
            if os.path.isfile(os.path.join(current, "_main.cfg")):
                self.addon_dirs.setdefault(os.path.basename(current), current)
            parent = os.path.dirname(current)
            if parent == current:
                return
            current = parent

    def _load_core_macros(self) -> None:
        macro_dir = os.path.join(self.data_dir or "", "core", "macros")
        if not os.path.isdir(macro_dir):
            return
        for name in sorted(os.listdir(macro_dir)):
            if name.endswith(".cfg"):
                try:
                    document = wml.parse_file(os.path.join(macro_dir, name))
                except (OSError, wml.WMLError):
                    continue
                self._collect_firing_macros(document)

    def _collect(self, document: wml.Document) -> None:
        self._collect_firing_macros(document)
        if self.terrain is not None:
            self.terrain.add_from(document)
        for node in self._all_nodes(document):
            if node.tag == "binary_path":
                value = node.get("path")
                if value is not None and not value.dynamic:
                    self.binary_paths.append(value.text.strip().rstrip("/"))
            elif node.tag == "fire_event":
                value = node.get("name")
                if value is not None and not value.dynamic:
                    self.fired.update(events.standardize(n) for n in events.split_names(value.text))
            elif node.tag == "event":
                value = node.get("name")
                if value is not None and not value.dynamic:
                    self.event_handlers.update(
                        events.standardize(n) for n in events.split_names(value.text)
                    )
            for text, _line in node.macros:
                self._collect_macro_call(text)
            for values in node.attrs.values():
                for value in values:
                    if "{" in value.text:
                        for call in re.findall(r"\{[^{}]*\}", value.text):
                            self._collect_macro_call(call)

    def _collect_firing_macros(self, document: wml.Document) -> None:
        for name, body in document.macros.items():
            for node in body.walk():
                if node.tag != "fire_event":
                    continue
                value = node.get("name")
                if value is None:
                    continue
                match = re.fullmatch(r"\{([A-Z0-9_]+)\}", value.text.strip())
                if not match:
                    continue
                params = self._macro_params(document, name)
                if match.group(1) in params:
                    self.firing_macros[name] = params.index(match.group(1))

    def _macro_params(self, document: wml.Document, name: str) -> List[str]:
        text = self.texts.get(document.path)
        if text is None:
            try:
                text = _read(document.path)
            except OSError:
                return []
        match = re.search(r"^[ \t]*#define[ \t]+%s\b([^\n]*)" % re.escape(name), text, re.M)
        return match.group(1).split() if match else []

    def _collect_macro_call(self, text: str) -> None:
        inner = text[1:-1].strip()
        parts = _split_macro_args(inner)
        if not parts:
            return
        index = self.firing_macros.get(parts[0])
        if index is not None and len(parts) > index + 1:
            arg = parts[index + 1].strip('"() ')
            if arg and "{" not in arg and "$" not in arg:
                self.fired.update(events.standardize(n) for n in events.split_names(arg))

    def _collect_fired(self, text: str) -> None:
        if _LUA_ADD_EVENT.search(text):
            self.lua_defines_events = True
        for block in _WML_FIRE_BLOCK.findall(text):
            for name in _WML_NAME.findall(block):
                self.fired.update(events.standardize(n) for n in events.split_names(name))
        for pattern in _LUA_FIRE:
            for name in pattern.findall(text):
                self.fired.update(events.standardize(n) for n in events.split_names(name))
        # Macro calls inside #else branches and other places the tree skips.
        for name, index in self.firing_macros.items():
            for match in re.finditer(r"\{%s\s+([^{}]*)\}" % re.escape(name), text):
                parts = _split_macro_args(match.group(1))
                if len(parts) > index:
                    arg = parts[index].strip('"() ')
                    if arg and "$" not in arg:
                        self.fired.update(events.standardize(n) for n in events.split_names(arg))

    @staticmethod
    def _all_nodes(document: wml.Document) -> Iterable[wml.Node]:
        yield from document.root.walk()
        for body in document.macros.values():
            yield from body.walk()

    # -- reporting -----------------------------------------------------------

    def report(self, path: str, line: int, column: int, check: str, message: str) -> None:
        if check in self.options.disabled:
            return
        document = self.documents.get(path)
        if document is not None:
            ignored = document.suppressed.get(line, set())
            if "*" in ignored or check in ignored:
                return
        self.findings.append(Finding(path, line, column, check, message))

    # -- running -----------------------------------------------------------

    def run(self) -> List[Finding]:
        self.load()
        for path in self.map_paths:
            game_map = self.read_map_file(path)
            if game_map is not None:
                self.check_map(path, game_map)
        for document in self.documents.values():
            self.check_events(document)
            self.check_fired_events(document)
            for node in document.root.children:
                if node.tag in SCENARIO_TAGS:
                    self.check_scenario(document, node)
        self.findings.sort(key=Finding.sort_key)
        return self.findings

    def read_map_file(self, path: str) -> Optional[maps.GameMap]:
        if path not in self.map_cache:
            try:
                self.map_cache[path] = maps.parse_map(_read(path))
            except OSError:
                return None
        return self.map_cache[path]

    # -- map checks ------------------------------------------------------------

    def check_map(self, path: str, game_map: maps.GameMap) -> None:
        for problem in game_map.problems:
            self.report(path, problem.line, problem.column, problem.check, problem.message)
        if self.terrain is not None:
            reported: Set[str] = set()
            for cell in game_map.cells():
                if cell.code and not self.terrain.known(cell.code) and cell.code not in reported:
                    reported.add(cell.code)
                    if any(p.line == cell.line and p.column == cell.column for p in game_map.problems):
                        continue
                    self.report(path, cell.line, cell.column, "unknown-terrain",
                                "terrain code %r is not defined by the game or "
                                "this add-on; the game will refuse to load this map"
                                % cell.code)
        if not game_map.rectangular:
            return
        for label, cells in game_map.starts.items():
            for cell in cells[1:]:
                first = cells[0]
                self.report(path, cell.line, cell.column, "duplicate-start",
                            "starting position %r is also at %d,%d (line %d); the "
                            "game keeps only one of them" % (label, first.x, first.y, first.line))
        is_keep = self.terrain.is_keep if self.terrain else terrain.guess_is_keep
        is_castle = self.terrain.is_castle if self.terrain else terrain.guess_is_castle
        for label, cells in game_map.starts.items():
            if not label.isdigit():
                continue
            for cell in cells:
                if not is_keep(cell.code):
                    continue
                if not any(is_castle(n.code) for n in game_map.neighbours(cell)):
                    self.report(path, cell.line, cell.column, "keep-without-castle",
                                "side %s starts on a keep (%s) at %d,%d with no castle "
                                "next to it, so its leader can't recruit there"
                                % (label, cell.code, cell.x, cell.y))

    # -- scenario checks ---------------------------------------------------------

    def check_scenario(self, document: wml.Document, scenario: wml.Node) -> None:
        game_map, map_known = self.scenario_map(document, scenario)
        sides = [n for n in scenario.children if n.tag == "side" and not n.merge]
        self.check_side_order(document, scenario, sides)
        if game_map is not None and map_known and game_map.rectangular:
            self.check_side_starts(document, scenario, sides, game_map)

    def scenario_map(self, document: wml.Document,
                     scenario: wml.Node) -> Tuple[Optional[maps.GameMap], bool]:
        """The scenario's map, and whether we're sure it is the one used."""
        data = scenario.get("map_data")
        if data is not None:
            if not data.dynamic:
                game_map = maps.parse_map(data.text, first_line=data.line)
                self.check_map(document.path, game_map)
                return game_map, not scenario.conditional
            include = re.fullmatch(r"\s*\{([^{}\s]+)\}\s*", data.text)
            if include:
                path = self.resolve_include(include.group(1), document.path)
                if path:
                    return self.read_map_file(path), not scenario.conditional
            return None, False
        value = scenario.get("map_file")
        if value is None or value.dynamic:
            return None, False
        name = value.text.strip()
        if not name:
            return None, False
        found, tried = self.resolve_map_file(name, document.path)
        if found:
            return self.read_map_file(found), len(scenario.attrs["map_file"]) == 1
        if tried:
            self.report(document.path, value.line, value.column, "missing-map-file",
                        "map_file=%s not found (looked in %s)"
                        % (name, ", ".join(_short(t) for t in tried)))
        return None, False

    def resolve_map_file(self, name: str, from_path: str) -> Tuple[Optional[str], List[str]]:
        """Find a map the way the game does: relative to the data directory,
        then in the maps/ folder of each [binary_path]. Returns the file
        found (or None) and the places looked in."""
        tried: List[str] = []
        if name.startswith("~"):
            path = self.userdata_path(name[1:])
            if path is None:
                return None, []
            tried.append(path)
            return (path if os.path.isfile(path) else None), tried
        name = name.lstrip("/")
        if self.data_dir:
            tried.append(os.path.join(self.data_dir, name))
        for binary_path in self.binary_paths:
            folder = self.game_path_to_dir(binary_path)
            if folder:
                tried.append(os.path.join(folder, "maps", name))
        addon = self.addon_root(from_path)
        if addon:
            tried.append(os.path.join(addon, "maps", name))
        tried = list(dict.fromkeys(os.path.normpath(t) for t in tried))
        for path in tried:
            if os.path.isfile(path):
                return path, tried
        return None, tried

    def resolve_include(self, name: str, from_path: str) -> Optional[str]:
        if name.startswith("~"):
            path = self.userdata_path(name[1:])
        elif name.startswith("./"):
            path = os.path.join(os.path.dirname(from_path), name[2:])
        elif self.data_dir:
            path = os.path.join(self.data_dir, name)
        else:
            path = None
        return path if path and os.path.isfile(path) else None

    def userdata_path(self, rest: str) -> Optional[str]:
        """Map "add-ons/Name/..." (under the user data folder) to a scanned
        add-on folder, if it is one we know."""
        parts = rest.lstrip("/").split("/")
        if len(parts) >= 2 and parts[0] == "add-ons" and parts[1] in self.addon_dirs:
            return os.path.join(self.addon_dirs[parts[1]], *parts[2:])
        return None

    def game_path_to_dir(self, game_path: str) -> Optional[str]:
        """Map a [binary_path] path= (relative to the game's data folder,
        e.g. data/add-ons/Name) to a folder on disk."""
        path = game_path.lstrip("/")
        if path.startswith("data/"):
            path = path[len("data/"):]
        parts = path.split("/")
        if len(parts) >= 2 and parts[0] == "add-ons" and parts[1] in self.addon_dirs:
            return os.path.join(self.addon_dirs[parts[1]], *parts[2:])
        if self.data_dir:
            return os.path.join(self.data_dir, path)
        return None

    def addon_root(self, path: str) -> Optional[str]:
        current = os.path.dirname(os.path.abspath(path))
        while True:
            if os.path.isfile(os.path.join(current, "_main.cfg")):
                return current
            parent = os.path.dirname(current)
            if parent == current:
                return None
            current = parent

    def check_side_order(self, document: wml.Document, scenario: wml.Node,
                         sides: List[wml.Node]) -> None:
        if any(side.conditional for side in sides):
            return
        last_side_line = sides[-1].line if sides else 0
        # A macro call before the last [side] might add sides of its own.
        if any(line < last_side_line and _may_add_sides(text) for text, line in scenario.macros):
            return
        for position, side in enumerate(sides, start=1):
            value = side.get("side")
            if value is None or value.dynamic:
                continue
            try:
                number = int(value.text.strip())
            except ValueError:
                continue
            if number != position:
                self.report(document.path, value.line, value.column, "side-order",
                            "this is [side] number %d in the scenario but it says "
                            "side=%d; sides must be listed in order, and the game "
                            "refuses to load the scenario (\"Invalid side definition\")"
                            % (position, number))

    def check_side_starts(self, document: wml.Document, scenario: wml.Node,
                          sides: List[wml.Node], game_map: maps.GameMap) -> None:
        if any(side.conditional for side in sides):
            return
        for position, side in enumerate(sides, start=1):
            number = position
            value = side.get("side")
            if value is not None and not value.dynamic and value.text.strip().isdigit():
                number = int(value.text.strip())
            if side.text("no_leader") in ("yes", "true") or side.macros:
                continue
            leader = None
            if side.text("type") and not side.get("type").dynamic:
                leader = side
            for child in side.child_list("leader"):
                if child.text("type") and not child.conditional:
                    leader = child
            if leader is None:
                continue
            if leader.has("x") or leader.has("y") or leader.has("location_id") or leader.macros:
                continue
            if str(number) in game_map.starts:
                continue
            self.report(document.path, leader.line, leader.column, "side-without-start",
                        "side %d has a leader but the map has no starting position %d "
                        "and the leader has no x,y; the leader will be put on the "
                        "recall list instead of the map" % (number, number))

    # -- events ------------------------------------------------------------------

    def check_events(self, document: wml.Document) -> None:
        for node in self._all_nodes(document):
            if node.tag != "event":
                continue
            value = node.get("name")
            if value is None or value.dynamic:
                continue
            for name in events.split_names(value.text):
                if events.is_builtin(name) or events.standardize(name) in self.fired:
                    continue
                better = events.suggestion(name, self.fired)
                if better is None:
                    continue
                self.report(document.path, value.line, value.column, "unknown-event",
                            "the game never fires an event called %r and nothing "
                            "here fires it with [fire_event]; did you mean %r?"
                            % (name, better.replace("_", " ")))

    def check_fired_events(self, document: wml.Document) -> None:
        if self.lua_defines_events:
            return
        for node in self._all_nodes(document):
            if node.tag != "fire_event":
                continue
            value = node.get("name")
            if value is None or value.dynamic:
                continue
            if "{" in value.text or "$" in value.text:
                continue
            for name in events.split_names(value.text):
                if events.is_builtin(name) or events.standardize(name) in self.event_handlers:
                    continue
                better = events.suggestion(name, self.event_handlers)
                if better is not None:
                    message = (
                        "nothing handles an event called %r and it isn't a built-in "
                        "event; did you mean %r?" % (name, better.replace("_", " "))
                    )
                else:
                    message = (
                        "nothing handles an event called %r and it isn't a built-in event"
                        % (name,)
                    )
                self.report(document.path, value.line, value.column, "fired-event-without-handler",
                            message)


def _may_add_sides(macro_text: str) -> bool:
    name = macro_text[1:].split(None, 1)[0] if len(macro_text) > 1 else ""
    return "SIDE" in name.upper() or "PLAYER" in name.upper()


def _split_macro_args(text: str) -> List[str]:
    """Split "NAME arg1 (arg 2) "arg 3"" into its words, keeping
    parenthesised and quoted arguments whole."""
    args: List[str] = []
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        start = i
        if text[i] == "(":
            depth = 0
            while i < n:
                if text[i] == "(":
                    depth += 1
                elif text[i] == ")":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
        elif text[i] == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 1
            i += 1
        elif text[i] == "{":
            depth = 0
            while i < n:
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
        else:
            while i < n and not text[i].isspace():
                i += 1
        args.append(text[start:i])
    return args


def _short(path: str) -> str:
    try:
        relative = os.path.relpath(path)
    except ValueError:
        return path
    return relative if not relative.startswith(".." + os.sep + "..") else path


def check_paths(paths: List[str], options: Optional[Options] = None) -> Tuple[Project, List[Finding]]:
    project = Project(paths, options or Options())
    return project, project.run()

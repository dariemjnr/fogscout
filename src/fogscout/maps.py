"""Reading Wesnoth map data (the contents of .map files and map_data=)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Tuple

#: Width of the border around every Wesnoth map, in hexes. The border is
#: stored in the map data but is not part of the playable area.
BORDER = 1



@dataclass
class Cell:
    code: str  # terrain code without starting positions, e.g. "Gg^Ve"
    row: int  # 0-based row in the map data, border included
    col: int  # 0-based column in the map data, border included
    line: int  # line in the file, 1-based
    column: int  # character column in the file, 1-based
    labels: List[str] = field(default_factory=list)  # starting positions

    @property
    def x(self) -> int:
        """Game x coordinate (1-based, as shown in the game and editor)."""
        return self.col - BORDER + 1

    @property
    def y(self) -> int:
        return self.row - BORDER + 1

    @property
    def base(self) -> str:
        return self.code.split("^", 1)[0]

    @property
    def overlay(self) -> str:
        return "^" + self.code.split("^", 1)[1] if "^" in self.code else ""


@dataclass
class MapProblem:
    check: str
    message: str
    line: int
    column: int = 1


@dataclass
class GameMap:
    rows: List[List[Cell]]
    problems: List[MapProblem]
    # starting position label -> cells where it is defined, in file order
    starts: Dict[str, List[Cell]]

    @property
    def rectangular(self) -> bool:
        return not any(p.check == "map-not-rectangular" for p in self.problems)

    def cells(self) -> Iterator[Cell]:
        for row in self.rows:
            yield from row

    def at(self, row: int, col: int) -> Optional[Cell]:
        if 0 <= row < len(self.rows) and 0 <= col < len(self.rows[row]):
            return self.rows[row][col]
        return None

    def neighbours(self, cell: Cell) -> List[Cell]:
        """The up to six hexes next to a cell.

        Wesnoth uses columns of hexes where every odd column (counting the
        game's 0-based x, which starts after the border) sits half a hex
        lower than its neighbours.
        """
        gx = cell.col - BORDER  # game x, 0-based
        r, c = cell.row, cell.col
        if gx % 2:  # odd column: shifted down
            offsets = [(-1, 0), (1, 0), (0, -1), (1, -1), (0, 1), (1, 1)]
        else:
            offsets = [(-1, 0), (1, 0), (-1, -1), (0, -1), (-1, 1), (0, 1)]
        result = []
        for dr, dc in offsets:
            other = self.at(r + dr, c + dc)
            if other is not None:
                result.append(other)
        return result


def strip_legacy_header(text: str) -> Tuple[str, int]:
    """Remove the header old maps had (border_size=, usage=), the same way
    the game does. Returns the map text and the number of lines removed."""
    header_end = text.find("\n\n")
    comma = text.find(",")
    if header_end == -1 or (comma != -1 and comma < header_end):
        return text, 0
    return text[header_end + 2:], text[:header_end + 2].count("\n")


def parse_map(text: str, first_line: int = 1) -> GameMap:
    """Read map data. ``first_line`` is the line in the file where the data
    starts, so that problems point at the right place."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text, header_lines = strip_legacy_header(text)
    line_no = first_line + header_lines
    # The game skips blank lines before and between rows.
    rows: List[List[Cell]] = []
    problems: List[MapProblem] = []
    starts: Dict[str, List[Cell]] = {}
    for raw_line in text.split("\n"):
        if raw_line.strip() == "":
            line_no += 1
            continue
        row_index = len(rows)
        row: List[Cell] = []
        offset = 0
        for col_index, chunk in enumerate(raw_line.split(",")):
            if chunk.strip():
                column = offset + (len(chunk) - len(chunk.lstrip())) + 1
            else:
                column = offset + 1
            offset += len(chunk) + 1
            parts = chunk.strip().split(" ")
            parts = [p for p in parts if p != ""]
            code = parts[-1] if parts else ""
            labels = parts[:-1]
            cell = Cell(code=code, row=row_index, col=col_index, line=line_no,
                        column=column, labels=labels)
            problem = _code_problem(code)
            if problem:
                problems.append(MapProblem("bad-terrain-code", problem, line_no, column))
            for label in labels:
                starts.setdefault(label, []).append(cell)
            row.append(cell)
        rows.append(row)
        line_no += 1

    if rows:
        width = len(rows[0])
        for row in rows[1:]:
            if len(row) != width:
                first = row[0]
                problems.append(MapProblem(
                    "map-not-rectangular",
                    "row %d has %d hexes but the first row has %d; the game "
                    "will refuse to load this map" % (first.row + 1, len(row), width),
                    first.line, 1))
    return GameMap(rows=rows, problems=problems, starts=starts)


def _code_problem(code: str) -> Optional[str]:
    if code == "":
        return "empty hex: every hex needs a terrain code"
    if code.count("^") > 1:
        return "terrain code %r has more than one '^'" % code
    for layer in code.split("^"):
        if layer == "" and code.startswith("^"):
            continue
        if len(layer) > 4:
            return ("terrain code %r: each part of a code can have at most 4 "
                    "characters" % code)
    return None

"""A small, forgiving reader for WML files.

This is not the game's preprocessor. It reads the text of a ``.cfg`` file
as written, without expanding macros, and builds a tree of tags and
attributes that the checks can look at. Things it cannot know about
(macro calls, ``#ifdef`` branches) are recorded on the nodes so that checks
can stay quiet when the answer depends on them.

How preprocessor directives are handled:

* ``#define`` ... ``#enddef``: the body is read as a separate, lenient
  fragment and kept in ``Document.macros``. Its tags may be unbalanced.
* ``#ifdef``/``#ifndef``/``#ifhave``/``#ifnhave``/``#ifver``/``#ifnver``:
  only the first branch is read into the tree, because each branch usually
  holds a complete alternative (for example a ``[side]`` for each
  difficulty). The ``#else`` branch is kept as text in
  ``Document.skipped`` so that names it mentions can still be collected.
  Nodes read inside a conditional have ``conditional`` set.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Tuple

_IF_DIRECTIVES = ("#ifdef", "#ifndef", "#ifhave", "#ifnhave", "#ifver", "#ifnver")
_IDENT = re.compile(r"[A-Za-z0-9_]+(?:\s*,\s*[A-Za-z0-9_]+)*")
_SUPPRESS = re.compile(r"fogscout\s*:\s*ignore\b([^#\n]*)")


class WMLError(Exception):
    """A problem that stops a file from being read, such as an unclosed tag."""

    def __init__(self, message: str, line: int, column: int = 1):
        super().__init__(message)
        self.message = message
        self.line = line
        self.column = column


@dataclass
class Value:
    """The value of one attribute.

    ``text`` has quotes and translation marks removed and the parts of a
    ``+`` concatenation joined. ``dynamic`` is true when the value contains a
    macro call or a ``$variable``, so its final text is only known in game.
    """

    text: str
    line: int
    column: int
    dynamic: bool = False
    quoted: bool = False


@dataclass
class Node:
    tag: str
    line: int
    column: int = 1
    parent: Optional["Node"] = None
    attrs: Dict[str, List[Value]] = field(default_factory=dict)
    children: List["Node"] = field(default_factory=list)
    # Macro calls that stand where a tag or attribute could be. Each entry is
    # (macro text, line).
    macros: List[Tuple[str, int]] = field(default_factory=list)
    conditional: bool = False
    merge: bool = False  # written as [+tag]

    def get(self, key: str) -> Optional[Value]:
        values = self.attrs.get(key)
        return values[-1] if values else None

    def text(self, key: str, default: str = "") -> str:
        value = self.get(key)
        return value.text if value is not None else default

    def has(self, key: str) -> bool:
        return key in self.attrs

    def child_list(self, tag: str) -> List["Node"]:
        return [c for c in self.children if c.tag == tag]

    def walk(self) -> Iterator["Node"]:
        yield self
        for child in self.children:
            yield from child.walk()

    def ancestors(self) -> Iterator["Node"]:
        node = self.parent
        while node is not None:
            yield node
            node = node.parent


@dataclass
class Document:
    path: str
    root: Node
    macros: Dict[str, Node] = field(default_factory=dict)
    skipped: List[Tuple[int, str]] = field(default_factory=list)
    # line number -> set of check names ignored on that line ("*" for all)
    suppressed: Dict[int, set] = field(default_factory=dict)
    textdomain: Optional[str] = None


class _Reader:
    def __init__(self, text: str, lenient: bool, line_offset: int = 0):
        self.s = text
        self.n = len(text)
        self.i = 0
        self.line = 1 + line_offset
        self.line_start = 0
        self.lenient = lenient
        self.root = Node(tag="", line=1)
        self.stack: List[Node] = [self.root]
        self.cond_depth = 0
        self.macros: Dict[str, Node] = {}
        self.skipped: List[Tuple[int, str]] = []
        self.suppressed: Dict[int, set] = {}
        self.textdomain: Optional[str] = None

    # -- low level helpers -------------------------------------------------

    def col(self) -> int:
        return self.i - self.line_start + 1

    def error(self, message: str, line: Optional[int] = None, column: int = 1) -> WMLError:
        return WMLError(message, line if line is not None else self.line, column)

    def newline(self) -> None:
        # Called with self.i on a "\n".
        self.i += 1
        self.line += 1
        self.line_start = self.i

    def skip_blanks(self) -> None:
        while self.i < self.n and self.s[self.i] in " \t\r":
            self.i += 1

    def rest_of_line(self) -> str:
        end = self.s.find("\n", self.i)
        if end == -1:
            end = self.n
        text = self.s[self.i:end]
        self.i = end
        return text

    def at_line_start(self) -> bool:
        return self.s[self.line_start:self.i].strip(" \t\r") == ""

    # -- comments and directives ------------------------------------------

    def comment(self) -> None:
        line = self.line
        text = self.rest_of_line()
        match = _SUPPRESS.search(text)
        if match:
            names = {w for w in re.split(r"[\s,]+", match.group(1).strip()) if w}
            self.suppressed.setdefault(line, set()).update(names or {"*"})

    def directive(self) -> bool:
        """Handle a preprocessor directive at self.i. Returns False if the
        text is an ordinary comment."""
        word_match = re.match(r"#[a-z]+", self.s[self.i:self.i + 16])
        word = word_match.group(0) if word_match else ""
        if word == "#define":
            self.read_define()
            return True
        if word in _IF_DIRECTIVES:
            self.rest_of_line()
            self.cond_depth += 1
            return True
        if word == "#else":
            self.rest_of_line()
            self.skip_branch()
            return True
        if word == "#endif":
            self.rest_of_line()
            if self.cond_depth > 0:
                self.cond_depth -= 1
            return True
        if word == "#textdomain":
            rest = self.rest_of_line()
            self.textdomain = rest[len("#textdomain"):].strip() or None
            return True
        if word in ("#undef", "#warning", "#error", "#enddef", "#arg", "#endarg", "#po", "#line"):
            self.rest_of_line()
            return True
        return False

    def skip_branch(self) -> None:
        """Skip an #else branch up to its #endif, keeping its text."""
        depth = 0
        start_line = self.line + 1
        chunks = []
        while self.i < self.n:
            if self.s[self.i] == "\n":
                self.newline()
                continue
            line_text = self.rest_of_line()
            stripped = line_text.strip()
            if any(stripped.startswith(d) for d in _IF_DIRECTIVES):
                depth += 1
            elif stripped.startswith("#endif"):
                if depth == 0:
                    if self.cond_depth > 0:
                        self.cond_depth -= 1
                    self.skipped.append((start_line, "\n".join(chunks)))
                    return
                depth -= 1
            chunks.append(line_text)
        self.skipped.append((start_line, "\n".join(chunks)))

    def read_define(self) -> None:
        header_line = self.line
        header = self.rest_of_line()
        parts = header.split()
        name = parts[1] if len(parts) > 1 else ""
        body_start = self.i + 1 if self.i < self.n else self.n
        match = re.compile(r"#enddef\b").search(self.s, body_start)
        body_end = match.start() if match else self.n
        body = self.s[body_start:body_end]
        sub = _Reader(body, lenient=True, line_offset=header_line)
        try:
            sub.run()
        except WMLError:
            pass
        for line, names in sub.suppressed.items():
            self.suppressed.setdefault(line, set()).update(names)
        if name:
            sub.root.tag = "#define " + name
            sub.root.line = header_line
            self.macros[name] = sub.root
        self.macros.update(sub.macros)
        self.skipped.extend(sub.skipped)
        # Move past the body, counting its lines.
        end = match.end() if match else self.n
        while self.i < end:
            if self.s[self.i] == "\n":
                self.newline()
            else:
                self.i += 1

    # -- tokens ------------------------------------------------------------

    def read_quoted(self) -> str:
        """Read a "..." string starting at self.i; doubled quotes are kept as
        one quote. May span lines."""
        assert self.s[self.i] == '"'
        start_line, start_col = self.line, self.col()
        self.i += 1
        out = []
        while True:
            if self.i >= self.n:
                raise self.error("string is never closed", start_line, start_col)
            c = self.s[self.i]
            if c == '"':
                if self.i + 1 < self.n and self.s[self.i + 1] == '"':
                    out.append('"')
                    self.i += 2
                    continue
                self.i += 1
                return "".join(out)
            if c == "\n":
                out.append(c)
                self.newline()
                continue
            out.append(c)
            self.i += 1

    def read_raw(self) -> str:
        """Read a <<...>> string."""
        start_line, start_col = self.line, self.col()
        self.i += 2
        end = self.s.find(">>", self.i)
        if end == -1:
            raise self.error("<< string is never closed", start_line, start_col)
        text = self.s[self.i:end]
        while self.i < end:
            if self.s[self.i] == "\n":
                self.newline()
            else:
                self.i += 1
        self.i = end + 2
        return text

    def read_macro(self) -> str:
        """Read a {...} macro call, with nested braces and quoted strings."""
        start_line, start_col = self.line, self.col()
        start = self.i
        depth = 0
        while self.i < self.n:
            c = self.s[self.i]
            if self.s.startswith("<<", self.i):
                self.read_raw()
            elif c == "{":
                depth += 1
                self.i += 1
            elif c == "}":
                depth -= 1
                self.i += 1
                if depth == 0:
                    return self.s[start:self.i]
            elif c == '"':
                try:
                    self.read_quoted()
                except WMLError:
                    raise self.error("macro call is never closed", start_line, start_col) from None
            elif c == "#":
                self.comment()
            elif c == "\n":
                self.newline()
            else:
                self.i += 1
        raise self.error("macro call is never closed", start_line, start_col)

    def read_value(self) -> Tuple[str, bool, bool]:
        """Read an attribute value up to the end of the line, following "+"
        concatenations. Returns (text, dynamic, quoted)."""
        parts = []
        dynamic = False
        quoted = False
        while True:
            self.skip_blanks()
            if self.i >= self.n:
                break
            c = self.s[self.i]
            if c == "_" and re.match(r"_\s*(\"|<<)", self.s[self.i:self.i + 40]):
                self.i += 1
                self.skip_blanks()
                continue
            if c == '"':
                parts.append(self.read_quoted())
                quoted = True
            elif self.s.startswith("<<", self.i):
                parts.append(self.read_raw())
                quoted = True
            elif c == "{":
                parts.append(self.read_macro())
                dynamic = True
            elif c in "\n#":
                break
            else:
                start = self.i
                while self.i < self.n:
                    ch = self.s[self.i]
                    if ch in '\n#"{' or self.s.startswith("<<", self.i):
                        break
                    if ch == "+" and _concat_follows(self.s, self.i + 1):
                        break
                    self.i += 1
                chunk = self.s[start:self.i]
                followed = self.i < self.n and self.s[self.i] in '"{<'
                parts.append(chunk if followed else chunk.rstrip())
                if not parts[-1] and not followed:
                    parts.pop()
            # Concatenation?
            self.skip_blanks()
            if self.i < self.n and self.s[self.i] == "+":
                self.i += 1
                self.skip_blanks()
                # A "+" at the end of a line continues on the next line.
                while self.i < self.n and self.s[self.i] in "\n#":
                    if self.s[self.i] == "#":
                        self.comment()
                    else:
                        self.newline()
                        self.skip_blanks()
                continue
            if self.i < self.n and self.s[self.i] not in "\n#":
                # Something follows without a "+", e.g. text after a string.
                continue
            break
        text = "".join(parts)
        # The preprocessor expands macros inside quoted strings too.
        if "$" in text or re.search(r"\{[^{}]*\}", text):
            dynamic = True
        return text, dynamic, quoted

    # -- structure -----------------------------------------------------------

    def open_tag(self, name: str, line: int, column: int, merge: bool) -> None:
        node = Node(tag=name, line=line, column=column, parent=self.stack[-1],
                    conditional=self.cond_depth > 0 or self.stack[-1].conditional,
                    merge=merge)
        self.stack[-1].children.append(node)
        self.stack.append(node)

    def close_tag(self, name: str, line: int, column: int) -> None:
        if len(self.stack) == 1:
            if self.lenient:
                return
            raise self.error("[/%s] closes a tag that was never opened" % name, line, column)
        top = self.stack[-1]
        if top.tag != name:
            if self.lenient:
                # Close up to a matching tag if there is one.
                for depth in range(len(self.stack) - 1, 0, -1):
                    if self.stack[depth].tag == name:
                        del self.stack[depth:]
                        return
                return
            raise self.error("[/%s] closes [%s], which was opened on line %d"
                             % (name, top.tag, top.line), line, column)
        self.stack.pop()

    def run(self) -> Node:
        s = self.s
        while self.i < self.n:
            c = s[self.i]
            if c == "\n":
                self.newline()
            elif c in " \t\r":
                self.i += 1
            elif c == "#":
                if self.at_line_start() and self.directive():
                    continue
                self.comment()
            elif c == "[":
                line, column = self.line, self.col()
                end = s.find("]", self.i)
                nl = s.find("\n", self.i)
                if end == -1 or (nl != -1 and nl < end):
                    raise self.error("tag is not closed with ']'", line, column)
                name = s[self.i + 1:end].strip()
                self.i = end + 1
                if name.startswith("/"):
                    self.close_tag(name[1:].strip(), line, column)
                elif name.startswith("+"):
                    self.open_tag(name[1:].strip(), line, column, merge=True)
                else:
                    self.open_tag(name, line, column, merge=False)
            elif c == "{":
                line = self.line
                text = self.read_macro()
                self.stack[-1].macros.append((text, line))
            else:
                match = _IDENT.match(s, self.i)
                if match:
                    after = match.end()
                    while after < self.n and s[after] in " \t":
                        after += 1
                    if after < self.n and s[after] == "=":
                        line, column = self.line, self.col()
                        keys = [k.strip() for k in match.group(0).split(",")]
                        self.i = after + 1
                        text, dynamic, quoted = self.read_value()
                        values = [text] if len(keys) == 1 else _split_values(text, len(keys))
                        node = self.stack[-1]
                        for key, value in zip(keys, values, strict=True):
                            node.attrs.setdefault(key, []).append(
                                Value(value, line, column, dynamic, quoted))
                        continue
                # Anything else (stray text) is skipped to the end of the line.
                self.rest_of_line()
        if len(self.stack) > 1 and not self.lenient:
            top = self.stack[-1]
            raise self.error("[%s] is never closed" % top.tag, top.line, top.column)
        return self.root


def _concat_follows(s: str, i: int) -> bool:
    """True if a "+" just before position i joins two value parts, rather
    than being part of an unquoted value such as "+5"."""
    while i < len(s) and s[i] in " \t\r":
        i += 1
    return i >= len(s) or s[i] in '\n"{_<#'


def _split_values(text: str, count: int) -> List[str]:
    parts = [p.strip() for p in text.split(",")]
    if len(parts) < count:
        parts += [""] * (count - len(parts))
    # Extra commas belong to the last value.
    if len(parts) > count:
        parts = parts[:count - 1] + [",".join(parts[count - 1:])]
    return parts


def parse(text: str, path: str = "<string>") -> Document:
    """Read WML text. Raises WMLError if the tags don't balance."""
    if text.startswith("﻿"):
        text = text[1:]
    reader = _Reader(text, lenient=False)
    root = reader.run()
    return Document(path=path, root=root, macros=reader.macros, skipped=reader.skipped,
                    suppressed=reader.suppressed, textdomain=reader.textdomain)


def parse_file(path: str) -> Document:
    with open(path, encoding="utf-8", errors="replace", newline="") as handle:
        text = handle.read().replace("\r\n", "\n")
    return parse(text, path)

"""Small, dependency-free helpers for reading the subset of PDX script used here.

The game's government requirement blocks use a custom syntax for potential and
possible.  Those blocks are parsed into a small AST so that they can be turned
into normal triggers.  Normal trigger blocks (playable / modification.add) are
kept as raw text instead; that avoids re-serialising operators such as >= or !=.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


class Block:
    """Ordered key/value pairs.  Duplicate keys are deliberately preserved."""

    __slots__ = ("items",)

    def __init__(self, items: list[tuple[str, Any]] | None = None):
        self.items = items or []

    def all(self, key: str) -> list[Any]:
        return [v for k, v in self.items if k.lower() == key.lower()]

    def first(self, key: str, default: Any = None) -> Any:
        for k, v in self.items:
            if k.lower() == key.lower():
                return v
        return default

    def keys(self) -> list[str]:
        return [k for k, _ in self.items]

    def __repr__(self) -> str:
        return f"Block({self.items!r})"


TOKEN_RE = re.compile(r'"(?:\\.|[^"\\])*"|[{}]|<=|>=|!=|[=<>]|[^\s{}=<>!]+')


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text)


class Parser:
    def __init__(self, tokens: list[str]):
        self.t = tokens
        self.i = 0

    def parse_value(self):
        if self.i >= len(self.t):
            return ""
        tok = self.t[self.i]
        if tok == "{":
            self.i += 1
            items = []
            while self.i < len(self.t) and self.t[self.i] != "}":
                k = self.t[self.i]
                self.i += 1
                if self.i < len(self.t) and self.t[self.i] == "=":
                    self.i += 1
                    v = self.parse_value()
                else:
                    v = None
                items.append((k, v))
            if self.i < len(self.t) and self.t[self.i] == "}":
                self.i += 1
            return Block(items)
        self.i += 1
        if len(tok) >= 2 and tok[0] == '"' and tok[-1] == '"':
            return tok[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        return tok

    def parse_block_contents(self) -> Block:
        items = []
        while self.i < len(self.t):
            if self.t[self.i] == "}":
                break
            k = self.t[self.i]
            self.i += 1
            if self.i < len(self.t) and self.t[self.i] == "=":
                self.i += 1
                v = self.parse_value()
            else:
                v = None
            items.append((k, v))
        return Block(items)


def parse_block(body: str) -> Block:
    return Parser(tokenize(body)).parse_block_contents()


def read_text(path: str) -> str:
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "gb18030", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", "replace")


def strip_comments_safe(text: str) -> str:
    """Remove # comments while leaving quoted strings intact."""
    out = []
    i = 0
    in_str = False
    n = len(text)
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
        else:
            if c == '"':
                in_str = True
                out.append(c)
                i += 1
            elif c == "#":
                while i < n and text[i] != "\n":
                    i += 1
            else:
                out.append(c)
                i += 1
    return "".join(out)


def extract_block(text: str, open_pos: int) -> tuple[str, int]:
    """Return the text inside the brace block at/after open_pos, and its end."""
    i = text.find("{", open_pos)
    if i < 0:
        raise ValueError("no opening brace")
    depth = 0
    in_str = False
    j = i
    while j < len(text):
        c = text[j]
        if in_str:
            if c == "\\":
                j += 2
                continue
            if c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return text[i + 1 : j], j + 1
        j += 1
    raise ValueError("unclosed block")


@dataclass
class RawField:
    key: str
    is_block: bool
    value: str  # inner text for a block, unquoted scalar otherwise


def split_top_level_fields(text: str) -> list[RawField]:
    """Read top-level `key = { ... }` and `key = scalar` fields from a body.

    Comparisons and arbitrary normal-trigger syntax inside a block are kept raw.
    """
    fields: list[RawField] = []
    i = 0
    n = len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        if text[i] == "}":
            i += 1
            continue
        start = i
        while i < n and not text[i].isspace() and text[i] not in "={}[]":
            i += 1
        key = text[start:i]
        if not key:
            i += 1
            continue
        while i < n and text[i].isspace():
            i += 1
        if i >= n or text[i] != "=":
            # Bare token/list item.  It is not needed by the caller's fields.
            continue
        i += 1
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        if text[i] == "{":
            try:
                inner, i = extract_block(text, i)
            except ValueError as exc:
                raise ValueError(f"unclosed field {key!r}") from exc
            fields.append(RawField(key, True, inner))
        elif text[i] == '"':
            i += 1
            buf = []
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    buf.append(text[i + 1])
                    i += 2
                    continue
                if c == '"':
                    i += 1
                    break
                buf.append(c)
                i += 1
            fields.append(RawField(key, False, "".join(buf)))
        else:
            start = i
            while i < n and not text[i].isspace() and text[i] not in "{}":
                i += 1
            fields.append(RawField(key, False, text[start:i]))
    return fields


def field_map(text: str) -> dict[str, RawField]:
    """Last occurrence wins, mirroring how duplicate top-level fields load."""
    out: dict[str, RawField] = {}
    for f in split_top_level_fields(text):
        out[f.key.lower()] = f
    return out


_SCALAR_OK_RE = re.compile(r"^[A-Za-z0-9_.:/+\-@\[\]]+$")


def render_scalar(value: str) -> str:
    value = str(value)
    if value == "":
        return '""'
    if _SCALAR_OK_RE.match(value):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_value(value: Any) -> str:
    if isinstance(value, Block):
        inner = " ".join(f"{k} = {render_value(v)}" for k, v in value.items)
        return "{ " + inner + " }"
    if value is None:
        return ""
    return render_scalar(value)


def render_block(block: Block) -> str:
    parts = []
    for k, v in block.items:
        if v is None:
            parts.append(k)
        else:
            parts.append(f"{k} = {render_value(v)}")
    return " ".join(parts)


class InlineLoader:
    """Resolve and expand `inline_script` files from the generated playset."""

    def __init__(self, sources: list[dict]):
        # Last loaded source has priority.  Store roots in load order.
        self.sources = sources
        self.raw_cache: dict[str, tuple[str, str]] = {}

    def raw(self, name: str) -> tuple[str, str]:
        name = name.strip().replace("\\", "/")
        if name.lower().endswith(".txt"):
            name = name[:-4]
        if name in self.raw_cache:
            return self.raw_cache[name]
        if ".." in name.split("/"):
            raise ValueError(f"unsafe inline_script path: {name}")
        for src in reversed(self.sources):
            path = __import__("os").path.join(src["path"], "common", "inline_scripts", name + ".txt")
            if __import__("os").path.isfile(path):
                text = strip_comments_safe(read_text(path))
                self.raw_cache[name] = (text, path)
                return text, path
        raise FileNotFoundError(f"inline_script not found: {name}")

    def expand(self, block: Block, stack: tuple[str, ...] = ()) -> Block:
        out: list[tuple[str, Any]] = []
        for key, value in block.items:
            if key.lower() == "inline_script":
                params: dict[str, Any] = {}
                if isinstance(value, Block):
                    name = value.first("script")
                    if not isinstance(name, str):
                        raise ValueError("inline_script block has no script name")
                    params = {k: v for k, v in value.items if k.lower() != "script"}
                elif isinstance(value, str):
                    name = value
                else:
                    raise ValueError("unsupported inline_script value")
                name = name.strip()
                if name in stack:
                    raise ValueError(f"recursive inline_script: {' -> '.join(stack + (name,))}")
                text, _ = self.raw(name)
                # Parameters may themselves be blocks or strings.  $NAME$ is a
                # textual macro in PDX's inline_script preprocessor.
                for pk, pv in params.items():
                    text = text.replace("$" + pk + "$", render_value(pv))
                if re.search(r"\$[A-Za-z0-9_.\-]+\$", text):
                    raise ValueError(f"unresolved parameter in inline_script {name}")
                sub = self.expand(parse_block(text), stack + (name,))
                out.extend(sub.items)
            else:
                if isinstance(value, Block):
                    value = self.expand(value, stack)
                out.append((key, value))
        return Block(out)

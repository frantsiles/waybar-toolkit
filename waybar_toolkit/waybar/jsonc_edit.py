"""Edit a JSONC object in place, keeping comments and formatting.

Waybar configs are usually hand-written JSONC with comments. Rewriting
them with ``json.dumps`` loses every comment, so these helpers change only
the text of the values that changed and append new members before the
closing brace.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Member:
    key: str
    key_start: int
    value_start: int
    value_end: int  # exclusive


class JsoncEditError(ValueError):
    pass


def _skip_string(text: str, i: int) -> int:
    """Index just past the string literal starting at ``text[i] == '"'``."""
    i += 1
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == '"':
            return i + 1
        i += 1
    raise JsoncEditError("unterminated string")


def _skip_ws(text: str, i: int) -> int:
    """Skip whitespace and comments."""
    n = len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                raise JsoncEditError("unterminated comment")
            i = j + 2
        else:
            break
    return i


def _skip_value(text: str, i: int) -> int:
    """Index just past the JSON value starting at ``i``."""
    c = text[i]
    if c == '"':
        return _skip_string(text, i)
    if c in "{[":
        depth = 0
        n = len(text)
        while i < n:
            i = _skip_ws(text, i)
            if i >= n:
                break
            c = text[i]
            if c == '"':
                i = _skip_string(text, i)
                continue
            if c in "{[":
                depth += 1
            elif c in "}]":
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        raise JsoncEditError("unbalanced brackets")
    j = i
    while j < len(text) and text[j] not in ",}] \t\r\n/":
        j += 1
    if j == i:
        raise JsoncEditError(f"unexpected character {c!r}")
    return j


def root_object(text: str) -> tuple[int, int]:
    """(index of '{', index of the matching '}') of the top-level object."""
    start = _skip_ws(text, 0)
    if start >= len(text) or text[start] != "{":
        raise JsoncEditError("the config is not a single JSON object")
    end = _skip_value(text, start) - 1
    return start, end


def members(text: str) -> list[Member]:
    """Members of the top-level object, in order."""
    start, end = root_object(text)
    result = []
    i = start + 1
    while True:
        i = _skip_ws(text, i)
        if i >= end:
            break
        if text[i] == ",":
            i += 1
            continue
        if text[i] != '"':
            raise JsoncEditError(f"expected a key at offset {i}")
        key_end = _skip_string(text, i)
        key = json.loads(text[i:key_end])
        j = _skip_ws(text, key_end)
        if j >= end or text[j] != ":":
            raise JsoncEditError(f"expected ':' after {key!r}")
        value_start = _skip_ws(text, j + 1)
        value_end = _skip_value(text, value_start)
        result.append(Member(key, i, value_start, value_end))
        i = value_end
    return result


def _indent_of(text: str, pos: int) -> str:
    line_start = text.rfind("\n", 0, pos) + 1
    prefix = text[line_start:pos]
    return prefix if prefix.strip() == "" else ""


def render_value(value: Any, indent: str = "    ") -> str:
    """JSON for ``value``; short lists of scalars stay on one line."""
    if isinstance(value, list) and all(not isinstance(v, (dict, list)) for v in value):
        return "[" + ", ".join(json.dumps(v, ensure_ascii=False) for v in value) + "]"
    text = json.dumps(value, ensure_ascii=False, indent=4)
    return text.replace("\n", "\n" + indent)


def replace_value(text: str, key: str, value: Any) -> str:
    for m in members(text):
        if m.key == key:
            new = render_value(value, _indent_of(text, m.key_start))
            return text[: m.value_start] + new + text[m.value_end:]
    raise KeyError(key)


def add_member(text: str, key: str, value: Any) -> str:
    """Append ``"key": value`` as the last member of the top-level object."""
    start, end = root_object(text)
    found = members(text)
    indent = (_indent_of(text, found[0].key_start) if found else "") or "    "
    entry = f"\n\n{indent}{json.dumps(key, ensure_ascii=False)}: {render_value(value, indent)}"
    if not found:
        return text[: start + 1] + entry + "\n" + text[start + 1:]
    last = found[-1].value_end
    after = _skip_ws(text, last)
    if after < end and text[after] == ",":  # trailing comma already there
        return text[: after + 1] + entry + text[after + 1:]
    return text[:last] + "," + entry + text[last:]


def update(text: str, old: dict[str, Any], new: dict[str, Any]) -> str:
    """Apply the differences between ``old`` and ``new`` (top-level keys).

    Raises JsoncEditError for changes it can't do in place (removed keys).
    """
    if set(old) - set(new):
        raise JsoncEditError("removing keys is not supported in place")
    existing = {m.key for m in members(text)}
    for key, value in new.items():
        if key in old and old[key] == value:
            continue
        if key in existing:
            text = replace_value(text, key, value)
        else:
            text = add_member(text, key, value)
    return text

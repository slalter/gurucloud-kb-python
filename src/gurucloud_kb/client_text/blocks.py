"""Split an email body (markdown) into the blocks the standard is judged on.

Only what the writer wrote as prose is kept: paragraphs (a heading is a
one-line paragraph) and bullets. Quoted lines (`>`), table rows, fenced code
and rules are left out: a quoted client message is not ours to reword, and a
table cell is not a sentence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Union

BULLET_RE = re.compile(r"^(\s*)(?:[-*+•]|\d+[.)])\s+(\S.*)$")
RULE_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
FENCE_RE = re.compile(r"^\s*(?:```|~~~)")


@dataclass(frozen=True)
class Paragraph:
    line: int
    text: str


@dataclass(frozen=True)
class Bullet:
    line: int
    depth: int  # 0 = top level, 1 = a sub-list item, ...
    text: str


Block = Union[Paragraph, Bullet]


def _indent(prefix: str) -> int:
    return len(prefix.expandtabs(4))


def parse_blocks(body: str) -> list[Block]:
    blocks: list[Block] = []
    indents: list[int] = []  # indent of each open list level
    open_kind = ""  # "paragraph" or "bullet" while the last block can still take a continuation line
    fenced = False
    for number, raw in enumerate(body.splitlines(), start=1):
        if FENCE_RE.match(raw):
            fenced, open_kind = not fenced, ""
            continue
        if fenced:
            continue
        stripped = raw.strip()
        if not stripped:
            open_kind = ""
            continue
        if stripped.startswith((">", "|")) or RULE_RE.match(raw):
            open_kind = ""
            continue
        bullet = BULLET_RE.match(raw)
        if bullet:
            indent = _indent(bullet.group(1))
            while indents and indents[-1] > indent:
                indents.pop()
            if not indents or indents[-1] < indent:
                indents.append(indent)
            blocks.append(Bullet(line=number, depth=len(indents) - 1, text=bullet.group(2).strip()))
            open_kind = "bullet"
            continue
        last = blocks[-1] if blocks else None
        if open_kind == "bullet" and isinstance(last, Bullet) and raw[:1] in (" ", "\t"):
            blocks[-1] = Bullet(line=last.line, depth=last.depth, text=f"{last.text} {stripped}")
            continue
        if open_kind == "paragraph" and isinstance(last, Paragraph) and not stripped.startswith("#"):
            blocks[-1] = Paragraph(line=last.line, text=f"{last.text} {stripped}")
            continue
        indents.clear()
        blocks.append(Paragraph(line=number, text=stripped.lstrip("#").strip() if stripped.startswith("#") else stripped))
        open_kind = "" if stripped.startswith("#") else "paragraph"
    return blocks

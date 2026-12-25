"""Deterministic layout for text an application sends on its own: a short subject and a scannable note.

- :func:`short_subject` cuts a long (often model-written) title to its lead
  clause, so a whole sentence never lands in a subject line.
- :func:`plain_layout` lays a note out as plain-text email (``"  - "`` bullets,
  ``"  1. "`` steps), drops markdown marks and breaks a paragraph of three or
  more sentences into a lead line and bullets. It never drops a word, so a
  wording fault never costs the message.

``note.py`` lists the faults, ``email_html.py`` renders the result.

Pure: no database, no network, no clock.
"""
from __future__ import annotations

import re
from typing import Literal, Optional

from .text import split_sentences, words

#: A title on its own, leaving room for a short reference tag inside Budget.subject_chars.
TITLE_CHARS = 60
#: Prose outside the bullets: a third sentence makes it a paragraph the reader cannot scan.
PARAGRAPH_SENTENCES = 2

_CLAUSE_BREAK = re.compile(r"\s+[-–—]\s+|;\s+|:\s+|\s+\(")
_MIN_LEAD_CHARS = 12
_TRAILING = " ,;:-–—.(/&"  # what a cut never ends on: "POs 1001 /…" reads as a mistake

_BULLET = re.compile(r"^\s*[-*+•]\s+(?=\S)")
_STEP = re.compile(r"^\s*(\d{1,2})[.)]\s+(?=\S)")
_HEADING = re.compile(r"^\s*#{1,6}\s+")
# "__" only at a word edge, so an identifier or a URL holding "a__b" stays whole.
_EMPHASIS = re.compile(r"\*\*|`|(?<!\w)__(?=\S)|(?<=\S)__(?!\w)")


def short_subject(title: Optional[str], limit: int = TITLE_CHARS) -> str:
    """A title cut to its lead clause, ``limit`` characters at most.

    A title that fits is returned whole. A longer one is cut at the last clause
    break (`` - ``, ``; ``, ``: ``, `` (``) that fits; with no usable break it
    is cut at a word boundary and ends in an ellipsis. With a reference tag in
    front, pass ``Budget().subject_chars - len(tag)``.
    """
    if limit < 1:
        raise ValueError("limit must be at least 1")
    text = " ".join((title or "").split())
    if len(text) <= limit:
        return text
    cut = 0
    for match in _CLAUSE_BREAK.finditer(text):
        if match.start() > limit:
            break
        if match.start() >= _MIN_LEAD_CHARS:
            cut = match.start()
    if cut:
        return text[:cut].rstrip(_TRAILING)
    head = text[: limit - 1]
    if " " in head[_MIN_LEAD_CHARS:]:
        head = head[: head.rindex(" ")]
    return head.rstrip(_TRAILING) + "…"


def has_markup(text: str) -> bool:
    """True when the text carries markdown emphasis, code or heading marks."""
    return bool(_EMPHASIS.search(text)) or any(_HEADING.match(line) for line in text.splitlines())


def item_kind(line: str) -> Optional[Literal["bullet", "step"]]:
    """What kind of list item the line is; None for prose and blank lines."""
    if _BULLET.match(line):
        return "bullet"
    return "step" if _STEP.match(line) else None


def _pieces(line: str) -> list[str]:
    """The line's sentences; a piece with no word in it (a lone emoji or dash) stays with the one before."""
    out: list[str] = []
    for part in split_sentences(line):
        if out and not words(part):
            out[-1] = f"{out[-1]} {part}"
        else:
            out.append(part)
    return out


def _lay_out_line(line: str) -> list[str]:
    bullet = _BULLET.match(line)
    if bullet:
        return [f"  - {line[bullet.end():].strip()}"]
    step = _STEP.match(line)
    if step:
        return [f"  {step.group(1)}. {line[step.end():].strip()}"]
    parts = _pieces(line)
    if len(parts) <= PARAGRAPH_SENTENCES:
        return [line.strip()]
    return [parts[0], *(f"  - {part}" for part in parts[1:])]


def plain_layout(text: Optional[str]) -> str:
    """The note in the plain-text email layout. Blank runs collapse to one line."""
    out: list[str] = []
    for raw in (text or "").strip().splitlines():
        line = _EMPHASIS.sub("", _HEADING.sub("", raw)).rstrip()
        if line.strip():
            out.extend(_lay_out_line(line))
        elif out and out[-1]:
            out.append("")
    return "\n".join(out).rstrip("\n")

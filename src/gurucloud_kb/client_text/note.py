"""The shape of a note-style email an application sends on its own: faults named for the writer to fix.

A capture tool calls :func:`note_faults` on what a model submitted and hands
the lines straight back, so the model rewrites. On the last attempt the caller
keeps the text and applies ``layout.plain_layout`` instead of losing it.

The sentence, bullet, semicolon and dash rules are the ones in ``rules.py``.
A note is read line by line (its line breaks survive into the email), and it
adds: ``long_note``, ``markup``, ``paragraph``, and the bullet limit counted
over the whole note.

Pure: no database, no network, no clock.
"""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Optional

from pydantic import Field

from .blocks import parse_blocks
from .budget import Budget
from .layout import PARAGRAPH_SENTENCES, has_markup, item_kind
from .models import Hit
from .rules import FIX_DASH, FIX_LIST, check_block
from .text import excerpt, prose, sentences, words

FIX_NOTE = "Keep what the reader needs to act. Leave the rest behind a link."
FIX_MARKUP = "Write plain words. The email renders the list."
FIX_PARAGRAPH = 'Open with one line on what the reader must do, then put each fact on its own line starting "- ".'

_DOUBLE_HYPHEN = re.compile(r"(?<=\S)\s+--\s+(?=\S)")


class NoteBudget(Budget):
    """The body limits plus the length of the whole note, in words. Inclusive, like the rest."""

    note_words: int = Field(default=120, gt=0)


def note_hits(text: Optional[str], budget: Optional[NoteBudget] = None) -> list[Hit]:
    """Every fault in one note: whole-note faults first (line 1), then line by line. Empty text has none."""
    budget = budget or NoteBudget()
    body = (text or "").strip()
    if not body:
        return []
    lines = body.splitlines()
    whole: list[Hit] = []
    total = len(words(prose(body)))
    if total > budget.note_words:
        whole.append(Hit(rule="long_note", line=1, measured=total, limit=budget.note_words,
                         what=f"note of {total} words (limit {budget.note_words})", excerpt=excerpt(prose(body)), fix=FIX_NOTE))
    if has_markup(body):
        whole.append(Hit(rule="markup", line=1, what="markdown marks (**, backticks or # headings) in a plain note",
                         excerpt=excerpt(body), fix=FIX_MARKUP))
    bullets = [line for line in lines if item_kind(line)]
    if len(bullets) > budget.list_bullets:
        whole.append(Hit(rule="long_list", line=lines.index(bullets[0]) + 1, measured=len(bullets), limit=budget.list_bullets,
                         what=f"{len(bullets)} bullets in the note (limit {budget.list_bullets})",
                         excerpt=excerpt(prose(bullets[0])), fix=FIX_LIST))
    by_line: list[Hit] = []
    for number, line in enumerate(lines, start=1):
        for block in parse_blocks(line):
            by_line.extend(check_block(replace(block, line=number), budget))
            text_of = prose(block.text)
            double = len(_DOUBLE_HYPHEN.findall(text_of))
            if double:
                by_line.append(Hit(rule="dash", line=number, measured=double, limit=0, what="dash used as punctuation",
                                   excerpt=excerpt(text_of), fix=FIX_DASH))
            count = len(sentences(text_of))
            if not item_kind(line) and count > PARAGRAPH_SENTENCES:
                by_line.append(Hit(rule="paragraph", line=number, measured=count, limit=PARAGRAPH_SENTENCES,
                                   what=f"paragraph of {count} sentences (limit {PARAGRAPH_SENTENCES})",
                                   excerpt=excerpt(text_of), fix=FIX_PARAGRAPH))
    return whole + by_line


def note_faults(text: Optional[str], budget: Optional[NoteBudget] = None) -> list[str]:
    """:func:`note_hits` as lines a capture tool returns to the model that wrote the note."""
    return [hit.as_line() for hit in note_hits(text, budget)]

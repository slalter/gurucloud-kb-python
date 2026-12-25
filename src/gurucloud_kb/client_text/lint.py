"""One call over one email: structure, subject, wording and filler, as a report a tool or a run log can keep."""
from __future__ import annotations

from typing import Iterable, Optional

from pydantic import BaseModel, ConfigDict

from .blocks import parse_blocks
from .budget import Budget
from .models import Hit
from .rules import structure_hits
from .subject import subject_hits
from .text import prose, words
from .wording import WRITING_RULES, Pattern, filler_hits, wording_hits


class LintReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    words: int
    hits: tuple[Hit, ...]

    @property
    def ok(self) -> bool:
        return not self.hits


def lint_text(
    body: str,
    *,
    subject: Optional[str] = None,
    budget: Optional[Budget] = None,
    wording: bool = True,
    filler: bool = True,
    patterns: Iterable[Pattern] = WRITING_RULES,
) -> LintReport:
    """Every fault in one email body (markdown or plain), in reading order.

    ``subject`` is the subject of a NEW thread; leave it out for a reply, whose
    subject is not the sender's to reword. ``patterns`` replaces the wording
    list for a product with a longer one of its own.
    """
    hits = subject_hits(subject, budget) + structure_hits(body, budget)
    if wording:
        hits += wording_hits(body, subject=subject, patterns=patterns)
    if filler:
        hits += filler_hits(body, subject=subject)
    hits.sort(key=lambda hit: hit.line)
    return LintReport(words=sum(len(words(prose(block.text))) for block in parse_blocks(body or "")), hits=tuple(hits))

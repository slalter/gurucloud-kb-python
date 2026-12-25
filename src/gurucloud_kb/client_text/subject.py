"""The subject rule: a subject line the reader can take in at a glance.

``long_subject``: the subject of a new thread is over ``Budget.subject_chars``
characters (70 by default, inclusive): kanban 8673a0b0, Platform Standards
entry 2e4a9900. ``layout.short_subject`` cuts a longer title to fit.

The hit sits on line 0, like the wording and filler hits of a subject. It is
one of ``WARNING_RULES``: reported on every send, never a reason to refuse
one. Whether a reply's subject is judged is the caller's decision
(services/client_text_structure_policy.py passes none for a reply: a thread's
subject is not the sender's to reword).

Pure: no database, no network, no clock.
"""
from __future__ import annotations

from typing import Optional

from .budget import Budget
from .models import Hit
from .text import excerpt

FIX_SUBJECT = "Keep the reference and the lead clause. Move the rest to the first line of the body."


def _measured(subject: Optional[str]) -> str:
    """The subject as the rule measures it: runs of whitespace count as one space."""
    return " ".join((subject or "").split())


def fits_subject(subject: Optional[str], budget: Optional[Budget] = None) -> bool:
    """True when ``subject_hits`` would report nothing for this subject.

    For code that writes a subject itself (the people check, the pending-send
    bundle): it picks the first form that fits instead of sending one over the
    limit (kanban def8425d).
    """
    return len(_measured(subject)) <= (budget or Budget()).subject_chars


def subject_hits(subject: Optional[str], budget: Optional[Budget] = None) -> list[Hit]:
    """At most one ``long_subject`` hit for a subject; none for an absent or blank one."""
    budget = budget or Budget()
    text = _measured(subject)
    count = len(text)
    if count <= budget.subject_chars:
        return []
    return [Hit(rule="long_subject", line=0, measured=count, limit=budget.subject_chars,
                what=f"subject of {count} characters (limit {budget.subject_chars})",
                excerpt=excerpt(text), fix=FIX_SUBJECT)]

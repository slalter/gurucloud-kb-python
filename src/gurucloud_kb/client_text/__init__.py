"""The writing standard for text sent to a client: one idea per sentence, short bullets, short lists.

One package, two homes. The canonical source is ``services/client_text_structure``
in the gurucloudai repository; ``scripts/check_client_text_mirror.py`` keeps a
byte-identical copy in the public ``gurucloud-kb`` package as
``gurucloud_kb.client_text`` (``pip install "gurucloud-kb[client-text]"``), which
is what a client repository imports. So: relative imports only, no platform
module, and no client or person named in these files.

Body rules (``structure_hits``):

- ``long_sentence``: a sentence over 25 words;
- ``sentence_over_target``: a sentence over the target (``sentence_words_soft``,
  off unless a budget sets it) and within the limit. Reported, never a refusal;
- ``semicolon``: any semicolon in prose;
- ``long_bullet``: a bullet over 35 words;
- ``long_list``: more than 6 bullets in one list (a sub-list is counted on its own);
- ``dash``: an em dash, or an en dash or hyphen standing alone between two words.

Around them:

- ``subject_hits`` (``long_subject``, over 70 characters; reported, never a refusal);
- ``wording_hits`` and ``filler_hits`` (wording.py);
- ``lint_text``: all of the above over one email, as a report;
- ``note_hits`` / ``note_faults``: the shape of a note an application sends;
- ``short_subject`` and ``plain_layout``: the same shape applied in code;
- ``render_email_html`` and ``note_html`` (email_html.py): the HTML part.

Limits are inclusive. Quoted lines (``>``), table rows, fenced code and rules
are not judged, and a URL counts as one word. They are the defaults of
:class:`Budget`; a client's own numbers are passed in as a ``Budget``.

On the platform the send gate is services/client_text_structure_policy.py and
the edition-only words are in services/client_text_wording.py. Not the trend
metric: services/send_quality_lint.py counts similar things and gates nothing.

Pure: no database, no network, no clock.
"""
from __future__ import annotations

from .budget import Budget
from .email_html import note_html, render_email_html
from .layout import plain_layout, short_subject
from .lint import LintReport, lint_text
from .models import WARNING_RULES, Hit, Rule
from .note import NoteBudget, note_faults, note_hits
from .rules import structure_hits
from .subject import fits_subject, subject_hits
from .wording import filler_hits, wording_hits

__all__ = [
    "Budget", "Hit", "LintReport", "NoteBudget", "Rule", "WARNING_RULES", "filler_hits", "fits_subject", "lint_text",
    "note_faults", "note_hits", "note_html", "plain_layout", "render_email_html", "short_subject", "structure_hits",
    "subject_hits", "wording_hits",
]

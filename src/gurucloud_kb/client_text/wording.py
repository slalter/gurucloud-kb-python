"""The words that must not reach a client: our own references, vendor and model names, and filler.

Two rule sets, both reported as the structure check's ``Hit``:

- ``WRITING_RULES`` (rule ``wording``): vendor, model and framework names, pull
  request numbers, card ids and numbers from our own queues (``#491``). Money
  words are left out on purpose: an invoice, a quote or a reply that names a
  price is a legitimate email.
- ``FILLER_RULES`` (rule ``filler``): words that carry nothing for the reader.
  Acknowledgements ("both are fair", "sounds good"), slang apologies ("our
  bad", "this one's on us") and thanks ("thanks for updating the page"), read
  sentence by sentence.

A product with a longer list of its own passes it to ``wording_hits`` as
``patterns``. Block by block, so quoted lines, tables and code are not judged.

Pure: no database, no network, no clock.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

from .blocks import parse_blocks
from .models import Hit
from .text import excerpt, plain, sentences

Pattern = tuple[str, re.Pattern[str]]

#: Names of the tools a text was made with.
BRANDING_RULES: tuple[Pattern, ...] = (
    ("model branding", re.compile(r"\bgpt[-\s]?\d|\bgpt-?[45]o\b|\bo[134]-mini\b", re.I)),
    ("vendor branding", re.compile(r"\bopenai\b|\banthropic\b|\bclaude\b|\bgemini\b", re.I)),
    ("framework naming", re.compile(r"\blanggraph\b|\blangchain\b|\bfastmcp\b", re.I)),
)
#: Our own references: pull requests, boards and card ids.
REFERENCE_RULES: tuple[Pattern, ...] = (
    ("internal reference", re.compile(r"\bPR\s?#\d+|\bkanban\b|\bpull request\b|\bmerge[sd]?\s+(?:(?-i:PR)\b|to main\b)", re.I)),
    ("internal id", re.compile(r"\b(?=[0-9a-f]*[a-f])[0-9a-f]{8}\b(?![0-9a-f-])")),
)

# "#491", "#4333": numbers from our own queues. The reader does not know our row ids.
# "PR #1020" is left to "internal reference", so one fault is reported once.
EMAIL_RULES: tuple[Pattern, ...] = (
    ("proposal or finding number", re.compile(r"(?<![\w&#])(?<![Pp][Rr] )#\d{2,}\b")),
)

#: What any email to a client person is judged on.
WRITING_RULES: tuple[Pattern, ...] = BRANDING_RULES + REFERENCE_RULES + EMAIL_RULES

FIX_WORDING = "Say it the way the reader would: name the thing itself, not our reference for it."

# Each pattern reads ONE sentence. An opener sits at its start, after a "Cole, " greeting at most.
_OPENS = r"^(?:\w+,\s+)?"

#: Words that carry nothing for the reader. See the module docstring.
FILLER_RULES: tuple[Pattern, ...] = (
    ("acknowledgement", re.compile(
        r"\bboth(?: points)? are fair\b|\bfair (?:enough|point)\b|\bsounds good\b|\bno worries\b"
        rf"|{_OPENS}(?:cool|great|perfect|awesome|got it)[,.!]"
        rf"|{_OPENS}(?:(?:that|this|it) )?makes sense[,.!]",
        re.I,
    )),
    # "our bad readings" is data, not an apology: the phrase must end the clause.
    ("slang apology", re.compile(
        r"\b(?:our|my) bad(?=\s*(?:[.,!;:)]|$)|\s+(?:and|but|so|on|for|here|there)\b)"
        r"|\b(?:this|that)(?: one)?(?:['’]s| is| was) on (?:us|me)\b",
        re.I,
    )),
    ("thanks", re.compile(
        r"\b(?:thanks|thank you)(?: again| so much| very much)? for\b"
        rf"|{_OPENS}(?:thanks|thank you)[.!]"
        r"|\bappreciate you(?:r (?:patience|help|time|flexibility|understanding))?\b",
        re.I,
    )),
)

_SIGN_OFF = re.compile(r"^(?:thanks|thank you)[.!,]?(?:\s+\w+(?: \w+)?)?$", re.I)  # "Thanks!" alone, or "Thanks," over a name
FIX_FILLER = "Start with the matter. Drop acknowledgements, thanks and apologies."

WS_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class Flag:
    label: str
    excerpt: str

    def __str__(self) -> str:
        return f"{self.label}: …{self.excerpt}…"


def find_flags(text: str, patterns: Iterable[Pattern]) -> list[Flag]:
    flags: list[Flag] = []
    for label, pattern in patterns:
        for match in pattern.finditer(text):
            start, end = max(0, match.start() - 30), min(len(text), match.end() + 30)
            flags.append(Flag(label=label, excerpt=WS_RE.sub(" ", text[start:end]).strip()))
    return flags


def wording_hits(body: str, *, subject: Optional[str] = None, patterns: Iterable[Pattern] = WRITING_RULES) -> list[Hit]:
    """One ``wording`` hit per forbidden reference in the body, in reading order.

    ``subject`` is read too when given; its hits sit on line 0 and say so.
    """
    rules = tuple(patterns)
    hits = [
        Hit(rule="wording", line=0, what=f"{flag.label} in the subject", excerpt=flag.excerpt, fix=FIX_WORDING)
        for flag in find_flags(subject or "", rules)
    ]
    for block in parse_blocks(body or ""):
        hits.extend(
            Hit(rule="wording", line=block.line, what=flag.label, excerpt=flag.excerpt, fix=FIX_WORDING)
            for flag in find_flags(plain(block.text), rules)
        )
    return hits


def _filler_in(text: str, line: int, where: str = "") -> list[Hit]:
    return [
        Hit(rule="filler", line=line, what=label + where, excerpt=excerpt(sentence), fix=FIX_FILLER)
        for sentence in sentences(plain(text))
        for label, pattern in FILLER_RULES
        if pattern.search(sentence)
    ]


def filler_hits(body: str, *, subject: Optional[str] = None) -> list[Hit]:
    """One ``filler`` hit per sentence and kind (acknowledgement, slang apology, thanks), in reading order.

    Block by block like :func:`wording_hits`, so quoted lines, tables and code
    (the other person's words) are not judged. ``subject`` hits sit on line 0.
    """
    hits = _filler_in(subject or "", 0, " in the subject")
    blocks = parse_blocks(body or "")
    if blocks and _SIGN_OFF.match(plain(blocks[-1].text).strip()):
        blocks = blocks[:-1]  # "Thanks!" closing the message is a sign-off, not an opener
    for block in blocks:
        hits.extend(_filler_in(block.text, block.line))
    return hits

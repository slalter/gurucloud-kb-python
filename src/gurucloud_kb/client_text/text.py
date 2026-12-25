"""Reading a block the way the recipient does: markup off, then sentences and words."""
from __future__ import annotations

import html
import re

LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
URL_RE = re.compile(r"(?:https?://|www\.)\S+")
MARK_RE = re.compile(r"\*+|`+|~~")
# A sentence may end here: closing punctuation, optional closing quote or bracket, then space.
BREAK_RE = re.compile(r"[.!?]+[\"'”’)\]]*\s+")
ABBREVIATIONS = frozenset({
    "e.g.", "i.e.", "vs.", "etc.", "approx.", "no.", "mr.", "mrs.", "ms.", "dr.", "st.", "jr.", "sr.",
    "inc.", "co.", "corp.", "a.m.", "p.m.", "u.s.", "jan.", "feb.", "mar.", "apr.", "jun.", "jul.",
    "aug.", "sep.", "sept.", "oct.", "nov.", "dec.",
})


def plain(text: str) -> str:
    """Markdown and entities resolved; URLs kept (the wording check reads them)."""
    return html.unescape(MARK_RE.sub("", LINK_RE.sub(r"\1", text)))


def prose(text: str) -> str:
    """`plain` with each URL folded to one word, so its dots and query marks end no sentence."""
    return URL_RE.sub("link", plain(text))


def words(text: str) -> list[str]:
    return [token for token in text.split() if any(ch.isalnum() for ch in token)]


def _ends_sentence(before: str, after: str) -> bool:
    last = before.split()[-1].lstrip("\"'“‘([").lower() if before.split() else ""
    if last in ABBREVIATIONS:
        return False
    if re.fullmatch(r"[a-z]\.", last):  # an initial: "J. Smith"
        return False
    return not after[:1].islower()


def split_sentences(text: str) -> list[str]:
    """Split on . ! ? followed by a space, except after an abbreviation, an initial or before a lower-case word.

    A decimal (0.01), a well id (1215699.01) and a version (v2.1) carry no space after the dot, so they never split.
    """
    out: list[str] = []
    start = 0
    for match in BREAK_RE.finditer(text):
        if _ends_sentence(text[start:match.end()].rstrip(), text[match.end():]):
            out.append(text[start:match.end()].strip())
            start = match.end()
    tail = text[start:].strip()
    if tail:
        out.append(tail)
    return out


def sentences(text: str) -> list[str]:
    """`split_sentences` without the pieces that hold no word (a lone emoji, "...")."""
    return [sentence for sentence in split_sentences(text) if words(sentence)]


def excerpt(text: str, limit: int = 12) -> str:
    tokens = text.split()
    return " ".join(tokens[:limit]) + (" …" if len(tokens) > limit else "")

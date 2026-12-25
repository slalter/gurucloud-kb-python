"""The structure rules: sentence length (limit and target), semicolons, bullet length, list length, dashes."""
from __future__ import annotations

import re
from typing import Optional, Sequence

from .blocks import Block, Bullet, Paragraph, parse_blocks
from .budget import Budget
from .models import Hit
from .text import excerpt, prose, sentences, words

# An em dash anywhere; an en dash or a hyphen standing alone between two words.
DASH_RE = re.compile(r"—|(?<=\S)\s+[–-]\s+(?=\S)")

FIX_SENTENCE = "Split it. One idea per sentence."
FIX_TARGET = "Split it if it carries two ideas. Leave it if it is one."
FIX_SEMICOLON = "End the sentence there, or give each idea its own bullet."
FIX_BULLET = "Make it two bullets or a sub-list, or give the count and say where to read the rest."
FIX_LIST = "Keep the ones that matter most. Count the rest and say where to read them."
FIX_DASH = "Use a comma, a colon or a new sentence."


def check_block(block: Block, budget: Budget) -> list[Hit]:
    text = prose(block.text)
    hits: list[Hit] = []
    for sentence in sentences(text):
        count = len(words(sentence))
        if count > budget.sentence_words:
            hits.append(Hit(rule="long_sentence", line=block.line, measured=count, limit=budget.sentence_words,
                            what=f"sentence of {count} words (limit {budget.sentence_words})",
                            excerpt=excerpt(sentence), fix=FIX_SENTENCE))
        elif budget.sentence_words_soft is not None and count > budget.sentence_words_soft:
            hits.append(Hit(rule="sentence_over_target", line=block.line, measured=count, limit=budget.sentence_words_soft,
                            what=f"sentence of {count} words (target {budget.sentence_words_soft}, limit {budget.sentence_words})",
                            excerpt=excerpt(sentence), fix=FIX_TARGET))
    semicolons = text.count(";")
    if semicolons:
        hits.append(Hit(rule="semicolon", line=block.line, measured=semicolons, limit=0,
                        what=f"{semicolons} semicolon{'s' if semicolons > 1 else ''} joining ideas",
                        excerpt=excerpt(text), fix=FIX_SEMICOLON))
    if isinstance(block, Bullet):
        count = len(words(text))
        if count > budget.bullet_words:
            hits.append(Hit(rule="long_bullet", line=block.line, measured=count, limit=budget.bullet_words,
                            what=f"bullet of {count} words (limit {budget.bullet_words}, about two lines)",
                            excerpt=excerpt(text), fix=FIX_BULLET))
    dashes = len(DASH_RE.findall(text))
    if dashes:
        hits.append(Hit(rule="dash", line=block.line, measured=dashes, limit=0,
                        what="dash used as punctuation", excerpt=excerpt(text), fix=FIX_DASH))
    return hits


def check_lists(blocks: Sequence[Block], budget: Budget) -> list[Hit]:
    """One hit per list with more bullets than the budget. A sub-list is counted on its own.

    A list is the run of bullets at one level; a paragraph or heading ends every open list, and a
    bullet ends the sub-lists below its own level.
    """
    hits: list[Hit] = []
    open_lists: dict[int, list[Bullet]] = {}
    label = ""  # the heading or lead-in line above the list, to name it in the hit

    def close(depth: int) -> None:
        bullets = open_lists.pop(depth)
        if len(bullets) > budget.list_bullets:
            hits.append(Hit(rule="long_list", line=bullets[0].line, measured=len(bullets), limit=budget.list_bullets,
                            what=f"{len(bullets)} bullets in one {'list' if depth == 0 else 'sub-list'} (limit {budget.list_bullets})",
                            excerpt=excerpt(prose(label)) if depth == 0 and label else excerpt(prose(bullets[0].text)),
                            fix=FIX_LIST))

    for block in blocks:
        if isinstance(block, Paragraph):
            for depth in sorted(open_lists, reverse=True):
                close(depth)
            label = block.text
            continue
        for depth in sorted((d for d in open_lists if d > block.depth), reverse=True):
            close(depth)
        open_lists.setdefault(block.depth, []).append(block)
    for depth in sorted(open_lists, reverse=True):
        close(depth)
    return sorted(hits, key=lambda hit: hit.line)


def structure_hits(body: str, budget: Optional[Budget] = None) -> list[Hit]:
    """Every structure fault in one text (markdown or plain), in reading order."""
    budget = budget or Budget()
    blocks = parse_blocks(body or "")
    hits: list[Hit] = list(check_lists(blocks, budget))
    for block in blocks:
        hits.extend(check_block(block, budget))
    hits.sort(key=lambda hit: hit.line)
    return hits

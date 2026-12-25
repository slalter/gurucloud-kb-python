"""What the structure check reports: one Hit per fault, with the line it sits on and how to fix it."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

Rule = Literal["long_sentence", "sentence_over_target", "semicolon", "long_bullet", "long_list", "dash", "wording", "filler", "long_subject", "company_name",
               "long_note", "markup", "paragraph"]
#: Reported, never a reason to refuse a send: a sentence over the target and within the limit,
#: a subject over its character limit (services/client_text_structure/subject.py), and the
#: company name written short (services/company_name.py).
WARNING_RULES: frozenset[str] = frozenset({"sentence_over_target", "long_subject", "company_name"})


class Hit(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    rule: Rule
    line: int  # 1-based line of the checked text where the block starts
    what: str  # the fault in plain words, with the count when there is one
    measured: Optional[int] = None  # words, bullets, semicolons or dashes counted
    limit: Optional[int] = None
    excerpt: str
    fix: str

    def as_line(self) -> str:
        """One line a sender can act on: where, what, the text, the fix."""
        return f"{self.rule} (line {self.line}): {self.what}: {self.excerpt} Fix: {self.fix}"

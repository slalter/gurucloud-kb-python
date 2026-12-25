"""The word and bullet budgets of the standard, in one place."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Budget(BaseModel):
    """Limits are inclusive: a sentence of exactly `sentence_words` words passes.

    `sentence_words_soft` is the target ("about 20 words"): a sentence over it
    and within `sentence_words` is reported as `sentence_over_target`, a hit
    that never refuses a send. None (the default) switches that tier off.

    `subject_chars` is the length of a new thread's subject, in characters
    (`long_subject`, reported and never a refusal).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    sentence_words: int = Field(default=25, gt=0)
    sentence_words_soft: Optional[int] = Field(default=None, gt=0)
    bullet_words: int = Field(default=35, gt=0)
    list_bullets: int = Field(default=6, gt=0)
    subject_chars: int = Field(default=70, gt=0)

    @model_validator(mode="after")
    def _target_below_limit(self) -> "Budget":
        if self.sentence_words_soft is not None and self.sentence_words_soft >= self.sentence_words:
            raise ValueError("sentence_words_soft must be below sentence_words")
        return self

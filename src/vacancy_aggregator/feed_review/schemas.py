"""The model's replies of the feed review (spec 052 §5.1).

The reply is data, not commands: verdicts, reasons, priorities and notes only. Unknown fields are
ignored by Pydantic; the code checks every id and reason after parsing.
"""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from vacancy_aggregator.config.models import HideReason

TriageVerdict = Literal["keep", "hide", "junk"]
DecisionVerdict = Literal["hide", "priority", "keep"]


class FeedTriageItem(BaseModel):
    position_id: int
    verdict: TriageVerdict
    reason: HideReason | None = None
    note: str = ""
    explanation: str = ""
    confidence: float | None = Field(None, ge=0, le=1)

    @model_validator(mode="after")
    def _reason(self) -> "FeedTriageItem":
        if self.verdict == "hide" and self.reason is None:
            raise ValueError("hide требует причину")
        if self.verdict != "hide" and self.reason is not None:
            self.reason = None
        if self.verdict == "junk" and not self.note.strip():
            self.note = "мусорный пост"
        return self


class FeedTriageReply(BaseModel):
    """The tool call's payload; the function's name in the prompt is `FeedTriageReply`."""

    items: list[FeedTriageItem] = Field(default_factory=list)


class FeedDecisionReply(BaseModel):
    """One position's verdict; the function's name in the prompt is `FeedDecisionReply`."""

    verdict: DecisionVerdict
    priority: Literal[5, 3, 1] | None = None
    hide_reasons: list[HideReason] = Field(default_factory=list)
    note: str = ""
    explanation: str = ""
    confidence: float | None = Field(None, ge=0, le=1)

    @model_validator(mode="after")
    def _required(self) -> "FeedDecisionReply":
        if self.verdict == "hide" and not self.hide_reasons:
            raise ValueError("hide требует причину")
        if self.verdict == "priority" and self.priority is None:
            raise ValueError("priority требует 5, 3 или 1")
        if self.verdict != "priority":
            self.priority = None
        if self.verdict != "hide":
            self.hide_reasons = []
        return self

"""Contracts for a learner panel and its article-local references."""

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

Level = Literal["beginner", "intermediate", "advanced"]
Understanding = Literal["UNDERSTOOD", "PARTIAL", "LOST"]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]


#: Article and requested difficulty for the learner simulation.
class LearnerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    article: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=3000)]
    level: Level

    @property
    def name(self) -> str:
        """Return the history display name for the lesson."""
        return f"Learners · {self.level.title()}"


#: Structured learner judgment with a reference to any confusing sentence.
class LearnerVote(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    persona_id: int = Field(ge=1, le=5)
    decision: Understanding
    sentence_id: int | None
    reason: ShortText

    @model_validator(mode="after")
    def require_confusion_reference(self) -> "LearnerVote":
        """Require a sentence reference when the vote indicates confusion."""
        if (self.decision == "UNDERSTOOD") != (self.sentence_id is None):
            raise ValueError("PARTIAL and LOST require a sentence ID. UNDERSTOOD uses null.")
        return self


#: Structured initial responses from the full learner panel.
class LearnerPanel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    votes: list[LearnerVote]

    @field_validator("votes")
    @classmethod
    def ordered_personas(cls, votes: list[LearnerVote]) -> list[LearnerVote]:
        """Enforce the fixed learner roster and its ordering."""
        if len(votes) != 5 or {vote.persona_id for vote in votes} != {1, 2, 3, 4, 5}:
            raise ValueError("Return one vote for each learner")
        return sorted(votes, key=lambda vote: vote.persona_id)


#: Structured model draft for rewriting a confusing sentence.
class LearnerRewriteDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    sentence_id: int
    replacement: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=340)]
    rationale: ShortText


#: Structured responses for one learner debate round.
class LearnerRoundDraft(LearnerPanel):
    rewrite: LearnerRewriteDraft


#: Learner decision, reason, and optional source sentence shown in reports.
class LearnerOpinion(BaseModel):
    decision: Understanding
    reason: str
    confused_sentence: str | None


#: Initial and final opinions for a named learner persona.
class LearnerOutcome(BaseModel):
    name: str
    level: Level
    before: LearnerOpinion
    after: LearnerOpinion


#: Original sentence and recommended revision shown in a learner report.
class LearnerRewrite(BaseModel):
    original: str
    replacement: str
    rationale: str


#: Final learner panel result with debate and suggested rewrite.
class LearnerResult(BaseModel):
    mode: Literal["learners"] = "learners"
    level: Level
    learners: list[LearnerOutcome]
    debate: list[list[LearnerOpinion]]
    rewrite: LearnerRewrite

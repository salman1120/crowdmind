"""Contracts for a learner panel and its article-local references."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Level = Literal["beginner", "intermediate", "advanced"]
Understanding = Literal["UNDERSTOOD", "PARTIAL", "LOST"]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]


class LearnerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    article: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=3000)]
    level: Level

    @property
    def name(self) -> str:
        return f"Learners · {self.level.title()}"


class LearnerVote(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    persona_id: int = Field(ge=1, le=5)
    decision: Understanding
    sentence_id: int | None
    reason: ShortText

    @model_validator(mode="after")
    def require_confusion_reference(self) -> "LearnerVote":
        if (self.decision == "UNDERSTOOD") != (self.sentence_id is None):
            raise ValueError("PARTIAL and LOST require a sentence ID. UNDERSTOOD uses null.")
        return self


class LearnerPanel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    votes: list[LearnerVote]

    @field_validator("votes")
    @classmethod
    def ordered_personas(cls, votes: list[LearnerVote]) -> list[LearnerVote]:
        if len(votes) != 5 or {vote.persona_id for vote in votes} != {1, 2, 3, 4, 5}:
            raise ValueError("Return one vote for each learner")
        return sorted(votes, key=lambda vote: vote.persona_id)


class LearnerRewriteDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    sentence_id: int
    replacement: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=340)]
    rationale: ShortText


class LearnerRoundDraft(LearnerPanel):
    rewrite: LearnerRewriteDraft


class LearnerOpinion(BaseModel):
    decision: Understanding
    reason: str
    confused_sentence: str | None


class LearnerOutcome(BaseModel):
    name: str
    level: Level
    before: LearnerOpinion
    after: LearnerOpinion


class LearnerRewrite(BaseModel):
    original: str
    replacement: str
    rationale: str


class LearnerResult(BaseModel):
    mode: Literal["learners"] = "learners"
    level: Level
    learners: list[LearnerOutcome]
    debate: list[list[LearnerOpinion]]
    rewrite: LearnerRewrite

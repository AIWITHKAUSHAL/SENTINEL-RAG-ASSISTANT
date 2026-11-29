"""Strict public contracts and a smaller, separately validated LLM contract."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ReasonCode = Literal[
    "R01_NEW_DEVICE",
    "R02_GEO_MISMATCH",
    "R03_ODD_HOUR",
    "R04_FAILED_ATTEMPTS",
    "R05_AMOUNT_SPIKE",
    "R06_NEW_ACCOUNT",
    "R07_VELOCITY",
    "R08_HIGH_RISK_MCC",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExplainRequest(StrictModel):
    transaction_id: str = Field(pattern=r"^TX_\d{10}$", examples=["TX_0000082299"])


class CitationRef(StrictModel):
    document_id: str
    chunk_id: str
    quote: str = Field(min_length=20, max_length=700)


class LLMAnswer(StrictModel):
    risk_summary: str = Field(min_length=30, max_length=2000)
    reason_codes: list[ReasonCode]
    recommended_action: Literal["allow", "request_verification", "manual_review"]
    action_rationale: str = Field(min_length=20, max_length=1000)
    cited_sources: list[CitationRef] = Field(min_length=1, max_length=5)


class Source(CitationRef):
    chunk_number: int
    title: str
    document_type: str
    retrieval_score: float
    is_synthetic: bool
    text: str


class Reason(StrictModel):
    code: ReasonCode
    description: str
    observed: dict
    provenance: str = "Supabase features; sentinel-features-1.0.0"


class ExplainResponse(StrictModel):
    transaction_id: str
    risk_summary: str
    reason_codes: list[ReasonCode]
    reasons: list[Reason]
    recommended_action: Literal["allow", "request_verification", "manual_review"]
    action_rationale: str
    cited_sources: list[Source]
    context: dict
    provenance: dict
    limitations: list[str]


class DependencyFailure(Exception):
    """Only a safe service name escapes dependency boundaries."""

    def __init__(self, service: str):
        """Record the safe service name and construct its public failure message."""
        self.service = service
        super().__init__(f"{service} unavailable")


class GroundingFailure(Exception):
    """The model output did not match the evidence contract."""

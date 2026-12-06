"""Shared data contracts. Every SiteGate tool takes and returns these models,
so Amber (or any MCP client) gets structured, citable output."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------- provenance
class Citation(BaseModel):
    """Where a fact came from. Either a project record or a region of a photo."""
    kind: Literal["record", "photo", "rule", "computation"]
    source: str = Field(description="File name of the record or photo")
    locator: Optional[str] = Field(None, description="Row id / section / clause, e.g. 'row asset_id=UPS-04'")
    revision: Optional[str] = None
    bbox: Optional[list[int]] = Field(None, description="Photo region [ymin,xmin,ymax,xmax] on a 0-1000 grid")
    crop_path: Optional[str] = Field(None, description="Path to an evidence crop image, if rendered")
    quote: Optional[str] = Field(None, description="Verbatim text or value read from the source")


class Epistemic(str, Enum):
    """How we know a fact. These are never interchangeable."""
    required = "required"     # project records say it must be so
    reported = "reported"     # someone/some system says it is so (delivery note, register)
    observed = "observed"     # read directly from physical evidence
    inferred = "inferred"     # derived, not directly seen
    verified = "verified"     # independent evidence establishes it


# ---------------------------------------------------------------- perception
class ImageQuality(BaseModel):
    path: str
    width: int
    height: int
    sharpness: float = Field(description="Variance of Laplacian on the grey image; higher = sharper")
    glare_fraction: float = Field(description="Share of near-saturated pixels")
    verdict: Literal["usable", "marginal", "unusable"]
    glare_side: Optional[str] = None
    issues: list[str] = []


class FieldReading(BaseModel):
    name: str
    value: Optional[str] = Field(None, description="Agreed raw reading; None if unreadable or disputed")
    unit: Optional[str] = None
    readings: list[Optional[str]] = Field(default_factory=list, description="Independent reads (one per view)")
    agreement: float = Field(0.0, ge=0, le=1, description="Share of reads agreeing with the leading value")
    legible: bool = False
    bbox: Optional[list[int]] = None
    state: Epistemic = Epistemic.observed


class Observation(BaseModel):
    observation_id: str
    equipment_visible: bool = False
    photo: str
    quality: ImageQuality
    equipment_type: Optional[str] = None
    fields: dict[str, FieldReading] = {}
    location_tags: list[dict[str, Any]] = Field(default_factory=list,
        description="Room/location markers detected IN THE SAME FRAME (QR decode or legible sign)")
    model: Optional[str] = None
    notes: list[str] = []


class LocationEvidence(BaseModel):
    room_id: str
    method: str
    colocated: bool
    uncertainty_m: float | None = Field(None, ge=0)
    citation: Citation


class Measurement(BaseModel):
    name: str
    value: float
    unit: str
    uncertainty: float = Field(ge=0)
    method: str
    citation: Citation


class ObservationBundle(BaseModel):
    bundle_id: str
    captured_at: datetime
    source_kind: Literal["photo", "lidar_scan", "apriltag", "voice_note"]
    observations: list[Observation] = Field(default_factory=list)
    location_evidence: list[LocationEvidence] = Field(default_factory=list)
    measurements: list[Measurement] = Field(default_factory=list)


Gate = Literal["pre_installation", "receiving"]


class PhysicsCheck(BaseModel):
    relation: str
    status: Literal["consistent", "inconsistent", "not_applicable"]
    detail: str
    state: Literal[Epistemic.inferred] = Epistemic.inferred
    computed: Optional[float] = None
    stated: Optional[float] = None
    deviation_pct: Optional[float] = None
    fields: tuple[str, ...] = ()
    evidence: list[Citation] = Field(default_factory=list)


# ---------------------------------------------------------------- identity
class Candidate(BaseModel):
    asset_id: str
    weight: float = Field(description="Fellegi-Sunter log2 match weight")
    posterior: float
    agreements: dict[str, str] = Field(default_factory=dict, description="field -> agree/disagree/missing")
    source: Citation


class IdentityResolution(BaseModel):
    status: Literal["identified", "ambiguous", "unknown_asset"]
    source: Citation | None = None
    asset_id: Optional[str] = None
    posterior: float = 0.0
    candidates: list[Candidate] = []
    discriminating_field: Optional[str] = Field(None,
        description="When ambiguous: the field that would separate the top candidates")
    evidence: list[Citation] = Field(default_factory=list)
    note: str = ""


# ---------------------------------------------------------------- verification
class CheckStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"


class Obligation(BaseModel):
    obligation_id: str
    check: str
    description: str
    expected: Any = None
    unit: Optional[str] = None
    tolerance_pct: Optional[float] = None
    mandatory: bool = True
    evidence_needed: str
    source: Citation


class CheckResult(BaseModel):
    obligation: Obligation
    status: CheckStatus
    observed: Any = None
    reason: str
    evidence: list[Citation] = []
    confidence: float = Field(ge=0, le=1)
    expected_state: Epistemic = Epistemic.required
    observed_state: Epistemic | None = None
    conclusion_state: Epistemic | None = None


class EvidenceRequest(BaseModel):
    for_obligation: Optional[str] = None
    kind: Literal["retake_photo", "nameplate_closeup", "location_in_frame", "serial_closeup",
                  "measurement_photo", "document", "human_decision"]
    instruction: str
    why: str
    resolves: str = Field(description="What this evidence would settle")
    priority: int = Field(description="1 = ask first")


class Decision(str, Enum):
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    MORE_EVIDENCE_REQUIRED = "MORE_EVIDENCE_REQUIRED"
    HOLD_ADVISED = "HOLD_ADVISED"


class ImpactActivity(BaseModel):
    activity_id: str
    name: str
    status: Literal["blocked_now", "delayed_under_assumption", "not_affected"]
    slip_days: Optional[float] = None
    total_float_days: Optional[float] = None
    source: Citation


class ImpactReport(BaseModel):
    status: Literal["assessed", "not_assessed"]
    assumption: str
    blocked: list[ImpactActivity] = []
    project_finish_slip_days: Optional[float] = None
    critical: bool = False
    note: str = ""


class RunMeta(BaseModel):
    models: list[str] = []
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    est_cost_usd: float = 0.0
    latency_s: float = 0.0


class DecisionRecord(BaseModel):
    """Proof-carrying result: everything needed to re-check the decision."""
    decision_id: str
    gate: Gate
    decision: Decision
    headline: str
    asset: IdentityResolution
    checks: list[CheckResult]
    physics: list[PhysicsCheck] = []
    next_evidence: list[EvidenceRequest] = []
    impact: Optional[ImpactReport] = None
    confidence: float = Field(ge=0, le=1, description="See README 'Confidence': min over mandatory checks")
    human_review_required: bool = True
    authorization: Literal["pending"] = "pending"
    record_revisions: dict[str, str] = Field(default_factory=dict,
        description="Revision of every project record used; a change invalidates this decision")
    observations: list[str] = []
    field_readings: dict[str, dict[str, FieldReading]] = Field(default_factory=dict)
    photo_paths: list[str] = Field(default_factory=list)
    asset_hint: str | None = None
    delay_days: float | None = None
    meta: RunMeta = RunMeta()
    disclaimer: str = ("Advisory verification of the checked fields only. It is not an engineering "
                       "approval; an authorised person releases or holds the work.")

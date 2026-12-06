"""Assemble the photo reader, deterministic decision rules, and local audit trail."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from . import evidence, impact, linkage, obligations, perception, physics, project, quality, verify
from .ledger import Ledger, state_root
from .observations import merge
from .schemas import Decision, DecisionRecord, Gate, IdentityResolution, ImpactReport, ObservationBundle, RunMeta

HEADLINES = {
    Decision.READY_FOR_REVIEW: "Every mandatory check is supported. Send to the authorised reviewer.",
    Decision.MORE_EVIDENCE_REQUIRED: "Do not proceed yet. Collect the requested evidence.",
    Decision.HOLD_ADVISED: "Hold recommended: a mandatory check conflicts with the evidence.",
}


def decide(bundles: list[ObservationBundle], gate: Gate, records: project.Project, *,
           asset_hint: str | None = None, delay_days: float | None = None,
           meta: RunMeta | None = None) -> DecisionRecord:
    start = perf_counter()
    merged = merge(bundles)
    obs = merged.observation
    physics_checks = physics.check(obs)
    linked = linkage.identify(obs, records, asset_hint)

    def cited_source(citation):
        name = citation.locator
        return physics.cite_field(merged.sources[name], obs.fields[name])

    for check in physics_checks:
        check.evidence = [cited_source(citation) for citation in check.evidence]
    linked.evidence = [cited_source(citation) for citation in linked.evidence]
    if merged.conflicting_identity:
        linked = IdentityResolution(status="ambiguous", candidates=linked.candidates, source=linked.source,
                                    evidence=linked.evidence, discriminating_field="serial",
                                    note="The photos show conflicting unit identifiers. Separate the photos by unit.")
    compiled = obligations.compile(gate, linked.asset_id, records) if linked.asset_id is not None else []
    checks, outcome, confidence = verify.verify(merged, linked, compiled, records, physics_checks)
    requests = evidence.requests(merged, linked, checks, physics_checks)
    schedule = None
    if outcome == Decision.HOLD_ADVISED:
        try:
            schedule = impact.assess_impact(linked.asset_id, delay_days, project=records)
        except ValueError as error:
            schedule = ImpactReport(status="not_assessed", assumption="No slip calculated: schedule inputs are invalid.",
                                    note=str(error))
    result = DecisionRecord(decision_id=uuid4().hex, gate=gate, decision=outcome,
                            headline=HEADLINES[outcome], asset=linked, checks=checks, physics=physics_checks,
                            next_evidence=requests, impact=schedule, confidence=confidence,
                            record_revisions=records.revisions, observations=[frame.observation_id for frame in merged.bundle.observations],
                            field_readings={frame.photo: frame.fields for frame in merged.bundle.observations},
                            photo_paths=[frame.photo for frame in merged.bundle.observations],
                            asset_hint=asset_hint, delay_days=delay_days, meta=meta if meta is not None else RunMeta())
    if meta is None:
        result.meta.latency_s = perf_counter() - start
    return result


def _save_crops(record: DecisionRecord, state: Path):
    citations = [*record.asset.evidence, *(cite for check in record.checks for cite in check.evidence),
                 *(cite for check in record.physics for cite in check.evidence)]
    saved = {}
    img = None
    source = None
    for citation in sorted(citations, key=lambda cite: cite.source):
        if citation.kind != "photo" or not quality.valid_box(citation.bbox):
            continue
        key = (citation.source, tuple(citation.bbox))
        if key not in saved:
            if citation.source != source:
                source = citation.source
                img = quality.load(source)
            folder = state / "crops" / record.decision_id
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = folder / (hashlib.sha256(repr(key).encode()).hexdigest()[:24] + ".jpg")
            path.write_bytes(quality.encode_jpeg(quality.crop_box(img, citation.bbox, pad=.01)))
            saved[key] = str(path)
        citation.crop_path = saved[key]


def _photo_paths(photos: list[str]) -> list[str]:
    if not photos:
        raise ValueError("Provide at least one equipment photo.")
    root = perception.ROOT
    allowed = os.environ.get("SITEGATE_PHOTO_DIRS")
    roots = [Path(item).resolve() for item in allowed.split(os.pathsep) if item] if allowed else [
        (root / "photos").resolve(), (root.parent / "photos").resolve(),
    ]
    roots.append((state_root() / "uploads").resolve())
    paths = []
    for photo in photos:
        path = Path(photo).expanduser().resolve()
        if (path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}
                or not any(path.is_relative_to(directory) for directory in roots)):
            raise ValueError("Use a JPG, PNG or WebP inside an approved equipment photo directory.")
        if not path.is_file():
            raise ValueError(f"Equipment photo does not exist: {path}")
        paths.append(str(path))
    return list(dict.fromkeys(paths))


def inspect(photos: list[str], gate: Gate = "pre_installation", asset_hint: str | None = None,
            delay_days: float | None = None) -> DecisionRecord:
    start = perf_counter()
    if gate not in ("pre_installation", "receiving"):
        raise ValueError(f"Unknown gate: {gate}")
    paths = _photo_paths(photos)
    root = project.project_root()
    state = state_root().resolve()
    records = project.load(root)
    meta = RunMeta()
    bundles = [perception.read_photo(photo, f"photo-{index}", meta) for index, photo in enumerate(paths, 1)]
    result = decide(bundles, gate, records, asset_hint=asset_hint, delay_days=delay_days, meta=meta)
    _save_crops(result, state)
    result.meta.latency_s = perf_counter() - start
    Ledger(state=state, project=root).append(result)
    return result


def add_evidence(decision_id: str, photo_paths: list[str]) -> DecisionRecord:
    if not photo_paths:
        raise ValueError("Provide at least one new equipment photo.")
    record = Ledger().get(decision_id)
    return inspect([*record.photo_paths, *photo_paths], record.gate, record.asset_hint, record.delay_days)

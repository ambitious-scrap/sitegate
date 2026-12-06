"""Resolve competing photo readings while retaining each winning source frame."""
from __future__ import annotations

from dataclasses import dataclass

from .linkage import normal_serial, normal_text
from .physics import read_field
from .schemas import FieldReading, Observation, ObservationBundle

IDENTIFIERS = ("serial", "asset_tag")


def _key(name: str, reading: FieldReading) -> tuple[str, str]:
    compare = normal_serial if name == "serial" else normal_text
    return compare(reading.value), (reading.unit or "").strip()


@dataclass(frozen=True)
class MergedEvidence:
    bundle: ObservationBundle
    observation: Observation
    sources: dict[str, Observation]
    conflicting_identity: bool

    def ties_to_unit(self, frame: Observation) -> bool:
        return any(
            _key(name, actual) == _key(name, agreed)
            for name in IDENTIFIERS
            if (actual := read_field(frame, name)) and (agreed := read_field(self.observation, name))
        )


def merge(bundles: list[ObservationBundle]) -> MergedEvidence:
    frames = [frame for bundle in bundles for frame in bundle.observations]
    if not frames:
        raise ValueError("inspection requires at least one equipment observation")
    fields = {}
    sources = {}
    identified_frames = []
    identifier_kinds = set()
    linked_kinds = False
    for frame in frames:
        kinds = [name for name in IDENTIFIERS if read_field(frame, name)]
        if kinds:
            identified_frames.append(frame)
            identifier_kinds.update(kinds)
            linked_kinds |= len(kinds) == len(IDENTIFIERS)
    # When at least one frame has an identifier, an unrelated anonymous close-up
    # cannot fill a checked value that the identified unit's own frames did not show.
    usable_frames = identified_frames or frames
    # Separate serial-only and tag-only photos may show different equipment.
    conflicting_identity = len(identifier_kinds) > 1 and not linked_kinds
    for name in dict.fromkeys(name for frame in frames for name in frame.fields):
        accepted = [(frame, item) for frame in usable_frames if (item := read_field(frame, name))]
        distinct = {_key(name, reading) for _, reading in accepted}
        if len(distinct) == 1:
            frame, reading = max(accepted, key=lambda pair: (pair[1].agreement, pair[0].quality.verdict == "usable"))
            fields[name] = reading
            sources[name] = frame
        else:
            if len(distinct) > 1 and name in IDENTIFIERS:
                conflicting_identity = True
            fields[name] = FieldReading(name=name, readings=[value for frame in frames
                                        if (item := frame.fields.get(name)) for value in item.readings or [item.value]])
    categories = {normal_text(frame.equipment_type): frame.equipment_type for frame in usable_frames if frame.equipment_type}
    merged = frames[-1].model_copy(update={"fields": fields, "equipment_type": next(iter(categories.values()))
                                         if len(categories) == 1 else None})
    combined = bundles[-1].model_copy(update={
        "observations": frames,
        "location_evidence": [location for bundle in bundles for location in bundle.location_evidence],
        "measurements": [measurement for bundle in bundles for measurement in bundle.measurements],
    })
    return MergedEvidence(combined, merged, sources, conflicting_identity)

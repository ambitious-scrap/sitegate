"""Turn uncertainty into a specific next piece of evidence."""
from __future__ import annotations

from .observations import MergedEvidence
from .schemas import CheckResult, CheckStatus, EvidenceRequest, IdentityResolution, PhysicsCheck

NAMES = {"serial": "serial number", "asset_tag": "asset tag", "model": "model number",
         "manufacturer": "manufacturer name", "voltage_v": "voltage rating",
         "power_kw": "real power rating", "power_kva": "apparent power rating",
         "phase": "phase marking", "category": "equipment type"}


def requests(evidence: MergedEvidence, identity: IdentityResolution, checks: list[CheckResult],
             physics: list[PhysicsCheck]) -> list[EvidenceRequest]:
    result = []

    def request(kind, instruction, why, resolves, priority, obligation=None):
        result.append(EvidenceRequest(for_obligation=obligation, kind=kind, instruction=instruction,
                                      why=why, resolves=resolves, priority=priority))

    def photo_instruction(field):
        frames = evidence.bundle.observations
        glare = next((frame.quality.glare_side for frame in reversed(frames) if frame.quality.glare_side), None)
        if glare:
            direction = "left" if glare.endswith("right") else "right" if glare.endswith("left") else "to one side"
            return f"Glare is {glare}; move about 30 cm {direction} and retake with the {field} in focus."
        if any(any(issue.startswith('blur') for issue in frame.quality.issues) for frame in frames):
            return f"Hold the camera steady, tap to focus on the {field}, and retake the close-up."
        return f"Take a sharp, glare-free close-up showing the {field}."

    if identity.status != "identified" or evidence.conflicting_identity:
        field = identity.discriminating_field or "serial"
        label = NAMES.get(field, field)
        kind = "serial_closeup" if field == "serial" else "nameplate_closeup"
        request(kind, photo_instruction(label), identity.note or "The unit has not been uniquely identified.", field, 1)
        if identity.status == "unknown_asset":
            request("document", "Provide the register row for the photographed unit if the serial is already readable.",
                    "No register entry is supported by the current photographs.", "equipment_register", 5)

    for check in checks:
        if check.status != CheckStatus.UNKNOWN:
            continue
        obligation = check.obligation
        name = obligation.check
        kind = obligation.evidence_needed
        common = (check.reason, name)
        oid = obligation.obligation_id
        if obligation.expected is None or kind == "document" or check.reason.startswith("Missing project record"):
            request("document", f"Provide or confirm {obligation.source.source}, {obligation.source.locator}.",
                    *common, 5, oid)
        elif kind == "location_in_frame":
            request("location_in_frame", "Photograph the unit with the room tag in the same frame. Include a legible serial or asset tag tying the frame to this unit.",
                    *common, 4, oid)
        elif kind == "measurement_photo":
            request("measurement_photo", "Photograph the equipment's service clearance with a tape measure and both endpoints in frame.",
                    *common, 6, oid)
        elif kind == "human_decision":
            request("human_decision", f"Have the authorised reviewer confirm: {obligation.description}.", *common, 6, oid)
        else:
            field = {"identity": "serial", "approved_model": "model"}.get(name, name)
            has_optical_issue = any(frame.quality.issues for frame in evidence.bundle.observations)
            request("serial_closeup" if field == "serial" else "retake_photo" if has_optical_issue else "nameplate_closeup",
                    photo_instruction(NAMES.get(field, field)), *common, 1 if field == "serial" else 2, oid)

    anomalies = [item.detail for item in physics if item.status == "inconsistent"]
    if anomalies:
        request("nameplate_closeup", photo_instruction("entire electrical ratings block"),
                " ".join(anomalies), "physics_consistency", 3)
    return sorted(result, key=lambda item: item.priority)

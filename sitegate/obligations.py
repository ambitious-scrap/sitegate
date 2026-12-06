"""Translate records into deterministic, individually cited obligations."""
from __future__ import annotations

from .project import Project
from .schemas import Citation, Gate, Obligation


def compile(gate: Gate, asset_id: str, project: Project) -> list[Obligation]:
    asset = project.equipment[asset_id]
    locator = f"asset_id={asset_id}"

    def compile_check(check, description, expected, evidence, source, **options):
        return Obligation(obligation_id=f"{asset_id}:{check}", check=check, description=description,
                          expected=expected if expected != "" else None, evidence_needed=evidence,
                          source=source if isinstance(source, Citation) else project.cite(source, locator), **options)

    sub_id = asset.get("submittal_id", "")
    sub = project.submittals.get(sub_id, {})
    sub_locator = f"{locator}; submittal_id={sub_id or '(missing)'}"
    if sub.get("section"):
        sub_locator += f"; section={sub['section']}"
    sub_source = project.cite("submittals.yaml", sub_locator)
    approved = {key: str(sub[key]) for key in ("manufacturer", "model") if sub.get(key)}
    identity = compile_check("identity", "Serial matches the register", asset.get("serial"),
                             "serial_closeup", "equipment_register.csv")
    model = compile_check("approved_model", "Manufacturer and model match the approved submittal",
                          approved or None, "nameplate_closeup", sub_source)
    if gate == "receiving":
        po = asset.get("po_line", "")
        order = project.orders.get(po, {})
        source = project.cite("purchase_orders.csv", f"{locator}; po_line={po or '(missing)'}")
        return [identity, compile_check("po_line", "An order line exists for the asset", po, "document", source),
                compile_check("qty_delivered", "Delivered quantity equals ordered quantity",
                              order.get("qty_ordered"), "document", source), model]
    if gate != "pre_installation":
        raise ValueError(f"unknown gate: {gate}")
    checks = [identity, model, compile_check("voltage_v", "Voltage meets the approved rating", sub.get("voltage_v"),
                                            "nameplate_closeup", sub_source, unit="V", tolerance_pct=5),
              compile_check("phase", "Phase matches the approved rating", sub.get("phase"),
                            "nameplate_closeup", sub_source)]
    for check, unit in (("power_kva", "kVA"), ("power_kw", "kW")):
        if sub.get(check) is not None:
            checks.append(compile_check(check, f"Power matches the approved {unit} rating", sub[check],
                                        "nameplate_closeup", sub_source, unit=unit))
    checks.append(compile_check("assigned_room", "Equipment is in its assigned room", asset.get("assigned_room"),
                                "location_in_frame", "equipment_register.csv"))
    if sub.get("clearance_m") is not None:
        checks.append(compile_check("clearance", "Service clearance meets the minimum", sub["clearance_m"],
                                    "measurement_photo", sub_source, unit="m"))
    return checks

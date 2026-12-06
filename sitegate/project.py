"""Read the project register and keep the exact input revisions with each decision."""
from __future__ import annotations

import csv
import hashlib
import io
import os
from dataclasses import dataclass
from pathlib import Path

import yaml

from .schemas import Citation

DEFAULT_PROJECT = Path(__file__).resolve().parent.parent / "sample_project"
CSV_KEYS = {
    "equipment_register.csv": "asset_id",
    "purchase_orders.csv": "po_line",
    "rooms.csv": "room_id",
    "schedule.csv": "activity_id",
    "deliveries.csv": "delivery_id",
}
RECORD_FILES = (*CSV_KEYS, "submittals.yaml")


def project_root() -> Path:
    return Path(os.environ.get("SITEGATE_PROJECT", DEFAULT_PROJECT))


def _read(root: Path, name: str) -> bytes | None:
    try:
        return (root / name).read_bytes()
    except FileNotFoundError:
        return None


def _revision(data: bytes | None) -> str:
    return hashlib.sha256(data).hexdigest() if data is not None else "missing"


def record_revisions(root: Path | None = None) -> dict[str, str]:
    root = root or project_root()
    return {name: _revision(_read(root, name)) for name in RECORD_FILES}


def _rows(data: bytes | None, key: str, name: str) -> dict[str, dict[str, str]]:
    if data is None:
        return {}
    lines = io.StringIO(data.decode("utf-8-sig"))
    while True:
        pos = lines.tell()
        if not lines.readline().lstrip().startswith("#"):
            lines.seek(pos)
            break
    reader = csv.DictReader(lines)
    if key not in (reader.fieldnames or ()):
        raise ValueError(f"{name}: missing {key} column")
    out = {}
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"{name}: row {reader.line_num} does not match the header")
        cleaned = {column: value.strip() for column, value in row.items()}
        identity = cleaned[key]
        if not identity or identity in out:
            raise ValueError(f"{name}: blank or duplicate {key} on row {reader.line_num}")
        out[identity] = cleaned
    return out


@dataclass(frozen=True)
class Project:
    equipment: dict
    orders: dict
    submittals: dict
    rooms: dict
    schedule: dict
    deliveries: dict
    revisions: dict[str, str]

    def cite(self, file: str, locator: str, quote: str | None = None) -> Citation:
        return Citation(kind="record", source=file, locator=locator, revision=self.revisions[file], quote=quote)

    def room_for(self, marker: str) -> str | None:
        token = marker.strip().casefold()
        if not token:
            return None
        rooms = [room_id for room_id, room in self.rooms.items()
                 if any(token == text.strip().casefold() for text in
                        (room_id, room.get("name", ""), room.get("qr_text", "")))]
        return rooms[0] if len(rooms) == 1 else None


def load(root: Path | None = None) -> Project:
    root = root or project_root()
    data = {name: _read(root, name) for name in RECORD_FILES}
    equipment, orders, rooms, schedule, deliveries = (
        _rows(data[name], key, name) for name, key in CSV_KEYS.items())
    submittal_data = data["submittals.yaml"]
    submittals = yaml.safe_load(submittal_data) if submittal_data else {}
    if not isinstance(submittals, dict) or not all(isinstance(row, dict) for row in submittals.values()):
        raise ValueError("submittals.yaml must map submittal IDs to record objects")
    return Project(equipment, orders, submittals, rooms, schedule, deliveries,
                   {name: _revision(blob) for name, blob in data.items()})

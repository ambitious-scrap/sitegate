"""Local append-only decision history with EPCIS-style what/where/when/why fields."""
from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .project import project_root, record_revisions
from .schemas import DecisionRecord, Epistemic

DEFAULT_STATE = Path(__file__).resolve().parent.parent / ".state"


def state_root() -> Path:
    return Path(os.environ.get("SITEGATE_STATE", DEFAULT_STATE))


def _event(event_type, what, why, where=None):
    return {"type": event_type, "what": what, "where": where,
            "when": datetime.now(timezone.utc).isoformat(), "why": why}


class Ledger:
    def __init__(self, state: Path | None = None, project: Path | None = None):
        self.path = (state or state_root()) / "events.jsonl"
        self.project = (project or project_root()).resolve()

    @contextmanager
    def _open(self, exclusive):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(self.path, "a+", opener=_private_open, encoding="utf-8") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
            stream.seek(0)
            yield stream
            if exclusive:
                stream.flush()

    def _events(self, stream):
        for line in stream:
            event = json.loads(line)
            if event["project"] == str(self.project):
                yield event

    def _write(self, stream, *events):
        for event in events:
            event["project"] = str(self.project)
        stream.write("".join(json.dumps(event, separators=(",", ":")) + "\n" for event in events))

    def append(self, record: DecisionRecord):
        room = next((check.observed for check in record.checks
                     if check.obligation.check == "assigned_room" and check.observed_state == Epistemic.observed), None)
        with self._open(exclusive=True) as stream:
            self._write(stream,
                        _event("observed", {"decision_id": record.decision_id, "photos": record.photo_paths},
                               "Evidence supplied for review.", room),
                        _event("decision", record.model_dump(mode="json"), record.gate, room))

    def get(self, decision_id: str) -> DecisionRecord:
        with self._open(exclusive=False) as stream:
            for event in self._events(stream):
                if event["type"] == "decision" and event["what"]["decision_id"] == decision_id:
                    return DecisionRecord.model_validate(event["what"])
        raise ValueError(f"No decision {decision_id!r} in this project's ledger")

    def revalidate(self) -> list[dict]:
        with self._open(exclusive=True) as stream:
            current = record_revisions(self.project)
            stale = []
            seen = set()
            decisions = []
            for event in self._events(stream):
                if event["type"] == "revision":
                    affected = event["what"]
                    seen.add((affected["decision_id"], tuple(sorted(affected["current_revisions"].items()))))
                elif event["type"] == "decision":
                    decisions.append(event["what"])
            snapshot = tuple(sorted(current.items()))
            for record in decisions:
                changed = [name for name, revision in record["record_revisions"].items() if current.get(name) != revision]
                if not changed:
                    continue
                decision_id = record["decision_id"]
                item = {"decision_id": decision_id, "status": "STALE", "changed_files": changed}
                stale.append(item)
                if (decision_id, snapshot) not in seen:
                    self._write(stream, _event("revision", {**item, "current_revisions": current},
                                               "One or more project records changed; inspect again."))
            return stale


def _private_open(path, flags):
    return os.open(path, flags, 0o600)


def revalidate() -> list[dict]:
    return Ledger().revalidate()

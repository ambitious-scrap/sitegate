"""Run inspections, replay evaluations, generate QR tags, and check revisions."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import quote


def main():
    parser = argparse.ArgumentParser(prog="sitegate")
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="Inspect equipment-only photos")
    inspect.add_argument("photos", nargs="+")
    inspect.add_argument("--gate", choices=("pre_installation", "receiving"), default="pre_installation")
    inspect.add_argument("--asset-hint")
    inspect.add_argument("--delay-days", type=float)
    add = commands.add_parser("add-evidence", help="Reinspect with additional equipment-only photos")
    add.add_argument("decision_id")
    add.add_argument("photos", nargs="+")
    get = commands.add_parser("get", help="Fetch a saved decision")
    get.add_argument("decision_id")
    commands.add_parser("revalidate", help="Check saved decisions for stale record revisions")
    tags = commands.add_parser("tags", help="Generate printable room and asset QR tags")
    tags.add_argument("--out", type=Path, default=Path(".state/tags"))
    evaluation = commands.add_parser("eval", help="Evaluate photo labels or run offline rules fixtures")
    evaluation.add_argument("--labels", type=Path, default=Path("eval/labels.csv"))
    evaluation.add_argument("--truth", type=Path, default=Path("eval/truth.json"))
    evaluation.add_argument("--split", choices=("all", "dev", "holdout"), default="all")
    evaluation.add_argument("--fixtures", type=Path, metavar="MANIFEST")
    args = parser.parse_args()
    try:
        payload = run(args)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"sitegate: {error}", file=sys.stderr)
        return 1
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def run(args):
    from . import engine, project
    from .ledger import Ledger

    match args.command:
        case "inspect":
            return engine.inspect(args.photos, args.gate, args.asset_hint, args.delay_days).model_dump(mode="json")
        case "add-evidence":
            return engine.add_evidence(args.decision_id, args.photos).model_dump(mode="json")
        case "get":
            return Ledger().get(args.decision_id).model_dump(mode="json")
        case "revalidate":
            return Ledger().revalidate()
        case "tags":
            import qrcode
            records = project.load()
            paths = []
            codes = [("room", room_id, f"ROOM:{room_id}") for room_id in records.rooms]
            codes.extend(("asset", asset_id, f"ASSET:{row.get('asset_tag') or asset_id}")
                         for asset_id, row in records.equipment.items())
            for kind, key, payload in codes:
                args.out.mkdir(parents=True, exist_ok=True)
                path = args.out / (kind + "-" + quote(key, safe="") + ".png")
                qrcode.make(payload).save(path)
                paths.append(str(path))
            return {"tags": paths}
        case "eval":
            from .evaluation import evaluate_fixtures, evaluate_photos
            if args.fixtures is not None:
                return evaluate_fixtures(args.fixtures)
            return evaluate_photos(args.labels, args.truth, args.split)


if __name__ == "__main__":
    raise SystemExit(main())

"""Perception: read a nameplate photo into fields, with a box for every value.

Design rules (see README):
  * The model never sees project records, so it cannot "read" the value it expects.
  * Each critical field is read from several views (original, contrast-equalised,
    nameplate crop). Disagreement -> the field is disputed, not guessed.
    These views come from ONE photo, so they are correlated: agreement is a
    necessary check, not proof. A new photo is the only real second witness.
  * Every model response is cached on disk, so runs are reproducible and the
    eval can be replayed offline (SITEGATE_MODE=replay).
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
from dotenv import load_dotenv

from . import quality as q
from .schemas import Citation, FieldReading, LocationEvidence, Observation, ObservationBundle, RunMeta

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
load_dotenv(ROOT.parent / ".env")
CACHE_DIR = Path(os.environ.get("SITEGATE_CACHE", ROOT / ".cache" / "perception"))
MODEL = os.environ.get("SITEGATE_MODEL", "gemini-3.1-flash-lite")
# Paid Gemini 3.1 Flash-Lite text/image input and output rates per million tokens.
PRICE_IN = float(os.environ.get("SITEGATE_PRICE_IN", "0.25"))
PRICE_OUT = float(os.environ.get("SITEGATE_PRICE_OUT", "1.50"))

CRITICAL = ["manufacturer", "model", "serial", "voltage_v", "current_a", "power_kva",
            "power_kw", "phase", "frequency_hz", "power_factor", "cooling_capacity_kw", "asset_tag"]

PROMPT = """You are reading an equipment NAMEPLATE / rating plate in a photo taken on a construction site.
Transcribe only what is printed and clearly legible. Never guess, complete or "correct" a value.
If a field is absent, cut off, blurred or hidden by glare, return value null and legible false.

Return JSON:
{
  "equipment_type": short noun or null (e.g. "split AC outdoor unit", "UPS", "pump motor"),
  "single_equipment_visible": true/false (true only when you see exactly one equipment unit's body, not just a label or a sign),
  "nameplate_found": true/false,
  "nameplate_box_2d": [ymin,xmin,ymax,xmax] (0-1000) or null,
  "fields": [
    {"name": one of %s or another snake_case name,
     "value": exact printed text of the value only (no unit), or null,
     "unit": printed unit or null,
     "legible": true/false,
     "box_2d": [ymin,xmin,ymax,xmax] (0-1000) of where the value is printed, or null}
  ],
  "location_signs": [ {"text": exact text of any room / area / location sign or tag visible in the frame,
                       "box_2d": [...]} ]
}
Rules: if a plate lists several voltages or currents (e.g. ranges, 220-240), copy the text exactly.
For serial numbers copy every character exactly, preserving letters vs digits.
""" % CRITICAL


def _norm(v: str | None) -> str | None:
    if v is None:
        return None
    v = " ".join(v.split()).casefold()
    return v or None


class GeminiReader:
    def __init__(self, model: str = MODEL):
        from google import genai  # lazy: replay mode needs no key
        key_name = os.environ.get("SITEGATE_GEMINI_KEY_ENV")
        key = os.environ.get(key_name) if key_name else (
            os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
        if not key:
            raise RuntimeError(f"{key_name or 'GEMINI_API_KEY'} not set (or use SITEGATE_MODE=replay)")
        self.client = genai.Client(api_key=key)
        self.model = model

    def read(self, jpeg: bytes, meta: RunMeta) -> dict[str, Any]:
        from google.genai import types
        t0 = time.perf_counter()
        resp = self.client.models.generate_content(
            model=self.model,
            contents=[types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"), PROMPT],
            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0),
        )
        u = resp.usage_metadata
        meta.llm_calls += 1
        if u:
            meta.input_tokens += u.prompt_token_count or 0
            meta.output_tokens += (u.candidates_token_count or 0) + (getattr(u, "thoughts_token_count", 0) or 0)
        meta.latency_s += time.perf_counter() - t0
        if self.model not in meta.models:
            meta.models.append(self.model)
        try:
            result = json.loads(resp.text or "")
        except json.JSONDecodeError as error:
            raise RuntimeError("Gemini did not return a valid observation") from error
        if not isinstance(result, dict):
            raise RuntimeError("Gemini returned an invalid observation shape")
        return result


def _cached_read(view_name: str, jpeg: bytes, meta: RunMeta, get_reader) -> dict[str, Any]:
    key = hashlib.sha256()
    key.update(MODEL.encode())
    key.update(PROMPT.encode())
    key.update(jpeg)
    path = CACHE_DIR / f"{key.hexdigest()}.json"
    if path.exists():
        return json.loads(path.read_text())
    if os.environ.get("SITEGATE_MODE") == "replay":
        raise RuntimeError(f"replay mode: no cached read for {view_name}")
    result = get_reader().read(jpeg, meta)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    # Atomic publication so simultaneous readers never see a partial JSON file.
    from tempfile import NamedTemporaryFile
    with NamedTemporaryFile(mode="w", dir=CACHE_DIR, delete=False, encoding="utf-8") as tmp:
        json.dump(result, tmp)
    Path(tmp.name).replace(path)
    return result


def _items(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _original_box(box, bounds, shape):
    if not q.valid_box(box):
        return None
    if bounds is None:
        return box
    y0, x0, y1, x1 = bounds
    h, w = shape[:2]
    return [int((offset + value / 1000 * span) * 1000 / dim) for value, offset, span, dim in
            zip(box, (y0, x0, y0, x0), (y1 - y0, x1 - x0) * 2, (h, w) * 2, strict=True)]


def _vote(reads, bounds, shape) -> dict[str, FieldReading]:
    views = []
    for view in reads:
        by_name = {}
        for field in _items(view.get("fields")):
            name = field.get("name")
            value = field.get("value")
            unit = field.get("unit")
            if (name in CRITICAL and field.get("legible") is True and isinstance(value, str)
                    and _norm(value) and (unit is None or isinstance(unit, str))):
                # Preserve unit case: mW and MW are different physical units.
                by_name.setdefault(name, []).append((value, unit, field.get("box_2d")))
        views.append(by_name)
    fields = {}
    for name in CRITICAL:
        if not any(name in view for view in views):
            continue
        hits = [view.get(name, []) for view in views]
        pairs = Counter((_norm(value), (unit or "").strip())
                        for hit in hits for value, unit, _ in hit)
        top, count = pairs.most_common(1)[0]
        agreement = min(count, len(views)) / len(views)
        legible = (len(pairs) == 1 and all(len(hit) <= 1 for hit in hits)
                   and count >= 2 and agreement >= 0.6)
        raw = [hit[0][0] if len(hit) == 1 else None for hit in hits]
        box = None
        if legible:
            for i, hit in enumerate(hits):
                if hit:
                    box = _original_box(hit[0][2], bounds if i == 2 else None, shape)
                    if q.valid_box(box):
                        break
                    box = None
            legible = box is not None
        fields[name] = FieldReading(
            name=name, value=next((value for value in raw if value is not None), None) if legible else None,
            unit=top[1] or None if legible else None, readings=raw,
            agreement=agreement, legible=legible, bbox=box,
        )
    return fields


def observe(photo: str | Path, observation_id: str | None = None, meta: RunMeta | None = None) -> Observation:
    if meta is None:
        meta = RunMeta()
    photo = str(photo)
    img = q.load(photo)
    qual = q.assess_image(img, photo)
    obs = Observation(observation_id=observation_id or Path(photo).stem, photo=photo, quality=qual)
    asset_codes = {}
    for tag in q.decode_qr(img):
        prefix, _, value = tag["text"].partition(":")
        if not value.strip():
            continue
        value = value.strip()
        if prefix == "ROOM":
            obs.location_tags.append({**tag, "text": value})
        elif prefix == "ASSET":
            asset_codes.setdefault(_norm(value), (value, tag["bbox"]))
    if len(asset_codes) == 1:
        value, box = next(iter(asset_codes.values()))
        obs.fields["asset_tag"] = FieldReading(
            name="asset_tag", value=value, agreement=1.0, legible=True, bbox=box)
    elif asset_codes:
        obs.fields["asset_tag"] = FieldReading(
            name="asset_tag", readings=[value for value, _ in asset_codes.values()])

    # Glare may be on a small part of the plate even in an otherwise usable frame.
    # Global brightness alone never proves a nameplate value is absent.
    if qual.sharpness < q.SHARP_UNUSABLE:
        obs.notes.append("Photo too blurred to read: " + "; ".join(qual.issues))
        return obs

    reader = None

    def get_reader():
        nonlocal reader
        if reader is None:
            reader = GeminiReader()
        return reader

    reads = [_cached_read("original", q.encode_jpeg(img), meta, get_reader),
             _cached_read("clahe", q.encode_jpeg(q.clahe(img)), meta, get_reader)]
    first = reads[0]
    nameplate = first.get("nameplate_box_2d")
    bounds = None
    if first.get("nameplate_found") is True and q.valid_box(nameplate):
        bounds = q.crop_bounds(img.shape, nameplate)
        y0, x0, y1, x1 = bounds
        crop = img[y0:y1, x0:x1]
        if min(crop.shape[:2]) > 40:
            scale = 1400 / max(crop.shape[:2])
            if scale > 1:
                crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            reads.append(_cached_read("crop", q.encode_jpeg(crop), meta, get_reader))
    obs.model = MODEL
    if MODEL not in meta.models:
        meta.models.append(MODEL)
    types = [r.get("equipment_type") for r in reads[:2]]
    if isinstance(types[0], str) and isinstance(types[1], str) and _norm(types[0]) == _norm(types[1]):
        obs.equipment_type = types[0]
    voted = _vote(reads, bounds, img.shape)
    voted.update(obs.fields)
    obs.fields = voted
    obs.equipment_visible = all(r.get("single_equipment_visible") is True for r in reads[:2])
    confirmed = {s["text"].strip().casefold() for s in _items(reads[1].get("location_signs"))
                 if isinstance(s.get("text"), str) and q.valid_box(s.get("box_2d"))}
    for sign in _items(first.get("location_signs")):
        text = sign.get("text")
        box = sign.get("box_2d")
        if isinstance(text, str) and text.strip() and text.strip().casefold() in confirmed and q.valid_box(box):
            obs.location_tags.append({"text": text.strip(), "method": "sign_text", "bbox": box})
    meta.est_cost_usd = meta.input_tokens / 1e6 * PRICE_IN + meta.output_tokens / 1e6 * PRICE_OUT
    return obs


def read_photo(photo: str | Path, observation_id: str, meta: RunMeta) -> ObservationBundle:
    obs = observe(photo, observation_id, meta)
    return ObservationBundle(
        bundle_id=observation_id,
        captured_at=datetime.fromtimestamp(Path(photo).stat().st_mtime, timezone.utc),
        source_kind="photo",
        observations=[obs],
        location_evidence=[
            LocationEvidence(
                room_id=tag["text"], method=tag["method"], colocated=obs.equipment_visible,
                citation=Citation(kind="photo", source=obs.photo, locator="room tag",
                                  bbox=tag["bbox"], quote=tag["text"]),
            )
            for tag in obs.location_tags
        ],
    )

# SiteGate

**Kaya AI Grand Challenge · Track 02: Contextual Intelligence · Students**

SiteGate checks equipment before receiving or installation. It reads the photos, matches the equipment without using its room, and checks the project records. When it can’t tell, it asks for the next usable photo or document. A person decides whether to release or hold the work.

## Run it

```sh
uv sync
```

Use Python 3.12 on macOS or Linux. Copy [`.env.example`](.env.example) to `.env` and set `GEMINI_API_KEY`. An exported value takes precedence over the file. SiteGate loads the repository’s `.env`, then the adjacent session’s `.env` if present.

```sh
# Runs end-to-end deterministic checks without a key or photos; explicitly fictional.
uv run sitegate eval --fixtures eval/rules_cases.json
uv run pytest -q

# For live use: populate the project records and add your equipment-only photos first.
uv run sitegate tags
uv run sitegate inspect photos/equipment.jpg --gate pre_installation
uv run sitegate add-evidence DECISION_ID photos/retake.jpg
uv run sitegate revalidate
```

`SITEGATE_PROJECT` selects the project folder; [`sample_project`](sample_project) contains FICTIONAL record templates. Enter values transcribed from your own equipment and approved documents. Put photos in the checkout’s `photos/` folder or its sibling `photos/` folder, or configure approved directories with `SITEGATE_PHOTO_DIRS` (colon-separated). Files are never accepted from outside those directories. Do not include people, reflections of people, or confidential records. Live mode sends image views (not records) to Google. `SITEGATE_MODE=replay` uses the local cache and fails explicitly on a missing read. Images, cache, private project files, and decision history should not be published.

### Local browser interface

```sh
uv run uvicorn sitegate.web:app --host 127.0.0.1 --port 8765
```

Open [the local inspection page](http://127.0.0.1:8765/). Upload one to four equipment-only photos, run the gate, and inspect the verdict, evidence crops, source rows, and follow-up requests. Uploads, crops and decisions are stored in the ignored `.state/` directory. Keep the server bound to loopback; it does not implement shared-user authentication. This optional interface was verified on local fixtures; use CLI and MCP for the submission unless the real-photo checkpoint passes.

The optional interface takes visual cues from [Kaya’s public app entry](https://app.usekaya.ai/) and [Amber’s product page](https://usekaya.ai/products/amber). SiteGate is an independent challenge prototype, not an official Kaya application.

### MCP (stdio)

Replace the two example paths with your actual `uv` binary and clone path (the SDK uses `MCPServer` v2):

```json
{
  "mcpServers": {
    "sitegate": {
      "command": "/absolute/path/to/uv",
      "args": ["--directory", "/absolute/path/to/sitegate", "run", "sitegate-mcp"]
    }
  }
}
```

- `inspect_equipment(photo_paths, gate="pre_installation", asset_hint=null)` — returns `DecisionRecord`: decision, confidence, mandatory checks, exact citations, and next evidence. The other gate is `receiving`.
- `get_next_evidence(decision_id)` and `add_evidence(decision_id, photo_paths)` — preview the request, then reinspect without modifying the earlier decision.
- `get_decision_record(decision_id)` and `revalidate_decisions()` — fetch the original decision or list decisions now `STALE`, with changed files.
- `assess_impact(asset_id, delay_days=null)` — lists downstream blocks. It calculates project-finish slip only when a delay is supplied.

An advisory decision is `READY_FOR_REVIEW`, `MORE_EVIDENCE_REQUIRED`, or `HOLD_ADVISED`. Every result requires human review; authorization remains `pending`. A failed mandatory check can recommend a hold. A missing or disputed value is `UNKNOWN`. A physics inconsistency requests the ratings block and lowers confidence; it cannot cause a hold on its own. A room tag must map to the room register and appear in a photo that shows and identifies the equipment. A separate tag shot is not observed location.

## What runs locally

1. **Read:** Original, local-contrast, and (when found) nameplate-crop views of each photo. Accept a field only with two agreeing views, no contradictory legible value or unit, and a usable evidence box. Unrelated anonymous close-ups cannot fill mandatory ratings for an identified unit. Raw readings and boxes stay with the decision. The timestamp used for a photo bundle is the file modification time, not trusted EXIF.
2. **Match:** Fixed Fellegi–Sunter log₂ weights are below. Missing fields add zero. Serial comparison normalizes punctuation/case; OCR confusions (`O/0`, `I/1/L`, `S/5`, `B/8`, `Z/2`) and edit distance ≤1 earn half the agree weight. Exact serial matching is then checked against the register. An asset hint never changes the scores. Room never enters the matcher.
3. **Decide:** Python checks the approved submittal, room register, and, for receiving, the order and reported delivery quantity. A mapped room conflict gets the photo and the corresponding record citations. All checks are revision-bound; `revalidate_decisions` flags any changed input file. Log events are local append-only JSONL; this is not a tamper-proof store.

| Match field | Agree (bits) | Disagree (bits) |
| --- | ---: | ---: |
| Serial | +12 | −8 |
| Asset tag (register tag or asset ID) | +12 | −8 |
| Model | +5 | −4 |
| Manufacturer | +1.5 | −3 |
| Voltage | +1 | −2 |
| Equipment category | +0.5 | −1 |

The matcher normalizes `2^weight` across candidates and a not-in-register hypothesis (+4 bits). Identification requires a score share ≥0.9 and a lead ≥6 bits. This is an open-set heuristic, not a learned probability. Check confidence is the source-view agreement × the identity score share, ×0.6 if any physics check is inconsistent, ×0.8 for a marginal photo. An unknown check scores 0. A room QR or a usable documentary fact starts with agreement 1. The minimum over mandatory checks is the decision confidence. A high score does not waive review.

## Model, cost, and evaluation

The only AI model is [Gemini 3.8 Flash](https://aistudio.google.com/docs/models/gemini-3.8-flash), available in the team key’s model list. On [Google’s published paid pricing](https://aistudio.google.com/docs/pricing#gemini-3.8-flash), through December 2026 the rates are **US$0.75 per million input tokens** and **US$3.75 per million output tokens**, including thinking output. Change `SITEGATE_MODEL`, `SITEGATE_PRICE_IN`, and `SITEGATE_PRICE_OUT` together if your model/tariff changes. `meta` reports model IDs, paid-rate estimate from actual uncached token counts, provider calls, and elapsed time through crop generation. Cached reads cost $0 for the current run. No live cost or latency has been measured yet.

| Metric | FICTIONAL rules run | Real-photo run |
| --- | ---: | ---: |
| Cases | 14 | 0 |
| Decision accuracy | 14/14 | — |
| **False-ready** among expected HOLD or MORE | **0/10** | — |
| False-hold among expected READY or MORE | 0/10 | — |
| Correct first evidence request | 6/6 | — |
| Correct asset among known identities | 11/11 | — |
| Field-reading accuracy | Not measured | — |
| Mean estimated cost / latency | $0 / 0.59 ms (rules only) | — |

[Raw rules run](eval/rules_results.json) · [Photo manifest](eval/labels.csv) · [Recorded photo run](eval/photo_results.json). The rules run tests hand-written observations, not Gemini or real-world safety. No independent real-photo sample exists for a statistical claim. For a future independent holdout with 0 false-ready out of *N* unsafe cases, the approximate 95% upper bound is 3/*N* (capped at 100%).

Add 4–6 labelled photos to `dev`, hold back the rest by physical equipment (not by crop or retake), and transcribe the visible fields into [`truth.json`](eval/truth.json). See the [evaluation format](eval/README.md). Cache live reads before running `SITEGATE_MODE=replay uv run sitegate eval --split holdout`.

## Data and limitations

- Real benchmark inputs must be equipment-only photos taken by the team, with permission and no personal or confidential data. No real photos have been included or evaluated. The FICTIONAL project templates contain no invented asset records; the separate FICTIONAL rule scenarios have invented project assignments and serial strings strictly as test inputs, not manufacturer specifications. Product identifiers are real [Schneider Electric SRT3000XLI](https://www.se.com/ww/en/product/SRT3000XLI/) and [SRT2200XLI](https://www.se.com/ww/en/product/SRT2200XLI/).
- All three views of a photo share the same pixels. They do not independently establish that a reading is correct. Nearby but detached photos do not establish location. Reflections, worn plates, multiple units, and mismatched photo sessions need a person to resolve.
- The electrical checks use simple 1- and 3-phase rating relationships with a 6% tolerance; multi-range, mixed rating blocks, and unavailable units can prevent comparison. No electrical engineering approval or automatic procurement action.
- Scope is equipment identity, selected ratings, receiving quantity from paperwork, and room markers. No LiDAR, installation clearance measurement from a photo, hidden-condition testing, resource-constrained schedule, or engineering release.

[Demo recording script](DEMO_SCRIPT.md) · [Nine-slide deck outline](DECK_OUTLINE.md)

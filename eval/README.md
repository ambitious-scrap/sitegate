# Evaluation

[Rules run](rules_results.json): **FICTIONAL** records and hand-written inputs, with zero vision calls. [Team-photo aggregate](team_photo_smoke.json): one development photo with live telemetry and cached replay. The [empty starter run](photo_results.json) records the original public template before photos arrived. These populations are never pooled.

```sh
uv run sitegate eval --fixtures eval/rules_cases.json
uv run sitegate eval --split dev
uv run sitegate eval --split holdout
SITEGATE_MODE=replay uv run sitegate eval --split holdout
```

In [`labels.csv`](labels.csv), set `photo` to a checkout-relative image path or several paths separated by `;` (one inspection), `gate` to `pre_installation` or `receiving`, `expected_decision` to a structured verdict, and `expected_asset` to the expected ID when known. Add a `group` for each physical unit, `split` of `dev` or `holdout`, and optional `expected_evidence` (priority-one kind or `resolves` value). Assign 4–6 photos to dev. No physical unit, crop, or retake may cross splits. Never tune on the holdout. Cache reads locally during live evaluation before running replay. Never publish the photo cache or a label naming a confidential asset.

The [`truth.json`](truth.json) map is keyed by photo path. Use manually transcribed fields, recording a unit when known. A `null` value labels a field as unreadable; do not copy from the register.

```json
{
  "photos/example.jpg": {
    "voltage_v": {"value": "220–240", "unit": "V"},
    "serial": null
  }
}
```

False-ready denominator: cases expected to HOLD or request more evidence. False-hold denominator: cases expected READY or MORE. Evidence rate: correct *first* request among rows with a labelled request. A missing denominator is reported as `null`, not zero. An approximate upper bound of 3/N for zero false-ready applies only to *N* independent unsafe holdout cases, not to preselected rule fixtures or repeated photos of the same unit.

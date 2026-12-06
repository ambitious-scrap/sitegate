# SiteGate — 4:55 Round 1 recording script

**Before recording:** Keep **SYNTHETIC** visible on both generated images and on every associated verdict, crop, and register view. Use the local demo commands below or the [hosted recorded walkthrough](https://sitegate-kaya-demo.vercel.app/). The only real reading example is the team’s `photos/ac1-nameplate-closeup.jpeg`; use the serial-free excerpt in the public recording. Do not call a generated frame, staged room assignment, or cached inference a real inspection.

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:40 | Title: **Before you bolt it in**. Use the SYNTHETIC motor as an illustration, with the label visible. | “The wrong unit can look right until it’s installed. A barcode check in one hospital study reduced non-timing medication errors from 11.5% to 6.8%. That’s an analogy, not a construction forecast. SiteGate checks equipment while there’s still time to act.” |
| 0:40–1:30 | **SYNTHETIC** first photo. Replay the original glare frame. Show `MORE_EVIDENCE_REQUIRED` and the first evidence request verbatim. | “The room sign is legible, but the unit isn’t identified. SiteGate never uses location to identify equipment. This is a cached run, so there are no new model calls.” |
| 1:30–2:30 | **SYNTHETIC** retake and **FICTIONAL** register. Point to the asset sticker, same-frame room placard, room citation, and the affected schedule. | “The asset tag identifies `TEST-A`. The photo shows R2, the fictional register says R1, and SiteGate advises a hold. Missing ratings stay UNKNOWN. Downstream work is blocked, but there’s no claimed slip without an assumed delay.” |
| 2:30–3:10 | Show the **REAL TEAM PHOTO** excerpt from `photos/ac1-nameplate-closeup.jpeg` and the saved live result. | “This is a real team nameplate photo. We show a serial-free excerpt here. Gemini matched five of eight labelled fields; the serial was disputed and no room sign was visible. SiteGate asked for another photo.” |
| 3:10–3:40 | Show **SYNTHETIC** project data and the original inspection's revision fingerprints. If demonstrating revalidation, change the register in a disposable local copy and show the actual `STALE` entry. | “A change in the project records makes the earlier decision stale. The original decision and its citations remain available.” |
| 3:40–4:20 | In a connected MCP client run `get_decision_record` for the **SYNTHETIC** replay decision. Highlight the room result, citation, and `authorization: pending`. | “Amber can read the decision over MCP. SiteGate proposes a hold; an authorised person decides.” |
| 4:20–4:55 | Separate the **hand-written fixture results** from **one real team development photo**. | “The rules got 14 of 14 fixture verdicts, with no false-ready in ten unsafe fixtures. The one real dev photo took 12.76 seconds live and an estimated $0.00533; replay took 0.26 seconds. We haven’t run a holdout. In Round 2 we’ll test clearance and location on recorded scans.” |

## Recording commands

Run from the repository root. The fictional sample project and bundled **SYNTHETIC** cache require no API key.

```sh
export SITEGATE_MODE=replay SITEGATE_CACHE=demo/replay SITEGATE_PHOTO_DIRS=demo/SYNTHETIC
export SITEGATE_PROJECT=sample_project SITEGATE_STATE=.state/recording
uv run sitegate inspect demo/SYNTHETIC/SYNTHETIC-glare.webp > /tmp/sitegate-first.json
jq '{decision, decision_id, next_evidence}' /tmp/sitegate-first.json
uv run sitegate add-evidence "$(jq -r .decision_id /tmp/sitegate-first.json)" demo/SYNTHETIC/SYNTHETIC-retake.webp
```

Give the MCP client the same environment values if using it to fetch the replay decision. For the real scene, show the [public-safe nameplate excerpt](demo/real-ac1-nameplate-excerpt.webp) and the [measured aggregate](eval/team_photo_smoke.json), not private evidence crops or raw JSON containing identifiers.

Clinical analogy: [Poon et al., *NEJM*, 2010, DOI 10.1056/NEJMsa0907115](https://pubmed.ncbi.nlm.nih.gov/20445181/). If more cases run before recording, use the new observed counts and keep rules-only and photo metrics separate. A narrated fixture cannot replace the required realistic end-to-end walkthrough.

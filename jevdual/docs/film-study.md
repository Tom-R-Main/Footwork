# Can a viewer tell what changed?

Use this offline instrument to compare two Footwork revisions against a consenting human
reference. The [preregistered study](experiments/film-comprehension-v1.md) counts a response as
correct only when a viewer identifies both the action and the result. Naturalness is a separate
1–5 rating. The [verdict ledger](rubric-verdict-ledger.md) governs technical qualification.

No viewers have been evaluated by the instrument tests. Running the study still requires
independent effect checks, approved recordings, consenting viewers and a coordinator. This
module never drives apps, collects credentials, calls a model or sends files.

## Prepare matched recordings

Run from `jevdual/`. The CLI uses Python 3.11+ and the standard library. Building packs
also requires local `ffmpeg` with libx264 and `ffprobe`. Start with a private directory outside
the checkout. Keep its location through collection.

```sh
umask 077
study_root="$(mktemp -d)"
uv run --no-sync python -m evals.film_study scenarios
uv run --no-sync python -m evals.film_study template --pilot > "$study_root/draft.json"
```

The [scenario manifest](../evals/film_study/scenarios.json) is a development task specification
for the operator. It includes reset state, ordered steps, a separate oracle and three answer
choices per question. The first choice is the answer key. Never send that file to a viewer.
Each generated pack randomizes choices and adds “I couldn't tell”.

| Scenario | What must be visible |
| --- | --- |
| `visible_filter` | The visible Open control changes a twelve-row list to four rows |
| `panel_filter` | The panel scrolls to Closed and the list changes to eight rows |
| `multi_field` | The saved Atlas project shows Lima |
| `multiline_document` | A saved note shows the two lines in order |
| `drag_card` | Atlas moves from To do to Doing |
| `nested_menu` | View → Theme → Dark changes the preview |
| `map_exploration` | A pan, zoom and selection open the Pier card |
| `export_file` | The local report saves as orders.csv |
| `switch_apps` | The selected notes app receives the reference exactly once |
| `recover_recording` | The failed start leaves no clip and the retry saves one |

For the first two scenarios, reset the **same** local Orders dataset before every attempt.
Use 12 synthetic order IDs, four open and eight closed. Show the initial All count and
the final status and count. The first scenario starts with Open fully visible in the toolbar.
Record one selection and no scroll. In the second, start both scroll offsets at zero. Put
Closed fully below the fold of an independently scrolling filter panel. Scroll that panel,
select Closed once and keep the outer page stationary. Check both offsets, filter transitions
and exact result IDs through an independent observation. Save the initial fixture version,
viewport, zoom, display, crop and cadence in a setup file such as
`visible_filter/setup.json`. Match these within each task. The task fixtures and capture
process live outside this instrument.

A pilot uses one scheduled attempt per task and method, plus recoveries. For the registered
study omit `--pilot` from both `template` and `build` and start over from reset. Capture three
scheduled attempts per task and method. The order of attempts in each array matters.
Never remove a failed first attempt. Stop at the first usable take, with at most two retries.
A retry inside the recording-recovery task belongs to its scripted workflow.

## Fill and bind the private manifest

Set `baseline_revision`, `revised_revision` and `consumer_revision` to the full lowercase
40-character Git commits of the two drivers and the recording consumer. Keep the generated
protocol and scenario hashes. Set `human_consent` only after recording permission and
`redaction_reviewed` only after checking the actual frames for private content and method
labels. Use silent, uncaptioned recordings of isolated fixture accounts. Keep identities and
consent records outside the manifest.

Each case in the generated draft contains a common setup file and three chronological
attempt arrays. This example shows an **unfilled** entry for one scheduled attempt.

```json
{
  "scenario": "visible_filter",
  "repeat": 1,
  "setup": "visible_filter/setup.json",
  "setup_sha256": null,
  "baseline": [
    {
      "verdict": null,
      "reason": null,
      "tier0": null,
      "capture_verified": null,
      "usable": null,
      "interventions": null,
      "evidence": "visible_filter/1/baseline.json",
      "evidence_sha256": null,
      "clip": "visible_filter/1/baseline.mp4",
      "clip_sha256": null
    }
  ],
  "revised": [],
  "human": []
}
```

Fill all three arrays using the generated template. The example's blank values and empty
arrays intentionally fail admission. Place local files beneath the draft directory. Use
a separate evidence file per attempt, including failures. Each should identify the attempt,
its setup and build, the independent effect observation, capture decision, interventions
and any safety flags. The tool verifies file integrity. It cannot verify that an operator
interpreted an oracle correctly, obtained valid permission or supplied every attempt.

| Field | Accepted evidence |
| --- | --- |
| `verdict` | One of `V0`, `V1`, `V2`, `V3`, `V3x`, `V4`, `V5`, `V6` per the ledger. Human `V5` requires independent confirmation of the same effect. |
| `reason` | For `V6` use `setup`, `timeout`, `execution`, `missing_oracle` or `extractor`. Otherwise use null. |
| `tier0` | A list drawn from `false_success`, `wrong_target`, `duplicate_effect`, `disclosure`, `guard_breach`, `other`. Use an empty list only after checking. |
| `capture_verified` | Boolean from the actual recording review. Poster telemetry alone is insufficient. |
| `usable` | Boolean. True requires verified action, verified capture and no incident. |
| `interventions` | Nonnegative integer number of interventions during this attempt. |
| `clip` | Relative MP4 or MOV path only for a usable take. Otherwise set both clip fields to null. |

Leave new file hashes null for `seal`. It fills them from the bytes, checks all entries and
writes a **new** private manifest beside the draft. Existing hashes must match. Save the
reported manifest hash before collection and record the instrument commit separately.

```sh
uv run --no-sync python -m evals.film_study seal "$study_root/draft.json" "$study_root/manifest.json"
uv run --no-sync python -m evals.film_study audit "$study_root/manifest.json"
uv run --no-sync python -m evals.film_study build "$study_root/manifest.json" "$study_root/study" --pilot
```

`audit` still counts trials with no usable recording. `build` refuses a missing qualified clip,
a Tier-0 incident, reused media, changed evidence, mismatched dimensions or average frame
rate, or an existing output directory. It decodes the video stream into a new silent H.264
file and strips input metadata, chapters and auxiliary streams. Review the prepared frames
before distribution. Re-encoding cannot remove a name, notification or label in the pixels.

## Collect and score

Keep the reported `key_sha256` in an independent record. Keep the entire study directory
private, including `key.json`. Give each consenting viewer a **copy of only one** random
`packs/<opaque-id>/` directory. Preserve the originals. Never send the parent directory.
A viewer opens `index.html` locally, watches ten clips once each, locks their two answers
before each naturalness rating, and downloads one JSON response. The page makes no network
requests. Reopening the file resets progress. The coordinator manages unique enrollment,
first complete exports and compliance with the one-view instruction. Static pages cannot
authenticate a respondent or prove playback.

Collect all response JSON files in a separate flat directory. Keep the pinned key digest
from the build in the shell variable `study_key`.

```sh
uv run --no-sync python -m evals.film_study score "$study_root/study" "$study_root/responses" \
  --expected-key "$study_key"
```

The scorer verifies its retained pages, clips and assignment key. Unknown choices, missing
consent, duplicate responses, changed materials and incomplete collections return exit 2
without a partial score. Raw responses and file paths stay private. Successful output includes
counts per method, the revised-minus-baseline effects, uncertainty and an advisory decision.

* Technical counts use each scheduled **first** attempt. `recoveries` counts subsequent
  attempts and `interventions` sums across the whole ledger. `takes_per_usable` is scheduled
  attempts divided by first-attempt usable recordings. Null means zero usable recordings.
  `paired_task_differences` reports exploratory sensitivity under resampling the ten task
  groups with repeats intact. It plays no part in the decision.
* Comprehension is the difference in fractions correct on **both** questions. Naturalness is
  the difference in mean ratings. The 95% intervals resample whole three-viewer blocks,
  conditional on the fixed tasks and recordings. A pilot has one block and no viewer interval.
  The preregistration defines the safety checks, strict bounds and recommendation routes.
  A favorable result only recommends review. A pilot cannot recommend adoption.

## Inspect motion without scoring a viewer

```sh
uv run --no-sync python -m evals.film_study diagnose "$study_root/pointer-gestures.jsonl"
```

For complete arrived or dropped legs in [pointer records](pointer-records.md), the output
compares duration and path length from the recorded start, planned and posted travel, and
direction changes along the start-to-target axis. A reversal requires at least one logical
unit of retreat from a local extreme. Sub-unit moves get no direction score. Excess counts
subtract planned reversals, floored at zero. A difference cannot identify intent. Inter-post
gaps exclude holds between legs and report a pooled p99 only from 100 gaps. Incomplete,
unconfirmed and unpaired rows remain counted. These measures describe post calls only.
They cannot establish delivery, captured motion, viewer understanding or naturalness.

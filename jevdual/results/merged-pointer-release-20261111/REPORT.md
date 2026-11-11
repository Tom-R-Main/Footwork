# Merged pointer release activation — November 11, 2026

[PR 23](https://github.com/Tom-R-Main/Footwork/pull/23) is merged at
`eded45c48d550b6867e1ce1314de64c41cbcfae8`. It includes the seven pending
commits with the pointer repair, regressions, notebook and installed qualification
evidence. The merged tree exactly equals qualified PR head `e575148`.

The stable `/Users/thomasmain/.local/bin/footwork`, also resolved by the shell's
`command -v footwork`, now selects the full-profile versioned release at
`/Users/thomasmain/.local/share/footwork/releases/eded45c48d550b6867e1ce1314de64c41cbcfae8`.
The stable launcher bytes are unchanged. The previous `2930faf` release remains
available for rollback.

The bundle was built from an archive of the exact merged commit and installed
offline into a fresh release. Its product wheel and exact
`0.46.0+footwork.5486b624.cleanup2` CUA wheel have identical hashes to the
native-qualified installation. Python and every installed distribution version
also match. See `runtime-equivalence.json` and `activation.json`.

Before activation and afterward through the stable launcher, all 218 Footwork
runtime/resource files and eight CUA files match their wheels byte for byte.
Installed tools, doctor, desktop-control schema and control status pass from the
owned host directory outside the checkout with deliberately hostile cwd/PYTHONPATH
modules. See `inactive-verification.json` and `active-verification.json`.

The **15/15 immediate-start native fixture result is carried forward by runtime
equivalence**, with explicit provenance to execution source `2930faf` and evidence
commit `e575148`. It was not rerun after merge. No fresh native pointer input or
recording was performed in this activation. The original native result has no
capture startup delay or timing wrapper, a 21.6 ms maximum gap under the unchanged
50 ms limit, and independent endpoint/page/background/fairness/cancellation checks.
Its report is `../pointer-startup-20261111/REPORT.md`; the installed release retains
that qualification under `qualification/native-qualified/`.

Historical stall attribution and general native reliability remain limited as in
that report. Merge/packaging equivalence does not broaden the native evidence.

Main is unprotected, has no required checks and has no branch rules. No checks or
rules were altered or bypassed. At the recorded CI snapshot, three jobs passed
and four remained running; no pending job is counted as passed (`merge-ci.json`).

Decision: keep the merged full-profile release active, retain prior releases and
all failed and passing native evidence, and preserve the unrelated Suno checkout.

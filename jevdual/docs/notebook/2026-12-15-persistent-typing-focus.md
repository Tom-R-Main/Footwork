# Opt-in pacing for filmed browser commands

## PTF1 · prediction · 2026-12-15 17:49
Hypothesis: The focus wait and the second scene and field reads in the gap between insertions explain avoidable work in the visible pacing study. A single fresh boundary read can verify the last acknowledged insertion and qualify the next.
Test: Simulate stationary and moving approaches, focused and result waits, and multiburst typing with the mode on and off. Perturb scene, custody, field, transport and settled readback. Check refusal priority, timing spans and exact receipts.
Predicts: The opt-in path removes only the implicit focus reading hold, one scene per successful stationary approach or preflight and one scene and inspection per gap. Every injected persistent fault stops further input without retry or unearned verification.
Against: Motion without a prior scene, altered default behavior, a missing final read, acceptance of a bad prefix or treating an acknowledgment alone as exact.
Refs: results/film-visible-pacing-v1-20261215/report.md, results/film-visible-pacing-v1-20261215/typing.json

## PTF2 · prediction · 2026-12-15 17:49
Hypothesis: The warm holder already retains the connection. Reusing the bridge alone cannot eliminate reattachment safely because tab handles change independently of the pinned page.
Test: Trace bind, attach, ownership, client checks and handle lifetime through the warm worker and holder. Check existing rebind evidence.
Predicts: A cached bridge would need new validation or fresh handles on every command.
Against: An existing stable handle and atomic identity proof allow bypassing attach with identical refusal behavior.

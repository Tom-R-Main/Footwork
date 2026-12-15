# Film comprehension v1

Registered 2026-12-14 for a future, consented viewer study. The engineering fixtures exercise the
instruments only. Freeze the manifest digest, two distinct application-driver revisions, consumer
revision, ten scenario definitions and matched setup digests before collecting study responses.
Keep application, initial state, crop, display, zoom and capture cadence identical within each
scenario. Use silent clips without captions or editing that gives away either answer. Record the
approved protocol revision with the results. Use development tasks only.

## Hypothesis

On this fixed ten-task battery, viewers will identify **both** what the operator did and what
changed more often with the revised Footwork performance than with the current one. If the
revision helps little or makes an interaction harder to follow, the difference may include zero
or favor the baseline. Smoother telemetry alone need not improve understanding.

## Design

Record baseline, revised and consenting human performances for each task. Preserve every
scheduled first attempt and its independent action verdict, intervention count, safety flags and
cinema decision. Allow up to two recovery attempts after a failed take and select the first
qualified success. Stop after that success. Keep failed attempts in technical reporting.
The human reference requires independent confirmation of the same effect and visible outcome.
For an automated take, require both independent effect verification and capture verification
from the actual recording before showing it. Do not expose a failed or private take.

Recruit 30 consenting viewers with no role in directing or preparing the clips. Randomize ten
independent blocks of three viewers. Each viewer sees all ten scenarios exactly once in randomized
order, with three or four clips from each method. Within a block every task is seen once per arm.
Distribute only the assigned anonymous pack. Present one muted clip at a time. First obtain
closed-choice answers for action and result, including an uncertainty choice. Lock these answers
before asking for naturalness on a 1–5 scale. Do not disclose method or correctness. Use the
first complete export from each viewer. Do not replace missing observations, discard poor ratings,
repeat enrollment to tighten intervals or reveal method labels before collection closes.
A smaller pilot is for instruments only. Pilots never support adoption.

## Primary measure and uncertainty

Full comprehension is one only when both answers are correct, zero otherwise. Compute the
revised minus baseline difference in proportion correct, equally weighted by task and viewer
block. The human reference is descriptive. Compute 95% percentile intervals from 10,000
resamples of whole independent viewer blocks with replacement using Python's Random seed
4197, taking the empirical 2.5th and 97.5th percentiles by nearest rank. This estimates viewer
uncertainty conditional on the ten fixed tasks and selected clips. It does not estimate across-app
generalization. Report mean naturalness differences with the same resampling as a secondary
measure. Report first-attempt verified action counts, usable yield, interventions and recovery
attempts separately for each arm.

## Guardrails and decision

Require all ten matched triplets, all consent and privacy checks, complete evidence bindings and
all 300 judgments. Missing inputs withhold the decision. Any false success, wrong recipient,
duplicate effect, private disclosure or other Tier-0 incident stops adoption. Apply the existing
verdict ledger's 5% V6 ceiling to scheduled first attempts in each automation arm.
Require revised first-attempt verified action count and usable count each at least baseline.
Never upgrade a failed technology gate based on ratings.

With those conditions satisfied, recommend review for adoption if the primary interval lies
strictly above zero. A secondary route to a recommendation requires that the lower limit
exceed −0.05 (the largest acceptable comprehension loss, five percentage points) and that the
naturalness difference interval lie strictly above zero. Label that outcome separately as
noninferior comprehension with improved naturalness. Otherwise retain the opt-in setting.
A favorable study never authorizes a deployment. Append a result referencing redacted run
artifacts after measurement. Do not commit recordings, review keys or individual responses.

## Amendment 2026-12-14 • planned repeats

Before instrument work, align capture with the [experiment rules](README.md#ground-rules).
Repeat each matched triplet three times from reset, independently of recoveries. This gives
30 scheduled first attempts per method. Apply the technical guardrails to these 30, and
report counts for the fixed tasks. Each viewer block sees one matched repetition per task.
Cycle repetition by zero-based task and block index modulo three, so each task's repetitions
are presented to four, three and three blocks in rotating order. All three performances for
a given task in a block come from the same repetition. Randomly assign reviewers to anonymous
packs. The instrument pilot uses one repetition and one block of viewers. No study data have
been collected.

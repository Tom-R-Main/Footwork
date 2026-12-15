# Guest worker custody under cancellation and claim-time crashes

## FWGC1 · prediction · 2026-12-15 10:31
Question: can cancelling the guest worker's job task during an inherited stage lose custody safety?
Hypothesis: `GuestAgent.run_job` treats any exit from `_execute` as a normal end and releases parent custody, journaling `custody_released`. `_run_step`'s cleanup SIGKILLs a stage still running but ignores the borrowed requests `end_grant` reports, and skips `end_grant` when the stage exited just before the cancellation. A recorder spawned in `_start_recorder` is not yet visible to `_execute`'s cleanup during its settle wait.
Alternatives: asyncio's cancellation never reaches these awaits in practice, or the registry's own pruning keeps a borrower's orphan reachable through the parent anyway.
Test: Offline stand-in guest with fixture stage and recorder scripts and a disposable registry. Cancel the job task (1) while an inherited stage holds lent custody, (2) during the post-timeout SIGTERM grace of a stage that ignores SIGTERM, (3) after the stage exited but before its grant was ended, (4) during the recorder's settle wait. Inspect the registry, the journal, process liveness, a restarted agent's recovery and `recover_custody`'s counts, then run a clean next job.
Predicts: Before the change at least one case releases the parent while a borrower or uncertain input remains, leaves a grant unended, journals `custody_released` after killing a live stage, or leaves the recorder running. After it every issued grant is ended once, a stage killed mid-run abandons the whole family, the recorder is stopped and journaled, an interrupted bundle is sealed without replay, recovery reports the parent and stage counts that were actually orphaned, and a clean job then completes.
Against: All four cases already settle grants, stop the recorder and keep custody orphaned on the current code, or the change makes an ordinary completed, stopped or timed-out job abandon custody.
Refs: python/jevdual/workers/guest.py, python/jevdual/coordination.py, tests/test_worker_custody_handoff.py

## FWGC2 · prediction · 2026-12-15 10:31
Question: what does recovery seal when the worker dies between claiming a job file and journaling its digest?
Hypothesis: `recover_interrupted` seals such a job with an empty job digest because the digest is only taken from the journal, so the host's `verify_bundle` refuses an honest interrupted bundle; with a job directory but an empty or digest-less journal it also seals an empty digest.
Test: Crash states built directly on disk: claimed file and no job directory; job directory with an empty journal; journal with `claimed` but no digest. Each with a valid job, a malformed file, a file naming another job, and (for a journal that recorded a digest) a claimed file swapped afterwards. Verify each sealed bundle with `verify_bundle` against the dispatched digest.
Predicts: Before the change the valid cases fail verification with binding_mismatch. After it a valid claimed job seals `interrupted`, `executed: false`, with its exact digest and verifies; malformed, wrong-job and swapped claimed files never lend their digest, still seal `interrupted` and fail verification against the dispatched digest, except that a digest the journal recorded before the swap is kept.
Against: Recovery already reconstructs the digest, or the fix accepts a digest computed from a file that names another job or contradicts the journal.
Refs: python/jevdual/workers/guest.py, python/jevdual/workers/evidence.py

## FWGCU1 · update · 2026-12-15 10:40
Resolves: FWGC1 = held
Observed: Against the guest.py at a2fcfac0, cancelling during a held stage and during the SIGTERM grace both journaled custody_released with the killed stage's borrowed request left orphaned, and recover_custody refused the job as not interrupted. Cancelling after the stage exited left its grant unended. Cancelling in the recorder's settle wait left the recorder running. At 0c153ce2 all 22 tests in tests/test_guest_custody_interruption.py pass, with 10 consecutive clean runs. Each cancelled job seals interrupted with every issued grant ended once and the recorder stopped and journaled. A cut-off stage abandons custody, and recovery reports parent_recovered and one stage request. A stage that had already exited cleanly, or a wait step, releases custody without recovery. A clean next job completes after restart. The existing worker, handoff and portable suites pass unchanged (82 passed, 1 skipped).
Inferred: The registry's pruning does not rescue the released case: once the parent row is gone, recovery through the worker is refused.
Next: The owner of docs/recording-workers.md should add the cancellation row, parent_recovered and claim_evidence.
Refs: a2fcfac0, 0c153ce2, tests/test_guest_custody_interruption.py

## FWGCU2 · update · 2026-12-15 10:40
Resolves: FWGC2 = held
Observed: Before 0c153ce2 a valid claimed job with no job directory, no journal, an empty journal, or a digest-less claimed event sealed job_digest "" and failed verify_bundle. Afterwards each seals its exact digest, executed false and its label, and verifies. Malformed, non-object, symlinked, wrong-job and manifest-invalid claimed files seal no digest and verify against none of the candidate digests. A swapped file keeps the journaled digest, records digest_mismatch and drops its label. Conflicting journaled digests seal none.
Inferred: The old code was already fail-closed for the bad-evidence cases because it never rebuilt a digest. Those tests failed before only on the new claim_evidence field.
Next: none in this package.
Refs: 0c153ce2, python/jevdual/workers/evidence.py

## FWGCS1 · summary · 2026-12-15 10:40
Established: A cancelled guest job now settles its stage, grant and recorder in place and keeps custody orphaned whenever a step was cut off. Claim-time crashes produce interrupted bundles that verify for valid jobs only.
Uncertain: Interruption cleanup blocks the event loop for up to the recorder's stop timeout. Grandchildren that leave the stage's session are outside the kill. A failure inside the cancellation seal leaves the job to the next start's recovery, which is not separately tested. The full suite, docs and CLI output were not run or changed here.
Decision: Hand off guest.py, the new test module and this notebook to the package owner for the full suite and docs.
Refs: FWGCU1, FWGCU2, 0c153ce2

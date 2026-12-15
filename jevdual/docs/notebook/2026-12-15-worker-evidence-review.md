# Isolate malformed evidence during collection

## FWQ1 · prediction · 2026-12-15 11:21
Hypothesis: The worker host lets malformed guest control JSON escape the per-job rejection path and block an otherwise healthy job.
Test: Run two simulated guests through the dispatcher, corrupt either control record in the first result, and collect both jobs. Bind the malformed result to its actual bytes for the decoder case and retain a wrong-digest control. Exercise the CLI, persistent ledger and second collection.
Predicts: Before correction a decode exception leaves a sent job. After correction only the damaged job is quarantined as verify_failed, the other is collected and neither is replayed. No private fragment appears in the failure report.
Against: No exception on the previous version, any raw guest content disclosed, or loss or replay of a healthy job.
Refs: 60c68270, PR 41, python/jevdual/workers/evidence.py, python/jevdual/workers/host.py, tests/test_workers.py

## FWQU1 · update · 2026-12-15 11:24
Resolves: FWQ1 = held
Observed: Before the fix 5 cases aborted collection with exit 7. The wrong-digest control already followed quarantine. With the fix 85 worker, CLI and notebook checks passed, including malformed bundle and result records, invalid UTF-8, non-object records, nested arrays and invalid status. The second job completed and repeat collection found no pending work in all seven scenarios.
Inferred: Decode the same bounded regular bytes used for the digest, and classify JSON and status failures before any ledger update. The existing evidence rejection path then isolates each failed job.
Next: Preserve these two-guest scenarios with the worker suites.
Refs: c5d46e9b, tests/test_session_scenarios.py, python/jevdual/workers/evidence.py

## FWQS1 · summary · 2026-12-15 11:24
Established: The dispatcher collected healthy evidence in the same call that quarantined a malformed sibling. No damaged payload text appeared in the report or ledger.
Uncertain: This is a local exchange check. Shared folders on other guest systems remain separately qualified.
Decision: Apply the correction to the open integration branch.
Refs: c5d46e9b, PR 41

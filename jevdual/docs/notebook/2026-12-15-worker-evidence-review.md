# Isolate malformed evidence during collection

## FWQ1 · prediction · 2026-12-15 11:21
Hypothesis: The worker host lets malformed guest control JSON escape the per-job rejection path and block an otherwise healthy job.
Test: Run two simulated guests through the dispatcher, corrupt either control record in the first result, and collect both jobs. Bind the malformed result to its actual bytes for the decoder case and retain a wrong-digest control. Exercise the CLI, persistent ledger and second collection.
Predicts: Before correction a decode exception leaves a sent job. After correction only the damaged job is quarantined as verify_failed, the other is collected and neither is replayed. No private fragment appears in the failure report.
Against: No exception on the previous version, any raw guest content disclosed, or loss or replay of a healthy job.
Refs: 60c68270, PR 41, python/jevdual/workers/evidence.py, python/jevdual/workers/host.py, tests/test_workers.py

# Parallel recording in independent virtual machines

## FWVG1 · prediction · 2026-12-15 04:38
Hypothesis: A private, per-guest VirtioFS exchange supports the atomic publication and transfer semantics required by the worker protocol while the source disk remains read-only.
Test: Stage the guest package prerequisites. Start a fresh development VM with only an empty private exchange and a separate mode. Verify network absence, kernel identity, filesystem support, hard links, atomic rename, visibility, separate UID access and orderly exit. Reject existing nonempty, linked or permissive host exchanges and attempts without explicit worker opt-in.
Predicts: The unprivileged guest can exchange an allowlisted marker atomically on the share. No data is sent to or read from any parent directories.
Against: Missing kernel driver, refused user access, ambiguous ownership, unintended mount, weakened isolation or inconsistent guest and host evidence.
Refs: docs/experiments/parallel-vm-workers-v1.md, scripts/linux/arm_vm/Boot.swift, python/jevdual/workers/host.py

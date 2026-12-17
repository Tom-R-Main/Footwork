## SCD1 · summary · 2026-12-16 15:04
Established: At cbea9276, command completion and effect verification have separate meanings. Durable requests can project a prior receipt without new input. Existing take export binds a closed ledger and recorder evidence. This handoff covers design and source review only.
Uncertain: Uniform structured results across ordinary, waited and interrupted commands, client cancellation behavior and the value of further native computation require qualification.
Decision: Propose an opt-in result contract and a Rust client over the existing command owner. Start with synthetic fixtures and preserve the current proof formats. Keep performance changes separate until measured.
Refs: docs/plans/footwork-session-core-r1.md, python/jevdual/agent_cli.py, python/jevdual/session.py, python/jevdual/session_operations.py, tests/test_session_scenarios.py, tests/test_take_export.py

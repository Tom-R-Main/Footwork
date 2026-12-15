# Declared recording rate and filmed approach dwell

## FWRD1 · prediction · 2026-12-15 03:02
Question: Can a declared recording rate reserve three frame periods for a moving approach through the shared filmed path while retaining each profile's other settings and the original evidence rules?
Hypothesis: Both platform setups already configure the same filmed record. Applying a lower bound to the post-arrival pause there and validating its provenance on reload and private export should leave stationary gestures, action pacing and existing exports unchanged.
Test: Exercise real start option routing with synthetic Linux and macOS geometry, a fake clock and poster, JSON session reloads and private take projection. Try boundary, fractional, malformed and unsupported rates, edited configuration and edited dwell metadata. Compare undeclared output with the old field set and bytes.
Predicts: At 30 fps an efficient moving arrival requests 0.1 s and retains its 0.06 s profile baseline. Longer pauses stay intact. Stationary approaches have no dwell. Invalid starts fail before acquiring a browser or desktop. Only declared moving gestures export a complete numeric rate, baseline and integer frame count with their planned and measured pause.
Against: A changed legacy record or other pacing, a fabricated stationary sample, loss of the declared rate across commands, acceptance of contradictory metadata or acquisition before refusal would disprove this.
Refs: 88896ea3, FWPWU73, docs/experiments/film-filter-linux-efficient-v1.md, results/film-filter-linux-efficient-v1-20261215, python/jevdual/filmed.py, python/jevdual/take_export.py

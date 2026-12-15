# Private command reuse in the detached Linux capture workflow

## LXWC1 · prediction · 2026-12-15 01:49
Hypothesis: The private film command child can reuse the existing guest holder if its binding separately checks the X11 guest's attached launch, scratch layout and isolation. The same route, ledger and stamp checks can still run, with every session boundary independent of the child.
Test: Use synthetic Harbor and Folio sessions, holder and recorder peers and a temporary home. Exercise the existing CLI sequence, child pipes, focus decisions, cancellation, failed and missing responses, changed identities and evidence, and the process verdict. Run only offline checks and compare the unchanged cold and Mac restrictions.
Predicts: Both clean synthetic layouts close with one verified command stream each, no additional controller and the same observed steps. Failed or missing responses stop input, leave no passing verdict and allow a matched take end, done and release. Substituted launch, path, clock or evidence fails closed.
Against: A skipped observation, replayed action, relaxed Mac guard, lost cleanup, surviving worker, invalid export, private value in the receipt or a positive consumer claim would contradict the hypothesis.
Refs: 8631f03f, docs/notebook/2026-12-15-film-warm-commands.md FWWCS1, docs/notebook/2026-12-14-portable-workflows.md FWPWU53, scripts/linux/portable_capture.py

## LXWCU1 · update · 2026-12-15 01:56
Observed: The synthetic guest completed both layouts in both modes. Losing the simulated action response left a closed take and no export. A separate reservation revocation stopped after the same action but the ordinary CLI refused the end and done calls with coordination_refused. The independent release still ran.
Inferred: Command transport failure and authority loss have different closure outcomes. The registered CLI can attempt each independent boundary in both cases. It cannot promise a closed ledger after revocation.
Next: Require an explicit refusal and no export on revocation. Keep the ordinary authority checks intact. Check isolated bindings, late changes, child exit and the redacted process verdict before resolving LXWC1.
Refs: 2c9a766f, tests/test_portable_linux_warm.py test_uncertainty_stops_input_but_not_independent_teardown, tests/test_film_warm_commands.py test_exclusive_reservation_is_rechecked_after_a_success

## LXWC2 · prediction · 2026-12-15 01:57
Hypothesis: An actual child with the guest environment can reproduce the attachment digest and ordered CLI stamps from the synthetic route across inherited pipes. Its last reply alone cannot establish clean process shutdown.
Test: Replace the in-process transport double with an isolated Python peer. Keep the simulated X11 and holder identities, application packets and temporary coordination registry. Lose a reply, change the display and holder pins, and exit nonzero at EOF. Exercise the final supervisor decision with incomplete worker evidence.
Predicts: A single healthy child completes both layouts. The parent can verify every step against the original ledger before export. A changed peer or anomalous exit prevents success without another controller or input retry.
Against: Divergent bindings for an unchanged peer, a failed child's apparent success, a leaked process or any need for a real desktop or browser.
Refs: LXWCU1, tests/_film_warm_peer.py, tests/test_portable_linux_warm.py

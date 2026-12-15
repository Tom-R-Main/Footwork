# Repeated film command startup, offline dev check

Registered 2026-12-15. This measures command startup in a synthetic refusal
case. It cannot apportion time inside an existing recording or estimate a
live take's duration.

## Hypothesis and alternatives

Starting Python and importing the CLI repeatedly accounts for a material
share of the cost of short commands. If so, a single isolated interpreter
should reduce batch time even with a fresh CLI invocation, parser, event
loop and coordination claims for each request. If the per-command work
dominates, avoiding startup should make little difference.

## Design

Freeze a named commit. Run four pairs of eight sequential JSON `look`
invocations per arm, alternating which arm runs first, starting with cold.
Use the same interpreter, checkout and request in both arms of each pair.
Use fresh temporary homes and isolated coordination storage. The session
does not exist. Every call must yield the same structured missing-session
refusal before a driver is needed. The cold arm uses the host's ordinary
one-shot invocation. The warm arm uses a **test-only** pipe peer with the
production request transport and CLI invocation primitive. Its only case
is the fixed missing-session refusal. This avoids any relaxation of the
production worker's live session admission rules. Include process startup,
replies and shutdown in monotonic wall time. Bound the comparison to
two minutes, including cleanup. Keep all pairs, with no warmup or retry.

## Primary metric and decision

Take the median of the four paired warm batch times divided by their
corresponding cold batch times. A ratio at or below 0.70 supports a
startup reduction on this dev path if all guardrails hold. Otherwise
withhold that conclusion. An interrupted or incomplete comparison is
inconclusive. No result authorizes a live attempt.

## Guardrails

Require equal return codes, error classification, completion, effect
semantics and response data. Every child must be reaped and every claim
released. Use no real session, credentials, network, browser, desktop,
recorder or user data. Bound output to counts, durations, revision and
controlled outcome fields. Keep measurements out of acceptance criteria
for the film itself. Verify dispatch, cancellation, independent evidence
and cleanup separately with offline simulations.

## Result

2026-12-15, source `85b9d21268cb476bfe67842694ffcf80f6eaa124`.
The median paired warm/cold time ratio was **0.1994**. All scheduled
calls returned the same `session_not_found` refusal within each pair.
All children exited and every temporary registry was empty. This meets
the registered startup decision. No live duration, recording improvement
or estimate of recoverable time in Harbor follows from this result.

The local synthetic run directory was
`jevdual/results/film-warm-commands-dev-v1-85b9d212/` under the temporary
test output root, outside the checkout. The SHA-256 of `summary.json` was
`ba1cafd37717762a9c99ca40be837ab8bf329dc82587fa818cc2af5c74a96a47`.
The receipt is temporary. To produce another one, use a clean checkout
and run `python -m tests.film_command_startup` from `jevdual/` with the
project interpreter and the checkout's `python/` on `PYTHONPATH`. Keep
each new receipt separately. The script accepts no session or command.

2026-12-15 integration. The original [measurement receipt](../../results/film-warm-commands-dev-v1-85b9d212/summary.json)
is preserved in this repository. Its digest matches the temporary receipt above after the redaction check.

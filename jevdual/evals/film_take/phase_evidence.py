"""Reconcile optional command-local spans. Nested work is counted only once."""

from collections import Counter

from . import require


def summarize(row, *, shot=None, mixed=False, keystroke=False):
    from jevdual.action_timing import LABELS

    start, end = row["started_ns"], row["ended_ns"]
    spans = row["phases"]
    require(type(spans) is list and 0 < len(spans) <= 4096, "invalid_phases")
    parents = []
    top = []
    times = Counter()
    counts = Counter()
    last = start
    for span in spans:
        require(type(span) is list and len(span) == 3, "invalid_phase")
        label, a, b = span
        require(type(label) is str and label in LABELS and type(a) is type(b) is int
                and last <= a <= b <= end, "invalid_phase")
        last = a
        while parents and parents[-1][1] <= a:
            parents.pop()
        if parents:
            require(b <= parents[-1][1], "phase_overlap")
            times[parents[-1][0]] -= b - a
        else:
            top.append(label)
        parents.append((label, b))
        times[label] += b - a
        counts[label] += 1
    action = row["command"]
    expected = {
        "do": ["bind", "ready" if shot and shot.op == "type" else "observe",
               "targeting", "dispatch", "log", "result", "log", "confirmation", "hold", "log", "release"],
        "look": ["bind", "observe", "release"],
        "preflight": ["preflight.load", "preflight.guard", "preflight.bind", "preflight.observe",
                      "preflight.step", "preflight.release"],
    }[action]
    require(top == expected, "missing_phase")
    if action == "do":
        require(counts["targeting.authorize"] == 1 and counts["wait.observe"] >= 1, "missing_phase")
    typing = bool(shot and shot.op == "type" and row["command"] == "do")
    if keystroke and typing:
        from jevdual.typed_input import plan_typing

        bursts = len(plan_typing(shot.expected, "keystroke"))
        require(counts["typing.send"] == bursts and 0 <= counts["typing.pause"] <= max(0, bursts - 1),
                "cadence_mismatch")
    else:
        bursts = (2 if mixed else 1) if typing else 0
        require(counts["typing.send"] == bursts and counts["typing.pause"] == max(0, bursts - 1),
                "cadence_mismatch")
    times["unattributed"] = end - start - sum(times.values())
    require(min(times.values()) >= 0, "phase_overlap")
    return dict(times)

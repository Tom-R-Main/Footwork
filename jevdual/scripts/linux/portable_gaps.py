"""Read-only breakdown of verified, matched X11 journey command intervals."""

from itertools import pairwise

from evals.film_take import require


def split_verified(commands, actions):
    """Account between actions after verify_intervals has checked the full schedule and IDs."""
    boundaries = [i for i, row in enumerate(commands) if row["command"] == "do"]
    require(len(boundaries) == len(actions) == 9, "gap_actions_missing")
    totals = dict.fromkeys((
        "action_overhead_ns", "return_ns", "host_ns", "preparation_ns", "look_ns", "preflight_ns",
    ), 0)
    gaps = []
    for i, (left, right) in enumerate(pairwise(boundaries), 1):
        start = actions[commands[left]["action_id"]]["end_ns"]
        end = actions[commands[right]["action_id"]]["start_ns"]
        bucket = dict.fromkeys(totals, 0)
        _split_pair(commands, left, right, start, end, bucket)
        for k, v in bucket.items():
            totals[k] += v
        gaps.append({"after_action": i, "total_ns": end - start, **bucket})
    return {"gaps": gaps, "totals": totals, "total_ns": sum(totals.values())}


def _split_pair(commands, left, right, start, end, bucket):
    now = start

    def advance(t, category):
        nonlocal now
        require(type(t) is int and now <= t <= end, "gap_interval_invalid")
        bucket[category] += t - now
        now = t

    for j in range(left, right + 1):
        row = commands[j]
        if j != left:
            advance(row["request_ns"], "host_ns")
            advance(row["started_ns"], "preparation_ns")
        if j == right:
            advance(end, "action_overhead_ns")
            break
        if j == left:
            advance(row["ended_ns"], "action_overhead_ns")
        else:
            require(row["command"] in ("look", "preflight"), "gap_unexpected_command")
            advance(row["ended_ns"], row["command"] + "_ns")
        advance(row["return_ns"], "return_ns")
    require(sum(bucket.values()) == end - start, "gap_accounting_error")

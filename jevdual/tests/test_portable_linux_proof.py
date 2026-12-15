"""Offline checks for the fixed X11 publication projection."""

from copy import deepcopy

import pytest

from evals.film_take import Refused
from scripts.linux import portable_proof as proof


def arm():
    checks = dict.fromkeys(("accessibility", "start", "holder", "geometry", "initial", "journey", "result",
                            "operator", "export", "done", "released", "cleanup", "capacity", "descendants"), True)
    return {
        "record_mode": "capture_warm_harbor", "scenario": "journey_harbor", "commit": "c" * 40,
        "checks": checks, "errors": {}, "arm_passed": True, "qualified": False, "input": "PRIVATE_TOKEN",
        "evidence": {"denied_before": 4, "denied_after": 4, "verified": True, "journey": {
            "matched_form": True, "mandatory_arrivals": True, "capture": "unassessed", "steps": 9, "phase": 9,
            "arrived": 7, "confirmed": 7, "focus_observed": 2, "private": "PRIVATE_TOKEN",
        }},
    }


@pytest.mark.parametrize("change", [
    lambda r: r["checks"].update(released=False),
    lambda r: r["checks"].pop("operator"),
    lambda r: r.update(record_mode="capture_folio"),
    lambda r: r["evidence"].update(verified=False),
    lambda r: r["evidence"].update(denied_after=5),
    lambda r: r["evidence"]["journey"].update(confirmed=9),
    lambda r: r["evidence"]["journey"].update(matched_form=False),
])
def test_only_checked_application_counts_cross_the_boundary(change):
    source = arm()
    allowed = proof._guest(source)
    assert allowed["app"] == "harbor" and allowed["commands"] == "warm"
    assert "PRIVATE_TOKEN" not in str(allowed)
    change(source)
    with pytest.raises(Refused):
        proof._guest(source)


def verdict():
    return {
        "recorded_take": {
            "source_binding_sha256": "c" * 64, "capture_verified": False, "interrupted": False,
            "actions": 9, "dispatched": 9, "events": 59, "arrivals": 7, "unassessed": 2, "confirmed": 7,
            "aligned_arrivals": 0, "calibrated_shapes": [], "detected_shapes": {}, "decoded_samples": 0,
            "capture": {"clock_synced": True, "frame_clock_joined": True, "g8_clock_synced": True, "legs": 9,
                        "g8_decoded_lag_frames": None, "capture_verified": False, "basis": "capture_frame_clock",
                        "gates": {"G1": True, "G5": None, "G7": None, "G8": None, "G9": True}},
        },
        "cinema_poster": {"capture_verified": False, "samples": 99, "legs": 9, "p99_gap_ms": 10.0,
                          "gates_v1": {"G1": True, "G2": False, "G3": False, "G4": True, "G6": None}},
        "proof_summary": {"confirmed_receipts": 7, "refused_or_noop_receipts": 2, "gestures_complete": 9,
                          "verdict": "failed", "gestures_incomplete": 0, "partial_receipts": 0,
                          "unverifiable_receipts": 0, "unknown_or_ambiguous_ops": 0},
    }


@pytest.mark.parametrize("change", [
    lambda r: r["proof_summary"].update(verdict="confirmed"),
    lambda r: r["recorded_take"].update(source_binding_sha256="b" * 64),
    lambda r: r["recorded_take"].update(events=60),
    lambda r: r["recorded_take"]["capture"].update(frame_clock_joined=False),
    lambda r: r["recorded_take"]["capture"]["gates"].update(G8=True),
    lambda r: r["recorded_take"].update(aligned_arrivals=1),
    lambda r: r["recorded_take"].update(confirmed=9),
    lambda r: r["cinema_poster"].update(p99_gap_ms=float("nan")),
])
def test_cannot_publish_a_changed_or_overstated_verdict(change):
    members = {"take-binding": "c" * 64, "video": "d" * 64}
    doc = verdict()
    reference = deepcopy(doc)
    result = proof._analysis(doc, members, 59, 99)
    assert doc == reference
    assert result["capture_verified"] is False and result["aligned_arrivals"] == 0
    change(doc)
    with pytest.raises(Refused):
        proof._analysis(doc, members, 59, 99)


def test_decoded_position_requires_same_media():
    members = {"take-binding": "c" * 64, "video": "d" * 64}
    doc = verdict()
    recorded = doc["recorded_take"]
    recorded.update(calibrated_shapes=["default", "pointer", "text"], decoded_samples=30,
                    detected_shapes={"text": 3, "pointer": 27}, aligned_arrivals=5)
    recorded["capture"].update(decoded_by="verify-media/iclk-sprite-v1", basis="decoded_cursor",
                               decoded_media_sha256=members["video"])
    assert proof._analysis(doc, members, 59, 99)["aligned_arrivals"] == 5
    members["video"] = "a" * 64
    with pytest.raises(Refused, match="decoded_unbound"):
        proof._analysis(doc, members, 59, 99)

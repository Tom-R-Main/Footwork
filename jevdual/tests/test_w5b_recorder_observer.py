"""Comprehensive tests for W5b live recorder observation stages and independent health classifier."""

from __future__ import annotations

import threading
import time

import pytest
from jevdual.recorder_observer import (
    APPLICATION_EFFECTS,
    SCHEMA,
    STAGE_OWNING_COMPONENTS,
    CaptureGeometry,
    CaptureHealth,
    CaptureHealthSnapshot,
    CapturingEvidence,
    CombinedTakeVerdict,
    EncodingEvidence,
    EvidenceOverflow,
    EvidenceRecord,
    FailedEvidence,
    FinalizedEvidence,
    FirstUsableFrameEvidence,
    GeometryInvalidation,
    PreviewFrame,
    PreviewQueue,
    RecorderEvent,
    RecorderObserver,
    RecorderStage,
    RequestedEvidence,
    RequiredEvidenceQueue,
    SourceComponent,
    StageTransitionError,
    StopLatch,
    classify_capture_health,
    combine_take_verdict,
)

SEC = 1_000_000_000
MS = 1_000_000


def _geom(display_id: int = 1, scale: float = 2.0, width: float = 1280.0, height: float = 720.0) -> CaptureGeometry:
    return CaptureGeometry(
        window_bounds=(100.0, 100.0, width, height),
        content_bounds=(100.0, 128.0, width, height - 28.0),
        display_id=display_id,
        backing_scale=scale,
    )


def _ev_requested(capture_id: str = "cap-1", gen: int = 1, ts: int = 1 * SEC) -> RecorderEvent:
    return RecorderEvent(
        capture_id=capture_id,
        display_generation=gen,
        timestamp_ns=ts,
        source_component=SourceComponent.CONTROLLER,
        stage=RecorderStage.REQUESTED,
        evidence=RequestedEvidence(requested=True, window_id=42),
    )


def _ev_capturing(
    capture_id: str = "cap-1",
    gen: int = 1,
    ts: int = 2 * SEC,
    *,
    capture_started: bool = True,
    component: str = SourceComponent.CAPTURE_SESSION,
) -> RecorderEvent:
    return RecorderEvent(
        capture_id=capture_id,
        display_generation=gen,
        timestamp_ns=ts,
        source_component=component,
        stage=RecorderStage.CAPTURING,
        evidence=CapturingEvidence(capture_started=capture_started, stream_id="stream-main", window_id=42),
    )


def _ev_first_frame(
    capture_id: str = "cap-1",
    gen: int = 1,
    ts: int = 3 * SEC,
    *,
    frame_index: int = 0,
    usable: bool = True,
    width: int = 1920,
    height: int = 1080,
    pts_ns: int = 0,
    component: str = SourceComponent.FRAME_DECODER,
) -> RecorderEvent:
    return RecorderEvent(
        capture_id=capture_id,
        display_generation=gen,
        timestamp_ns=ts,
        source_component=component,
        stage=RecorderStage.FIRST_USABLE_FRAME,
        evidence=FirstUsableFrameEvidence(
            frame_index=frame_index,
            usable=usable,
            width=width,
            height=height,
            pts_ns=pts_ns,
            display_host_ns=ts,
        ),
    )


def _ev_encoding(
    capture_id: str = "cap-1",
    gen: int = 1,
    ts: int = 4 * SEC,
    *,
    frames_submitted: int = 10,
    keyframes_confirmed: int = 1,
    completions_received: int = 10,
    last_submit_ns: int | None = None,
    last_completion_ns: int | None = None,
    encoder_closed: bool = False,
    component: str = SourceComponent.ENCODER,
) -> RecorderEvent:
    return RecorderEvent(
        capture_id=capture_id,
        display_generation=gen,
        timestamp_ns=ts,
        source_component=component,
        stage=RecorderStage.ENCODING,
        evidence=EncodingEvidence(
            frames_submitted=frames_submitted,
            keyframes_confirmed=keyframes_confirmed,
            completions_received=completions_received,
            last_submit_ns=last_submit_ns,
            last_completion_ns=last_completion_ns,
            encoder_closed=encoder_closed,
        ),
    )


def _ev_finalized(
    capture_id: str = "cap-1",
    gen: int = 1,
    ts: int = 5 * SEC,
    *,
    usable_frames: int = 30,
    finalized_bytes: int = 131_072,
    stop_reason: str = "requested",
    finalize_error: str | None = None,
    media_readable: bool = True,
    component: str = SourceComponent.FINALIZER,
) -> RecorderEvent:
    return RecorderEvent(
        capture_id=capture_id,
        display_generation=gen,
        timestamp_ns=ts,
        source_component=component,
        stage=RecorderStage.FINALIZED,
        evidence=FinalizedEvidence(
            usable_frames=usable_frames,
            finalized_bytes=finalized_bytes,
            stop_reason=stop_reason,
            finalize_error=finalize_error,
            media_readable=media_readable,
            media_path="take.mp4",
            media_sha256="a" * 64,
        ),
    )


def _advance_to_encoding(
    observer: RecorderObserver,
    *,
    gen: int = 1,
    base_ns: int = 1 * SEC,
    frames_submitted: int = 10,
    keyframes_confirmed: int = 1,
    completions_received: int = 10,
) -> None:
    cid = observer.capture_id
    observer.observe(_ev_capturing(cid, gen, base_ns + 100 * MS))
    observer.observe(_ev_first_frame(cid, gen, base_ns + 200 * MS))
    observer.observe(
        _ev_encoding(
            cid,
            gen,
            base_ns + 300 * MS,
            frames_submitted=frames_submitted,
            keyframes_confirmed=keyframes_confirmed,
            completions_received=completions_received,
        )
    )


# ---------------------------------------------------------------- 1. Lifecycle stages & evidence


def test_six_stages_happy_path_and_monotonic_encoding() -> None:
    assert SCHEMA == "footwork.recorder_observer/1"
    assert [s.value for s in RecorderStage] == [
        "requested",
        "capturing",
        "first_usable_frame",
        "encoding",
        "finalized",
        "failed",
    ]
    assert set(STAGE_OWNING_COMPONENTS) == set(RecorderStage)

    obs = RecorderObserver("cap-1", display_generation=1, geometry=_geom())
    assert obs.stage is RecorderStage.REQUESTED
    assert obs.classify_health() is CaptureHealth.NOT_READY

    r0 = obs.observe(_ev_requested("cap-1", 1, 1 * SEC))
    assert r0.accepted and r0.stage is RecorderStage.REQUESTED

    r1 = obs.observe(_ev_capturing("cap-1", 1, 2 * SEC))
    assert r1.accepted and r1.stage is RecorderStage.CAPTURING
    assert obs.stage is RecorderStage.CAPTURING
    assert obs.classify_health(now_ns=2 * SEC + 100 * MS) is CaptureHealth.NOT_READY

    r2 = obs.observe(_ev_first_frame("cap-1", 1, 3 * SEC))
    assert r2.accepted and r2.stage is RecorderStage.FIRST_USABLE_FRAME
    assert obs.stage is RecorderStage.FIRST_USABLE_FRAME

    r3 = obs.observe(
        _ev_encoding(
            "cap-1",
            1,
            4 * SEC,
            frames_submitted=15,
            keyframes_confirmed=1,
            completions_received=15,
        )
    )
    assert r3.accepted and r3.stage is RecorderStage.ENCODING
    assert obs.classify_health(now_ns=4 * SEC + 50 * MS) is CaptureHealth.WORKING_CAPTURE

    # Monotonic progress update within ENCODING is valid.
    r4 = obs.observe(
        _ev_encoding(
            "cap-1",
            1,
            5 * SEC,
            frames_submitted=30,
            keyframes_confirmed=2,
            completions_received=30,
        )
    )
    assert r4.accepted and r4.stage is RecorderStage.ENCODING

    r5 = obs.observe(_ev_finalized("cap-1", 1, 6 * SEC, usable_frames=30, finalized_bytes=262_144))
    assert r5.accepted and r5.stage is RecorderStage.FINALIZED
    assert obs.stage is RecorderStage.FINALIZED
    assert obs.failure_code is None
    assert obs.evidence_incomplete is False
    assert obs.classify_health(now_ns=20 * SEC) is CaptureHealth.WORKING_CAPTURE
    assert len(obs.history) == 6


def test_missing_or_invalid_component_evidence_rejected_without_mutating_state() -> None:
    obs = RecorderObserver("cap-1", display_generation=1)

    # Controller cannot claim CAPTURING merely because it requested capture.
    with pytest.raises(StageTransitionError) as exc:
        obs.observe(_ev_capturing("cap-1", 1, 1 * SEC, component=SourceComponent.CONTROLLER))
    assert exc.value.code == "wrong_source_component"
    assert obs.stage is RecorderStage.REQUESTED

    # Preview cannot claim any recorder stage.
    with pytest.raises(StageTransitionError) as exc:
        obs.observe(_ev_capturing("cap-1", 1, 1 * SEC, component="preview"))
    assert exc.value.code == "wrong_source_component"
    assert obs.stage is RecorderStage.REQUESTED

    # Missing evidence payload rejected.
    with pytest.raises(StageTransitionError) as exc:
        obs.observe(
            RecorderEvent(
                capture_id="cap-1",
                display_generation=1,
                timestamp_ns=1 * SEC,
                source_component=SourceComponent.CAPTURE_SESSION,
                stage=RecorderStage.CAPTURING,
                evidence=None,
            )
        )
    assert exc.value.code == "missing_evidence"
    assert obs.stage is RecorderStage.REQUESTED

    # CAPTURING requires capture_started=True.
    with pytest.raises(StageTransitionError) as exc:
        obs.observe(_ev_capturing("cap-1", 1, 1 * SEC, capture_started=False))
    assert exc.value.code == "capture_not_started"
    assert obs.stage is RecorderStage.REQUESTED

    # Advance validly to CAPTURING.
    obs.observe(_ev_capturing("cap-1", 1, 1 * SEC))

    # FIRST_USABLE_FRAME rejects usable=False, empty dims, negative index/pts, bool-as-int.
    for bad_ev in (
        _ev_first_frame("cap-1", 1, 2 * SEC, usable=False),
        _ev_first_frame("cap-1", 1, 2 * SEC, frame_index=-1),
        _ev_first_frame("cap-1", 1, 2 * SEC, width=0),
        _ev_first_frame("cap-1", 1, 2 * SEC, height=0),
        _ev_first_frame("cap-1", 1, 2 * SEC, pts_ns=-10),
        _ev_first_frame("cap-1", 1, 2 * SEC, frame_index=True),  # type: ignore[arg-type]
        _ev_first_frame("cap-1", 1, 2 * SEC, width=True),  # type: ignore[arg-type]
        _ev_first_frame("cap-1", 1, 2 * SEC, component=SourceComponent.CAPTURE_SESSION),
    ):
        with pytest.raises(StageTransitionError):
            obs.observe(bad_ev)
        assert obs.stage is RecorderStage.CAPTURING

    obs.observe(_ev_first_frame("cap-1", 1, 2 * SEC))

    # ENCODING rejects 0 submissions, impossible counts, bool-as-int, wrong component.
    for bad_enc in (
        _ev_encoding("cap-1", 1, 3 * SEC, frames_submitted=0, keyframes_confirmed=0, completions_received=0),
        _ev_encoding("cap-1", 1, 3 * SEC, frames_submitted=5, keyframes_confirmed=6, completions_received=5),
        _ev_encoding("cap-1", 1, 3 * SEC, frames_submitted=5, keyframes_confirmed=1, completions_received=6),
        _ev_encoding("cap-1", 1, 3 * SEC, frames_submitted=True, keyframes_confirmed=1, completions_received=1),  # type: ignore[arg-type]
        _ev_encoding("cap-1", 1, 3 * SEC, component=SourceComponent.FRAME_DECODER),
    ):
        with pytest.raises(StageTransitionError):
            obs.observe(bad_enc)
        assert obs.stage is RecorderStage.FIRST_USABLE_FRAME

    obs.observe(_ev_encoding("cap-1", 1, 3 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=8))

    # Non-monotonic counter regression rejected inside ENCODING.
    with pytest.raises(StageTransitionError) as exc:
        obs.observe(_ev_encoding("cap-1", 1, 4 * SEC, frames_submitted=9, keyframes_confirmed=1, completions_received=8))
    assert exc.value.code == "non_monotonic_counters"

    with pytest.raises(StageTransitionError) as exc:
        obs.observe(_ev_encoding("cap-1", 1, 4 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=7))
    assert exc.value.code == "non_monotonic_counters"

    # Non-monotonic timestamp rejected inside active segment.
    with pytest.raises(StageTransitionError) as exc:
        obs.observe(_ev_encoding("cap-1", 1, 2 * SEC, frames_submitted=11, keyframes_confirmed=1, completions_received=9))
    assert exc.value.code == "non_monotonic_timestamp"


def test_skipped_backward_and_terminal_stage_transitions_rejected() -> None:
    # Cannot skip CAPTURING or FIRST_USABLE_FRAME or ENCODING.
    obs = RecorderObserver("cap-1", display_generation=1)
    for skipped in (
        _ev_first_frame("cap-1", 1, 1 * SEC),
        _ev_encoding("cap-1", 1, 1 * SEC),
        _ev_finalized("cap-1", 1, 1 * SEC, usable_frames=10, finalized_bytes=4096),
        _ev_finalized("cap-1", 1, 1 * SEC, usable_frames=0, finalized_bytes=0),
    ):
        with pytest.raises(StageTransitionError) as exc:
            obs.observe(skipped)
        assert exc.value.code == "invalid_transition"
        assert obs.stage is RecorderStage.REQUESTED

    obs.observe(_ev_requested("cap-1", 1, 1 * SEC))
    with pytest.raises(StageTransitionError):
        obs.observe(_ev_requested("cap-1", 1, 1 * SEC + 1))

    obs.observe(_ev_capturing("cap-1", 1, 2 * SEC))
    # Backward CAPTURING -> REQUESTED rejected.
    with pytest.raises(StageTransitionError):
        obs.observe(_ev_requested("cap-1", 1, 2 * SEC + 1))
    # Skipped CAPTURING -> ENCODING and healthy CAPTURING -> FINALIZED rejected.
    with pytest.raises(StageTransitionError):
        obs.observe(_ev_encoding("cap-1", 1, 3 * SEC))
    with pytest.raises(StageTransitionError):
        obs.observe(_ev_finalized("cap-1", 1, 3 * SEC, usable_frames=10, finalized_bytes=4096))

    obs.observe(_ev_first_frame("cap-1", 1, 3 * SEC))
    # Backward and duplicate FIRST_USABLE_FRAME rejected.
    with pytest.raises(StageTransitionError):
        obs.observe(_ev_capturing("cap-1", 1, 3 * SEC + 1))
    with pytest.raises(StageTransitionError):
        obs.observe(_ev_first_frame("cap-1", 1, 3 * SEC + 1, frame_index=1))
    # Skipped healthy FIRST_USABLE_FRAME -> FINALIZED rejected.
    with pytest.raises(StageTransitionError):
        obs.observe(_ev_finalized("cap-1", 1, 4 * SEC, usable_frames=5, finalized_bytes=2048))

    obs.observe(_ev_encoding("cap-1", 1, 4 * SEC))
    # Backward ENCODING -> FIRST_USABLE_FRAME rejected.
    with pytest.raises(StageTransitionError):
        obs.observe(_ev_first_frame("cap-1", 1, 4 * SEC + 1, frame_index=2))

    obs.observe(_ev_finalized("cap-1", 1, 5 * SEC, usable_frames=10, finalized_bytes=4096))
    # Terminal FINALIZED rejects all further transitions.
    for after_terminal in (
        _ev_encoding("cap-1", 1, 6 * SEC, frames_submitted=11, keyframes_confirmed=1, completions_received=11),
        _ev_finalized("cap-1", 1, 6 * SEC, usable_frames=10, finalized_bytes=4096),
        RecorderEvent(
            capture_id="cap-1",
            display_generation=1,
            timestamp_ns=6 * SEC,
            source_component=SourceComponent.FINALIZER,
            stage=RecorderStage.FAILED,
            evidence=FailedEvidence(failure_code="late_error"),
        ),
    ):
        with pytest.raises(StageTransitionError) as exc:
            obs.observe(after_terminal)
        assert exc.value.code == "terminal_stage"
        assert obs.stage is RecorderStage.FINALIZED


@pytest.mark.parametrize(
    ("kwargs", "expected_code", "expected_health"),
    [
        (
            {"usable_frames": 0, "finalized_bytes": 128, "media_readable": True, "stop_reason": "requested"},
            "finalized_unusable_frames",
            CaptureHealth.FINALIZED_UNUSABLE,
        ),
        (
            {"usable_frames": 10, "finalized_bytes": 4096, "media_readable": False, "stop_reason": "requested"},
            "finalized_unusable_frames",
            CaptureHealth.FINALIZED_UNUSABLE,
        ),
        (
            {"usable_frames": 10, "finalized_bytes": 0, "media_readable": True, "stop_reason": "requested"},
            "finalized_unusable_frames",
            CaptureHealth.FINALIZED_UNUSABLE,
        ),
        (
            {
                "usable_frames": 10,
                "finalized_bytes": 4096,
                "media_readable": True,
                "stop_reason": "requested",
                "finalize_error": "disk_full",
            },
            "finalize_error",
            CaptureHealth.CAPTURE_FAILED,
        ),
        (
            {"usable_frames": 10, "finalized_bytes": 4096, "media_readable": True, "stop_reason": "window_closed"},
            "unexpected_stop_reason",
            CaptureHealth.CAPTURE_FAILED,
        ),
    ],
)
def test_finalized_unusable_or_errored_never_reaches_healthy_finalized(
    kwargs: dict,
    expected_code: str,
    expected_health: CaptureHealth,
) -> None:
    obs = RecorderObserver("cap-1", display_generation=1)
    _advance_to_encoding(obs, gen=1)

    res = obs.observe(_ev_finalized("cap-1", 1, 5 * SEC, **kwargs))
    assert res.accepted is True
    assert res.stage is RecorderStage.FAILED
    assert res.failure_code == expected_code
    assert obs.stage is RecorderStage.FAILED
    assert obs.failure_code == expected_code
    assert obs.classify_health() is expected_health

    # Terminal FAILED rejects subsequent transitions.
    with pytest.raises(StageTransitionError) as exc:
        obs.observe(_ev_finalized("cap-1", 1, 6 * SEC, usable_frames=10, finalized_bytes=4096))
    assert exc.value.code == "terminal_stage"


def test_capturing_zero_usable_frames_finalized_transitions_to_failed_unusable() -> None:
    obs = RecorderObserver("cap-1", display_generation=1)
    obs.observe(_ev_capturing("cap-1", 1, 1 * SEC))
    # Capture never yielded a usable frame, and muxer finalized an empty 0-frame file.
    res = obs.observe(_ev_finalized("cap-1", 1, 2 * SEC, usable_frames=0, finalized_bytes=64))
    assert res.stage is RecorderStage.FAILED
    assert res.failure_code == "finalized_unusable_frames"
    assert obs.stage is RecorderStage.FAILED
    assert obs.classify_health() is CaptureHealth.FINALIZED_UNUSABLE


def test_explicit_failed_stage_and_preview_component_cannot_fail_recorder() -> None:
    obs = RecorderObserver("cap-1", display_generation=1)
    obs.observe(_ev_capturing("cap-1", 1, 1 * SEC))

    with pytest.raises(StageTransitionError) as exc:
        obs.observe(
            RecorderEvent(
                capture_id="cap-1",
                display_generation=1,
                timestamp_ns=2 * SEC,
                source_component="preview",
                stage=RecorderStage.FAILED,
                evidence=FailedEvidence(failure_code="preview_crashed"),
            )
        )
    assert exc.value.code == "wrong_source_component"
    assert obs.stage is RecorderStage.CAPTURING

    res = obs.observe(
        RecorderEvent(
            capture_id="cap-1",
            display_generation=1,
            timestamp_ns=2 * SEC,
            source_component=SourceComponent.CAPTURE_SESSION,
            stage=RecorderStage.FAILED,
            evidence=FailedEvidence(failure_code="capture_permission_revoked", reason="revoked"),
        )
    )
    assert res.accepted and res.stage is RecorderStage.FAILED
    assert obs.failure_code == "capture_permission_revoked"
    assert obs.classify_health() is CaptureHealth.CAPTURE_FAILED


# ---------------------------------------------------------------- 2. Generation & identity isolation


def test_retired_generation_and_mismatched_capture_callbacks_strictly_discarded() -> None:
    obs = RecorderObserver("cap-active", display_generation=3, geometry=_geom(display_id=1, scale=2.0))
    obs.observe(_ev_capturing("cap-active", 3, 10 * SEC))

    # Late callbacks from retired generations 0, 1, 2 (including FINALIZED/FAILED/ENCODING).
    stale_events = [
        _ev_first_frame("cap-active", 2, 1 * SEC),
        _ev_encoding("cap-active", 1, 2 * SEC, frames_submitted=99, keyframes_confirmed=3, completions_received=99),
        _ev_finalized("cap-active", 2, 3 * SEC, usable_frames=99, finalized_bytes=99_999),
        RecorderEvent(
            capture_id="cap-active",
            display_generation=0,
            timestamp_ns=500 * MS,
            source_component=SourceComponent.ENCODER,
            stage=RecorderStage.FAILED,
            evidence=FailedEvidence(failure_code="retired_gen_crash"),
        ),
    ]
    for ev in stale_events:
        res = obs.observe(ev)
        assert res.accepted is False
        assert res.discarded_stale is True
        assert res.reason == "stale_display_generation"
        assert res.stage is RecorderStage.CAPTURING

    # Mismatched capture_id callbacks (even on same or higher generation) strictly discarded.
    wrong_cap = _ev_finalized("cap-other", 3, 11 * SEC, usable_frames=50, finalized_bytes=50_000)
    res_other = obs.observe(wrong_cap)
    assert res_other.accepted is False
    assert res_other.discarded_stale is True
    assert res_other.reason == "mismatched_capture_id"

    assert obs.discarded_stale_events == 5
    assert obs.stage is RecorderStage.CAPTURING
    assert obs.failure_code is None
    assert obs.health_snapshot().frames_submitted == 0
    assert obs.health_snapshot().first_usable_frame_seen is False

    # Stale preview frames and evidence records are also discarded without entering queues.
    assert obs.submit_preview(PreviewFrame("cap-active", 2, 0, 0, 1 * SEC)) is False
    assert obs.submit_preview(PreviewFrame("cap-other", 3, 0, 0, 1 * SEC)) is False
    assert obs.preview_queue.enqueued_count == 0
    assert obs.enqueue_evidence(EvidenceRecord("cap-active", 2, 1 * SEC, "late")) is None
    assert obs.discarded_stale_events == 8

    # Unannounced future generation is rejected (cannot jump generation via callback).
    with pytest.raises(StageTransitionError) as exc:
        obs.observe(_ev_first_frame("cap-active", 4, 12 * SEC))
    assert exc.value.code == "unexpected_future_generation"


def test_geometry_change_new_segment_invalidates_proposals_and_isolates_segments() -> None:
    invalidations: list[GeometryInvalidation] = []
    geom1 = _geom(display_id=1, scale=1.0, width=1280.0, height=720.0)
    geom2 = _geom(display_id=2, scale=1.5, width=1920.0, height=1080.0)

    obs = RecorderObserver(
        "cap-seg",
        display_generation=1,
        geometry=geom1,
        on_spatial_invalidation=invalidations.append,
    )
    _advance_to_encoding(obs, gen=1, base_ns=1 * SEC)
    # Push a stalled preview frame on segment 1 so segment 1 has a frozen preview.
    obs.submit_preview(PreviewFrame("cap-seg", 1, 0, 0, 1 * SEC))
    obs.submit_preview(PreviewFrame("cap-seg", 1, 1, 16 * MS, 3 * SEC))
    obs.observe(_ev_encoding("cap-seg", 1, 3 * SEC, frames_submitted=20, keyframes_confirmed=1, completions_received=20))
    assert obs.classify_health(now_ns=3 * SEC) is CaptureHealth.FROZEN_PREVIEW

    assert obs.spatial_proposal_invalidated is False
    assert obs.segment_id == 1

    inv = obs.on_geometry_change(2, geom2, mode="new_segment", timestamp_ns=4 * SEC)

    # Immediate invalidation + callback invocation.
    assert obs.spatial_proposal_invalidated is True
    assert obs.invalidation_count == 1
    assert len(invalidations) == 1
    assert invalidations[0] == inv
    assert inv.previous_generation == 1
    assert inv.new_generation == 2
    assert inv.previous_geometry == geom1
    assert inv.new_geometry == geom2
    assert inv.mode == "new_segment"
    assert inv.segment_id == 2

    # Generation & segment advanced; new segment reset to REQUESTED; segment 1 archived.
    assert obs.display_generation == 2
    assert obs.segment_id == 2
    assert obs.geometry == geom2
    assert obs.stage is RecorderStage.REQUESTED
    assert obs.take_ended is False
    assert len(obs.retired_segments) == 1
    retired = obs.retired_segments[0]
    assert retired.segment_id == 1
    assert retired.display_generation == 1
    assert retired.stage is RecorderStage.ENCODING
    assert retired.frames_submitted == 20

    # Stale gen-1 preview frame was evicted from preview_queue on new_segment.
    assert obs.preview_queue.pending_count == 0

    # Late callbacks from gen 1 cannot corrupt segment 2.
    stale_fin = obs.observe(_ev_finalized("cap-seg", 1, 4 * SEC + 10 * MS, usable_frames=0, finalized_bytes=0))
    assert stale_fin.discarded_stale is True
    assert obs.stage is RecorderStage.REQUESTED
    assert obs.discarded_stale_events == 1

    # Cannot acknowledge with retired generation; active generation clears invalidation flag.
    with pytest.raises(StageTransitionError):
        obs.acknowledge_geometry(1)
    obs.acknowledge_geometry(2)
    assert obs.spatial_proposal_invalidated is False

    # Segment 2 requires fresh evidenced stages and classifies as WORKING_CAPTURE cleanly.
    _advance_to_encoding(obs, gen=2, base_ns=5 * SEC)
    assert obs.classify_health(now_ns=5 * SEC + 350 * MS) is CaptureHealth.WORKING_CAPTURE
    obs.observe(_ev_finalized("cap-seg", 2, 6 * SEC, usable_frames=10, finalized_bytes=65_536))
    assert obs.stage is RecorderStage.FINALIZED
    assert obs.classify_health() is CaptureHealth.WORKING_CAPTURE


def test_geometry_change_end_take_mode_ends_take_and_discards_late_callbacks() -> None:
    invalidations: list[GeometryInvalidation] = []
    geom1 = _geom(display_id=1, scale=2.0)
    geom2 = _geom(display_id=1, scale=1.25)

    obs = RecorderObserver(
        "cap-end",
        display_generation=1,
        geometry=geom1,
        on_spatial_invalidation=invalidations.append,
    )
    _advance_to_encoding(obs, gen=1, base_ns=1 * SEC)

    inv = obs.on_geometry_change(2, geom2, mode="end_take", timestamp_ns=3 * SEC)
    assert inv.mode == "end_take"
    assert inv.segment_id == 1
    assert len(invalidations) == 1
    assert obs.spatial_proposal_invalidated is True
    assert obs.display_generation == 2
    assert obs.segment_id == 1
    assert obs.take_ended is True
    assert obs.take_end_reason == "geometry_change"
    assert obs.stop_latch.stopped is True
    assert obs.stop_latch.reason == "geometry_change_end_take"

    # Retired gen-1 callback is discarded cleanly.
    late = obs.observe(_ev_encoding("cap-end", 1, 3 * SEC + 10 * MS, frames_submitted=11, keyframes_confirmed=1, completions_received=11))
    assert late.discarded_stale is True
    assert obs.discarded_stale_events == 1

    # Gen-2 events, acknowledgements, and further geometry changes are refused after end_take.
    with pytest.raises(StageTransitionError) as exc:
        obs.observe(_ev_capturing("cap-end", 2, 4 * SEC))
    assert exc.value.code == "take_ended"

    with pytest.raises(StageTransitionError) as exc:
        obs.acknowledge_geometry(2)
    assert exc.value.code == "take_ended"

    with pytest.raises(StageTransitionError) as exc:
        obs.on_geometry_change(3, geom1, mode="new_segment")
    assert exc.value.code == "take_ended"

    # Non-advancing generation rejected on live observer.
    obs2 = RecorderObserver("cap-gen", display_generation=5)
    with pytest.raises(StageTransitionError) as exc:
        obs2.on_geometry_change(5, geom2)
    assert exc.value.code == "non_advancing_generation"
    with pytest.raises(StageTransitionError) as exc:
        obs2.on_geometry_change(4, geom2)
    assert exc.value.code == "non_advancing_generation"


# ---------------------------------------------------------------- 3. Dual-queue isolation


def test_preview_queue_coalesces_burst_without_blocking_capture_evidence_or_stop() -> None:
    pq = PreviewQueue(capacity=1)
    burst = 500
    for i in range(burst):
        coalesced = pq.put(
            PreviewFrame(
                capture_id="cap-burst",
                display_generation=1,
                frame_index=i,
                pts_ns=i * 16 * MS,
                enqueued_ns=1 * SEC + i * 16 * MS,
                width=1920,
                height=1080,
            )
        )
        assert coalesced is (i > 0)

    assert pq.pending_count == 1
    assert pq.enqueued_count == burst
    assert pq.coalesced_count == burst - 1
    assert pq.consumed_count == 0
    latest = pq.peek_latest()
    assert latest is not None and latest.frame_index == burst - 1

    popped = pq.get_nowait(consumed_ns=10 * SEC)
    assert popped is not None and popped.frame_index == burst - 1
    assert pq.pending_count == 0
    assert pq.consumed_count == 1
    assert pq.get_nowait() is None

    # Multi-slot preview queue keeps the newest N frames in order.
    pq2 = PreviewQueue(capacity=2)
    for i in range(5):
        pq2.put(PreviewFrame("cap-burst", 1, i, i * 16 * MS, 1 * SEC + i * 16 * MS))
    assert pq2.coalesced_count == 3
    f_a = pq2.get_nowait(consumed_ns=2 * SEC)
    f_b = pq2.get_nowait(consumed_ns=2 * SEC + 1)
    assert f_a is not None and f_a.frame_index == 3
    assert f_b is not None and f_b.frame_index == 4


def test_slow_preview_consumer_thread_never_blocks_stop_or_required_evidence() -> None:
    obs = RecorderObserver("cap-iso", display_generation=1, preview_capacity=1, evidence_capacity=64)
    consumer_started = threading.Event()
    release_consumer = threading.Event()
    consumed_frames: list[int] = []

    def slow_preview_consumer() -> None:
        consumer_started.set()
        # Simulate a completely wedged UI preview thread.
        release_consumer.wait(timeout=5.0)
        frame = obs.preview_queue.get_nowait(consumed_ns=9 * SEC)
        if frame is not None:
            consumed_frames.append(frame.frame_index)

    worker = threading.Thread(target=slow_preview_consumer, daemon=True)
    worker.start()
    assert consumer_started.wait(timeout=2.0)

    t0 = time.monotonic()
    _advance_to_encoding(obs, gen=1, base_ns=1 * SEC)
    for i in range(1000):
        obs.submit_preview(
            PreviewFrame("cap-iso", 1, i, i * 16 * MS, 2 * SEC + i * 16 * MS, width=1280, height=720)
        )
    for j in range(10):
        ov = obs.enqueue_evidence(
            EvidenceRecord("cap-iso", 1, 3 * SEC + j * MS, "frame_timing", {"seq": j})
        )
        assert ov is None

    # Stop latches immediately even while preview consumer is still wedged!
    sig = obs.request_stop(reason="user_requested", timestamp_ns=4 * SEC)
    elapsed_s = time.monotonic() - t0

    assert sig.latched is True
    assert sig.first_trigger is True
    assert obs.stop_latch.stopped is True
    assert obs.preview_queue.coalesced_count == 999
    assert obs.evidence_incomplete is False
    assert obs.required_evidence_queue.overflow_count == 0
    assert elapsed_s < 1.0

    release_consumer.set()
    worker.join(timeout=2.0)
    assert consumed_frames == [999]


def test_required_evidence_queue_overflow_latches_incomplete_and_emits_typed_record() -> None:
    seen_overflows: list[EvidenceOverflow] = []
    q = RequiredEvidenceQueue(capacity=2, on_overflow=seen_overflows.append)

    assert q.evidence_incomplete is False
    assert q.overflow_count == 0

    assert q.put(EvidenceRecord("cap-1", 1, 1 * SEC, "ev_a", {"n": 1})) is None
    assert q.put(EvidenceRecord("cap-1", 1, 2 * SEC, "ev_b", {"n": 2})) is None
    assert q.evidence_incomplete is False
    assert len(q) == 2

    # 3rd record overflows: never silently dropped!
    ov1 = q.put(EvidenceRecord("cap-1", 1, 3 * SEC, "ev_c", {"n": 3}))
    assert isinstance(ov1, EvidenceOverflow)
    assert ov1.capture_id == "cap-1"
    assert ov1.display_generation == 1
    assert ov1.timestamp_ns == 3 * SEC
    assert ov1.overflow_sequence == 1
    assert ov1.queue_capacity == 2
    assert ov1.pending_count == 2
    assert ov1.rejected_kind == "ev_c"
    assert ov1.reason == "required_evidence_queue_overflow"

    assert q.evidence_incomplete is True
    assert q.overflow_count == 1
    assert len(q.overflow_records) == 1
    assert seen_overflows == [ov1]

    # Second overflow increments sequence and keeps original items intact.
    ov2 = q.put(EvidenceRecord("cap-1", 1, 4 * SEC, "ev_d"))
    assert isinstance(ov2, EvidenceOverflow)
    assert ov2.overflow_sequence == 2
    assert q.overflow_count == 2

    # Draining queue later NEVER clears evidence_incomplete!
    drained = q.drain()
    assert [r.kind for r in drained] == ["ev_a", "ev_b"]
    assert len(q) == 0
    assert q.evidence_incomplete is True
    assert q.overflow_count == 2


def test_observer_evidence_overflow_blocks_working_capture_and_never_blocks_stop() -> None:
    overflows: list[EvidenceOverflow] = []
    obs = RecorderObserver(
        "cap-ovf",
        display_generation=1,
        evidence_capacity=2,
        on_evidence_overflow=overflows.append,
    )
    obs.observe(_ev_capturing("cap-ovf", 1, 1 * SEC))
    obs.observe(_ev_first_frame("cap-ovf", 1, 2 * SEC))
    # 3rd transition overflows the capacity-2 required-evidence queue.
    res = obs.observe(_ev_encoding("cap-ovf", 1, 3 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=10))
    assert res.accepted is True
    assert isinstance(res.evidence_overflow, EvidenceOverflow)
    assert obs.evidence_incomplete is True
    assert obs.required_evidence_queue.overflow_count == 1
    assert len(overflows) == 1

    # Classifier refuses WORKING_CAPTURE when evidence overflowed.
    assert obs.classify_health(now_ns=3 * SEC) is CaptureHealth.EVIDENCE_INCOMPLETE

    # Stop latch still succeeds immediately despite required-evidence overflow.
    sig = obs.request_stop(reason="overflow_stop", timestamp_ns=4 * SEC)
    assert sig.latched is True
    assert obs.stop_latch.stopped is True


# ---------------------------------------------------------------- 4. Independent CaptureHealth classifier


def test_classify_all_five_w5b_health_scenarios_and_capture_stall_distinction() -> None:
    # Scenario 1: WORKING_CAPTURE (live with healthy 30fps preview coalescing, and finalized).
    obs_ok = RecorderObserver("cap-ok", display_generation=1, preview_capacity=1)
    _advance_to_encoding(obs_ok, gen=1, base_ns=1 * SEC, frames_submitted=60, keyframes_confirmed=2, completions_received=60)
    # 60fps capture with healthy 30fps consumer (coalesces every other frame, never stalls).
    obs_ok.submit_preview(PreviewFrame("cap-ok", 1, 58, 58 * 16 * MS, 1 * SEC + 280 * MS))
    obs_ok.submit_preview(PreviewFrame("cap-ok", 1, 59, 59 * 16 * MS, 1 * SEC + 296 * MS))
    obs_ok.preview_queue.get_nowait(consumed_ns=1 * SEC + 300 * MS)
    assert obs_ok.preview_queue.coalesced_count == 1
    assert classify_capture_health(obs_ok, now_ns=1 * SEC + 320 * MS) is CaptureHealth.WORKING_CAPTURE
    obs_ok.observe(_ev_finalized("cap-ok", 1, 2 * SEC, usable_frames=60, finalized_bytes=524_288))
    assert classify_capture_health(obs_ok, now_ns=10 * SEC) is CaptureHealth.WORKING_CAPTURE

    # Scenario 2: FROZEN_PREVIEW (capture/encoded frames advancing while preview consumer is stalled).
    obs_frozen = RecorderObserver("cap-frozen", display_generation=1, preview_capacity=1)
    _advance_to_encoding(obs_frozen, gen=1, base_ns=1 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=10)
    obs_frozen.submit_preview(PreviewFrame("cap-frozen", 1, 0, 0, 1 * SEC + 300 * MS))
    obs_frozen.preview_queue.get_nowait(consumed_ns=1 * SEC + 310 * MS)
    # Preview stops consuming while capture + encoding keep advancing for 3 seconds.
    for k in range(1, 31):
        ts = 1 * SEC + 300 * MS + k * 100 * MS
        obs_frozen.submit_preview(PreviewFrame("cap-frozen", 1, k, k * 100 * MS, ts))
        obs_frozen.observe(
            _ev_encoding(
                "cap-frozen",
                1,
                ts,
                frames_submitted=10 + k,
                keyframes_confirmed=1 + (k // 15),
                completions_received=10 + k,
            )
        )
    assert obs_frozen.preview_queue.coalesced_count == 29
    assert (
        classify_capture_health(
            obs_frozen,
            now_ns=4 * SEC + 350 * MS,
            preview_stall_threshold_ns=1 * SEC,
            capture_stall_threshold_ns=2 * SEC,
        )
        is CaptureHealth.FROZEN_PREVIEW
    )
    # When preview consumer wakes up and drains the newest frame, health recovers to WORKING_CAPTURE.
    woke = obs_frozen.preview_queue.get_nowait(consumed_ns=4 * SEC + 360 * MS)
    assert woke is not None and woke.frame_index == 30
    assert (
        classify_capture_health(
            obs_frozen,
            now_ns=4 * SEC + 370 * MS,
            preview_stall_threshold_ns=1 * SEC,
            capture_stall_threshold_ns=2 * SEC,
        )
        is CaptureHealth.WORKING_CAPTURE
    )

    # Contrast with CAPTURE_STALLED (capture stopped advancing -> MUST NOT be FROZEN_PREVIEW!).
    obs_stalled = RecorderObserver("cap-stalled", display_generation=1, preview_capacity=1)
    _advance_to_encoding(obs_stalled, gen=1, base_ns=1 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=10)
    obs_stalled.submit_preview(PreviewFrame("cap-stalled", 1, 0, 0, 1 * SEC + 300 * MS))
    obs_stalled.preview_queue.get_nowait(consumed_ns=1 * SEC + 305 * MS)
    # 5 seconds pass with NO new capture/encode progress.
    assert (
        classify_capture_health(
            obs_stalled,
            now_ns=6 * SEC + 300 * MS,
            preview_stall_threshold_ns=1 * SEC,
            capture_stall_threshold_ns=2 * SEC,
        )
        is CaptureHealth.CAPTURE_STALLED
    )

    # Scenario 3: MISSING_KEYFRAME (frames submitted without any keyframe confirmed).
    obs_nokf = RecorderObserver("cap-nokf", display_generation=1)
    _advance_to_encoding(obs_nokf, gen=1, base_ns=1 * SEC, frames_submitted=20, keyframes_confirmed=0, completions_received=0)
    assert classify_capture_health(obs_nokf, now_ns=1 * SEC + 400 * MS) is CaptureHealth.MISSING_KEYFRAME
    # Still MISSING_KEYFRAME even if completions_received > 0 without any confirmed keyframe.
    obs_nokf.observe(
        _ev_encoding("cap-nokf", 1, 2 * SEC, frames_submitted=25, keyframes_confirmed=0, completions_received=5)
    )
    assert classify_capture_health(obs_nokf, now_ns=5 * SEC) is CaptureHealth.MISSING_KEYFRAME

    # Scenario 4: DROPPED_COMPLETION (past completion deadline while live, and at close).
    obs_drop = RecorderObserver("cap-drop", display_generation=1)
    _advance_to_encoding(obs_drop, gen=1, base_ns=1 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=10)
    # Submit 5 more frames at t=2.0s; completions stay at 10.
    obs_drop.observe(
        _ev_encoding(
            "cap-drop",
            1,
            2 * SEC,
            frames_submitted=15,
            keyframes_confirmed=1,
            completions_received=10,
            last_submit_ns=2 * SEC,
        )
    )
    # Within 1s completion deadline -> still WORKING_CAPTURE (in-flight frame allowed).
    assert (
        classify_capture_health(obs_drop, now_ns=2 * SEC + 500 * MS, completion_deadline_ns=1 * SEC)
        is CaptureHealth.WORKING_CAPTURE
    )
    # Even if more frames keep submitting while completions stay stuck at 10, oldest_pending_submit_ns
    # trips the completion deadline!
    obs_drop.observe(
        _ev_encoding(
            "cap-drop",
            1,
            3 * SEC + 200 * MS,
            frames_submitted=20,
            keyframes_confirmed=1,
            completions_received=10,
            last_submit_ns=3 * SEC + 200 * MS,
        )
    )
    assert (
        classify_capture_health(obs_drop, now_ns=3 * SEC + 200 * MS, completion_deadline_ns=1 * SEC)
        is CaptureHealth.DROPPED_COMPLETION
    )
    # At close (encoder_closed=True), any uncompleted submission is DROPPED_COMPLETION immediately.
    obs_drop_close = RecorderObserver("cap-drop-close", display_generation=1)
    _advance_to_encoding(obs_drop_close, gen=1, base_ns=1 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=9)
    obs_drop_close.observe(
        _ev_encoding(
            "cap-drop-close",
            1,
            1 * SEC + 350 * MS,
            frames_submitted=10,
            keyframes_confirmed=1,
            completions_received=9,
            encoder_closed=True,
        )
    )
    assert (
        classify_capture_health(obs_drop_close, now_ns=1 * SEC + 350 * MS, completion_deadline_ns=10 * SEC)
        is CaptureHealth.DROPPED_COMPLETION
    )

    # Scenario 5: FINALIZED_UNUSABLE (finalized on disk with 0 usable frames or unreadable media).
    obs_unusable = RecorderObserver("cap-unusable", display_generation=1)
    _advance_to_encoding(obs_unusable, gen=1, base_ns=1 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=10)
    obs_unusable.observe(_ev_finalized("cap-unusable", 1, 2 * SEC, usable_frames=0, finalized_bytes=512))
    assert obs_unusable.stage is RecorderStage.FAILED
    assert obs_unusable.failure_code == "finalized_unusable_frames"
    assert classify_capture_health(obs_unusable) is CaptureHealth.FINALIZED_UNUSABLE


def test_standalone_health_snapshot_classification_edge_cases() -> None:
    # Standalone finalized snapshot with 0 usable frames -> FINALIZED_UNUSABLE.
    snap_zero = CaptureHealthSnapshot(
        stage=RecorderStage.FINALIZED,
        usable_frames=0,
        finalized_bytes=1024,
        frames_submitted=10,
        keyframes_confirmed=1,
        completions_received=10,
    )
    assert classify_capture_health(snap_zero) is CaptureHealth.FINALIZED_UNUSABLE

    # Standalone finalized snapshot with dropped completions -> DROPPED_COMPLETION.
    snap_dropped = CaptureHealthSnapshot(
        stage=RecorderStage.FINALIZED,
        usable_frames=8,
        finalized_bytes=32_768,
        frames_submitted=10,
        keyframes_confirmed=1,
        completions_received=8,
        stop_reason="requested",
    )
    assert classify_capture_health(snap_dropped) is CaptureHealth.DROPPED_COMPLETION

    # Standalone FROZEN_PREVIEW when preview never consumed a single frame.
    snap_never_consumed = CaptureHealthSnapshot(
        stage=RecorderStage.ENCODING,
        first_usable_frame_seen=True,
        frames_submitted=60,
        keyframes_confirmed=2,
        completions_received=60,
        last_capture_ns=5 * SEC,
        last_completion_ns=5 * SEC,
        preview_enqueued_count=60,
        preview_consumed_count=0,
        preview_coalesced_count=59,
        first_preview_enqueued_ns=1 * SEC,
        last_preview_enqueued_ns=5 * SEC,
        last_preview_consumed_ns=None,
    )
    assert classify_capture_health(snap_never_consumed) is CaptureHealth.FROZEN_PREVIEW

    # Standalone CAPTURE_STALLED overrides stale preview when capture itself stopped.
    snap_both_stalled = CaptureHealthSnapshot(
        stage=RecorderStage.ENCODING,
        first_usable_frame_seen=True,
        frames_submitted=10,
        keyframes_confirmed=1,
        completions_received=10,
        last_capture_ns=1 * SEC,
        last_completion_ns=1 * SEC,
        preview_enqueued_count=10,
        preview_consumed_count=2,
        preview_coalesced_count=7,
        first_preview_enqueued_ns=500 * MS,
        last_preview_enqueued_ns=1 * SEC,
        last_preview_consumed_ns=600 * MS,
    )
    assert classify_capture_health(snap_both_stalled, now_ns=6 * SEC) is CaptureHealth.CAPTURE_STALLED

    # Zero completions received cannot claim WORKING_CAPTURE even before completion deadline.
    snap_zero_comp = CaptureHealthSnapshot(
        stage=RecorderStage.ENCODING,
        first_usable_frame_seen=True,
        frames_submitted=5,
        keyframes_confirmed=1,
        completions_received=0,
        last_capture_ns=2 * SEC,
        last_submit_ns=2 * SEC,
        oldest_pending_submit_ns=2 * SEC,
    )
    assert classify_capture_health(snap_zero_comp, now_ns=2 * SEC + 100 * MS) is CaptureHealth.NOT_READY
    assert classify_capture_health(snap_zero_comp, now_ns=4 * SEC) is CaptureHealth.DROPPED_COMPLETION

    # Uncompleted frames without timestamps cannot falsely claim WORKING_CAPTURE.
    snap_untimed_pending = CaptureHealthSnapshot(
        stage=RecorderStage.ENCODING,
        first_usable_frame_seen=True,
        frames_submitted=10,
        keyframes_confirmed=1,
        completions_received=5,
    )
    assert classify_capture_health(snap_untimed_pending) is CaptureHealth.NOT_READY


# ---------------------------------------------------------------- 5. Stop & Verdict independence


def test_stop_latch_idempotency_and_callback_once() -> None:
    signals = []
    latch = StopLatch(on_stop=signals.append)
    assert latch.stopped is False
    assert latch.requested_ns is None
    assert latch.reason is None

    s1 = latch.request_stop(reason="user_hotkey", timestamp_ns=1 * SEC)
    assert s1.latched is True
    assert s1.first_trigger is True
    assert s1.requested_ns == 1 * SEC
    assert s1.reason == "user_hotkey"
    assert s1.request_count == 1
    assert latch.wait(timeout=0.05) is True

    s2 = latch.request_stop(reason="second_call", timestamp_ns=2 * SEC)
    assert s2.latched is True
    assert s2.first_trigger is False
    assert s2.requested_ns == 1 * SEC
    assert s2.reason == "user_hotkey"
    assert s2.request_count == 2
    assert len(signals) == 1


def test_bidirectional_independence_between_application_effect_and_recording_health() -> None:
    # Direction A: Recording failure / unusable file / incomplete evidence NEVER erases or
    # downgrades a confirmed application receipt.
    failing_recording_cases = [
        (CaptureHealth.FINALIZED_UNUSABLE, True, RecorderStage.FAILED, "finalized_unusable_frames"),
        (CaptureHealth.FINALIZED_UNUSABLE, False, RecorderStage.FAILED, "finalized_unusable_frames"),
        (CaptureHealth.MISSING_KEYFRAME, True, RecorderStage.ENCODING, None),
        (CaptureHealth.DROPPED_COMPLETION, True, RecorderStage.FINALIZED, None),
        (CaptureHealth.FROZEN_PREVIEW, True, RecorderStage.ENCODING, None),
        (CaptureHealth.CAPTURE_STALLED, True, RecorderStage.ENCODING, None),
        (CaptureHealth.EVIDENCE_INCOMPLETE, False, RecorderStage.ENCODING, None),
        (CaptureHealth.CAPTURE_FAILED, False, RecorderStage.FAILED, "encoder_crash"),
    ]
    for health, complete, stage, code in failing_recording_cases:
        verdict = CombinedTakeVerdict(
            application_effect="confirmed",
            recording_health=health,
            evidence_complete=complete,
            recorder_stage=stage,
            failure_code=code,
        )
        assert verdict.application_effect == "confirmed"
        assert verdict.application_proven is True
        assert verdict.recording_health is health
        assert verdict.evidence_complete is complete
        assert verdict.recording_qualified is False

    # Direction B: Healthy WORKING_CAPTURE + complete evidence NEVER upgrades or repairs an
    # unproven, refused, pending, partial, or suspected_noop application effect.
    unproven_effects = sorted(APPLICATION_EFFECTS - {"confirmed"})
    for effect in unproven_effects:
        verdict = combine_take_verdict(
            effect,
            CaptureHealth.WORKING_CAPTURE,
            True,
            recorder_stage=RecorderStage.FINALIZED,
        )
        assert verdict.application_effect == effect
        assert verdict.application_proven is False
        assert verdict.recording_health is CaptureHealth.WORKING_CAPTURE
        assert verdict.evidence_complete is True
        assert verdict.recording_qualified is True

    # End-to-end via RecorderObserver.combine_verdict in both directions.
    obs_failed_video = RecorderObserver("cap-fail-vid", display_generation=1, evidence_capacity=2)
    _advance_to_encoding(obs_failed_video, gen=1)
    obs_failed_video.observe(_ev_finalized("cap-fail-vid", 1, 5 * SEC, usable_frames=0, finalized_bytes=128))
    v_confirmed_app = obs_failed_video.combine_verdict("confirmed")
    assert v_confirmed_app.application_effect == "confirmed"
    assert v_confirmed_app.application_proven is True
    assert v_confirmed_app.recording_health is CaptureHealth.FINALIZED_UNUSABLE
    assert v_confirmed_app.evidence_complete is False
    assert v_confirmed_app.recording_qualified is False
    assert v_confirmed_app.to_dict() == {
        "application_effect": "confirmed",
        "application_proven": True,
        "recording_health": "finalized_unusable",
        "evidence_complete": False,
        "recording_qualified": False,
        "recorder_stage": "failed",
        "failure_code": "finalized_unusable_frames",
    }

    obs_healthy_video = RecorderObserver("cap-good-vid", display_generation=1)
    _advance_to_encoding(obs_healthy_video, gen=1, frames_submitted=30, keyframes_confirmed=2, completions_received=30)
    obs_healthy_video.observe(_ev_finalized("cap-good-vid", 1, 5 * SEC, usable_frames=30, finalized_bytes=200_000))
    for bad_app_effect in ("suspected_noop", "refused", "pending"):
        v_unproven_app = obs_healthy_video.combine_verdict(bad_app_effect)
        assert v_unproven_app.application_effect == bad_app_effect
        assert v_unproven_app.application_proven is False
        assert v_unproven_app.recording_health is CaptureHealth.WORKING_CAPTURE
        assert v_unproven_app.evidence_complete is True
        assert v_unproven_app.recording_qualified is True


def test_input_validation_rejects_booleans_nans_and_invalid_bounds() -> None:
    with pytest.raises(ValueError):
        PreviewQueue(capacity=0)
    with pytest.raises(ValueError):
        PreviewQueue(capacity=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        RequiredEvidenceQueue(capacity=0)
    with pytest.raises(ValueError):
        RequiredEvidenceQueue(capacity=False)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        CaptureGeometry((0.0, 0.0, 100.0, 100.0), display_id=1, backing_scale=float("nan"))
    with pytest.raises(ValueError):
        CaptureGeometry((0.0, 0.0, 0.0, 100.0), display_id=1, backing_scale=1.0)
    with pytest.raises(ValueError):
        CaptureGeometry((0.0, 0.0, 100.0, 100.0), display_id=True, backing_scale=1.0)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        CombinedTakeVerdict("unknown_effect", CaptureHealth.WORKING_CAPTURE, True)
    with pytest.raises(TypeError):
        CombinedTakeVerdict("confirmed", CaptureHealth.WORKING_CAPTURE, 1)  # type: ignore[arg-type]


# ---------------------------------------------------------------- 6. Verifier regression tests


def test_empty_preview_queue_after_coalescing_never_false_positives_frozen_preview() -> None:
    obs = RecorderObserver("cap-drained-prev", display_generation=1, preview_capacity=1)
    _advance_to_encoding(obs, gen=1, base_ns=1 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=10)

    # Burst and coalesce preview frames, then completely drain the preview queue.
    obs.submit_preview(PreviewFrame("cap-drained-prev", 1, 0, 0, 1 * SEC + 300 * MS))
    obs.submit_preview(PreviewFrame("cap-drained-prev", 1, 1, 16 * MS, 1 * SEC + 316 * MS))
    assert obs.preview_queue.coalesced_count == 1
    popped = obs.preview_queue.get_nowait(consumed_ns=1 * SEC + 320 * MS)
    assert popped is not None and popped.frame_index == 1
    assert obs.preview_queue.pending_count == 0

    # Capture/encoding continues for 3s with preview paused/detached (0 pending frames).
    for step in range(1, 7):
        ts = 1 * SEC + 300 * MS + step * 500 * MS
        obs.observe(
            _ev_encoding(
                "cap-drained-prev",
                1,
                ts,
                frames_submitted=10 + step,
                keyframes_confirmed=1,
                completions_received=10 + step,
            )
        )
    assert (
        obs.classify_health(
            now_ns=4 * SEC + 350 * MS,
            preview_stall_threshold_ns=1 * SEC,
            capture_stall_threshold_ns=2 * SEC,
        )
        is CaptureHealth.WORKING_CAPTURE
    )

    # Standalone drained snapshot (enqueued == consumed + coalesced, pending == 0) is also WORKING_CAPTURE.
    snap = CaptureHealthSnapshot(
        stage=RecorderStage.ENCODING,
        first_usable_frame_seen=True,
        frames_submitted=60,
        keyframes_confirmed=2,
        completions_received=60,
        last_capture_ns=5 * SEC,
        last_completion_ns=5 * SEC,
        preview_pending=0,
        preview_enqueued_count=20,
        preview_consumed_count=5,
        preview_coalesced_count=15,
        first_preview_enqueued_ns=1 * SEC,
        last_preview_enqueued_ns=2 * SEC,
        last_preview_consumed_ns=2 * SEC,
        first_unconsumed_preview_ns=None,
    )
    assert classify_capture_health(snap, now_ns=5 * SEC) is CaptureHealth.WORKING_CAPTURE


def test_unchanged_counter_encoding_heartbeats_cannot_mask_capture_stall() -> None:
    obs = RecorderObserver("cap-noop-hb", display_generation=1)
    _advance_to_encoding(obs, gen=1, base_ns=1 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=10)
    assert obs.classify_health(now_ns=1 * SEC + 400 * MS) is CaptureHealth.WORKING_CAPTURE

    # Repeated no-op ENCODING heartbeats with identical counters across > capture_stall_threshold_ns.
    for ts in (2 * SEC, 3 * SEC, 4 * SEC):
        obs.observe(
            _ev_encoding(
                "cap-noop-hb",
                1,
                ts,
                frames_submitted=10,
                keyframes_confirmed=1,
                completions_received=10,
                last_completion_ns=ts,
            )
        )

    assert obs.classify_health(now_ns=4 * SEC, capture_stall_threshold_ns=2 * SEC) is CaptureHealth.CAPTURE_STALLED
    # Even without explicit now_ns, last_observed_ns exposes the stall.
    assert obs.classify_health(capture_stall_threshold_ns=2 * SEC) is CaptureHealth.CAPTURE_STALLED

    # Once counters genuinely advance again, health recovers to WORKING_CAPTURE.
    obs.observe(
        _ev_encoding("cap-noop-hb", 1, 4 * SEC + 100 * MS, frames_submitted=11, keyframes_confirmed=1, completions_received=11)
    )
    assert obs.classify_health(now_ns=4 * SEC + 150 * MS, capture_stall_threshold_ns=2 * SEC) is CaptureHealth.WORKING_CAPTURE


def test_closed_encoder_cannot_be_reopened_or_accept_new_submissions() -> None:
    obs = RecorderObserver("cap-closed-enc", display_generation=1)
    _advance_to_encoding(obs, gen=1, base_ns=1 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=8)
    obs.observe(
        _ev_encoding(
            "cap-closed-enc",
            1,
            2 * SEC,
            frames_submitted=10,
            keyframes_confirmed=1,
            completions_received=8,
            encoder_closed=True,
        )
    )
    assert obs.classify_health(now_ns=2 * SEC) is CaptureHealth.DROPPED_COMPLETION

    # Reopening with encoder_closed=False must be rejected without mutating state.
    with pytest.raises(StageTransitionError) as exc:
        obs.observe(
            _ev_encoding(
                "cap-closed-enc",
                1,
                3 * SEC,
                frames_submitted=12,
                keyframes_confirmed=1,
                completions_received=12,
                encoder_closed=False,
            )
        )
    assert exc.value.code == "encoder_closed"
    assert obs.classify_health(now_ns=3 * SEC) is CaptureHealth.DROPPED_COMPLETION
    assert obs.health_snapshot().encoder_closed is True
    assert obs.health_snapshot().frames_submitted == 10

    # Submitting additional frames while keeping encoder_closed=True must also be rejected.
    with pytest.raises(StageTransitionError) as exc:
        obs.observe(
            _ev_encoding(
                "cap-closed-enc",
                1,
                3 * SEC + 100 * MS,
                frames_submitted=11,
                keyframes_confirmed=1,
                completions_received=11,
                encoder_closed=True,
            )
        )
    assert exc.value.code == "encoder_closed"

    # Finalization after encoder close is still permitted and retains DROPPED_COMPLETION.
    res = obs.observe(_ev_finalized("cap-closed-enc", 1, 4 * SEC, usable_frames=8, finalized_bytes=32_768))
    assert res.accepted is True
    assert obs.stage is RecorderStage.FINALIZED
    assert obs.classify_health() is CaptureHealth.DROPPED_COMPLETION


def test_combined_verdict_recording_qualified_requires_encoding_or_finalized_stage() -> None:
    for non_qualified_stage in (
        RecorderStage.REQUESTED,
        RecorderStage.CAPTURING,
        RecorderStage.FIRST_USABLE_FRAME,
        RecorderStage.FAILED,
    ):
        verdict = CombinedTakeVerdict(
            application_effect="confirmed",
            recording_health=CaptureHealth.WORKING_CAPTURE,
            evidence_complete=True,
            recorder_stage=non_qualified_stage,
        )
        assert verdict.application_proven is True
        assert verdict.recording_qualified is False

    for qualified_stage in (None, RecorderStage.ENCODING, RecorderStage.FINALIZED):
        verdict = CombinedTakeVerdict(
            application_effect="confirmed",
            recording_health=CaptureHealth.WORKING_CAPTURE,
            evidence_complete=True,
            recorder_stage=qualified_stage,
        )
        assert verdict.application_proven is True
        assert verdict.recording_qualified is True


def test_preview_queue_rejects_retired_generation_after_retire() -> None:
    q = PreviewQueue(capacity=2)
    assert q.put_if_current(PreviewFrame("cap-q", 0, 1, 100, 100)) == (True, False)
    evicted = q.retire_generation(1)
    assert evicted == 1
    assert q.pending_count == 0

    # A stale gen-0 frame arriving directly after retire_generation(1) must never enter the queue.
    assert q.put_if_current(PreviewFrame("cap-q", 0, 2, 200, 200)) == (False, False)
    q.put(PreviewFrame("cap-q", 0, 3, 250, 250))
    assert q.pending_count == 0
    assert q.peek_latest() is None

    # A current gen-1 frame is accepted normally.
    assert q.put_if_current(PreviewFrame("cap-q", 1, 4, 300, 300)) == (True, False)
    assert q.pending_count == 1
    assert q.peek_latest().display_generation == 1


def test_submit_preview_synchronized_with_concurrent_geometry_retirement() -> None:
    """Two-thread stress and end_take check: retired gen-0 frames never survive gen-1 retirement."""
    for mode in ("new_segment", "end_take"):
        for iteration in range(60):
            obs = RecorderObserver("cap-race", display_generation=0, geometry=_geom(display_id=1, scale=2.0))
            barrier = threading.Barrier(2)
            submit_results: list[bool] = []

            def submit_gen0(
                observer: RecorderObserver = obs,
                start: threading.Barrier = barrier,
                out: list[bool] = submit_results,
                idx: int = iteration,
            ) -> None:
                start.wait(timeout=2.0)
                out.append(observer.submit_preview(PreviewFrame("cap-race", 0, idx, 1 * SEC, 1 * SEC)))

            def advance_geometry(
                observer: RecorderObserver = obs,
                start: threading.Barrier = barrier,
                change_mode: str = mode,
            ) -> None:
                start.wait(timeout=2.0)
                observer.on_geometry_change(
                    1,
                    _geom(display_id=1, scale=1.5),
                    mode=change_mode,
                    timestamp_ns=2 * SEC,
                )

            t_submit = threading.Thread(target=submit_gen0)
            t_geom = threading.Thread(target=advance_geometry)
            t_submit.start()
            t_geom.start()
            t_submit.join(timeout=5.0)
            t_geom.join(timeout=5.0)

            assert len(submit_results) == 1
            assert obs.display_generation == 1
            queued = obs.preview_queue.get_nowait(consumed_ns=3 * SEC)
            assert queued is None, f"retired frame leaked into active generation 1 queue ({mode}): {queued}"
            if submit_results[0] is False:
                assert obs.discarded_stale_events >= 1




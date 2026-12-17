"""Layer 1 — Component-evidenced recorder lifecycle observer, queues, stop latch, and capture health."""

from __future__ import annotations

from jevdual.recorder_observer import (
    CaptureHealth,
    CaptureHealthSnapshot,
    CombinedTakeVerdict,
    PreviewQueue,
    RecorderEvent,
    RecorderObserver,
    RecorderStage,
    RequiredEvidenceQueue,
    StageTransitionError,
    StopLatch,
    classify_capture_health,
)

__all__ = [
    "CaptureHealth",
    "CaptureHealthSnapshot",
    "CombinedTakeVerdict",
    "PreviewQueue",
    "RecorderEvent",
    "RecorderObserver",
    "RecorderStage",
    "RequiredEvidenceQueue",
    "StageTransitionError",
    "StopLatch",
    "classify_capture_health",
]

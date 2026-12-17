"""Live recorder observation stages, dual-queue isolation, and independent health classification.

This module tracks recorder lifecycle progress from component-evidenced events without moving
frame bytes through the command path and without coupling application settlement or cooperative
stop to preview pressure or media qualification.

Invariants:
- Six explicit lifecycle stages (``REQUESTED``, ``CAPTURING``, ``FIRST_USABLE_FRAME``,
  ``ENCODING``, ``FINALIZED``, ``FAILED``) require typed evidence from the owning component.
- Every incoming callback is tagged with ``(capture_id, display_generation)``; late callbacks
  from retired generations or mismatched captures are strictly discarded without mutating state.
- Preview delivery coalesces obsolete frames in a bounded non-blocking queue and never blocks
  capture callbacks, required evidence, or stop requests.
- Required take evidence uses a separate bounded queue that never silently drops; overflow
  immediately latches ``evidence_incomplete`` and emits a typed ``EvidenceOverflow`` record.
- ``StopLatch`` latches independently of preview and required-evidence queues.
- ``CombinedTakeVerdict`` preserves bidirectional independence between application effect
  receipts and recording health / evidence completeness.
"""

from __future__ import annotations

import math
import re
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

from .pointer_trace import CLOCK, uptime_raw_ns

SCHEMA = "footwork.recorder_observer/1"

DEFAULT_COMPLETION_DEADLINE_NS = 1_000_000_000
DEFAULT_PREVIEW_STALL_THRESHOLD_NS = 1_000_000_000
DEFAULT_CAPTURE_STALL_THRESHOLD_NS = 2_000_000_000

APPLICATION_EFFECTS = frozenset({
    "confirmed",
    "partial",
    "unverifiable",
    "suspected_noop",
    "refused",
    "pending",
    "unassessed",
})

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_COORDINATE = 1.0e7

GeometryMode = Literal["new_segment", "end_take"]


class StageTransitionError(ValueError):
    """Raised when a recorder lifecycle transition is invalid or lacks owning-component evidence."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class RecorderStage(StrEnum):
    """Six distinct, component-evidenced live recorder lifecycle stages."""

    REQUESTED = "requested"
    CAPTURING = "capturing"
    FIRST_USABLE_FRAME = "first_usable_frame"
    ENCODING = "encoding"
    FINALIZED = "finalized"
    FAILED = "failed"


class SourceComponent(StrEnum):
    """Owning components permitted to emit typed recorder stage evidence."""

    CONTROLLER = "controller"
    CAPTURE_SESSION = "capture_session"
    FRAME_DECODER = "frame_decoder"
    ENCODER = "encoder"
    FINALIZER = "finalizer"
    MEDIA_VERIFIER = "media_verifier"


STAGE_OWNING_COMPONENTS: dict[RecorderStage, frozenset[str]] = {
    RecorderStage.REQUESTED: frozenset({SourceComponent.CONTROLLER}),
    RecorderStage.CAPTURING: frozenset({SourceComponent.CAPTURE_SESSION}),
    RecorderStage.FIRST_USABLE_FRAME: frozenset({SourceComponent.FRAME_DECODER}),
    RecorderStage.ENCODING: frozenset({SourceComponent.ENCODER}),
    RecorderStage.FINALIZED: frozenset({SourceComponent.FINALIZER}),
    RecorderStage.FAILED: frozenset({
        SourceComponent.CONTROLLER,
        SourceComponent.CAPTURE_SESSION,
        SourceComponent.FRAME_DECODER,
        SourceComponent.ENCODER,
        SourceComponent.FINALIZER,
        SourceComponent.MEDIA_VERIFIER,
    }),
}


class CaptureHealth(StrEnum):
    """Independent capture health classification from observed timestamps and counters."""

    WORKING_CAPTURE = "working_capture"
    FROZEN_PREVIEW = "frozen_preview"
    MISSING_KEYFRAME = "missing_keyframe"
    DROPPED_COMPLETION = "dropped_completion"
    FINALIZED_UNUSABLE = "finalized_unusable"
    CAPTURE_STALLED = "capture_stalled"
    EVIDENCE_INCOMPLETE = "evidence_incomplete"
    NOT_READY = "not_ready"
    CAPTURE_FAILED = "capture_failed"


# ---------------------------------------------------------------- validation helpers


def _is_strict_int(value: Any) -> bool:
    return type(value) is int


def _is_finite_number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _require_nonempty_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _require_nonneg_int(value: Any, name: str) -> int:
    if not _is_strict_int(value) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _require_pos_int(value: Any, name: str) -> int:
    if not _is_strict_int(value) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _validate_rect(rect: Any, name: str) -> tuple[float, float, float, float]:
    if not isinstance(rect, (tuple, list)) or len(rect) != 4:
        raise ValueError(f"{name} must be a 4-tuple (x, y, width, height)")
    if not all(_is_finite_number(v) and abs(v) <= _MAX_COORDINATE for v in rect):
        raise ValueError(f"{name} coordinates must be finite numbers within bounds")
    if rect[2] <= 0 or rect[3] <= 0:
        raise ValueError(f"{name} width and height must be positive")
    return (float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3]))


# ---------------------------------------------------------------- geometry & segments


@dataclass(frozen=True)
class CaptureGeometry:
    """Display and capture geometry bound to a specific ``display_generation``."""

    window_bounds: tuple[float, float, float, float]
    display_id: int
    backing_scale: float
    content_bounds: tuple[float, float, float, float] | None = None
    capture_crop: tuple[float, float, float, float] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "window_bounds", _validate_rect(self.window_bounds, "window_bounds"))
        if not _is_strict_int(self.display_id):
            raise ValueError("display_id must be an integer")
        if not _is_finite_number(self.backing_scale) or self.backing_scale <= 0:
            raise ValueError("backing_scale must be a finite positive number")
        object.__setattr__(self, "backing_scale", float(self.backing_scale))
        if self.content_bounds is not None:
            object.__setattr__(
                self,
                "content_bounds",
                _validate_rect(self.content_bounds, "content_bounds"),
            )
        if self.capture_crop is not None:
            object.__setattr__(
                self,
                "capture_crop",
                _validate_rect(self.capture_crop, "capture_crop"),
            )


@dataclass(frozen=True)
class GeometryInvalidation:
    """Record emitted immediately when a geometry/display generation change invalidates proposals."""

    capture_id: str
    previous_generation: int
    new_generation: int
    previous_geometry: CaptureGeometry | None
    new_geometry: CaptureGeometry
    mode: GeometryMode
    segment_id: int
    timestamp_ns: int


@dataclass(frozen=True)
class SegmentRecord:
    """Immutable record of a retired recorder segment."""

    segment_id: int
    capture_id: str
    display_generation: int
    geometry: CaptureGeometry | None
    stage: RecorderStage
    failure_code: str | None
    usable_frames: int
    frames_submitted: int
    keyframes_confirmed: int
    completions_received: int
    started_ns: int | None
    ended_ns: int
    end_reason: str


# ---------------------------------------------------------------- stage evidence & events


@dataclass(frozen=True)
class RequestedEvidence:
    """Typed evidence that a capture request was issued by the controller."""

    requested: bool = True
    window_id: int | None = None
    geometry: CaptureGeometry | None = None


@dataclass(frozen=True)
class CapturingEvidence:
    """Typed evidence from the capture session that active capture has started."""

    capture_started: bool
    stream_id: str = "stream-0"
    window_id: int | None = None


@dataclass(frozen=True)
class FirstUsableFrameEvidence:
    """Typed evidence from the frame decoder that the first usable frame was produced."""

    frame_index: int
    usable: bool
    width: int
    height: int
    pts_ns: int
    display_host_ns: int | None = None


@dataclass(frozen=True)
class EncodingEvidence:
    """Typed evidence from the encoder reporting cumulative frame submission and completion counts."""

    frames_submitted: int
    keyframes_confirmed: int
    completions_received: int
    last_submit_ns: int | None = None
    last_completion_ns: int | None = None
    encoder_closed: bool = False


@dataclass(frozen=True)
class FinalizedEvidence:
    """Typed finalization receipt from the finalizer describing the media on disk."""

    usable_frames: int
    finalized_bytes: int
    stop_reason: str = "requested"
    finalize_error: str | None = None
    media_readable: bool = True
    media_path: str | None = None
    media_sha256: str | None = None


@dataclass(frozen=True)
class FailedEvidence:
    """Typed failure evidence emitted when a recorder component fails."""

    failure_code: str
    reason: str = ""
    recoverable: bool = False


StageEvidence = (
    RequestedEvidence
    | CapturingEvidence
    | FirstUsableFrameEvidence
    | EncodingEvidence
    | FinalizedEvidence
    | FailedEvidence
)


@dataclass(frozen=True)
class RecorderEvent:
    """Component-tagged lifecycle event bound to ``(capture_id, display_generation)``."""

    capture_id: str
    display_generation: int
    timestamp_ns: int
    source_component: str
    stage: RecorderStage
    evidence: StageEvidence | None = None

    def __post_init__(self) -> None:
        _require_nonempty_str(self.capture_id, "capture_id")
        _require_nonneg_int(self.display_generation, "display_generation")
        _require_nonneg_int(self.timestamp_ns, "timestamp_ns")
        if not isinstance(self.source_component, str):
            raise TypeError("source_component must be a string")
        if not isinstance(self.stage, RecorderStage):
            raise TypeError("stage must be a RecorderStage")


@dataclass(frozen=True)
class ObserveResult:
    """Outcome of submitting a ``RecorderEvent`` to ``RecorderObserver.observe``."""

    accepted: bool
    stage: RecorderStage
    discarded_stale: bool = False
    reason: str | None = None
    failure_code: str | None = None
    evidence_overflow: EvidenceOverflow | None = None


# ---------------------------------------------------------------- dual-queue isolation


@dataclass(frozen=True)
class PreviewFrame:
    """Metadata reference for one preview frame; coalesced freely under consumer pressure."""

    capture_id: str
    display_generation: int
    frame_index: int
    pts_ns: int
    enqueued_ns: int
    width: int = 0
    height: int = 0
    payload_ref: str | None = None

    def __post_init__(self) -> None:
        _require_nonempty_str(self.capture_id, "capture_id")
        _require_nonneg_int(self.display_generation, "display_generation")
        _require_nonneg_int(self.frame_index, "frame_index")
        _require_nonneg_int(self.pts_ns, "pts_ns")
        _require_nonneg_int(self.enqueued_ns, "enqueued_ns")
        _require_nonneg_int(self.width, "width")
        _require_nonneg_int(self.height, "height")


@dataclass(frozen=True)
class PreviewQueueStats:
    """Point-in-time counters and timestamps for ``PreviewQueue``."""

    capacity: int
    pending: int
    enqueued_count: int
    coalesced_count: int
    consumed_count: int
    segment_enqueued_count: int
    segment_coalesced_count: int
    segment_consumed_count: int
    first_preview_enqueued_ns: int | None
    last_enqueued_ns: int | None
    last_consumed_ns: int | None
    first_unconsumed_enqueued_ns: int | None
    last_consumed_frame_index: int | None


class PreviewQueue:
    """Bounded coalescing queue for optional preview frames.

    Under burst load or a stalled preview consumer, ``put`` evicts the oldest pending frame
    and replaces it with the newest one in O(1) time. It never blocks capture callbacks,
    required evidence, or stop latches.
    """

    def __init__(self, capacity: int = 1) -> None:
        self._capacity = _require_pos_int(capacity, "capacity")
        self._lock = threading.Lock()
        self._buf: deque[PreviewFrame] = deque()
        self._min_generation = 0
        self._enqueued_count = 0
        self._coalesced_count = 0
        self._consumed_count = 0
        self._segment_enqueued_count = 0
        self._segment_coalesced_count = 0
        self._segment_consumed_count = 0
        self._first_preview_enqueued_ns: int | None = None
        self._last_enqueued_ns: int | None = None
        self._last_consumed_ns: int | None = None
        self._first_unconsumed_enqueued_ns: int | None = None
        self._last_consumed_frame_index: int | None = None

    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def coalesced_count(self) -> int:
        with self._lock:
            return self._coalesced_count

    @property
    def enqueued_count(self) -> int:
        with self._lock:
            return self._enqueued_count

    @property
    def consumed_count(self) -> int:
        with self._lock:
            return self._consumed_count

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._buf)

    def __len__(self) -> int:
        return self.pending_count

    def put_if_current(self, frame: PreviewFrame) -> tuple[bool, bool]:
        """Enqueue ``frame`` only if its generation has not been retired.

        Returns ``(accepted, coalesced)``. Retired frames (``display_generation < min_generation``)
        are rejected atomically under the queue lock without mutating queue state.
        """
        if not isinstance(frame, PreviewFrame):
            raise TypeError("frame must be a PreviewFrame")
        with self._lock:
            if frame.display_generation < self._min_generation:
                return False, False
            coalesced = False
            if len(self._buf) >= self._capacity:
                self._buf.popleft()
                self._coalesced_count += 1
                self._segment_coalesced_count += 1
                coalesced = True
            self._buf.append(frame)
            self._enqueued_count += 1
            self._segment_enqueued_count += 1
            if self._first_preview_enqueued_ns is None:
                self._first_preview_enqueued_ns = frame.enqueued_ns
            self._last_enqueued_ns = frame.enqueued_ns
            if self._first_unconsumed_enqueued_ns is None:
                self._first_unconsumed_enqueued_ns = frame.enqueued_ns
            return True, coalesced

    def put(self, frame: PreviewFrame) -> bool:
        """Enqueue a preview frame without blocking, coalescing the oldest pending frame if full.

        Frames from retired generations are dropped without modifying the queue.
        Returns ``True`` when an obsolete pending frame was coalesced/replaced, ``False`` otherwise.
        """
        _, coalesced = self.put_if_current(frame)
        return coalesced

    def get_nowait(self, *, consumed_ns: int | None = None) -> PreviewFrame | None:
        """Pop the oldest buffered preview frame without blocking, or return ``None`` if empty."""
        if consumed_ns is not None:
            _require_nonneg_int(consumed_ns, "consumed_ns")
        with self._lock:
            if not self._buf:
                return None
            frame = self._buf.popleft()
            ts = consumed_ns if consumed_ns is not None else uptime_raw_ns()
            self._consumed_count += 1
            self._segment_consumed_count += 1
            self._last_consumed_ns = ts
            self._last_consumed_frame_index = frame.frame_index
            self._first_unconsumed_enqueued_ns = self._buf[0].enqueued_ns if self._buf else None
            return frame

    def retire_generation(self, min_generation: int) -> int:
        """Evict buffered frames from retired generations and reset segment preview tracking."""
        _require_nonneg_int(min_generation, "min_generation")
        with self._lock:
            self._min_generation = max(self._min_generation, min_generation)
            kept = deque(f for f in self._buf if f.display_generation >= self._min_generation)
            evicted = len(self._buf) - len(kept)
            self._buf = kept
            self._segment_enqueued_count = len(kept)
            self._segment_coalesced_count = 0
            self._segment_consumed_count = 0
            self._first_preview_enqueued_ns = kept[0].enqueued_ns if kept else None
            self._last_enqueued_ns = kept[-1].enqueued_ns if kept else None
            self._last_consumed_ns = None
            self._first_unconsumed_enqueued_ns = kept[0].enqueued_ns if kept else None
            return evicted

    def peek_latest(self) -> PreviewFrame | None:
        """Inspect the newest buffered preview frame without consuming it."""
        with self._lock:
            return self._buf[-1] if self._buf else None

    def stats(self) -> PreviewQueueStats:
        with self._lock:
            return PreviewQueueStats(
                capacity=self._capacity,
                pending=len(self._buf),
                enqueued_count=self._enqueued_count,
                coalesced_count=self._coalesced_count,
                consumed_count=self._consumed_count,
                segment_enqueued_count=self._segment_enqueued_count,
                segment_coalesced_count=self._segment_coalesced_count,
                segment_consumed_count=self._segment_consumed_count,
                first_preview_enqueued_ns=self._first_preview_enqueued_ns,
                last_enqueued_ns=self._last_enqueued_ns,
                last_consumed_ns=self._last_consumed_ns,
                first_unconsumed_enqueued_ns=self._first_unconsumed_enqueued_ns,
                last_consumed_frame_index=self._last_consumed_frame_index,
            )


@dataclass(frozen=True)
class EvidenceRecord:
    """One required take-evidence item bound to ``(capture_id, display_generation)``."""

    capture_id: str
    display_generation: int
    timestamp_ns: int
    kind: str
    payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_nonempty_str(self.capture_id, "capture_id")
        _require_nonneg_int(self.display_generation, "display_generation")
        _require_nonneg_int(self.timestamp_ns, "timestamp_ns")
        _require_nonempty_str(self.kind, "kind")
        if not isinstance(self.payload, dict):
            raise TypeError("payload must be a dict")
        object.__setattr__(self, "payload", dict(self.payload))


@dataclass(frozen=True)
class EvidenceOverflow:
    """Typed record emitted whenever required evidence cannot fit in ``RequiredEvidenceQueue``."""

    capture_id: str
    display_generation: int
    timestamp_ns: int
    overflow_sequence: int
    queue_capacity: int
    pending_count: int
    rejected_kind: str
    reason: str = "required_evidence_queue_overflow"


class RequiredEvidenceQueue:
    """Bounded queue for required take evidence that never silently drops.

    When full, ``put`` never blocks and never silently discards: it immediately latches
    ``evidence_incomplete = True``, increments ``overflow_count``, records and returns a typed
    ``EvidenceOverflow``, and invokes an optional overflow callback. Draining the queue later
    never clears ``evidence_incomplete``.
    """

    def __init__(
        self,
        capacity: int,
        *,
        on_overflow: Callable[[EvidenceOverflow], None] | None = None,
    ) -> None:
        self._capacity = _require_pos_int(capacity, "capacity")
        self._on_overflow = on_overflow
        self._lock = threading.Lock()
        self._buf: deque[EvidenceRecord] = deque()
        self._evidence_incomplete = False
        self._overflow_count = 0
        self._overflow_records: list[EvidenceOverflow] = []
        self._enqueued_count = 0
        self._consumed_count = 0

    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def evidence_incomplete(self) -> bool:
        with self._lock:
            return self._evidence_incomplete

    @property
    def overflow_count(self) -> int:
        with self._lock:
            return self._overflow_count

    @property
    def overflow_records(self) -> tuple[EvidenceOverflow, ...]:
        with self._lock:
            return tuple(self._overflow_records)

    @property
    def enqueued_count(self) -> int:
        with self._lock:
            return self._enqueued_count

    @property
    def consumed_count(self) -> int:
        with self._lock:
            return self._consumed_count

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._buf)

    def __len__(self) -> int:
        return self.pending_count

    def put(self, record: EvidenceRecord) -> EvidenceOverflow | None:
        """Enqueue required evidence or emit ``EvidenceOverflow`` and latch ``evidence_incomplete``."""
        if not isinstance(record, EvidenceRecord):
            raise TypeError("record must be an EvidenceRecord")
        overflow: EvidenceOverflow | None = None
        with self._lock:
            if len(self._buf) < self._capacity:
                self._buf.append(record)
                self._enqueued_count += 1
                return None
            self._evidence_incomplete = True
            self._overflow_count += 1
            overflow = EvidenceOverflow(
                capture_id=record.capture_id,
                display_generation=record.display_generation,
                timestamp_ns=record.timestamp_ns,
                overflow_sequence=self._overflow_count,
                queue_capacity=self._capacity,
                pending_count=len(self._buf),
                rejected_kind=record.kind,
            )
            self._overflow_records.append(overflow)
        if self._on_overflow is not None:
            self._on_overflow(overflow)
        return overflow

    def get_nowait(self) -> EvidenceRecord | None:
        """Pop the oldest required evidence item without clearing ``evidence_incomplete``."""
        with self._lock:
            if not self._buf:
                return None
            self._consumed_count += 1
            return self._buf.popleft()

    def drain(self) -> list[EvidenceRecord]:
        """Drain all currently queued evidence records in FIFO order."""
        with self._lock:
            items = list(self._buf)
            self._buf.clear()
            self._consumed_count += len(items)
            return items


# ---------------------------------------------------------------- stop & verdict independence


@dataclass(frozen=True)
class StopSignal:
    """Result of latching a cooperative stop request."""

    latched: bool
    first_trigger: bool
    requested_ns: int
    reason: str
    request_count: int


class StopLatch:
    """Independent cooperative stop latch decoupled from preview and evidence queues."""

    def __init__(self, *, on_stop: Callable[[StopSignal], None] | None = None) -> None:
        self._lock = threading.Lock()
        self._event = threading.Event()
        self._on_stop = on_stop
        self._requested_ns: int | None = None
        self._reason: str | None = None
        self._request_count = 0

    @property
    def stopped(self) -> bool:
        return self._event.is_set()

    def is_stopped(self) -> bool:
        return self._event.is_set()

    @property
    def requested_ns(self) -> int | None:
        with self._lock:
            return self._requested_ns

    @property
    def reason(self) -> str | None:
        with self._lock:
            return self._reason

    @property
    def request_count(self) -> int:
        with self._lock:
            return self._request_count

    def request_stop(
        self,
        *,
        reason: str = "requested",
        timestamp_ns: int | None = None,
    ) -> StopSignal:
        """Latch stop immediately without waiting on any preview or evidence consumer."""
        _require_nonempty_str(reason, "reason")
        ts = uptime_raw_ns() if timestamp_ns is None else _require_nonneg_int(timestamp_ns, "timestamp_ns")
        with self._lock:
            first_trigger = not self._event.is_set()
            self._request_count += 1
            if first_trigger:
                self._requested_ns = ts
                self._reason = reason
                self._event.set()
            signal = StopSignal(
                latched=True,
                first_trigger=first_trigger,
                requested_ns=self._requested_ns if self._requested_ns is not None else ts,
                reason=self._reason if self._reason is not None else reason,
                request_count=self._request_count,
            )
        if first_trigger and self._on_stop is not None:
            self._on_stop(signal)
        return signal

    def wait(self, timeout: float | None = None) -> bool:
        return self._event.wait(timeout=timeout)


@dataclass(frozen=True)
class CombinedTakeVerdict:
    """Joint verdict keeping application settlement and recording qualification strictly separate.

    - ``application_effect`` is never erased or downgraded when recording fails or evidence is
      incomplete.
    - An unproven or failed ``application_effect`` is never upgraded or repaired by healthy video.
    """

    application_effect: str
    recording_health: CaptureHealth
    evidence_complete: bool
    recorder_stage: RecorderStage | None = None
    failure_code: str | None = None
    application_proven: bool = field(init=False)
    recording_qualified: bool = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.application_effect, str) or self.application_effect not in APPLICATION_EFFECTS:
            raise ValueError(
                f"application_effect must be one of {sorted(APPLICATION_EFFECTS)}, "
                f"got {self.application_effect!r}"
            )
        if not isinstance(self.recording_health, CaptureHealth):
            raise TypeError("recording_health must be a CaptureHealth")
        if type(self.evidence_complete) is not bool:
            raise TypeError("evidence_complete must be a bool")
        if self.recorder_stage is not None and not isinstance(self.recorder_stage, RecorderStage):
            raise TypeError("recorder_stage must be a RecorderStage or None")
        if self.failure_code is not None:
            _require_nonempty_str(self.failure_code, "failure_code")
        # Strict bidirectional independence:
        # 1. Application proof depends ONLY on application_effect.
        object.__setattr__(self, "application_proven", self.application_effect == "confirmed")
        # 2. Recording qualification depends ONLY on recording health, evidence completeness, and stage.
        stage_ok = self.recorder_stage in (None, RecorderStage.ENCODING, RecorderStage.FINALIZED)
        object.__setattr__(
            self,
            "recording_qualified",
            self.recording_health is CaptureHealth.WORKING_CAPTURE
            and self.evidence_complete
            and stage_ok,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "application_effect": self.application_effect,
            "application_proven": self.application_proven,
            "recording_health": self.recording_health.value,
            "evidence_complete": self.evidence_complete,
            "recording_qualified": self.recording_qualified,
            "recorder_stage": self.recorder_stage.value if self.recorder_stage is not None else None,
            "failure_code": self.failure_code,
        }


def combine_take_verdict(
    application_effect: str,
    recording_health: CaptureHealth,
    evidence_complete: bool,
    *,
    recorder_stage: RecorderStage | None = None,
    failure_code: str | None = None,
) -> CombinedTakeVerdict:
    """Build a ``CombinedTakeVerdict`` without conflating application and recording outcomes."""
    return CombinedTakeVerdict(
        application_effect=application_effect,
        recording_health=recording_health,
        evidence_complete=evidence_complete,
        recorder_stage=recorder_stage,
        failure_code=failure_code,
    )


# ---------------------------------------------------------------- independent health classifier


@dataclass(frozen=True)
class CaptureHealthSnapshot:
    """Observed counters and timestamps used by ``classify_capture_health``."""

    stage: RecorderStage
    first_usable_frame_seen: bool = False
    usable_frames: int = 0
    frames_submitted: int = 0
    keyframes_confirmed: int = 0
    completions_received: int = 0
    encoder_closed: bool = False
    take_ended: bool = False
    finalized_attempted: bool = False
    finalized_bytes: int = 0
    media_readable: bool = True
    finalize_error: str | None = None
    stop_reason: str | None = None
    failure_code: str | None = None
    evidence_incomplete: bool = False
    last_observed_ns: int | None = None
    last_capture_ns: int | None = None
    last_submit_ns: int | None = None
    last_completion_ns: int | None = None
    oldest_pending_submit_ns: int | None = None
    preview_pending: int = 0
    preview_enqueued_count: int = 0
    preview_consumed_count: int = 0
    preview_coalesced_count: int = 0
    first_preview_enqueued_ns: int | None = None
    last_preview_enqueued_ns: int | None = None
    last_preview_consumed_ns: int | None = None
    first_unconsumed_preview_ns: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.stage, RecorderStage):
            raise TypeError("stage must be a RecorderStage")
        for bool_name in (
            "first_usable_frame_seen",
            "encoder_closed",
            "take_ended",
            "finalized_attempted",
            "media_readable",
            "evidence_incomplete",
        ):
            if type(getattr(self, bool_name)) is not bool:
                raise ValueError(f"{bool_name} must be a bool")
        for int_name in (
            "usable_frames",
            "frames_submitted",
            "keyframes_confirmed",
            "completions_received",
            "finalized_bytes",
            "preview_pending",
            "preview_enqueued_count",
            "preview_consumed_count",
            "preview_coalesced_count",
        ):
            _require_nonneg_int(getattr(self, int_name), int_name)
        for ts_name in (
            "last_observed_ns",
            "last_capture_ns",
            "last_submit_ns",
            "last_completion_ns",
            "oldest_pending_submit_ns",
            "first_preview_enqueued_ns",
            "last_preview_enqueued_ns",
            "last_preview_consumed_ns",
            "first_unconsumed_preview_ns",
        ):
            val = getattr(self, ts_name)
            if val is not None:
                _require_nonneg_int(val, ts_name)


def _latest_timestamp(*values: int | None) -> int | None:
    present = [v for v in values if v is not None]
    return max(present) if present else None


def classify_capture_health(
    source: CaptureHealthSnapshot | RecorderObserver,
    *,
    now_ns: int | None = None,
    completion_deadline_ns: int = DEFAULT_COMPLETION_DEADLINE_NS,
    preview_stall_threshold_ns: int = DEFAULT_PREVIEW_STALL_THRESHOLD_NS,
    capture_stall_threshold_ns: int = DEFAULT_CAPTURE_STALL_THRESHOLD_NS,
) -> CaptureHealth:
    """Independently classify live or closed capture health from observed timestamps and counters.

    Distinguishes all five W5b scenarios cleanly (``WORKING_CAPTURE``, ``FROZEN_PREVIEW``,
    ``MISSING_KEYFRAME``, ``DROPPED_COMPLETION``, ``FINALIZED_UNUSABLE``) while refusing to
    misreport capture stalls, evidence overflow, pre-capture states, or generic failures as
    healthy capture or frozen preview.
    """
    snapshot = source.health_snapshot() if isinstance(source, RecorderObserver) else source
    if not isinstance(snapshot, CaptureHealthSnapshot):
        raise TypeError("source must be a CaptureHealthSnapshot or RecorderObserver")
    if now_ns is not None:
        _require_nonneg_int(now_ns, "now_ns")
    _require_nonneg_int(completion_deadline_ns, "completion_deadline_ns")
    _require_nonneg_int(preview_stall_threshold_ns, "preview_stall_threshold_ns")
    _require_nonneg_int(capture_stall_threshold_ns, "capture_stall_threshold_ns")

    # 1. Finalized unusable file on disk (0 usable frames, unreadable media, or 0 bytes).
    is_finalized_file = (
        snapshot.finalized_attempted
        or snapshot.stage is RecorderStage.FINALIZED
        or snapshot.failure_code == "finalized_unusable_frames"
    )
    if is_finalized_file and (
        snapshot.usable_frames <= 0
        or not snapshot.media_readable
        or snapshot.finalized_bytes <= 0
    ):
        return CaptureHealth.FINALIZED_UNUSABLE

    # 2. Missing keyframe: frames submitted to encoder without keyframe confirmation.
    if snapshot.frames_submitted > 0 and snapshot.keyframes_confirmed == 0:
        return CaptureHealth.MISSING_KEYFRAME

    effective_now_ns = (
        now_ns
        if now_ns is not None
        else _latest_timestamp(
            snapshot.last_observed_ns,
            snapshot.last_capture_ns,
            snapshot.last_submit_ns,
            snapshot.last_completion_ns,
            snapshot.last_preview_enqueued_ns,
            snapshot.last_preview_consumed_ns,
        )
    )

    # 3. Dropped completion: submitted frames exceed completed frames at close or past deadline.
    closed_or_terminal = (
        snapshot.encoder_closed
        or snapshot.take_ended
        or snapshot.stage in (RecorderStage.FINALIZED, RecorderStage.FAILED)
    )
    if snapshot.frames_submitted > snapshot.completions_received:
        if closed_or_terminal:
            return CaptureHealth.DROPPED_COMPLETION
        anchor_ns = (
            snapshot.oldest_pending_submit_ns
            if snapshot.oldest_pending_submit_ns is not None
            else (
                snapshot.last_submit_ns
                if snapshot.last_submit_ns is not None
                else snapshot.last_completion_ns
            )
        )
        if (
            effective_now_ns is not None
            and anchor_ns is not None
            and (effective_now_ns - anchor_ns) > completion_deadline_ns
        ):
            return CaptureHealth.DROPPED_COMPLETION

    # 4. Non-finalized-unusable failures (explicit error or unexpected stop reason).
    if (
        snapshot.stage is RecorderStage.FAILED
        or snapshot.finalize_error is not None
        or (
            snapshot.finalized_attempted
            and snapshot.stop_reason is not None
            and snapshot.stop_reason != "requested"
        )
    ):
        return CaptureHealth.CAPTURE_FAILED

    # 5. Required evidence overflow: never classify as working capture.
    if snapshot.evidence_incomplete:
        return CaptureHealth.EVIDENCE_INCOMPLETE

    # 6. Pre-encoding / pre-usable-frame stages.
    last_capture_progress_ns = _latest_timestamp(
        snapshot.last_capture_ns,
        snapshot.last_submit_ns,
        snapshot.last_completion_ns,
    )
    if snapshot.stage in (
        RecorderStage.REQUESTED,
        RecorderStage.CAPTURING,
        RecorderStage.FIRST_USABLE_FRAME,
    ):
        if (
            snapshot.stage is not RecorderStage.REQUESTED
            and effective_now_ns is not None
            and last_capture_progress_ns is not None
            and (effective_now_ns - last_capture_progress_ns) > capture_stall_threshold_ns
        ):
            return CaptureHealth.CAPTURE_STALLED
        return CaptureHealth.NOT_READY

    # 7. Live capture stall vs frozen preview (applies only while live, not after clean finalize).
    if not closed_or_terminal:
        if (
            effective_now_ns is not None
            and last_capture_progress_ns is not None
            and (effective_now_ns - last_capture_progress_ns) > capture_stall_threshold_ns
        ):
            return CaptureHealth.CAPTURE_STALLED

        # Capture/encoding is actively advancing; check if preview consumer is stalled.
        # Only treat preview as backlogged when an unconsumed frame is actually waiting;
        # a previously coalesced segment whose preview queue is now empty is not frozen.
        has_unconsumed_preview = (
            snapshot.first_unconsumed_preview_ns is not None
            or snapshot.preview_pending > 0
            or snapshot.preview_enqueued_count
            > (snapshot.preview_consumed_count + snapshot.preview_coalesced_count)
        )
        if snapshot.preview_enqueued_count > 0 and has_unconsumed_preview and effective_now_ns is not None:
            if snapshot.first_unconsumed_preview_ns is not None:
                preview_anchor_ns: int | None = snapshot.first_unconsumed_preview_ns
            elif snapshot.last_preview_consumed_ns is not None:
                preview_anchor_ns = snapshot.last_preview_consumed_ns
            elif snapshot.first_preview_enqueued_ns is not None:
                preview_anchor_ns = snapshot.first_preview_enqueued_ns
            else:
                preview_anchor_ns = snapshot.last_preview_enqueued_ns
            if (
                preview_anchor_ns is not None
                and (effective_now_ns - preview_anchor_ns) > preview_stall_threshold_ns
            ):
                return CaptureHealth.FROZEN_PREVIEW

    # 8. Working capture requires positive usable-frame, keyframe, and timely completion evidence.
    has_usable = snapshot.usable_frames > 0 or snapshot.first_usable_frame_seen
    timely_completions = snapshot.completions_received > 0 and (
        snapshot.frames_submitted == snapshot.completions_received
        or (
            effective_now_ns is not None
            and (
                snapshot.oldest_pending_submit_ns is not None
                or snapshot.last_submit_ns is not None
                or snapshot.last_completion_ns is not None
            )
        )
    )
    if (
        has_usable
        and snapshot.frames_submitted > 0
        and snapshot.keyframes_confirmed > 0
        and timely_completions
    ):
        return CaptureHealth.WORKING_CAPTURE
    return CaptureHealth.NOT_READY


# ---------------------------------------------------------------- recorder observer


class RecorderObserver:
    """Component-evidenced state machine for live recorder observation.

    Enforces strict stage transitions, ``(capture_id, display_generation)`` isolation,
    geometry-change invalidation and segmentation, dual-queue isolation between preview
    coalescing and required take evidence, and independent stop/verdict handling.
    """

    def __init__(
        self,
        capture_id: str,
        display_generation: int = 0,
        *,
        geometry: CaptureGeometry | None = None,
        clock: str = CLOCK,
        preview_capacity: int = 1,
        evidence_capacity: int = 256,
        preview_queue: PreviewQueue | None = None,
        required_evidence_queue: RequiredEvidenceQueue | None = None,
        stop_latch: StopLatch | None = None,
        on_spatial_invalidation: Callable[[GeometryInvalidation], None] | None = None,
        on_evidence_overflow: Callable[[EvidenceOverflow], None] | None = None,
    ) -> None:
        self._capture_id = _require_nonempty_str(capture_id, "capture_id")
        self._display_generation = _require_nonneg_int(display_generation, "display_generation")
        if geometry is not None and not isinstance(geometry, CaptureGeometry):
            raise TypeError("geometry must be a CaptureGeometry or None")
        self._geometry = geometry
        self._clock = _require_nonempty_str(clock, "clock")
        self._on_spatial_invalidation = on_spatial_invalidation

        self.preview_queue = (
            preview_queue if preview_queue is not None else PreviewQueue(capacity=preview_capacity)
        )
        self.required_evidence_queue = (
            required_evidence_queue
            if required_evidence_queue is not None
            else RequiredEvidenceQueue(capacity=evidence_capacity, on_overflow=on_evidence_overflow)
        )
        self.stop_latch = stop_latch if stop_latch is not None else StopLatch()

        self._lock = threading.Lock()
        self._segment_id = 1
        self._spatial_proposal_invalidated = False
        self._invalidation_count = 0
        self._invalidations: list[GeometryInvalidation] = []
        self._retired_segments: list[SegmentRecord] = []
        self._take_ended = False
        self._take_end_reason: str | None = None
        self._discarded_stale_events = 0
        self._history: list[RecorderEvent] = []

        self._reset_active_segment_state()

    def _reset_active_segment_state(self) -> None:
        self._stage = RecorderStage.REQUESTED
        self._requested_evidenced = False
        self._failure_code: str | None = None
        self._failure_reason: str | None = None
        self._segment_started_ns: int | None = None
        self._last_event_ns: int | None = None
        self._last_capture_ns: int | None = None
        self._capturing_evidence: CapturingEvidence | None = None
        self._first_usable_frame: FirstUsableFrameEvidence | None = None
        self._usable_frames = 0
        self._frames_submitted = 0
        self._keyframes_confirmed = 0
        self._completions_received = 0
        self._last_submit_ns: int | None = None
        self._last_completion_ns: int | None = None
        self._oldest_pending_submit_ns: int | None = None
        self._encoder_closed = False
        self._finalized_attempted = False
        self._finalization: FinalizedEvidence | None = None

    # ---- read-only properties

    @property
    def capture_id(self) -> str:
        return self._capture_id

    @property
    def clock(self) -> str:
        return self._clock

    @property
    def display_generation(self) -> int:
        with self._lock:
            return self._display_generation

    @property
    def segment_id(self) -> int:
        with self._lock:
            return self._segment_id

    @property
    def geometry(self) -> CaptureGeometry | None:
        with self._lock:
            return self._geometry

    @property
    def stage(self) -> RecorderStage:
        with self._lock:
            return self._stage

    @property
    def failure_code(self) -> str | None:
        with self._lock:
            return self._failure_code

    @property
    def failure_reason(self) -> str | None:
        with self._lock:
            return self._failure_reason

    @property
    def discarded_stale_events(self) -> int:
        with self._lock:
            return self._discarded_stale_events

    @property
    def spatial_proposal_invalidated(self) -> bool:
        with self._lock:
            return self._spatial_proposal_invalidated

    @property
    def invalidation_count(self) -> int:
        with self._lock:
            return self._invalidation_count

    @property
    def invalidations(self) -> tuple[GeometryInvalidation, ...]:
        with self._lock:
            return tuple(self._invalidations)

    @property
    def retired_segments(self) -> tuple[SegmentRecord, ...]:
        with self._lock:
            return tuple(self._retired_segments)

    @property
    def take_ended(self) -> bool:
        with self._lock:
            return self._take_ended

    @property
    def take_end_reason(self) -> str | None:
        with self._lock:
            return self._take_end_reason

    @property
    def evidence_incomplete(self) -> bool:
        return self.required_evidence_queue.evidence_incomplete

    @property
    def history(self) -> tuple[RecorderEvent, ...]:
        with self._lock:
            return tuple(self._history)

    # ---- stage evidence validation

    @staticmethod
    def _validate_component(event: RecorderEvent) -> None:
        allowed = STAGE_OWNING_COMPONENTS[event.stage]
        if event.source_component not in allowed:
            raise StageTransitionError(
                "wrong_source_component",
                f"stage {event.stage.value!r} requires evidence from one of "
                f"{sorted(allowed)}, got {event.source_component!r}",
            )

    @staticmethod
    def _validate_requested(evidence: Any) -> RequestedEvidence:
        if not isinstance(evidence, RequestedEvidence):
            raise StageTransitionError("missing_evidence", "REQUESTED requires RequestedEvidence")
        if evidence.requested is not True:
            raise StageTransitionError("invalid_evidence", "RequestedEvidence.requested must be True")
        if evidence.window_id is not None and (
            not _is_strict_int(evidence.window_id) or evidence.window_id <= 0
        ):
            raise StageTransitionError("invalid_evidence", "window_id must be a positive integer")
        if evidence.geometry is not None and not isinstance(evidence.geometry, CaptureGeometry):
            raise StageTransitionError("invalid_evidence", "geometry must be a CaptureGeometry")
        return evidence

    @staticmethod
    def _validate_capturing(evidence: Any) -> CapturingEvidence:
        if not isinstance(evidence, CapturingEvidence):
            raise StageTransitionError("missing_evidence", "CAPTURING requires CapturingEvidence")
        if evidence.capture_started is not True:
            raise StageTransitionError(
                "capture_not_started",
                "CAPTURING requires capture_started=True from the capture session",
            )
        if not isinstance(evidence.stream_id, str) or not evidence.stream_id.strip():
            raise StageTransitionError("invalid_evidence", "stream_id must be a non-empty string")
        if evidence.window_id is not None and (
            not _is_strict_int(evidence.window_id) or evidence.window_id <= 0
        ):
            raise StageTransitionError("invalid_evidence", "window_id must be a positive integer")
        return evidence

    @staticmethod
    def _validate_first_usable_frame(evidence: Any) -> FirstUsableFrameEvidence:
        if not isinstance(evidence, FirstUsableFrameEvidence):
            raise StageTransitionError(
                "missing_evidence",
                "FIRST_USABLE_FRAME requires FirstUsableFrameEvidence",
            )
        if evidence.usable is not True:
            raise StageTransitionError(
                "unusable_frame",
                "FIRST_USABLE_FRAME requires usable=True",
            )
        if not _is_strict_int(evidence.frame_index) or evidence.frame_index < 0:
            raise StageTransitionError("invalid_evidence", "frame_index must be an integer >= 0")
        if not _is_strict_int(evidence.width) or evidence.width <= 0:
            raise StageTransitionError("invalid_evidence", "frame width must be an integer > 0")
        if not _is_strict_int(evidence.height) or evidence.height <= 0:
            raise StageTransitionError("invalid_evidence", "frame height must be an integer > 0")
        if not _is_strict_int(evidence.pts_ns) or evidence.pts_ns < 0:
            raise StageTransitionError("invalid_evidence", "pts_ns must be an integer >= 0")
        if evidence.display_host_ns is not None and (
            not _is_strict_int(evidence.display_host_ns) or evidence.display_host_ns < 0
        ):
            raise StageTransitionError("invalid_evidence", "display_host_ns must be an integer >= 0")
        return evidence

    @staticmethod
    def _validate_encoding(
        evidence: Any,
        *,
        prev_submitted: int,
        prev_keyframes: int,
        prev_completions: int,
    ) -> EncodingEvidence:
        if not isinstance(evidence, EncodingEvidence):
            raise StageTransitionError("missing_evidence", "ENCODING requires EncodingEvidence")
        if not _is_strict_int(evidence.frames_submitted) or evidence.frames_submitted <= 0:
            raise StageTransitionError(
                "invalid_evidence",
                "ENCODING requires frames_submitted > 0",
            )
        if not _is_strict_int(evidence.keyframes_confirmed) or evidence.keyframes_confirmed < 0:
            raise StageTransitionError(
                "invalid_evidence",
                "keyframes_confirmed must be an integer >= 0",
            )
        if not _is_strict_int(evidence.completions_received) or evidence.completions_received < 0:
            raise StageTransitionError(
                "invalid_evidence",
                "completions_received must be an integer >= 0",
            )
        if evidence.keyframes_confirmed > evidence.frames_submitted:
            raise StageTransitionError(
                "invalid_evidence",
                "keyframes_confirmed cannot exceed frames_submitted",
            )
        if evidence.completions_received > evidence.frames_submitted:
            raise StageTransitionError(
                "invalid_evidence",
                "completions_received cannot exceed frames_submitted",
            )
        if (
            evidence.frames_submitted < prev_submitted
            or evidence.keyframes_confirmed < prev_keyframes
            or evidence.completions_received < prev_completions
        ):
            raise StageTransitionError(
                "non_monotonic_counters",
                "encoder counters cannot decrease within a segment",
            )
        if evidence.last_submit_ns is not None and (
            not _is_strict_int(evidence.last_submit_ns) or evidence.last_submit_ns < 0
        ):
            raise StageTransitionError("invalid_evidence", "last_submit_ns must be an integer >= 0")
        if evidence.last_completion_ns is not None and (
            not _is_strict_int(evidence.last_completion_ns) or evidence.last_completion_ns < 0
        ):
            raise StageTransitionError("invalid_evidence", "last_completion_ns must be an integer >= 0")
        if type(evidence.encoder_closed) is not bool:
            raise StageTransitionError("invalid_evidence", "encoder_closed must be a bool")
        return evidence

    @staticmethod
    def _validate_finalized(evidence: Any) -> FinalizedEvidence:
        if not isinstance(evidence, FinalizedEvidence):
            raise StageTransitionError("missing_evidence", "FINALIZED requires FinalizedEvidence")
        if not _is_strict_int(evidence.usable_frames) or evidence.usable_frames < 0:
            raise StageTransitionError("invalid_evidence", "usable_frames must be an integer >= 0")
        if not _is_strict_int(evidence.finalized_bytes) or evidence.finalized_bytes < 0:
            raise StageTransitionError("invalid_evidence", "finalized_bytes must be an integer >= 0")
        if type(evidence.media_readable) is not bool:
            raise StageTransitionError("invalid_evidence", "media_readable must be a bool")
        if not isinstance(evidence.stop_reason, str) or not evidence.stop_reason.strip():
            raise StageTransitionError("invalid_evidence", "stop_reason must be a non-empty string")
        if evidence.finalize_error is not None and (
            not isinstance(evidence.finalize_error, str) or not evidence.finalize_error.strip()
        ):
            raise StageTransitionError("invalid_evidence", "finalize_error must be None or non-empty str")
        if evidence.media_path is not None and (
            not isinstance(evidence.media_path, str) or not evidence.media_path.strip()
        ):
            raise StageTransitionError("invalid_evidence", "media_path must be None or non-empty str")
        if evidence.media_sha256 is not None and (
            not isinstance(evidence.media_sha256, str)
            or _SHA256_RE.fullmatch(evidence.media_sha256) is None
        ):
            raise StageTransitionError("invalid_evidence", "media_sha256 must be 64 lowercase hex chars")
        return evidence

    @staticmethod
    def _validate_failed(evidence: Any) -> FailedEvidence:
        if not isinstance(evidence, FailedEvidence):
            raise StageTransitionError("missing_evidence", "FAILED requires FailedEvidence")
        if not isinstance(evidence.failure_code, str) or not evidence.failure_code.strip():
            raise StageTransitionError("invalid_evidence", "failure_code must be a non-empty string")
        if not isinstance(evidence.reason, str):
            raise StageTransitionError("invalid_evidence", "reason must be a string")
        if type(evidence.recoverable) is not bool:
            raise StageTransitionError("invalid_evidence", "recoverable must be a bool")
        return evidence

    # ---- core observation entrypoints

    def observe(self, event: RecorderEvent) -> ObserveResult:
        """Process one component-evidenced ``RecorderEvent``.

        - Late callbacks from retired generations or mismatched ``capture_id`` are discarded
          strictly without mutating active state.
        - Invalid stage transitions, wrong owning components, or missing/invalid evidence raise
          ``StageTransitionError`` atomically without mutating state.
        - A finalized file with ``usable_frames == 0``, unreadable media, or 0 bytes transitions
          to ``FAILED`` (``failure_code="finalized_unusable_frames"``), never healthy ``FINALIZED``.
        """
        if not isinstance(event, RecorderEvent):
            raise TypeError("event must be a RecorderEvent")

        evidence_record: EvidenceRecord | None = None
        result: ObserveResult

        with self._lock:
            # 1. Capture identity & retired generation isolation (runs first!).
            if event.capture_id != self._capture_id:
                self._discarded_stale_events += 1
                return ObserveResult(
                    accepted=False,
                    stage=self._stage,
                    discarded_stale=True,
                    reason="mismatched_capture_id",
                )
            if event.display_generation < self._display_generation:
                self._discarded_stale_events += 1
                return ObserveResult(
                    accepted=False,
                    stage=self._stage,
                    discarded_stale=True,
                    reason="stale_display_generation",
                )
            if event.display_generation > self._display_generation:
                raise StageTransitionError(
                    "unexpected_future_generation",
                    f"event generation {event.display_generation} exceeds active generation "
                    f"{self._display_generation}; call on_geometry_change first",
                )

            if self._take_ended:
                raise StageTransitionError(
                    "take_ended",
                    "cannot accept recorder stage transitions after take ended on geometry change",
                )

            # 2. Enforce monotonic timestamps within the active segment.
            if self._last_event_ns is not None and event.timestamp_ns < self._last_event_ns:
                raise StageTransitionError(
                    "non_monotonic_timestamp",
                    f"event timestamp {event.timestamp_ns} precedes previous {self._last_event_ns}",
                )

            # 3. Validate owning component and terminal guards.
            self._validate_component(event)

            current = self._stage
            target = event.stage

            if current in (RecorderStage.FINALIZED, RecorderStage.FAILED):
                raise StageTransitionError(
                    "terminal_stage",
                    f"cannot transition from terminal stage {current.value!r} to {target.value!r}",
                )

            # 4. Validate stage transition and typed evidence atomically before mutating state.
            if target is RecorderStage.REQUESTED:
                if current is not RecorderStage.REQUESTED or self._requested_evidenced:
                    raise StageTransitionError(
                        "invalid_transition",
                        f"cannot transition from {current.value!r} to 'requested'",
                    )
                ev = self._validate_requested(event.evidence)
                self._requested_evidenced = True
                if ev.geometry is not None and self._geometry is None:
                    self._geometry = ev.geometry
                if self._segment_started_ns is None:
                    self._segment_started_ns = event.timestamp_ns
                self._last_event_ns = event.timestamp_ns
                self._history.append(event)
                evidence_record = EvidenceRecord(
                    capture_id=self._capture_id,
                    display_generation=self._display_generation,
                    timestamp_ns=event.timestamp_ns,
                    kind="stage_requested",
                    payload={"segment_id": self._segment_id, "component": event.source_component},
                )
                result = ObserveResult(accepted=True, stage=self._stage)

            elif target is RecorderStage.CAPTURING:
                if current is not RecorderStage.REQUESTED:
                    raise StageTransitionError(
                        "invalid_transition",
                        f"CAPTURING requires current stage 'requested', got {current.value!r}",
                    )
                ev_cap = self._validate_capturing(event.evidence)
                self._stage = RecorderStage.CAPTURING
                self._capturing_evidence = ev_cap
                if self._segment_started_ns is None:
                    self._segment_started_ns = event.timestamp_ns
                self._last_event_ns = event.timestamp_ns
                self._last_capture_ns = event.timestamp_ns
                self._history.append(event)
                evidence_record = EvidenceRecord(
                    capture_id=self._capture_id,
                    display_generation=self._display_generation,
                    timestamp_ns=event.timestamp_ns,
                    kind="stage_capturing",
                    payload={
                        "segment_id": self._segment_id,
                        "stream_id": ev_cap.stream_id,
                        "capture_started": True,
                    },
                )
                result = ObserveResult(accepted=True, stage=self._stage)

            elif target is RecorderStage.FIRST_USABLE_FRAME:
                if current is not RecorderStage.CAPTURING:
                    raise StageTransitionError(
                        "invalid_transition",
                        f"FIRST_USABLE_FRAME requires current stage 'capturing', got {current.value!r}",
                    )
                ev_frame = self._validate_first_usable_frame(event.evidence)
                self._stage = RecorderStage.FIRST_USABLE_FRAME
                self._first_usable_frame = ev_frame
                self._usable_frames = max(self._usable_frames, 1)
                self._last_event_ns = event.timestamp_ns
                self._last_capture_ns = event.timestamp_ns
                self._history.append(event)
                evidence_record = EvidenceRecord(
                    capture_id=self._capture_id,
                    display_generation=self._display_generation,
                    timestamp_ns=event.timestamp_ns,
                    kind="stage_first_usable_frame",
                    payload={
                        "segment_id": self._segment_id,
                        "frame_index": ev_frame.frame_index,
                        "width": ev_frame.width,
                        "height": ev_frame.height,
                        "pts_ns": ev_frame.pts_ns,
                    },
                )
                result = ObserveResult(accepted=True, stage=self._stage)

            elif target is RecorderStage.ENCODING:
                if current not in (RecorderStage.FIRST_USABLE_FRAME, RecorderStage.ENCODING):
                    raise StageTransitionError(
                        "invalid_transition",
                        "ENCODING requires current stage 'first_usable_frame' or 'encoding', "
                        f"got {current.value!r}",
                    )
                if self._encoder_closed:
                    raise StageTransitionError(
                        "encoder_closed",
                        "cannot accept ENCODING updates or reopen encoder after encoder_closed=True",
                    )
                ev_enc = self._validate_encoding(
                    event.evidence,
                    prev_submitted=self._frames_submitted,
                    prev_keyframes=self._keyframes_confirmed,
                    prev_completions=self._completions_received,
                )
                entering_encoding = current is RecorderStage.FIRST_USABLE_FRAME
                prev_submitted = self._frames_submitted
                prev_keyframes = self._keyframes_confirmed
                prev_completions = self._completions_received
                counters_advanced = (
                    ev_enc.frames_submitted > prev_submitted
                    or ev_enc.keyframes_confirmed > prev_keyframes
                    or ev_enc.completions_received > prev_completions
                )
                self._stage = RecorderStage.ENCODING
                self._frames_submitted = ev_enc.frames_submitted
                self._keyframes_confirmed = ev_enc.keyframes_confirmed
                self._completions_received = ev_enc.completions_received
                self._encoder_closed = ev_enc.encoder_closed
                submit_ts = ev_enc.last_submit_ns if ev_enc.last_submit_ns is not None else event.timestamp_ns
                if entering_encoding or ev_enc.frames_submitted > prev_submitted:
                    self._last_submit_ns = submit_ts
                if ev_enc.completions_received > prev_completions or (
                    entering_encoding and ev_enc.completions_received > 0
                ):
                    self._last_completion_ns = (
                        ev_enc.last_completion_ns
                        if ev_enc.last_completion_ns is not None
                        else event.timestamp_ns
                    )
                # Track oldest uncompleted submission timestamp without letting new submissions
                # mask a stuck completion pipeline.
                if self._frames_submitted == self._completions_received:
                    self._oldest_pending_submit_ns = None
                elif self._oldest_pending_submit_ns is None:
                    self._oldest_pending_submit_ns = submit_ts
                elif ev_enc.completions_received > prev_completions:
                    comp_ts = (
                        self._last_completion_ns
                        if self._last_completion_ns is not None
                        else event.timestamp_ns
                    )
                    self._oldest_pending_submit_ns = max(self._oldest_pending_submit_ns, comp_ts)
                self._last_event_ns = event.timestamp_ns
                if entering_encoding or counters_advanced:
                    self._last_capture_ns = event.timestamp_ns
                self._history.append(event)
                evidence_record = EvidenceRecord(
                    capture_id=self._capture_id,
                    display_generation=self._display_generation,
                    timestamp_ns=event.timestamp_ns,
                    kind="stage_encoding",
                    payload={
                        "segment_id": self._segment_id,
                        "frames_submitted": ev_enc.frames_submitted,
                        "keyframes_confirmed": ev_enc.keyframes_confirmed,
                        "completions_received": ev_enc.completions_received,
                        "encoder_closed": ev_enc.encoder_closed,
                    },
                )
                result = ObserveResult(accepted=True, stage=self._stage)

            elif target is RecorderStage.FINALIZED:
                if current is RecorderStage.REQUESTED:
                    raise StageTransitionError(
                        "invalid_transition",
                        "cannot finalize directly from 'requested' without starting capture",
                    )
                ev_fin = self._validate_finalized(event.evidence)
                unusable_file = (
                    ev_fin.usable_frames == 0
                    or not ev_fin.media_readable
                    or ev_fin.finalized_bytes == 0
                )
                if unusable_file:
                    failure_code = "finalized_unusable_frames"
                    failure_reason = (
                        "finalized media has zero usable frames, zero bytes, or is unreadable"
                    )
                elif ev_fin.finalize_error is not None:
                    failure_code = "finalize_error"
                    failure_reason = ev_fin.finalize_error
                elif ev_fin.stop_reason != "requested":
                    failure_code = "unexpected_stop_reason"
                    failure_reason = f"stop_reason={ev_fin.stop_reason}"
                else:
                    failure_code = None
                    failure_reason = None

                # Healthy FINALIZED may ONLY follow ENCODING (never skipping earlier stages).
                if failure_code is None and current is not RecorderStage.ENCODING:
                    raise StageTransitionError(
                        "invalid_transition",
                        f"healthy FINALIZED requires current stage 'encoding', got {current.value!r}",
                    )

                self._finalized_attempted = True
                self._finalization = ev_fin
                self._usable_frames = ev_fin.usable_frames
                self._last_event_ns = event.timestamp_ns
                self._history.append(event)

                if failure_code is not None:
                    self._stage = RecorderStage.FAILED
                    self._failure_code = failure_code
                    self._failure_reason = failure_reason
                    evidence_record = EvidenceRecord(
                        capture_id=self._capture_id,
                        display_generation=self._display_generation,
                        timestamp_ns=event.timestamp_ns,
                        kind="stage_failed",
                        payload={
                            "segment_id": self._segment_id,
                            "failure_code": failure_code,
                            "usable_frames": ev_fin.usable_frames,
                            "finalized_bytes": ev_fin.finalized_bytes,
                            "media_readable": ev_fin.media_readable,
                            "stop_reason": ev_fin.stop_reason,
                        },
                    )
                    result = ObserveResult(
                        accepted=True,
                        stage=self._stage,
                        reason=failure_code,
                        failure_code=failure_code,
                    )
                else:
                    self._stage = RecorderStage.FINALIZED
                    evidence_record = EvidenceRecord(
                        capture_id=self._capture_id,
                        display_generation=self._display_generation,
                        timestamp_ns=event.timestamp_ns,
                        kind="stage_finalized",
                        payload={
                            "segment_id": self._segment_id,
                            "usable_frames": ev_fin.usable_frames,
                            "finalized_bytes": ev_fin.finalized_bytes,
                            "stop_reason": ev_fin.stop_reason,
                        },
                    )
                    result = ObserveResult(accepted=True, stage=self._stage)

            elif target is RecorderStage.FAILED:
                ev_fail = self._validate_failed(event.evidence)
                self._stage = RecorderStage.FAILED
                self._failure_code = ev_fail.failure_code
                self._failure_reason = ev_fail.reason
                self._last_event_ns = event.timestamp_ns
                self._history.append(event)
                evidence_record = EvidenceRecord(
                    capture_id=self._capture_id,
                    display_generation=self._display_generation,
                    timestamp_ns=event.timestamp_ns,
                    kind="stage_failed",
                    payload={
                        "segment_id": self._segment_id,
                        "failure_code": ev_fail.failure_code,
                        "recoverable": ev_fail.recoverable,
                    },
                )
                result = ObserveResult(
                    accepted=True,
                    stage=self._stage,
                    reason=ev_fail.failure_code,
                    failure_code=ev_fail.failure_code,
                )

            else:  # pragma: no cover - exhaustive enum match
                raise StageTransitionError("unknown_stage", f"unsupported stage {target!r}")

        overflow: EvidenceOverflow | None = None
        if evidence_record is not None:
            overflow = self.required_evidence_queue.put(evidence_record)
        if overflow is not None:
            return ObserveResult(
                accepted=result.accepted,
                stage=result.stage,
                discarded_stale=result.discarded_stale,
                reason=result.reason,
                failure_code=result.failure_code,
                evidence_overflow=overflow,
            )
        return result

    # ---- geometry change & spatial proposal invalidation

    def on_geometry_change(
        self,
        new_generation: int,
        new_geometry: CaptureGeometry,
        *,
        mode: GeometryMode = "new_segment",
        timestamp_ns: int | None = None,
    ) -> GeometryInvalidation:
        """Handle a mid-take display/window geometry change.

        Immediately invalidates any active spatial proposal, invokes the optional invalidation
        callback, advances ``display_generation``, retires the active segment, and either opens
        a new evidenced segment (``mode="new_segment"``) or ends the take cleanly
        (``mode="end_take"``).
        """
        _require_nonneg_int(new_generation, "new_generation")
        if not isinstance(new_geometry, CaptureGeometry):
            raise TypeError("new_geometry must be a CaptureGeometry")
        if mode not in ("new_segment", "end_take"):
            raise ValueError("mode must be 'new_segment' or 'end_take'")
        ts = uptime_raw_ns() if timestamp_ns is None else _require_nonneg_int(timestamp_ns, "timestamp_ns")

        with self._lock:
            if self._take_ended:
                raise StageTransitionError(
                    "take_ended",
                    "cannot apply geometry change after take has already ended",
                )
            if new_generation <= self._display_generation:
                raise StageTransitionError(
                    "non_advancing_generation",
                    f"new_generation ({new_generation}) must exceed current "
                    f"display_generation ({self._display_generation})",
                )
            previous_generation = self._display_generation
            previous_geometry = self._geometry
            retired = SegmentRecord(
                segment_id=self._segment_id,
                capture_id=self._capture_id,
                display_generation=previous_generation,
                geometry=previous_geometry,
                stage=self._stage,
                failure_code=self._failure_code,
                usable_frames=self._usable_frames,
                frames_submitted=self._frames_submitted,
                keyframes_confirmed=self._keyframes_confirmed,
                completions_received=self._completions_received,
                started_ns=self._segment_started_ns,
                ended_ns=ts,
                end_reason=f"geometry_change_{mode}",
            )
            self._retired_segments.append(retired)
            self._spatial_proposal_invalidated = True
            self._invalidation_count += 1
            self._display_generation = new_generation
            self._geometry = new_geometry

            if mode == "new_segment":
                self._segment_id += 1
                self._reset_active_segment_state()
            else:
                self._take_ended = True
                self._take_end_reason = "geometry_change"

            invalidation = GeometryInvalidation(
                capture_id=self._capture_id,
                previous_generation=previous_generation,
                new_generation=new_generation,
                previous_geometry=previous_geometry,
                new_geometry=new_geometry,
                mode=mode,
                segment_id=self._segment_id,
                timestamp_ns=ts,
            )
            self._invalidations.append(invalidation)
            callback = self._on_spatial_invalidation
            # Atomically retire stale preview frames under self._lock (strict lock order:
            # RecorderObserver._lock -> PreviewQueue._lock) so a concurrent submit_preview()
            # cannot insert a retired-generation frame after retirement completes.
            self.preview_queue.retire_generation(new_generation)

        if mode == "end_take":
            self.stop_latch.request_stop(reason="geometry_change_end_take", timestamp_ns=ts)
        if callback is not None:
            callback(invalidation)
        self.required_evidence_queue.put(
            EvidenceRecord(
                capture_id=self._capture_id,
                display_generation=new_generation,
                timestamp_ns=ts,
                kind=f"geometry_change_{mode}",
                payload={
                    "previous_generation": previous_generation,
                    "new_generation": new_generation,
                    "segment_id": invalidation.segment_id,
                    "display_id": new_geometry.display_id,
                    "backing_scale": new_geometry.backing_scale,
                },
            )
        )
        return invalidation

    def acknowledge_geometry(self, expected_generation: int) -> None:
        """Clear ``spatial_proposal_invalidated`` once a fresh observation matches the active generation."""
        _require_nonneg_int(expected_generation, "expected_generation")
        with self._lock:
            if self._take_ended:
                raise StageTransitionError("take_ended", "cannot acknowledge geometry on an ended take")
            if expected_generation != self._display_generation:
                raise StageTransitionError(
                    "generation_mismatch",
                    f"expected_generation {expected_generation} does not match active "
                    f"display_generation {self._display_generation}",
                )
            self._spatial_proposal_invalidated = False

    # ---- dual-queue submission & independent stop

    def submit_preview(self, frame: PreviewFrame) -> bool:
        """Submit a preview frame without blocking capture, required evidence, or stop.

        Stale-generation or mismatched-capture preview frames are discarded and counted in
        ``discarded_stale_events`` rather than entering the preview queue. Returns ``True`` if
        the frame was accepted into ``preview_queue``, ``False`` if discarded as stale.
        """
        if not isinstance(frame, PreviewFrame):
            raise TypeError("frame must be a PreviewFrame")
        with self._lock:
            if (
                frame.capture_id != self._capture_id
                or frame.display_generation < self._display_generation
            ):
                self._discarded_stale_events += 1
                return False
            if frame.display_generation > self._display_generation:
                raise StageTransitionError(
                    "unexpected_future_generation",
                    f"preview generation {frame.display_generation} exceeds active generation "
                    f"{self._display_generation}",
                )
            accepted, _ = self.preview_queue.put_if_current(frame)
            if not accepted:
                self._discarded_stale_events += 1
                return False
            return True

    def enqueue_evidence(self, record: EvidenceRecord) -> EvidenceOverflow | None:
        """Submit required take evidence to ``required_evidence_queue`` without silently dropping."""
        if not isinstance(record, EvidenceRecord):
            raise TypeError("record must be an EvidenceRecord")
        with self._lock:
            if (
                record.capture_id != self._capture_id
                or record.display_generation < self._display_generation
            ):
                self._discarded_stale_events += 1
                return None
            if record.display_generation > self._display_generation:
                raise StageTransitionError(
                    "unexpected_future_generation",
                    f"evidence generation {record.display_generation} exceeds active generation "
                    f"{self._display_generation}",
                )
        return self.required_evidence_queue.put(record)

    def request_stop(
        self,
        *,
        reason: str = "requested",
        timestamp_ns: int | None = None,
    ) -> StopSignal:
        """Latch cooperative stop independently of preview and required-evidence queues."""
        return self.stop_latch.request_stop(reason=reason, timestamp_ns=timestamp_ns)

    # ---- independent health classification & combined verdict

    def health_snapshot(self) -> CaptureHealthSnapshot:
        """Capture an immutable point-in-time snapshot of observed timestamps and counters."""
        evidence_incomplete = self.required_evidence_queue.evidence_incomplete
        with self._lock:
            preview_stats = self.preview_queue.stats()
            fin = self._finalization
            return CaptureHealthSnapshot(
                stage=self._stage,
                first_usable_frame_seen=self._first_usable_frame is not None,
                usable_frames=self._usable_frames,
                frames_submitted=self._frames_submitted,
                keyframes_confirmed=self._keyframes_confirmed,
                completions_received=self._completions_received,
                encoder_closed=self._encoder_closed,
                take_ended=self._take_ended,
                finalized_attempted=self._finalized_attempted,
                finalized_bytes=fin.finalized_bytes if fin is not None else 0,
                media_readable=fin.media_readable if fin is not None else True,
                finalize_error=fin.finalize_error if fin is not None else None,
                stop_reason=fin.stop_reason if fin is not None else None,
                failure_code=self._failure_code,
                evidence_incomplete=evidence_incomplete,
                last_observed_ns=self._last_event_ns,
                last_capture_ns=self._last_capture_ns,
                last_submit_ns=self._last_submit_ns,
                last_completion_ns=self._last_completion_ns,
                oldest_pending_submit_ns=self._oldest_pending_submit_ns,
                preview_pending=preview_stats.pending,
                preview_enqueued_count=preview_stats.segment_enqueued_count,
                preview_consumed_count=preview_stats.segment_consumed_count,
                preview_coalesced_count=preview_stats.segment_coalesced_count,
                first_preview_enqueued_ns=preview_stats.first_preview_enqueued_ns,
                last_preview_enqueued_ns=preview_stats.last_enqueued_ns,
                last_preview_consumed_ns=preview_stats.last_consumed_ns,
                first_unconsumed_preview_ns=preview_stats.first_unconsumed_enqueued_ns,
            )

    def classify_health(
        self,
        *,
        now_ns: int | None = None,
        completion_deadline_ns: int = DEFAULT_COMPLETION_DEADLINE_NS,
        preview_stall_threshold_ns: int = DEFAULT_PREVIEW_STALL_THRESHOLD_NS,
        capture_stall_threshold_ns: int = DEFAULT_CAPTURE_STALL_THRESHOLD_NS,
    ) -> CaptureHealth:
        """Classify current capture health from observed timestamps and counters."""
        return classify_capture_health(
            self.health_snapshot(),
            now_ns=now_ns,
            completion_deadline_ns=completion_deadline_ns,
            preview_stall_threshold_ns=preview_stall_threshold_ns,
            capture_stall_threshold_ns=capture_stall_threshold_ns,
        )

    def combine_verdict(
        self,
        application_effect: str,
        *,
        now_ns: int | None = None,
        completion_deadline_ns: int = DEFAULT_COMPLETION_DEADLINE_NS,
        preview_stall_threshold_ns: int = DEFAULT_PREVIEW_STALL_THRESHOLD_NS,
        capture_stall_threshold_ns: int = DEFAULT_CAPTURE_STALL_THRESHOLD_NS,
    ) -> CombinedTakeVerdict:
        """Combine an independent application effect with current recording health and evidence."""
        snapshot = self.health_snapshot()
        health = classify_capture_health(
            snapshot,
            now_ns=now_ns,
            completion_deadline_ns=completion_deadline_ns,
            preview_stall_threshold_ns=preview_stall_threshold_ns,
            capture_stall_threshold_ns=capture_stall_threshold_ns,
        )
        return CombinedTakeVerdict(
            application_effect=application_effect,
            recording_health=health,
            evidence_complete=not snapshot.evidence_incomplete,
            recorder_stage=snapshot.stage,
            failure_code=snapshot.failure_code,
        )


__all__ = [
    "APPLICATION_EFFECTS",
    "DEFAULT_CAPTURE_STALL_THRESHOLD_NS",
    "DEFAULT_COMPLETION_DEADLINE_NS",
    "DEFAULT_PREVIEW_STALL_THRESHOLD_NS",
    "SCHEMA",
    "STAGE_OWNING_COMPONENTS",
    "CaptureGeometry",
    "CaptureHealth",
    "CaptureHealthSnapshot",
    "CapturingEvidence",
    "CombinedTakeVerdict",
    "EncodingEvidence",
    "EvidenceOverflow",
    "EvidenceRecord",
    "FailedEvidence",
    "FinalizedEvidence",
    "FirstUsableFrameEvidence",
    "GeometryInvalidation",
    "ObserveResult",
    "PreviewFrame",
    "PreviewQueue",
    "PreviewQueueStats",
    "RecorderEvent",
    "RecorderObserver",
    "RecorderStage",
    "RequestedEvidence",
    "RequiredEvidenceQueue",
    "SegmentRecord",
    "SourceComponent",
    "StageTransitionError",
    "StopLatch",
    "StopSignal",
    "classify_capture_health",
    "combine_take_verdict",
]

"""Session-level performance profiles for filmed pointer motion.

A profile is a named, recorded set of settings for how a filmed session moves and paces itself: the
planner timing and arc fallbacks, the pause on a target before acting, typing and reading paces,
wheel-scroll pacing, whether the approach tells the planner the target's real bounds, whether the
planner's reduced-motion path is used, and whether the pointer voluntarily parks off a result after an
action. Changing a value here is a settings change (CONTRIBUTING.md), not tuning toward a result.

``legacy`` is the default and reproduces the filmed route as it was before profiles existed: the
values below are the ``Filmed`` dataclass defaults, the planner gets no target and no reduced motion,
and nothing parks on its own.

Integration API (for the session and other consumers):

- ``PROFILE_NAMES``: the accepted names, ``legacy`` first.
- ``resolve(name)``: the ``MotionProfile`` for a name (``None`` or ``""`` means ``legacy``; ``_`` and
  ``-`` are interchangeable; case is ignored). Raises ``UnknownProfile`` (a ``ValueError`` with
  ``code == "profile_unknown"``) for anything else.
- ``MotionProfile.to_record()``: a JSON-safe dict of every setting, for logs and ``--json`` output.
- ``describe()``: every profile's record, keyed by name.

``Filmed.configure_profile(name, capture_fps=...)`` can extend a moving approach's dwell for a
declared recording rate. ``Filmed.performance()`` always returns the original profile.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

DEFAULT_PROFILE = "legacy"
MIN_CAPTURE_FPS = 12
MAX_CAPTURE_FPS = 240
MINIMUM_DWELL_FRAMES = 3


class UnknownProfile(ValueError):
    """A profile name that is not one of ``PROFILE_NAMES``."""

    code = "profile_unknown"

    def __init__(self, name: object) -> None:
        super().__init__(f"profile_unknown: {name!r} is not one of {', '.join(PROFILE_NAMES)}")
        self.name = name


@dataclass(frozen=True)
class ScrollPace:
    """Relative wheel increments and minimum interval between their starts."""

    weights: tuple[int, ...]
    interval_s: float


@dataclass(frozen=True)
class TypingPace:
    """Repeating grapheme counts and minimum pauses before the next insertion."""

    sizes: tuple[int, ...]
    within_ms: int
    word_ms: int
    phrase_ms: int
    line_ms: int


@dataclass(frozen=True)
class MotionProfile:
    name: str
    #: a ``CursorMotionTiming`` member name (``drag.TIMING_CHOICES``)
    timing: str
    #: arc sizes tried in order (mirrored by ``drag.mirrored_arcs``)
    arcs: tuple[float, ...]
    #: the pause on a target after arriving, before the action
    dwell_s: float
    #: delay for a single native type_text call on routes that use it
    type_delay_ms: int
    #: a pause a reader needs after a visible result, before the next gesture; advisory for the caller
    reading_pause_s: float
    scroll: ScrollPace | None
    typing: TypingPace | None
    #: hand the planner the target's real bounds on an approach (``CursorMotionRect``)
    target_aware: bool
    #: use the planner's reduced-motion path
    reduced_motion: bool
    #: after an action, move off its result to a rest candidate when that is safe
    voluntary_park: bool

    def to_record(self) -> dict[str, object]:
        out = asdict(self)
        out["arcs"] = list(self.arcs)
        if self.scroll is not None:
            out["scroll"]["weights"] = list(self.scroll.weights)
        if self.typing is not None:
            out["typing"]["sizes"] = list(self.typing.sizes)
        return out


_LEGACY_ARCS: tuple[float, ...] = (0.18, 0.1, 0.05, 0.0)

PROFILES: dict[str, MotionProfile] = {
    p.name: p
    for p in (
        MotionProfile(
            name="legacy", timing="DELIBERATE", arcs=_LEGACY_ARCS, dwell_s=0.18, type_delay_ms=65,
            reading_pause_s=0.0, scroll=None,
            typing=None,
            target_aware=False, reduced_motion=False, voluntary_park=False,
        ),
        MotionProfile(
            name="efficient", timing="FITTS", arcs=(0.1, 0.05, 0.0), dwell_s=0.06, type_delay_ms=25,
            reading_pause_s=0.2, scroll=ScrollPace((2, 3, 3, 2), .036),
            typing=TypingPace((6, 5, 7), 30, 65, 130, 175),
            target_aware=True, reduced_motion=False, voluntary_park=False,
        ),
        MotionProfile(
            name="natural", timing="STEADY", arcs=_LEGACY_ARCS, dwell_s=0.18, type_delay_ms=65,
            reading_pause_s=0.6, scroll=ScrollPace((1, 3, 4, 3, 2, 1), .048),
            typing=TypingPace((3, 2, 4, 3), 65, 115, 235, 310),
            target_aware=True, reduced_motion=False, voluntary_park=False,
        ),
        MotionProfile(
            name="presenter", timing="CALM", arcs=_LEGACY_ARCS, dwell_s=0.45, type_delay_ms=110,
            reading_pause_s=1.2, scroll=ScrollPace((1, 2, 3, 4, 4, 3, 2, 1), .075),
            typing=TypingPace((3, 4, 2), 85, 160, 360, 475),
            target_aware=True, reduced_motion=False, voluntary_park=True,
        ),
        MotionProfile(
            name="precise", timing="DELIBERATE", arcs=(0.05, 0.0), dwell_s=0.25, type_delay_ms=65,
            reading_pause_s=0.4, scroll=ScrollPace((1, 2, 2, 2, 2, 2, 2, 1), .060),
            typing=TypingPace((1, 2, 1), 90, 145, 250, 330),
            target_aware=True, reduced_motion=False, voluntary_park=False,
        ),
        MotionProfile(
            name="reduced-motion", timing="DELIBERATE", arcs=(0.0,), dwell_s=0.12, type_delay_ms=65,
            reading_pause_s=0.6, scroll=ScrollPace((1, 1, 1, 1, 1, 1), .090),
            typing=TypingPace((12,), 20, 40, 90, 120),
            target_aware=True, reduced_motion=True, voluntary_park=False,
        ),
    )
}

PROFILE_NAMES: tuple[str, ...] = tuple(PROFILES)


def canonical(name: str | None) -> str:
    """The profile name ``name`` means, or raise ``UnknownProfile``."""
    if name is None or (isinstance(name, str) and not name.strip()):
        return DEFAULT_PROFILE
    if not isinstance(name, str):
        raise UnknownProfile(name)
    key = name.strip().casefold().replace("_", "-")
    if key not in PROFILES:
        raise UnknownProfile(name)
    return key


def resolve(name: str | None) -> MotionProfile:
    """The ``MotionProfile`` for ``name`` (``None`` means ``legacy``)."""
    return PROFILES[canonical(name)]


def describe() -> dict[str, dict[str, object]]:
    return {name: p.to_record() for name, p in PROFILES.items()}


@dataclass(frozen=True)
class CaptureDwell:
    """A presentation request. Only decoded samples can establish the recorded dwell."""

    profile: MotionProfile
    capture_fps: float

    def __post_init__(self) -> None:
        if self.profile.name == DEFAULT_PROFILE:
            raise ValueError("--capture-fps requires an explicit non-legacy --performance-profile")
        rate = self.capture_fps
        # Check the type before the bounds. Booleans, strings, NaN and infinities are all invalid.
        if type(rate) not in (int, float) or not MIN_CAPTURE_FPS <= rate <= MAX_CAPTURE_FPS:
            raise ValueError(f"--capture-fps needs a finite rate from {MIN_CAPTURE_FPS} to {MAX_CAPTURE_FPS}")

    @property
    def planned_s(self) -> float:
        return max(self.profile.dwell_s, MINIMUM_DWELL_FRAMES / self.capture_fps)

    def metadata(self) -> dict[str, float | int]:
        return {"capture_fps": self.capture_fps, "base_dwell_s": self.profile.dwell_s,
                "minimum_frames": MINIMUM_DWELL_FRAMES}

    @classmethod
    def from_record(cls, film: dict[str, Any]) -> CaptureDwell | None:
        """Validate the declaration and its derived dwell before reusing a filmed session."""
        if "capture_fps" not in film:
            return None
        if film.get("profile") not in PROFILE_NAMES:
            raise ValueError("invalid recorded --capture-fps profile")
        profile = resolve(film["profile"])
        plan = cls(profile, film["capture_fps"])
        # Different profiles can share a dwell when the frame minimum dominates. Check
        # the other settings configure_profile persisted before attributing a baseline.
        arcs = film.get("arcs")
        if (film.get("dwell_s") != plan.planned_s or film.get("timing") != profile.timing
                or type(film.get("type_delay_ms")) is not int or film["type_delay_ms"] != profile.type_delay_ms
                or not isinstance(arcs, (list, tuple)) or tuple(arcs) != profile.arcs
                or any(type(v) not in (float, int) for v in arcs)):
            raise ValueError("recorded settings disagree with --capture-fps and the performance profile")
        return plan

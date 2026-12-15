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

``Filmed.configure_profile(name)`` applies a profile to a filmed take and persists its name in the
take's record; ``Filmed.performance()`` returns the take's resolved profile.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

DEFAULT_PROFILE = "legacy"


class UnknownProfile(ValueError):
    """A profile name that is not one of ``PROFILE_NAMES``."""

    code = "profile_unknown"

    def __init__(self, name: object) -> None:
        super().__init__(f"profile_unknown: {name!r} is not one of {', '.join(PROFILE_NAMES)}")
        self.name = name


@dataclass(frozen=True)
class ScrollPace:
    """How a filmed wheel scroll is paced; read by whoever delivers the wheel (not this package)."""

    #: CSS px per wheel delta
    step_px: float
    #: seconds between deltas
    interval_s: float
    #: pause after the last delta, before the result is read
    settle_s: float


@dataclass(frozen=True)
class MotionProfile:
    name: str
    #: a ``CursorMotionTiming`` member name (``drag.TIMING_CHOICES``)
    timing: str
    #: arc sizes tried in order (mirrored by ``drag.mirrored_arcs``)
    arcs: tuple[float, ...]
    #: the pause on a target after arriving, before the action
    dwell_s: float
    #: per-character typing delay handed to the typing route
    type_delay_ms: int
    #: a pause a reader needs after a visible result, before the next gesture; advisory for the caller
    reading_pause_s: float
    scroll: ScrollPace
    #: hand the planner the target's real bounds on an approach (``CursorMotionRect``)
    target_aware: bool
    #: use the planner's reduced-motion path
    reduced_motion: bool
    #: after an action, move off its result to a rest candidate when that is safe
    voluntary_park: bool

    def to_record(self) -> dict[str, object]:
        out = asdict(self)
        out["arcs"] = list(self.arcs)
        return out


_LEGACY_ARCS: tuple[float, ...] = (0.18, 0.1, 0.05, 0.0)

PROFILES: dict[str, MotionProfile] = {
    p.name: p
    for p in (
        MotionProfile(
            name="legacy", timing="DELIBERATE", arcs=_LEGACY_ARCS, dwell_s=0.18, type_delay_ms=65,
            reading_pause_s=0.0, scroll=ScrollPace(step_px=100.0, interval_s=0.05, settle_s=0.15),
            target_aware=False, reduced_motion=False, voluntary_park=False,
        ),
        MotionProfile(
            name="efficient", timing="FITTS", arcs=(0.1, 0.05, 0.0), dwell_s=0.06, type_delay_ms=25,
            reading_pause_s=0.2, scroll=ScrollPace(step_px=160.0, interval_s=0.03, settle_s=0.1),
            target_aware=True, reduced_motion=False, voluntary_park=False,
        ),
        MotionProfile(
            name="natural", timing="STEADY", arcs=_LEGACY_ARCS, dwell_s=0.18, type_delay_ms=65,
            reading_pause_s=0.6, scroll=ScrollPace(step_px=100.0, interval_s=0.05, settle_s=0.2),
            target_aware=True, reduced_motion=False, voluntary_park=False,
        ),
        MotionProfile(
            name="presenter", timing="CALM", arcs=_LEGACY_ARCS, dwell_s=0.45, type_delay_ms=110,
            reading_pause_s=1.2, scroll=ScrollPace(step_px=60.0, interval_s=0.08, settle_s=0.4),
            target_aware=True, reduced_motion=False, voluntary_park=True,
        ),
        MotionProfile(
            name="precise", timing="DELIBERATE", arcs=(0.05, 0.0), dwell_s=0.25, type_delay_ms=65,
            reading_pause_s=0.4, scroll=ScrollPace(step_px=40.0, interval_s=0.06, settle_s=0.25),
            target_aware=True, reduced_motion=False, voluntary_park=False,
        ),
        MotionProfile(
            name="reduced-motion", timing="DELIBERATE", arcs=(0.0,), dwell_s=0.12, type_delay_ms=65,
            reading_pause_s=0.6, scroll=ScrollPace(step_px=200.0, interval_s=0.0, settle_s=0.2),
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

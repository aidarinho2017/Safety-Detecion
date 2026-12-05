"""Lightweight sequential Signal for Help detector using existing hand landmarks.

Heuristic MVP: open palm -> thumb across palm -> fingers close over thumb.
No additional model or dependencies. Thresholds require live validation.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import hypot, isfinite
from typing import Sequence

from core import _angle, _distance, is_open_palm

FINGERS = ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20))


@dataclass(frozen=True)
class HandObservation:
    landmarks: Sequence
    handedness: str | None = None


@dataclass(frozen=True)
class _Palm:
    wrist: tuple[float, float]
    scale: float
    thumb_u: float
    thumb_v: float


def _palm(points: Sequence) -> _Palm | None:
    if len(points) != 21 or not all(isfinite(v) for p in points for v in (p.x, p.y, p.z)):
        return None
    wrist, index, pinky, thumb = (points[i] for i in (0, 5, 17, 4))
    # Local palm coordinates: u along index -> pinky, v from wrist -> knuckles.
    # Independent of left/right hand, translation and in-plane rotation.
    wx, wy = pinky.x - index.x, pinky.y - index.y
    hx = (index.x + pinky.x) / 2 - wrist.x
    hy = (index.y + pinky.y) / 2 - wrist.y
    width, height = hypot(wx, wy), hypot(hx, hy)
    det = wx * hy - wy * hx
    if min(width, height) < 0.025 or abs(det) < 0.20 * width * height:
        return None
    tx, ty = thumb.x - wrist.x, thumb.y - wrist.y
    return _Palm((wrist.x, wrist.y), max(width, height),
                 (tx * hy - ty * hx) / det,
                 (wx * ty - wy * tx) / det)


def classify_hand(points: Sequence) -> str:
    """Classify only the three required shapes; ambiguous shapes are unknown."""
    palm = _palm(points)
    if palm is None:
        return "unknown"
    wrist = points[0]
    angles = [_angle(points[m], points[p], points[t]) for m, p, t in FINGERS]
    ratios = [_distance(points[t], wrist) / max(_distance(points[p], wrist), 1e-8)
              for _, p, t in FINGERS]
    fingers_open = all(a > 150 and r > 1.10 for a, r in zip(angles, ratios))
    fingers_closed = all(a < 145 and r < 1.15 for a, r in zip(angles, ratios))
    tucked = -0.28 <= palm.thumb_u <= 0.75 and 0.15 <= palm.thumb_v <= 1.15
    if fingers_open and tucked:
        return "thumb_tucked"
    if fingers_open and not tucked and is_open_palm(points):
        return "open_palm"
    # The thumb is often occluded in the final pose; use a wider palm region.
    # Still require the previously observed tucked-thumb state and four curled fingers.
    if fingers_closed and -0.55 <= palm.thumb_u <= 0.85 and -0.10 <= palm.thumb_v <= 1.35:
        return "thumb_trapped"
    return "unknown"


class SignalForHelpDetector:
    """Track one unambiguous hand and require all three states in order.

    Call once per fresh MediaPipe result, never for duplicated video frames.
    The host application owns incident cooldown and duplicate suppression.
    """

    def __init__(self, window: float = 4.0, max_gap: float = 0.45,
                 min_dwell: float = 0.07) -> None:
        self.window = window
        self.max_gap = max_gap
        self.min_dwell = min_dwell
        self.reset()

    def reset(self) -> None:
        self.stage = "waiting"
        self._start: float | None = None
        self._last_seen: float | None = None
        self._palm: _Palm | None = None
        self._label: str | None = None
        self._pending: str | None = None
        self._pending_since: float | None = None
        self._last_observation: float | None = None

    def _stable(self, shape: str, now: float) -> bool:
        if self._pending != shape:
            self._pending, self._pending_since = shape, now
            return False
        return self._pending_since is not None and now - self._pending_since >= self.min_dwell

    def _clear_pending(self) -> None:
        self._pending = None
        self._pending_since = None

    def update(self, hands: Sequence[HandObservation], now: float) -> tuple[str, bool]:
        if self.stage == "complete":
            return self.stage, False
        if self._last_observation is not None and now <= self._last_observation:
            return self.stage, False
        if (self._start is not None and now - self._start > self.window or
                self._last_seen is not None and now - self._last_seen > self.max_gap):
            self.reset()
        self._last_observation = now
        candidates = [(hand, palm) for hand in hands if (palm := _palm(hand.landmarks)) is not None]
        if self._palm is not None:
            matched = []
            for hand, palm in candidates:
                distance = hypot(palm.wrist[0] - self._palm.wrist[0], palm.wrist[1] - self._palm.wrist[1])
                ratio = palm.scale / self._palm.scale
                if (self._label is not None and hand.handedness is not None
                        and self._label != hand.handedness):
                    continue
                if 0.50 <= ratio <= 2.0 and distance <= max(0.035, 0.80 * self._palm.scale):
                    matched.append((hand, palm))
            if len(matched) != 1:
                # No switching to a different visible hand, and no ambiguous match.
                self._clear_pending()
                if candidates or (self._last_seen is not None and now - self._last_seen > self.max_gap):
                    self.reset()
                return self.stage, False
            hand, palm = matched[0]
        else:
            opened = [(hand, palm) for hand, palm in candidates
                      if classify_hand(hand.landmarks) == "open_palm"]
            if len(opened) != 1:
                self._clear_pending()
                return self.stage, False
            hand, palm = opened[0]
            self._start = now
            self._label = hand.handedness

        self._palm, self._last_seen = palm, now
        if self._label is None:
            self._label = hand.handedness
        shape = classify_hand(hand.landmarks)

        if self.stage == "waiting":
            if shape == "open_palm":
                if self._stable(shape, now):
                    self.stage = "open_palm"
                    self._clear_pending()
            else:
                self.reset()
        elif self.stage == "open_palm":
            if shape == "thumb_tucked":
                if self._stable(shape, now):
                    self.stage = "thumb_tucked"
                    self._clear_pending()
            elif shape == "thumb_trapped":
                self.reset()  # ordinary fist without an observed thumb tuck
            else:
                self._clear_pending()
        elif self.stage == "thumb_tucked":
            if shape == "thumb_trapped":
                if self._stable(shape, now):
                    self.stage = "complete"
                    self._clear_pending()
                    return self.stage, True
            elif shape == "open_palm":
                self.reset()  # reversed sequence: begin again on a fresh observation
            else:
                self._clear_pending()
        return self.stage, False

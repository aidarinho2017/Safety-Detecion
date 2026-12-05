from __future__ import annotations

from dataclasses import dataclass
from math import acos, degrees, sqrt
from typing import Sequence


@dataclass
class GestureTimer:
    hold_seconds: float = 6.0
    gap_tolerance: float = 0.4
    started_at: float | None = None
    last_seen_at: float | None = None
    triggered: bool = False

    def update(self, open_palm: bool, now: float) -> tuple[float, bool]:
        if self.triggered:
            return 1.0, False

        if open_palm:
            if self.started_at is None:
                self.started_at = now
            self.last_seen_at = now
        elif self.last_seen_at is None or now - self.last_seen_at > self.gap_tolerance:
            self.reset()
            return 0.0, False

        progress = min(1.0, (now - self.started_at) / self.hold_seconds) if self.started_at is not None else 0.0
        if open_palm and progress >= 1.0:
            self.triggered = True
            return 1.0, True
        return progress, False

    def reset(self) -> None:
        self.started_at = None
        self.last_seen_at = None
        self.triggered = False


def _distance(a, b) -> float:
    return sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)


def _angle(a, b, c) -> float:
    first = (a.x - b.x, a.y - b.y, a.z - b.z)
    second = (c.x - b.x, c.y - b.y, c.z - b.z)
    denominator = sqrt(sum(v * v for v in first)) * sqrt(sum(v * v for v in second))
    if denominator == 0:
        return 0.0
    cosine = max(-1.0, min(1.0, sum(x * y for x, y in zip(first, second)) / denominator))
    return degrees(acos(cosine))


def is_open_palm(landmarks: Sequence) -> bool:
    """Return true when all five fingers are straight and away from the wrist."""
    if len(landmarks) != 21:
        return False

    wrist = landmarks[0]
    fingers = ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20))
    long_fingers_open = all(
        _angle(landmarks[mcp], landmarks[pip], landmarks[tip]) > 155
        and _distance(landmarks[tip], wrist) > _distance(landmarks[pip], wrist) * 1.12
        for mcp, pip, tip in fingers
    )
    thumb_open = (
        _angle(landmarks[2], landmarks[3], landmarks[4]) > 145
        and _distance(landmarks[4], wrist) > _distance(landmarks[3], wrist) * 1.08
    )
    return long_fingers_open and thumb_open

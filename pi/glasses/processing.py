"""Obstacle detection: the "real work" the Pi does itself.

The VL53L0X gives one distance in millimetres about every 30-100 ms. Raw
readings are noisy and sometimes nonsense, so the Pi:

1. Throws away impossible readings (DistanceFilter.accept).
   8190 / 8191 mean "nothing in range", 0 means a failed read.
2. Smooths the rest with a moving *median* (DistanceFilter.add). A median
   ignores one wild spike, where an average would be dragged by it.
3. Works out how fast the distance is shrinking, with a straight-line fit
   over the last second (CollisionPredictor). Distance / closing speed =
   time to collision.
4. Picks an alert level: clear, caution or danger. Going *up* a level
   happens at once (safety first). Going *down* needs a few calm readings
   in a row, so the warning does not flicker on and off (hysteresis).

No hardware imports here, so everything can be unit-tested on a laptop.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from statistics import median

# ---------- 1 + 2: cleaning the readings ----------

MIN_VALID_MM = 30  # closer than this the VL53L0X is not reliable
MAX_VALID_MM = 2000  # its rated range in default mode
OUT_OF_RANGE_CODES = {8190, 8191}


class DistanceFilter:
    def __init__(self, window: int = 5):
        if window < 1:
            raise ValueError("window must be at least 1")
        self._samples: deque[int] = deque(maxlen=window)

    @staticmethod
    def accept(raw_mm: int | None) -> bool:
        if raw_mm is None or raw_mm in OUT_OF_RANGE_CODES:
            return False
        return MIN_VALID_MM <= raw_mm <= MAX_VALID_MM

    def add(self, raw_mm: int | None) -> int | None:
        """Add one raw reading. Returns the smoothed distance, or None if nothing is in range."""
        if self.accept(raw_mm):
            self._samples.append(int(raw_mm))
        elif raw_mm is not None and (raw_mm in OUT_OF_RANGE_CODES or raw_mm > MAX_VALID_MM):
            # Nothing near (8190 code, or further than the sensor is rated for):
            # forget old samples so a stale obstacle does not linger.
            self._samples.clear()
        if not self._samples:
            return None
        return int(median(self._samples))


# ---------- 3: closing speed and time to collision ----------


class CollisionPredictor:
    def __init__(self, window_s: float = 1.0, min_closing_mm_s: float = 100.0):
        self.window_s = window_s
        self.min_closing_mm_s = min_closing_mm_s  # slower than walking pace counts as "not approaching"
        self._points: deque[tuple[float, float]] = deque()

    def add(self, t: float, distance_mm: int | None) -> float | None:
        """Add a smoothed reading at time t (seconds). Returns time to collision in seconds, or None."""
        if distance_mm is None:
            self._points.clear()
            return None
        self._points.append((t, float(distance_mm)))
        while self._points and self._points[0][0] < t - self.window_s:
            self._points.popleft()

        speed = self.closing_speed()
        if speed is None or speed < self.min_closing_mm_s:
            return None
        return distance_mm / speed

    def closing_speed(self) -> float | None:
        """How fast the distance shrinks, in mm/s (positive = getting closer).

        Least-squares slope of distance against time:
            slope = sum((t - t_mean)(d - d_mean)) / sum((t - t_mean)^2)
        """
        if len(self._points) < 3:
            return None
        ts = [p[0] for p in self._points]
        ds = [p[1] for p in self._points]
        t_mean = sum(ts) / len(ts)
        d_mean = sum(ds) / len(ds)
        denominator = sum((t - t_mean) ** 2 for t in ts)
        if denominator == 0:
            return None
        slope = sum((t - t_mean) * (d - d_mean) for t, d in zip(ts, ds)) / denominator
        return -slope


# ---------- 4: alert level ----------

LEVELS = ("clear", "caution", "danger")


@dataclass(frozen=True)
class AlertThresholds:
    danger_mm: int = 500
    caution_mm: int = 1000
    danger_ttc_s: float = 1.5
    caution_ttc_s: float = 3.0


@dataclass(frozen=True)
class Assessment:
    level: str
    distance_mm: int | None
    time_to_collision_s: float | None
    changed: bool


def raw_level(distance_mm: int | None, ttc_s: float | None, th: AlertThresholds) -> str:
    if distance_mm is None:
        return "clear"
    if distance_mm < th.danger_mm or (ttc_s is not None and ttc_s < th.danger_ttc_s):
        return "danger"
    if distance_mm < th.caution_mm or (ttc_s is not None and ttc_s < th.caution_ttc_s):
        return "caution"
    return "clear"


class ObstacleDetector:
    """Ties the steps together. Feed it raw readings, get an Assessment back."""

    def __init__(self, thresholds: AlertThresholds | None = None, calm_readings_to_lower: int = 5, window: int = 5):
        self.thresholds = thresholds or AlertThresholds()
        self.calm_readings_to_lower = calm_readings_to_lower
        self.filter = DistanceFilter(window)
        self.predictor = CollisionPredictor()
        self.level = "clear"
        self._calm_count = 0

    def update(self, t: float, raw_mm: int | None) -> Assessment:
        distance = self.filter.add(raw_mm)
        ttc = self.predictor.add(t, distance)
        wanted = raw_level(distance, ttc, self.thresholds)
        previous = self.level

        if LEVELS.index(wanted) > LEVELS.index(self.level):
            self.level = wanted  # more dangerous: switch at once
            self._calm_count = 0
        elif LEVELS.index(wanted) < LEVELS.index(self.level):
            self._calm_count += 1
            if self._calm_count >= self.calm_readings_to_lower:
                self.level = wanted
                self._calm_count = 0
        else:
            self._calm_count = 0

        ttc_rounded = round(ttc, 2) if ttc is not None else None
        return Assessment(self.level, distance, ttc_rounded, changed=self.level != previous)

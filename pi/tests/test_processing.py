import pytest

from glasses.hardware import FakeDistanceSensor
from glasses.processing import (
    AlertThresholds,
    CollisionPredictor,
    DistanceFilter,
    ObstacleDetector,
    raw_level,
)

# ---------- DistanceFilter ----------


@pytest.mark.parametrize("raw", [None, 0, 8190, 8191, 10, 5000, -1])
def test_impossible_readings_are_rejected(raw):
    assert not DistanceFilter.accept(raw)


@pytest.mark.parametrize("raw", [30, 500, 2000])
def test_valid_readings_are_accepted(raw):
    assert DistanceFilter.accept(raw)


def test_median_ignores_one_spike():
    f = DistanceFilter(window=5)
    for raw in [800, 805, 795, 120, 802]:  # 120 is a glitch
        smoothed = f.add(raw)
    assert smoothed == 800


def test_out_of_range_clears_old_obstacle():
    f = DistanceFilter()
    f.add(400)
    assert f.add(8190) is None


def test_reading_beyond_range_clears_old_obstacle():
    # Regression: walking away gave 2500+ readings, which were rejected but
    # did not clear the window, so the old 900 mm obstacle stayed forever.
    f = DistanceFilter()
    for raw in [900, 900, 900]:
        f.add(raw)
    assert f.add(2500) is None


def test_failed_read_keeps_last_good_value():
    f = DistanceFilter()
    f.add(600)
    assert f.add(0) == 600  # one failed read is not "nothing there"


# ---------- CollisionPredictor ----------


def test_closing_speed_of_steady_walk():
    p = CollisionPredictor()
    # 1000 mm/s towards the wall (brisk walk), one reading every 0.1 s.
    for i in range(10):
        ttc = p.add(i * 0.1, 2000 - i * 100)
    assert p.closing_speed() == pytest.approx(1000, rel=0.01)
    assert ttc == pytest.approx(1100 / 1000, rel=0.05)  # 1.1 m left at 1 m/s


def test_standing_still_has_no_collision_time():
    p = CollisionPredictor()
    for i in range(10):
        ttc = p.add(i * 0.1, 700)
    assert ttc is None


def test_walking_away_has_no_collision_time():
    p = CollisionPredictor()
    for i in range(10):
        ttc = p.add(i * 0.1, 500 + i * 100)
    assert ttc is None


def test_needs_three_points():
    p = CollisionPredictor()
    assert p.add(0.0, 1000) is None
    assert p.add(0.1, 900) is None


def test_old_points_drop_out_of_window():
    p = CollisionPredictor(window_s=1.0)
    for i in range(30):
        p.add(i * 0.1, 1500)
    assert all(t >= 1.9 for t, _ in p._points)


# ---------- Levels ----------


def test_raw_levels():
    th = AlertThresholds()
    assert raw_level(None, None, th) == "clear"
    assert raw_level(1500, None, th) == "clear"
    assert raw_level(900, None, th) == "caution"
    assert raw_level(400, None, th) == "danger"
    # Far away but closing fast still counts as danger.
    assert raw_level(1800, 1.0, th) == "danger"
    assert raw_level(1800, 2.5, th) == "caution"


def test_alert_rises_at_once():
    d = ObstacleDetector(window=1)
    assert d.update(0.0, 1500).level == "clear"
    result = d.update(0.1, 300)
    assert result.level == "danger"
    assert result.changed


def test_alert_drops_only_after_calm_readings():
    d = ObstacleDetector(window=1, calm_readings_to_lower=3)
    d.update(0.0, 300)
    levels = [d.update(1 + i, 1500).level for i in range(3)]
    assert levels == ["danger", "danger", "clear"]


def test_flicker_resets_calm_count():
    d = ObstacleDetector(window=1, calm_readings_to_lower=3)
    d.update(0.0, 300)
    d.update(1.0, 1500)
    d.update(2.0, 1500)
    d.update(3.0, 300)  # danger again
    assert d.update(4.0, 1500).level == "danger"


def test_fake_walk_reaches_danger_then_clears():
    sensor = FakeDistanceSensor()
    detector = ObstacleDetector()
    levels = [detector.update(i * 0.05, sensor.read_mm()).level for i in range(110)]
    assert "caution" in levels
    assert "danger" in levels
    assert levels[-1] == "clear"
    # caution must appear before danger as the wearer approaches
    assert levels.index("caution") < levels.index("danger")

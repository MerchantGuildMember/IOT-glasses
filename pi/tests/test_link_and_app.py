import json
from pathlib import Path

import pytest

from glasses.app import Glasses
from glasses.config import ConfigError, load_pi_settings
from glasses.hardware import FakeCamera, FakeClimateSensor, FakeDistanceSensor, FakeIndicator, FakeSpeaker
from glasses.link import Command, Link, parse_command

TOKEN = "d" * 64


def settings(**extra):
    env = {"SERVER_URL": "https://glasses.example.com", "DEVICE_TOKEN": TOKEN, **extra}
    return load_pi_settings(env)


# ---------- config ----------


def test_https_required_by_default():
    with pytest.raises(ConfigError, match="https"):
        settings(SERVER_URL="http://192.168.1.50:8000")


def test_http_allowed_only_when_asked():
    assert settings(SERVER_URL="http://192.168.1.50:8000", ALLOW_INSECURE_HTTP="1").server_url.startswith("http://")


def test_short_token_refused():
    with pytest.raises(ConfigError, match="DEVICE_TOKEN"):
        load_pi_settings({"SERVER_URL": "https://x.example.com", "DEVICE_TOKEN": "short"})


def test_mqtt_needs_password():
    with pytest.raises(ConfigError, match="MQTT_PASSWORD"):
        settings(MQTT_HOST="mqtt.example.com")


@pytest.mark.parametrize("device_id", ["glasses/+", "#", "a b"])
def test_device_id_cannot_contain_wildcards(device_id):
    with pytest.raises(ConfigError, match="DEVICE_ID"):
        settings(DEVICE_ID=device_id)


def test_thresholds_must_make_sense():
    with pytest.raises(ConfigError):
        settings(ALERT_MM="1200", CAUTION_MM="1000")


def test_repr_hides_token():
    assert TOKEN not in repr(settings())


# ---------- commands from the broker ----------


def test_valid_commands():
    assert parse_command(b'{"type":"capture"}') == Command("capture")
    assert parse_command(b'{"type":"say","text":"Hello"}') == Command("say", "Hello")


@pytest.mark.parametrize(
    "payload",
    [
        b"rm -rf /",
        b"[]",
        b'{"type":"shell","cmd":"reboot"}',
        b'{"type":"say","text":""}',
        b'{"type":"say","text":123}',
        b'{"type":"say","text":"hi","extra":true}',
        b'{"type":"capture","now":true}',
        json.dumps({"type": "say", "text": "x" * 301}).encode(),
        b"\xff\xfe",
    ],
)
def test_bad_commands_are_ignored(payload):
    assert parse_command(payload) is None


def test_control_characters_removed():
    assert parse_command(b'{"type":"say","text":"hi\\u001b[31m there"}').text == "hi[31m there"


# ---------- publishing (offline mode records what it would send) ----------


def test_topics_use_device_id():
    link = Link(settings(DEVICE_ID="glasses-07"), lambda c: None)
    link.publish_reading(distance_mm=700)
    topic, payload = link.published[0]
    assert topic == "glasses/glasses-07/readings"
    assert json.loads(payload)["distance_mm"] == 700


def test_empty_reading_not_sent():
    link = Link(settings(), lambda c: None)
    link.publish_reading(temperature_c=None, humidity_pct=None)
    assert link.published == []


def test_upload_sends_token_and_returns_description(tmp_path):
    photo = tmp_path / "p.jpg"
    photo.write_bytes(b"\xff\xd8\xff")
    seen = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"description": "A door ahead."}

    def fake_post(url, headers, files, timeout):
        seen.update(url=url, headers=headers, name=files["image"][0], type=files["image"][2])
        return Response()

    description = Link(settings(), lambda c: None).upload_photo(photo, post=fake_post)
    assert description == "A door ahead."
    assert seen["url"] == "https://glasses.example.com/api/capture"
    assert seen["headers"] == {"X-Device-Token": TOKEN}
    assert seen["type"] == "image/jpeg"


# ---------- the whole loop with fake hardware ----------


@pytest.fixture
def glasses(tmp_path):
    return Glasses(
        settings(),
        FakeDistanceSensor(),
        FakeClimateSensor(),
        FakeIndicator(),
        FakeSpeaker(),
        FakeCamera(tmp_path / "x.jpg"),
    )


def run_walk(glasses, steps=110, dt=0.05):
    for i in range(steps):
        glasses.step(i * dt)


def test_walk_triggers_led_speech_and_alerts(glasses):
    run_walk(glasses)
    assert glasses.indicator.levels[:3] == ["clear", "caution", "danger"]
    assert "Stop. Obstacle very close." in glasses.speaker.said
    alerts = [json.loads(p)["level"] for t, p in glasses.link.published if t.endswith("/alerts")]
    assert alerts[:2] == ["caution", "danger"]
    assert alerts[-1] == "clear"


def test_say_command_speaks(glasses):
    glasses.on_command(Command("say", "Dinner is ready"))
    assert glasses.speaker.said[-1] == "Dinner is ready"


def test_capture_command_is_queued_not_run_on_mqtt_thread(glasses):
    glasses.on_command(Command("capture"))
    assert glasses.capture_requests.get_nowait() == "carer"


def test_describe_scene_speaks_description(glasses, monkeypatch):
    monkeypatch.setattr(glasses.link, "upload_photo", lambda path: "A chair on your left.")
    assert glasses.describe_scene() == "A chair on your left."
    assert glasses.speaker.said[-1] == "A chair on your left."


def test_describe_scene_survives_network_error(glasses, monkeypatch):
    def boom(path):
        raise ConnectionError("server down")

    monkeypatch.setattr(glasses.link, "upload_photo", boom)
    assert glasses.describe_scene() == ""
    assert glasses.speaker.said[-1] == "Sorry, something went wrong."
def test_readings_are_rate_limited(glasses):
    # Regression: the first temperature reading waited 10 s after boot,
    # because the "last sent" time started at 0 and the clock starts near 0.

    run_walk(glasses, steps=100, dt=0.05)  # 5 seconds
    distance_msgs = [p for t, p in glasses.link.published if t.endswith("/readings") and "distance_mm" in p]
    climate_msgs = [p for t, p in glasses.link.published if t.endswith("/readings") and "temperature_c" in p]
    assert 4 <= len(distance_msgs) <= 6  # about one a second, not 20 a second
    assert len(climate_msgs) == 1



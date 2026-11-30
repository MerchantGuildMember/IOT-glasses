"""Pub-sub handling, tested without a broker by calling MqttBridge.handle() directly."""

import json
import time

import pytest

from conftest import csrf_from


def msg(**fields):
    return json.dumps({"ts": time.time(), **fields}).encode()


@pytest.fixture
def bridge(app):
    return app.state.bridge


def test_valid_reading_is_stored(app, bridge):
    assert bridge.handle("glasses/glasses-01/readings", msg(distance_mm=750, temperature_c=21.4, humidity_pct=40))
    assert [r["value"] for r in app.state.db.recent_readings("distance_mm")] == [750]
    assert app.state.live["readings"]["temperature_c"] == 21.4


def test_valid_alert_is_stored(app, bridge):
    assert bridge.handle(
        "glasses/glasses-01/alerts", msg(level="danger", distance_mm=420, time_to_collision_s=0.9)
    )
    assert app.state.db.recent_alerts()[0]["level"] == "danger"


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        msg(distance_mm=-5),  # negative distance
        msg(temperature_c=500),  # impossible temperature
        msg(distance_mm=700, sql="'; DROP TABLE readings;--"),  # extra field
        json.dumps({"ts": time.time() + 99999, "distance_mm": 700}).encode(),  # from the future
        json.dumps({"distance_mm": 700}).encode(),  # no timestamp
        b"{" + b" " * 5000 + b"}",  # too big
    ],
)
def test_bad_readings_are_dropped(app, bridge, payload):
    assert not bridge.handle("glasses/glasses-01/readings", payload)
    assert app.state.db.recent_readings("distance_mm") == []


def test_bad_alert_level_is_dropped(bridge):
    assert not bridge.handle("glasses/glasses-01/alerts", msg(level="panic"))


def test_other_devices_are_ignored(app, bridge):
    assert not bridge.handle("glasses/someone-else/readings", msg(distance_mm=700))
    assert not bridge.handle("other/glasses-01/readings", msg(distance_mm=700))
    assert not bridge.handle("glasses/glasses-01/readings/extra", msg(distance_mm=700))
    assert app.state.db.recent_readings("distance_mm") == []


def test_status_online_offline(app, bridge):
    assert bridge.handle("glasses/glasses-01/status", b"online")
    assert app.state.live["device"] == "online"
    assert not bridge.handle("glasses/glasses-01/status", b"<b>hacked</b>")
    assert app.state.live["device"] == "online"


def test_server_ignores_its_own_command_topic(bridge):
    assert not bridge.handle("glasses/glasses-01/commands", b'{"type":"say","text":"hi"}')


# ---------- commands from the dashboard ----------


@pytest.fixture
def sent(bridge):
    messages = []
    bridge.use_publisher(lambda t, p: messages.append((t, json.loads(p))))
    return messages


def csrf_header(client):
    return {"X-CSRF-Token": csrf_from(client.get("/").text)}


def test_say_command_needs_login(client, sent):
    assert client.post("/api/commands/say", json={"text": "hi"}).status_code == 401
    assert client.post("/api/commands/capture").status_code == 401
    assert sent == []


def test_say_command_needs_csrf(logged_in, sent):
    assert logged_in.post("/api/commands/say", json={"text": "hi"}).status_code == 403
    assert sent == []


def test_say_command_is_published(logged_in, sent):
    response = logged_in.post("/api/commands/say", json={"text": "Dinner is ready"}, headers=csrf_header(logged_in))
    assert response.status_code == 200
    assert sent == [("glasses/glasses-01/commands", {"type": "say", "text": "Dinner is ready"})]


def test_capture_command_is_published(logged_in, sent):
    assert logged_in.post("/api/commands/capture", headers=csrf_header(logged_in)).status_code == 200
    assert sent == [("glasses/glasses-01/commands", {"type": "capture"})]


@pytest.mark.parametrize("body", [{"text": ""}, {"text": "x" * 301}, {"text": "hi", "extra": 1}, {}])
def test_bad_say_text_is_rejected(logged_in, sent, body):
    assert logged_in.post("/api/commands/say", json=body, headers=csrf_header(logged_in)).status_code == 422
    assert sent == []


def test_command_when_broker_off_says_so(logged_in):
    response = logged_in.post("/api/commands/capture", headers=csrf_header(logged_in))
    assert response.status_code == 503


def test_readings_api(logged_in, bridge):
    bridge.handle("glasses/glasses-01/readings", msg(distance_mm=900))
    bridge.handle("glasses/glasses-01/readings", msg(distance_mm=800))
    values = [r["value"] for r in logged_in.get("/api/readings?kind=distance_mm").json()]
    assert values == [900, 800]
    assert logged_in.get("/api/readings?kind=password_hash").status_code == 400


def test_readings_and_alerts_need_login(client):
    assert client.get("/api/readings").status_code == 401
    assert client.get("/api/alerts").status_code == 401


def test_mqtt_settings_require_login(env):
    from app.config import SettingsError, load_settings

    env["MQTT_HOST"] = "mqtt.example.com"
    with pytest.raises(SettingsError, match="MQTT_USERNAME"):
        load_settings(env)
    env["MQTT_USERNAME"] = "server"
    with pytest.raises(SettingsError, match="MQTT_PASSWORD"):
        load_settings(env)


@pytest.mark.parametrize("device_id", ["glasses/+", "#", "a/b", "x" * 40])
def test_device_id_cannot_contain_wildcards(env, device_id):
    from app.config import SettingsError, load_settings

    env["DEVICE_ID"] = device_id
    with pytest.raises(SettingsError, match="DEVICE_ID"):
        load_settings(env)

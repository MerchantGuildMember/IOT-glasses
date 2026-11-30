"""Connects the server to the MQTT broker (Mosquitto).

Security of the channel:
- TLS on port 8883: readings and commands are encrypted in transit and the
  server checks the broker's certificate, so nobody can pretend to be it.
- Username + password: the broker refuses anonymous clients.
- ACL on the broker (deploy/mosquitto/acl): the server account may read the
  devices' readings/alerts/status and write their commands; each Pi may only
  touch its own topics. Even with a stolen Pi password you cannot read
  another device or send commands.
- Every message is validated (messages.py) before it reaches the database.

MqttBridge.handle() holds the logic and takes plain (topic, payload) values,
so tests call it directly without a broker.
"""

from __future__ import annotations

import logging
import ssl
import threading
from typing import Callable

from .config import Settings
from .db import Database
from .messages import Alert, CaptureCommand, Reading, SayCommand, decode, parse_topic, topic

log = logging.getLogger("glasses.pubsub")

Publish = Callable[[str, str], None]


class MqttBridge:
    def __init__(self, settings: Settings, db: Database, live: dict):
        self.settings = settings
        self.db = db
        self.live = live
        self.dropped = 0
        self._client = None
        self._publish: Publish | None = None
        self._lock = threading.Lock()

    # ---------- incoming ----------

    def handle(self, topic_name: str, payload: bytes) -> bool:
        """Process one message. Returns True if it was valid and stored."""
        parsed = parse_topic(topic_name)
        if parsed is None or parsed[0] != self.settings.device_id:
            return self._drop(topic_name, "unknown topic or device")
        device_id, channel = parsed

        if channel == "status":
            status = payload.decode("utf-8", "replace")
            if status not in {"online", "offline"}:
                return self._drop(topic_name, "bad status")
            with self._lock:
                self.live["device"] = status
            return True

        if channel == "readings":
            reading = decode(Reading, payload)
            if reading is None:
                return self._drop(topic_name, "invalid reading")
            for kind in ("distance_mm", "temperature_c", "humidity_pct"):
                value = getattr(reading, kind)
                if value is not None:
                    self.db.add_reading(device_id, kind, value, reading.ts)
            with self._lock:
                self.live["readings"] = reading.model_dump(exclude_none=True)
            return True

        if channel == "alerts":
            alert = decode(Alert, payload)
            if alert is None:
                return self._drop(topic_name, "invalid alert")
            self.db.add_alert(device_id, alert.level, alert.distance_mm, alert.time_to_collision_s, alert.ts)
            with self._lock:
                self.live["alert"] = alert.model_dump()
            return True

        return self._drop(topic_name, "channel not handled by server")

    def _drop(self, topic_name: str, reason: str) -> bool:
        self.dropped += 1
        log.warning("Dropped MQTT message on %r: %s", topic_name[:100], reason)
        return False

    # ---------- outgoing ----------

    def send_say(self, text: str) -> bool:
        command = SayCommand(type="say", text=text)
        return self._send_command(command.model_dump_json())

    def send_capture(self) -> bool:
        return self._send_command(CaptureCommand(type="capture").model_dump_json())

    def _send_command(self, payload: str) -> bool:
        if self._publish is None:
            return False
        self._publish(topic(self.settings.device_id, "commands"), payload)
        return True

    # ---------- connection (real broker) ----------

    def use_publisher(self, publish: Publish) -> None:
        """Tests plug in a fake publisher here."""
        self._publish = publish

    def start(self) -> None:
        if not self.settings.mqtt_host:
            log.info("MQTT_HOST not set: pub-sub is off")
            return
        import paho.mqtt.client as mqtt

        s = self.settings
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"server-{s.device_id}")
        client.username_pw_set(s.mqtt_username, s.mqtt_password)
        if s.mqtt_tls:
            # Verifies the broker's certificate and hostname; TLS 1.2 minimum.
            context = ssl.create_default_context(cafile=s.mqtt_ca_file or None)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            client.tls_set_context(context)

        def on_connect(client, userdata, flags, reason_code, properties):
            if reason_code.is_failure:
                log.error("MQTT connect refused: %s", reason_code)
                return
            for channel in ("readings", "alerts", "status"):
                client.subscribe(topic(s.device_id, channel), qos=1)
            log.info("MQTT connected to %s:%s", s.mqtt_host, s.mqtt_port)

        def on_message(client, userdata, message):
            try:
                self.handle(message.topic, message.payload)
            except Exception:  # never let one bad message kill the MQTT thread
                log.exception("Error handling MQTT message")

        client.on_connect = on_connect
        client.on_message = on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        client.connect_async(s.mqtt_host, s.mqtt_port, keepalive=30)
        client.loop_start()  # network loop in a background thread
        self._client = client
        self._publish = lambda t, p: client.publish(t, p, qos=1)

    def stop(self) -> None:
        if self._client is not None:
            self._client.loop_stop()
            self._client.disconnect()


"""The Pi's connection to the outside world.

- MQTT (pub-sub) for small, frequent messages: readings, alerts, online
  status, and commands coming back from the carer.
- HTTPS for photos, which are too big for MQTT messages to be sensible.

Commands from the broker are treated as untrusted input: only the two known
command types are accepted, text is length-limited, and nothing is ever
run as a shell command.
"""

from __future__ import annotations

import json
import logging
import ssl
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import PiSettings

log = logging.getLogger("glasses.link")

MAX_COMMAND_BYTES = 1024
MAX_SAY_CHARS = 300


@dataclass(frozen=True)
class Command:
    type: str  # "say" or "capture"
    text: str = ""


def parse_command(payload: bytes) -> Command | None:
    """Return a safe Command, or None if the payload is not one we accept."""
    if len(payload) > MAX_COMMAND_BYTES:
        return None
    try:
        data = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if data == {"type": "capture"}:
        return Command("capture")
    if set(data) == {"type", "text"} and data["type"] == "say":
        text = data["text"]
        if isinstance(text, str) and 0 < len(text) <= MAX_SAY_CHARS:
            # Drop control characters so nothing odd reaches the speech engine.
            clean = "".join(ch for ch in text if ch.isprintable())
            return Command("say", clean) if clean else None
    return None


class Link:
    """Publishes data and receives commands. Without MQTT_HOST it just logs (offline mode)."""

    def __init__(self, settings: PiSettings, on_command: Callable[[Command], None]):
        self.settings = settings
        self.on_command = on_command
        self.published: list[tuple[str, str]] = []  # kept for tests / --fake runs
        self._client = None

    def topic(self, channel: str) -> str:
        return f"glasses/{self.settings.device_id}/{channel}"

    # ---------- MQTT ----------

    def start(self) -> None:
        s = self.settings
        if not s.mqtt_host:
            log.info("MQTT_HOST not set: running offline, messages are only logged")
            return
        import paho.mqtt.client as mqtt

        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=s.device_id)
        client.username_pw_set(s.mqtt_username, s.mqtt_password)
        if s.mqtt_tls:
            context = ssl.create_default_context(cafile=s.mqtt_ca_file or None)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            client.tls_set_context(context)
        # "Last will": if the Pi drops off without saying goodbye (battery dies,
        # Wi-Fi lost), the broker publishes "offline" for it.
        client.will_set(self.topic("status"), "offline", qos=1, retain=True)

        def on_connect(client, userdata, flags, reason_code, properties):
            if reason_code.is_failure:
                log.error("MQTT connect refused: %s", reason_code)
                return
            client.subscribe(self.topic("commands"), qos=1)
            client.publish(self.topic("status"), "online", qos=1, retain=True)
            log.info("MQTT connected")

        def on_message(client, userdata, message):
            command = parse_command(message.payload)
            if command is None:
                log.warning("Ignored a bad command")
                return
            try:
                self.on_command(command)
            except Exception:
                log.exception("Command failed")

        client.on_connect = on_connect
        client.on_message = on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        client.connect_async(s.mqtt_host, s.mqtt_port, keepalive=30)
        client.loop_start()
        self._client = client

    def stop(self) -> None:
        if self._client is not None:
            self._client.publish(self.topic("status"), "offline", qos=1, retain=True).wait_for_publish(2)
            self._client.loop_stop()
            self._client.disconnect()

    def _publish(self, channel: str, data: dict) -> None:
        payload = json.dumps(data, separators=(",", ":"))
        self.published.append((self.topic(channel), payload))
        if len(self.published) > 1000:
            del self.published[:500]
        if self._client is not None:
            self._client.publish(self.topic(channel), payload, qos=1)
        else:
            log.debug("offline publish %s %s", channel, payload)

    def publish_reading(self, distance_mm=None, temperature_c=None, humidity_pct=None) -> None:
        data = {"ts": round(time.time(), 3)}
        if distance_mm is not None:
            data["distance_mm"] = int(distance_mm)
        if temperature_c is not None:
            data["temperature_c"] = round(float(temperature_c), 1)
        if humidity_pct is not None:
            data["humidity_pct"] = round(float(humidity_pct), 1)
        if len(data) > 1:
            self._publish("readings", data)

    def publish_alert(self, level: str, distance_mm: int | None, ttc_s: float | None) -> None:
        self._publish(
            "alerts",
            {"ts": round(time.time(), 3), "level": level, "distance_mm": distance_mm, "time_to_collision_s": ttc_s},
        )

    # ---------- HTTPS photo upload ----------

    def upload_photo(self, path: Path, post=None) -> str:
        """Send a photo to the server; returns the description (may be empty)."""
        import requests

        post = post or requests.post
        media_type = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
        with path.open("rb") as f:
            response = post(
                f"{self.settings.server_url}/api/capture",
                headers={"X-Device-Token": self.settings.device_token},
                files={"image": (path.name, f, media_type)},
                timeout=180,
                # requests checks the server's HTTPS certificate by default (verify=True).
            )
        response.raise_for_status()
        return str(response.json().get("description", ""))[:1000]

"""The main program that runs on the glasses.

    python -m glasses            real hardware
    python -m glasses --fake     fake sensors, runs anywhere (laptop, tests)
    python -m glasses --fake --image test.jpg   fake camera that sends test.jpg

Every ~50 ms the loop:
  1. reads the distance sensor,
  2. runs obstacle detection on the Pi (processing.py),
  3. updates the LED and speaks a warning when the level goes up,
  4. publishes an alert over MQTT when the level changes,
  5. once a second publishes the distance, every 10 s temperature/humidity.

Pressing Enter (or a "capture" command from the carer's dashboard) takes a
photo and sends it over HTTPS for the LLM to describe, then reads it aloud.
"""

from __future__ import annotations

import argparse
import logging
import queue
import sys
import threading
import time
from pathlib import Path

from .config import PI_DIR, load_pi_settings
from .hardware import (
    FakeCamera,
    FakeClimateSensor,
    FakeDistanceSensor,
    FakeIndicator,
    FakeSpeaker,
)
from .link import Command, Link
from .processing import AlertThresholds, ObstacleDetector

log = logging.getLogger("glasses")

WARNINGS = {"caution": "Caution, obstacle ahead.", "danger": "Stop. Obstacle very close."}


class Glasses:
    def __init__(self, settings, distance, climate, indicator, speaker, camera, link_factory=Link):
        self.settings = settings
        self.distance = distance
        self.climate = climate
        self.indicator = indicator
        self.speaker = speaker
        self.camera = camera
        self.detector = ObstacleDetector(AlertThresholds(danger_mm=settings.alert_mm, caution_mm=settings.caution_mm))
        self.link = link_factory(settings, self.on_command)
        self.capture_requests: queue.Queue[str] = queue.Queue()
        # None = "never sent", so the first step always sends.
        self._last_reading_at: float | None = None
        self._last_climate_at: float | None = None
        self.last_assessment = None

    # ---------- commands from the carer ----------

    def on_command(self, command: Command) -> None:
        # Called from the MQTT thread: do quick work only, queue the slow photo upload.
        if command.type == "say":
            self.speaker.say(command.text)
        elif command.type == "capture":
            self.capture_requests.put("carer")

    # ---------- one tick of the sensor loop ----------

    def step(self, now: float) -> None:
        assessment = self.detector.update(now, self.distance.read_mm())
        self.last_assessment = assessment
        self.indicator.set_level(assessment.level)

        if assessment.changed:
            self.link.publish_alert(assessment.level, assessment.distance_mm, assessment.time_to_collision_s)
            if assessment.level in WARNINGS:
                self.speaker.say(WARNINGS[assessment.level])

        if self._last_reading_at is None or now - self._last_reading_at >= self.settings.reading_interval_s:
            self._last_reading_at = now
            # 8190 = "nothing in range", the same code the sensor itself uses.
            self.link.publish_reading(distance_mm=assessment.distance_mm if assessment.distance_mm else 8190)

        if self._last_climate_at is None or now - self._last_climate_at >= self.settings.climate_interval_s:
            self._last_climate_at = now
            temperature, humidity = self.climate.read()
            self.link.publish_reading(temperature_c=temperature, humidity_pct=humidity)

    # ---------- photo + description ----------

    def describe_scene(self, image: Path | None = None) -> str:
        try:
            self.speaker.say("Looking.")
            path = image or self.camera.capture(PI_DIR / "captures")
            description = self.link.upload_photo(path)
            self.speaker.say(description or "Photo sent.")
            return description
        except Exception as exc:
            log.error("Capture failed: %s", exc)
            self.speaker.say("Sorry, something went wrong.")
            return ""

    # ---------- run forever ----------

    def run(self, period_s: float = 0.05, max_steps: int | None = None) -> None:
        self.link.start()
        self.speaker.say("Smart glasses ready.")
        steps = 0
        try:
            while max_steps is None or steps < max_steps:
                self.step(time.monotonic())
                try:
                    self.capture_requests.get_nowait()
                    # Photo upload is slow (LLM); do it off the sensor loop so
                    # obstacle warnings keep working while we wait.
                    threading.Thread(target=self.describe_scene, daemon=True).start()
                except queue.Empty:
                    pass
                steps += 1
                time.sleep(period_s)
        finally:
            self.indicator.off()
            self.link.stop()


def build(fake: bool, image: Path | None):
    settings = load_pi_settings()
    if fake:
        camera = FakeCamera(image) if image else None
        return Glasses(settings, FakeDistanceSensor(), FakeClimateSensor(), FakeIndicator(), FakeSpeaker(), camera)

    from .hardware import Dht22Sensor, EspeakSpeaker, LedIndicator, PiCamera, Vl53l0xSensor

    camera = FakeCamera(image) if image else PiCamera()
    return Glasses(settings, Vl53l0xSensor(), Dht22Sensor(), LedIndicator(17), EspeakSpeaker(), camera)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m glasses")
    parser.add_argument("--fake", action="store_true", help="use fake sensors (no Pi needed)")
    parser.add_argument("--image", type=Path, help="send this photo instead of using the camera")
    parser.add_argument("--steps", type=int, help="stop after this many loop steps (for demos)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    glasses = build(args.fake, args.image)

    def keyboard():  # Enter = capture button, until a GPIO button is added
        for _ in sys.stdin:
            glasses.capture_requests.put("button")

    threading.Thread(target=keyboard, daemon=True).start()
    print("Running. Press Enter to describe the scene, Ctrl+C to stop.")
    try:
        glasses.run(max_steps=args.steps)
    except KeyboardInterrupt:
        print("\nBye.")

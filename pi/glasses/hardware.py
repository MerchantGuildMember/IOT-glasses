"""Hardware abstraction layer.

The rest of the code talks to small interfaces (DistanceSensor, Indicator,
ClimateSensor, Speaker, Camera), never to a library directly. Each one has:

- a real version that imports the Pi library *inside* __init__, so this file
  can be imported on Windows or in tests where those libraries do not exist;
- a fake version for tests and for `--fake` runs without the Pi.

This is why the project can be tested before anything is wired up.
"""

from __future__ import annotations

import random
import shutil
import subprocess
import time
from pathlib import Path
from typing import Iterable, Protocol

# ---------- Interfaces ----------


class DistanceSensor(Protocol):
    def read_mm(self) -> int | None: ...


class ClimateSensor(Protocol):
    def read(self) -> tuple[float | None, float | None]:  # (temperature C, humidity %)
        ...


class Indicator(Protocol):
    def set_level(self, level: str) -> None: ...
    def off(self) -> None: ...


class Speaker(Protocol):
    def say(self, text: str) -> None: ...


class Camera(Protocol):
    def capture(self, folder: Path) -> Path: ...


# ---------- Real hardware ----------


class Vl53l0xSensor:
    """VL53L0X time-of-flight sensor on I2C (address 0x29). See WIRING.md."""

    def __init__(self):
        import adafruit_vl53l0x
        import board
        import busio

        self._sensor = adafruit_vl53l0x.VL53L0X(busio.I2C(board.SCL, board.SDA))
        # 33 ms per reading = about 30 readings a second, the sensor's default accuracy.
        self._sensor.measurement_timing_budget = 33000

    def read_mm(self) -> int | None:
        try:
            return int(self._sensor.range)
        except OSError:  # I2C glitch, e.g. a loose jumper wire
            return None


class Dht22Sensor:
    """DHT22 / AM2302 on GPIO4 (physical pin 7). Failed reads are normal; we return None."""

    def __init__(self, pin_name: str = "D4"):
        import adafruit_dht
        import board

        self._sensor = adafruit_dht.DHT22(getattr(board, pin_name))

    def read(self) -> tuple[float | None, float | None]:
        try:
            return self._sensor.temperature, self._sensor.humidity
        except RuntimeError:
            return None, None


class LedIndicator:
    """One LED on a GPIO pin: off = clear, blinking = caution, solid = danger."""

    def __init__(self, gpio_pin: int = 17):
        from gpiozero import LED

        self._led = LED(gpio_pin)
        self._level = "clear"

    def set_level(self, level: str) -> None:
        if level == self._level:
            return
        self._level = level
        if level == "danger":
            self._led.on()
        elif level == "caution":
            self._led.blink(on_time=0.2, off_time=0.2)  # gpiozero blinks in a background thread
        else:
            self._led.off()

    def off(self) -> None:
        self._led.off()


class EspeakSpeaker:
    """Text to speech with espeak-ng through the 3.5 mm jack or the I2S amp."""

    def say(self, text: str) -> None:
        if not text:
            return
        if shutil.which("espeak-ng") is None:
            print("[speaker] espeak-ng not installed, would say:", text)
            return
        # Arguments are passed as a list (no shell), so text from the server or
        # LLM can never be run as a command (no command injection).
        subprocess.run(["espeak-ng", "-s", "150", "--", text[:500]], check=False)


class PiCamera:
    """Pi Camera Module via rpicam-still, or a USB webcam via fswebcam."""

    def capture(self, folder: Path) -> Path:
        folder.mkdir(exist_ok=True)
        path = folder / f"capture_{int(time.time())}.jpg"
        if shutil.which("rpicam-still"):
            result = subprocess.run(
                ["rpicam-still", "-n", "-t", "500", "--width", "1280", "--height", "960", "-o", str(path)],
                capture_output=True,
            )
            if result.returncode == 0 and path.exists():
                return path
        if shutil.which("fswebcam"):
            result = subprocess.run(["fswebcam", "-r", "1280x720", "--no-banner", str(path)], capture_output=True)
            if result.returncode == 0 and path.exists():
                return path
        raise RuntimeError("No camera found. Use --image <file> or install fswebcam for a USB webcam.")


# ---------- Fakes (tests and --fake mode) ----------


class FakeDistanceSensor:
    """Plays back a list of readings, then repeats the last one.

    The default script is someone walking towards a wall with realistic
    noise and the odd 8190 "out of range" glitch, like the real sensor.
    """

    def __init__(self, readings: Iterable[int | None] | None = None, seed: int = 1):
        if readings is None:
            rng = random.Random(seed)
            walk = [max(40, 1800 - i * 25 + rng.randint(-30, 30)) for i in range(70)]
            walk[10] = 8190
            walk[30] = 0
            readings = [8190] * 10 + walk + [8190] * 20
        self._readings = list(readings)
        self._index = 0

    def read_mm(self) -> int | None:
        if not self._readings:
            return None
        value = self._readings[min(self._index, len(self._readings) - 1)]
        self._index += 1
        return value


class FakeClimateSensor:
    def __init__(self, temperature: float = 21.5, humidity: float = 45.0):
        self.temperature = temperature
        self.humidity = humidity

    def read(self) -> tuple[float | None, float | None]:
        return self.temperature, self.humidity


class FakeIndicator:
    def __init__(self):
        self.levels: list[str] = []

    def set_level(self, level: str) -> None:
        if not self.levels or self.levels[-1] != level:
            self.levels.append(level)
            print(f"[led] {level}")

    def off(self) -> None:
        self.set_level("clear")


class FakeSpeaker:
    def __init__(self):
        self.said: list[str] = []

    def say(self, text: str) -> None:
        self.said.append(text)
        print(f"[speaker] {text}")


class FakeCamera:
    def __init__(self, image: Path):
        self.image = image

    def capture(self, folder: Path) -> Path:
        return self.image

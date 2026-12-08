# Wiring guide (Raspberry Pi 4)

**Turn the Pi off before wiring.** Use the breadboard and jumper wires.
Pin numbers below are *physical* pin numbers: pin 1 is the corner pin nearest the SD card, marked with a square pad.
Pin 1 is on the inside row and pin 2 is on the edge row. Odd numbers continue down the inside row, even numbers down the edge.

```
        3V3  (1) (2)  5V
 SDA  GPIO2  (3) (4)  5V
 SCL  GPIO3  (5) (6)  GND
      GPIO4  (7) (8)
        GND  (9) (10)
     GPIO17 (11) (12) GPIO18
             ...
        3V3 (17) ...
```

All the sensors below run on **3.3 V**, so you don't need the logic level converter.

## 1. VL53L0X distance sensor (start with one)

| Sensor pin | Pi pin |
|---|---|
| VIN | 1 (3.3 V) |
| GND | 6 (GND) |
| SDA | 3 (GPIO2) |
| SCL | 5 (GPIO3) |

Leave the other pins (XSHUT, GPIO1) unconnected for now. You only need XSHUT later, when you add the second sensor.

Check that it's detected: `sudo raspi-config` → Interface Options → I2C → Enable, reboot, then run
`i2cdetect -y 1`. You should see **29** in the grid.

## 2. LED (proximity alert)

GPIO17 (pin 11) → **220–330 Ω resistor** → LED long leg. LED short leg → GND (pin 9).
The resistor stops the LED from burning out. If your PiHut LED kit didn't include resistors, any value from 220 Ω to 1 kΩ works.

## 3. DHT22 / AM2302 (temperature and humidity)

| Sensor | Pi pin |
|---|---|
| + / VCC (red wire on the AM2302) | 17 (3.3 V) |
| out / data (yellow) | 7 (GPIO4) |
| − / GND (black) | 9 or any GND |

If yours is the bare 4-pin DHT22 without a small board, also put a 10 kΩ resistor between data and 3.3 V. The AM2302 already has one built in.

## 4. Sound

**Easiest, for today:** plug earphones or any powered speaker into the Pi's 3.5 mm jack, then run
`sudo apt install espeak-ng` and `python speak.py`.

**Optional, later: MAX98357A amp with the small speaker**

| Amp pin | Pi pin |
|---|---|
| VIN | 2 (5 V) |
| GND | 14 (GND) |
| BCLK | 12 (GPIO18) |
| LRC | 35 (GPIO19) |
| DIN | 40 (GPIO21) |

Connect the speaker to the amp's + and − terminals. Then edit `/boot/firmware/config.txt`: change `dtparam=audio=on` to `#dtparam=audio=on`, add `dtoverlay=max98357a`, and reboot.

## 5. Camera

The OV2640/OV5640 boards with a flat cable are built for ESP32 or Arduino, so they **won't plug into the Pi's camera port**.
Options:
- a Raspberry Pi Camera Module (v2 or v3), which `rpicam-still` picks up
- any USB webcam (`sudo apt install fswebcam`)
- for the demo: `python -m glasses --image some_photo.jpg`

## Software setup on the Pi (once)

```bash
cd ~/IOT-glasses/pi
python3 -m venv --system-site-packages .venv   # system packages give you gpiozero
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # then edit SERVER_URL, DEVICE_TOKEN and the MQTT settings
chmod 600 .env          # only your user can read the secrets
python -m glasses --fake --steps 120   # runs the full program with fake sensors
```

Fritzing: the sketch of this wiring is in `docs/fritzing/` (see [Fritzing sketch](#fritzing-sketch) below).

## First run checklist (when the Pi is wired up)

Do these in order. Each step tests one thing, so if something breaks you know where.

1. **Pi security first.** `passwd` (change the default password), set up SSH keys,
   `sudo apt update && sudo apt full-upgrade -y`.
2. **I2C sees the ToF sensor.** `i2cdetect -y 1` shows `29`. If not: check VIN/GND/SDA/SCL and that I2C is enabled.
3. **Distance readings make sense.** `python distance_alert.py`. Hold your hand at about 20 cm, then 50 cm: the
   numbers should follow. `8190` means nothing in range (normal when pointing at open space). The LED lights under 50 cm.
4. **Speaker.** `python speak.py "test"`.
5. **DHT22.** `python dht_monitor.py`. One failed read now and then is normal.
6. **Unit tests on the Pi.** `pip install pytest && pytest` (in `pi/`). All should pass, same as on the PC.
7. **Fake mode, then real mode, offline.** `python -m glasses --fake --steps 120`, then `python -m glasses`.
   Walk towards a wall: LED blinks (caution), then stays on and it says "Stop" (danger).
8. **Server on your PC first.** Run the server (see README), set `SERVER_URL=http://<PC IP>:8000` and
   `ALLOW_INSECURE_HTTP=1` in `pi/.env`, press Enter on the Pi, check the photo on the dashboard.
9. **Full setup.** After [docs/DEPLOY.md](../docs/DEPLOY.md): `SERVER_URL=https://<your domain>`, remove
   `ALLOW_INSECURE_HTTP`, set `MQTT_HOST` and the Pi's MQTT password. The dashboard should show
   the device as **online**, live distance, and alerts. Try "Say it" and "Ask glasses to look".
10. **Start at boot.** Install `deploy/systemd/glasses-pi.service` and reboot.

## Fritzing sketch

The sketch of this wiring is [docs/fritzing/smart-glasses.fzz](../docs/fritzing/smart-glasses.fzz)
(open it with Fritzing 1.0 or later). It shows the Raspberry Pi 4, the VL53L0X, the DHT22, the LED with
its 220 Ω resistor, and the MAX98357A amp with the speaker, all wired to the pins in the tables above.
Wire colours: red power, black GND, blue SDA, yellow SCL, orange LED, green data.
The breadboard view is also saved as [an image](../docs/fritzing/smart-glasses-breadboard.png).

The VL53L0X and MAX98357A parts are from the [Adafruit Fritzing library](https://github.com/adafruit/Fritzing-Library)
(CC BY-SA) and are bundled inside the `.fzz`, so nothing else needs installing. They look like the Adafruit
boards; the pins and wiring are the same on the generic boards. The camera is not drawn: it plugs into
the camera port or a USB port, not the GPIO header.

The schematic view starts unrouted: Fritzing shows the connections as dashed lines, which you can
route with *Routing > Autoroute* if you want a schematic image too.

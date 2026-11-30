# Architecture

## Overview

```mermaid
flowchart LR
    subgraph Pi["Raspberry Pi 4 (the glasses)"]
        TOF[VL53L0X distance<br/>I2C 0x29] --> DET[Obstacle detection<br/>median filter + time to collision]
        DET --> LED[Alert LED<br/>GPIO17]
        DET --> SPK[Speaker<br/>espeak-ng]
        DHT[DHT22 temp/humidity<br/>GPIO4]
        BTN[Capture: Enter key<br/>or carer command] --> CAM[Camera]
    end

    subgraph AWS["AWS EC2 · glasses.example.com · encrypted EBS disk"]
        NGX[Nginx<br/>TLS 1.2+ on 443] --> APP[FastAPI app<br/>127.0.0.1:8000]
        MQ[(Mosquitto broker<br/>TLS on 8883<br/>passwords + ACL)]
        APP <--> MQ
        APP --> DB[(SQLite<br/>hashed passwords<br/>Fernet-encrypted photos<br/>and descriptions)]
    end

    LLM[LLM<br/>Claude API or LM Studio]
    CARER([Carer's browser])

    DET -- "MQTT/TLS: readings, alerts, status" --> MQ
    DHT -- "MQTT/TLS: readings" --> MQ
    MQ -- "MQTT/TLS: say / capture commands" --> SPK
    CAM -- "HTTPS + device token: photo" --> NGX
    APP -- "HTTPS: image" --> LLM
    CARER -- "HTTPS + login + CSRF" --> NGX
```

## Data flows

| Flow | Path | Protocol | How it is secured |
|---|---|---|---|
| Sensor readings | Pi → Mosquitto → FastAPI → SQLite | MQTT over TLS | Pi's own broker login, ACL limits it to `glasses/<its id>/…`, server validates every message |
| Obstacle alerts | Pi → Mosquitto → FastAPI → SQLite | MQTT over TLS | same as readings; worked out on the Pi so warnings still work offline |
| Online / offline | Pi → Mosquitto (retained, last will) → FastAPI | MQTT over TLS | broker publishes "offline" if the Pi vanishes |
| Commands (say, capture) | Carer → FastAPI → Mosquitto → Pi | HTTPS, then MQTT/TLS | login + CSRF on the dashboard; only the server account may write `commands`; Pi accepts only two exact command shapes |
| Photo | Pi → Nginx → FastAPI | HTTPS | secret device token, size limit, real file type check, stored encrypted |
| Description | FastAPI → LLM → FastAPI → Pi | HTTPS | API key only on the server; returned in the upload response and stored encrypted |
| Dashboard | Browser ↔ Nginx ↔ FastAPI | HTTPS | login, hashed passwords, lockout, CSRF, strict security headers |

## Why these choices

- **MQTT for small, frequent data, HTTPS for photos.** MQTT is built for
  many tiny messages from devices on flaky networks (keep-alive, QoS 1,
  last will). A 1 MB photo fits better in one HTTPS upload.
- **Obstacle detection on the Pi, not the server.** A warning that needs a
  round trip to AWS would be late, and would stop if Wi-Fi drops. The Pi
  only *reports* alerts; it does not need the server to raise them.
- **SQLite.** One file on the server, no database port open to the network,
  easy to back up. It is enough for one carer and a few devices.
- **One EC2 instance.** Nginx, FastAPI and Mosquitto on the same machine keep
  costs at free tier. FastAPI listens only on 127.0.0.1, so the outside
  world can reach it only through Nginx.

## Code map

| File | Job |
|---|---|
| `server/app/main.py` | Routes: login, dashboard, APIs, device upload |
| `server/app/config.py` | Reads and checks all settings and secrets |
| `server/app/passwords.py` | scrypt password hashing |
| `server/app/crypto.py` | Fernet encryption at rest |
| `server/app/db.py` | SQLite tables and queries |
| `server/app/storage.py` | Encrypted photo + description storage |
| `server/app/security.py` | Headers, login limiter, CSRF, file type check |
| `server/app/messages.py` | MQTT topics and message validation |
| `server/app/pubsub.py` | Server's MQTT connection |
| `pi/glasses/processing.py` | Filter, closing speed, alert levels |
| `pi/glasses/hardware.py` | Real and fake sensors, LED, speaker, camera |
| `pi/glasses/link.py` | Pi's MQTT connection and HTTPS upload |
| `pi/glasses/app.py` | Main loop on the glasses |
| `deploy/` | Nginx, Mosquitto, systemd configs for AWS |

## Hardware

Wiring and a Fritzing checklist are in [pi/WIRING.md](../pi/WIRING.md).

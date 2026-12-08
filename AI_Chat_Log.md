# AI Chat Log

Module: IoT (Software Development), I-CA. AI policy for this assessment: **Open Use**
(generative AI allowed for any purpose, must be acknowledged).

Tool: Claude (Anthropic), used through Claude Code with access to this repository.

## Earlier sessions

### 11 November 2026 (before checkpoint 2)

**What I asked for.** Check my component list against the smart glasses idea, explain the I-CA brief and
how my idea fits it, then write a first working version for the checkpoint.

**What the AI produced.**
- An analysis of my parts for the Pi 4: the OV2640/OV5640 camera boards are made for ESP32/Arduino and
  will not plug into the Pi's camera port, the two VL53L0X sensors share I2C address 0x29 (XSHUT is needed
  for the second one), and the AM2302 is the same sensor as the DHT22.
- A summary of the brief and a plan: a carer dashboard fed by the glasses, photo upload over HTTPS and
  sensor data over pub-sub.
- First code: FastAPI login and dashboard with `/api/capture`, an LLM module (LM Studio or Claude API),
  Pi test scripts (`speak.py`, `distance_alert.py`, `dht_monitor.py`), the first `WIRING.md`, and an
  image-only mode (`LLM_BACKEND=none`) because I had no paid API key yet.
- A checkpoint-2 version with SQLite, an MQTT listener and Docker files, plus a setup guide, an explainer
  page and a quiz. These came as patch files because the AI could not push to GitHub then. I did not apply
  them as they were; the 30 November session rebuilt those parts in smaller, tested branches.

- A set of Pi reference notes (how to find the Pi on the network, share the laptop's connection over
  ethernet, fix the clock when the college network blocks time sync, reset a lost password) and a script
  that finds the Pi's IP address.

**What I changed / checked.** Set up the Pi myself (network sharing, clock fix at college) and tried the
scripts on it.

## Session: 30 November 2026

**What I asked for.** Take the existing prototype (photo upload, dashboard, Pi scripts) as close to the
brief as possible: pub-sub, database, security for data in transit and at rest, AWS deployment configs,
and tests that run without the Pi, since my hardware was not connected yet. I asked for a separate git
branch for each feature, fix and set of tests, with small commits following the Chris Beams rules.
I chose MQTT with Mosquitto as the pub-sub service.

**What the AI produced** (each item is its own branch, merged into `develop`):

| Branch | What it did |
|---|---|
| `feature/server-settings` | `config.py` that refuses missing, example or short secrets; app factory `create_app()` |
| `fix/llm-backend-default` | LLM backend defaulted to "local" in code but "none" in `.env.example` |
| `feature/hashed-passwords` | SQLite users table, scrypt hashing, `python -m app.manage add-user` |
| `feature/encrypted-storage` | Fernet encryption for photos and descriptions; captures, readings, alerts tables |
| `feature/security-hardening` | Security headers + CSP, CSRF tokens, POST logout, login lockout, magic-byte image check |
| `test/server-security` | Tests for settings, hashing, encryption, login, CSRF, lockout, uploads |
| `feature/pi-obstacle-detection` | Hardware abstraction with fake sensors; median filter, closing speed, time to collision, alert hysteresis |
| `test/pi-obstacle-detection` | Tests for the filter, predictor and alert levels |
| `fix/stale-obstacle-when-far` | Readings beyond 2 m did not clear the old obstacle (found while writing tests) |
| `feature/mqtt-pubsub` | Topics, strict message validation, server MQTT bridge over TLS, command endpoints |
| `test/server-pubsub` | Tests for message validation, topic isolation and commands |
| `feature/dashboard-live-data` | Live readings, alerts, chart, "Say it" and "Ask glasses to look" |
| `feature/pi-mqtt-client` | Pi settings, MQTT client with last will, safe command parsing, main program with `--fake` |
| `test/pi-link-and-app` | Tests for Pi config, commands and the whole loop with fake hardware |
| `fix/first-climate-reading-delay` | First temperature reading waited 10 s after boot (found by a test) |
| `fix/speak-option-injection` | Text starting with "-" was read as an espeak-ng option |
| `feature/aws-deploy-configs` | Nginx, Mosquitto (TLS + ACL), systemd units, deployment guide |
| `docs/architecture-and-security` | Architecture diagram, security write-up, wiring first-run checklist, this log |
| `claude/project-thread-ddz7gd` | Photo upload rate limit (1/s, one LLM call at a time, 500/day) and a per-IP login cap, to protect the LLM credit |

**How I checked it.** Ran both test suites (server and Pi) and the glasses program in `--fake` mode.
Hardware steps are in `pi/WIRING.md` and still need testing on the real Pi.

**What I still need to do myself.** Wire and test the hardware, deploy to AWS on my domain, make the
Fritzing sketch, record the screencast, fill in the AI usage cover sheet.

## Session: 7 December 2026

**What I asked for.** Get the repository ready to submit: the Claude API as the default LLM (I am paying
for the API), an architecture diagram and a Fritzing sketch, the repository link in the README, this log,
and a check for the things that give a mark of zero (leaked secrets, default server configs, endpoints
without a login, unprotected data). A separate AI session moved the AWS deploy to Docker Compose with
Nginx and Mosquitto.

**What the AI produced** (each item is its own commit):

| Commit | What it did |
|---|---|
| Use the Claude API as the default LLM backend | `LLM_BACKEND` defaults to `claude`; the server will not start without `ANTHROPIC_API_KEY` |
| Turn on secure-only cookies by default | `HTTPS_ONLY` was off unless set, and was missing from `.env.example`, so a server copied from the example sent the login cookie over plain HTTP |
| Add a Fritzing sketch of the wiring | `docs/fritzing/smart-glasses.fzz` with the Pi 4, VL53L0X, DHT22, LED + resistor, MAX98357A and speaker |
| Update the architecture diagram for Docker Compose | Redrawn diagram, also as PNG and SVG |
| Update the docs for the Docker Compose deploy | README and security write-up describe the containers |
| Link the repository and submission files in the README | Repository, live site, diagram and sketch links |

**Security check the AI did.** Searched the whole git history (every branch) for API keys, tokens,
private keys, certificates, `.env` and database files: none were ever committed. Checked that every
route except `/login` needs a login (the Pi's upload needs the device token), that the Nginx and
Mosquitto configs replace the defaults, and that data is encrypted in transit (HTTPS, MQTT over TLS)
and at rest (Fernet, encrypted EBS disk). The only problem found was the cookie setting above.

**AWS deployment (same day, separate session).** I asked for a production deployment on AWS that meets
the brief: Nginx in front of the app, a self-hosted Mosquitto broker over TLS, Docker Compose, HTTPS on my
own domain, and no default configurations or committed secrets. The AI produced `docker-compose.yml`, the
app `Dockerfile`, a custom Nginx configuration, the Mosquitto TLS configuration, a certificate renewal hook
and the step-by-step runbook in `docs/DEPLOY.md`. It tested the full stack locally with a test certificate
before I deployed it.

## Session: 8 December 2026 (deployment and hardware)

**What I asked for.** Step-by-step guidance while I deployed the server to AWS and connected the Pi, help
diagnosing the problems I hit along the way, and a script for the screencast.

**What I did, with the AI guiding.**
- Launched the EC2 instance (Ubuntu 24.04, encrypted disk, a security group allowing only SSH from my IP,
  HTTP, HTTPS and MQTT over TLS), attached an Elastic IP, and added the `glasses.ksander.org` DNS record
  in Cloudflare with the proxy turned off so MQTT on port 8883 reaches the server.
- Installed Docker, generated fresh secrets on the server, created the MQTT accounts, obtained the
  Let's Encrypt certificate and started the containers.
- Wired the VL53L0X distance sensor, the LED with its resistor, the AM2302 temperature and humidity
  sensor and the Pi Camera Module 3, with the AI explaining breadboard rows, resistor colour codes and
  which of my parts would not work with the Pi (the ESP32 camera boards, the unsoldered amplifier).
- Moved the Pi's settings from my old local setup to the live server.

**Problems found and fixed.**
- `main` was missing the deploy files, which had only been merged into `develop`. The AI opened a PR that
  brought `main` up to date and resolved the conflicts (PR #6).
- Multi-line pastes were mangled by my SSH terminal, so the AI switched to one-line commands.
- The Pi's old `.env` used outdated setting names and a wrong device name, so it never connected to MQTT.
- The server's MQTT password did not match the broker's, which the broker log showed as "not authorised".
  The AI gave a command that copies the password from the settings file into the broker without retyping it.

**How I checked it.** Logged in on https://glasses.ksander.org, took a photo with the Pi camera and got
the Claude description on the dashboard, watched the device go online and the distance and obstacle alert
update live, and ran the security checks shown in the screencast (HTTP redirect, 401 without login, MQTT
refused without a password, port 1883 closed).

**Known gaps.** The AM2302 readings do not come through yet, and the amplifier and speaker are not
connected (speech uses the Pi's audio jack). The AI also drafted the screencast script, which I adapted
to what my prototype actually does.

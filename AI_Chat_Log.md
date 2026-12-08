# AI Chat Log

Module: IoT (Software Development), I-CA. AI policy for this assessment: **Open Use**
(generative AI allowed for any purpose, must be acknowledged).

Tool: Claude (Anthropic), used through Claude Code with access to this repository.

## Earlier sessions

_Add the entries from the earlier check-up log here (date, what I asked, what the AI produced, what I changed)._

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

**What I learned / can explain.** _Fill in after going through the study guide: e.g. why scrypt and a
salt, how the MQTT ACL `%u` pattern isolates devices, why obstacle detection runs on the Pi._

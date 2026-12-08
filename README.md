# IOT-glasses: Smart Glasses for visually impaired users

Press a button, and the glasses take a photo of what is in front of you. An LLM turns the photo into a short description, and a speaker reads it out loud.
A distance (time-of-flight) sensor warns about obstacles and predicts collisions, worked out on the Pi itself.
A carer can log in to a web dashboard to see the latest image, what the LLM said, live sensor readings and alerts,
and can send a spoken message to the wearer. The Pi and the server talk through an MQTT broker (Mosquitto) over TLS.

DkIT Software Development, IoT I-CA. Platform: **Raspberry Pi 4**.

- **Repository:** https://github.com/MerchantGuildMember/IOT-glasses
- **Live dashboard:** https://glasses.ksander.org (login required)
- **Screencast:** https://youtu.be/PPRQWzO6Rts
- **Architecture diagram:** [docs/architecture.png](docs/architecture.png) (explained in [docs/architecture.md](docs/architecture.md))
- **Fritzing sketch:** [docs/fritzing/smart-glasses.fzz](docs/fritzing/smart-glasses.fzz) ([breadboard view as an image](docs/fritzing/smart-glasses-breadboard.png))

## Repo layout

| Folder | What's in it |
|---|---|
| `server/` | FastAPI web app: login, dashboard, MQTT bridge, encrypted storage, and the `/api/capture` endpoint the Pi calls |
| `pi/glasses/` | The program that runs on the glasses (`python -m glasses`) |
| `pi/*.py` | Small scripts to test each piece of hardware on its own, plus [WIRING.md](pi/WIRING.md) |
| `docker-compose.yml`, `deploy/` | The cloud side: nginx, app and Mosquitto containers and their configs (plus a systemd unit to start the Pi program at boot) |
| `docs/` | [Architecture](docs/architecture.md), [Security](docs/security.md), [Deploying to AWS](docs/DEPLOY.md), [Fritzing sketch](docs/fritzing/) |

## Run the server (on your PC)

```bash
cd server
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # then fill in the secrets (Linux/Mac: cp); set HTTPS_ONLY=0 for local http
python -m app.manage add-user carer     # create a dashboard login (hidden password prompt)
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open http://localhost:8000 and log in with that user. Leave `MQTT_HOST` empty to run without the broker.

## Tests (no hardware needed)

```bash
cd server && pip install -r requirements-dev.txt && pytest      # 90 tests
cd pi && pip install pytest python-dotenv && pytest             # 53 tests
```

The Pi code talks to hardware through small interfaces with fake versions, so
`python -m glasses --fake` runs the whole glasses program on a laptop.

### Choosing the LLM

- **Claude API (default):** `LLM_BACKEND=claude`. Put your key in `ANTHROPIC_API_KEY` in `server/.env`
  (create one at https://console.anthropic.com). You pay per photo. `CLAUDE_MODEL` defaults to
  `claude-opus-5-5`; `claude-haiku-5-5` is much cheaper. The server refuses to start without the key.
- **Free, local:** install a vision model in LM Studio (for example Gemma 3 4B or Qwen2.5-VL 7B), then start its local server (Developer tab → Start server).
  Set `LLM_BACKEND=local` and `LOCAL_LLM_MODEL` to the model name LM Studio shows.
- **None (image only):** set `LLM_BACKEND=none`. The Pi's photo shows up on the dashboard, and no description is generated.

## Run on the Pi

See [pi/WIRING.md](pi/WIRING.md) for wiring and setup. Then:

```bash
python speak.py "Hello"                          # test the speaker
python distance_alert.py                         # live distance + LED alert
python dht_monitor.py                            # temperature and humidity
python -m glasses                                # the full glasses program
python -m glasses --image test.jpg               # same, with a saved photo instead of a camera
```

## Deploy

See [docs/DEPLOY.md](docs/DEPLOY.md) for AWS: one EC2 instance running nginx, the app and Mosquitto with Docker Compose, on a custom HTTPS domain.

## Security

Summary (details in [docs/security.md](docs/security.md)):

- Secrets live only in git-ignored `.env` files; the server will not start with missing, example or short secrets.
- Every dashboard page and API needs a login. Passwords are scrypt-hashed; logins are rate-limited and CSRF-protected.
- The device endpoint needs a secret device token; uploads are size- and type-checked.
- Photos and descriptions are encrypted at rest (Fernet); the EBS disk is encrypted too.
- The app container runs as a non-root user on a private network with no published port; only nginx and Mosquitto face the internet.
- HTTPS everywhere (Nginx, TLS 1.2+), MQTT over TLS with per-device logins and topic ACLs.
- The interactive API docs (`/docs`) are turned off.

## AI use

AI was used in this project (allowed under the module's Open Use policy). See [AI_Chat_Log.md](AI_Chat_Log.md).

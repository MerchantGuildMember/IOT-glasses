# Security

The brief gives a mark of zero for leaked secret keys, default server
configs, or endpoints without a login. This page lists how each part of the
system is protected, and the known gaps.

## Data in transit (moving between parts)

| Link | Protection |
|---|---|
| Browser ↔ server | HTTPS via Nginx, TLS 1.2+ only, Let's Encrypt certificate, HSTS so the browser never falls back to HTTP |
| Pi → server (photos) | HTTPS; the Pi refuses an `http://` server address unless `ALLOW_INSECURE_HTTP=1` is set for home testing; `requests` verifies the certificate |
| Pi ↔ broker, server ↔ broker | MQTT over TLS on port 8883; clients verify the broker's certificate and hostname; plain port 1883 is never opened |
| Server → LLM | HTTPS to the Claude API (the default); the API key lives only in the server's `.env`. LM Studio on the local machine is an offline alternative |

## Data at rest (stored)

| Data | Protection |
|---|---|
| Dashboard passwords | Never stored. scrypt hash with a random 16-byte salt per user |
| Photos | Fernet-encrypted files (AES + HMAC) with random names, mode 600 |
| LLM descriptions | Fernet-encrypted in the database |
| Database file | Mode 600, in a Docker volume only the app container mounts, owned by its non-root user |
| Whole disk | EBS volume encryption turned on when creating the EC2 instance |
| Secrets (`.env`) | Mode 600, git-ignored, only on the server or Pi |

Sensor readings (distance, temperature, humidity) and alerts are stored in
plain columns so they can be charted and queried. They are not personal
on their own, and they are still covered by the disk encryption.

## Access to each part

- **Web server.** Every page and API except `/login` needs a session login
  (tests check each one returns 401). Sessions are signed cookies,
  `HttpOnly`, `SameSite=Strict`, `Secure` (HTTPS_ONLY is on unless turned off for local testing), 8 hour
  lifetime, and a fresh session is started at login. Five wrong passwords
  lock that IP + username out for five minutes, and twenty wrong passwords
  from one IP (any usernames) lock that IP out, plus an Nginx rate limit.
  The error never says whether the username exists. FastAPI's `/docs` are
  off.
- **Forms and buttons.** CSRF tokens on login, logout and the command
  buttons. Logout is POST only.
- **Browser hardening.** Content-Security-Policy allows scripts only from
  our own site (no inline scripts), no framing (clickjacking), no MIME
  sniffing, no referrer. Server text is shown with `textContent`.
- **Device upload.** Needs the secret `X-Device-Token` (compared in
  constant time). Size limit, and the file's magic bytes must match JPEG or
  PNG. The uploaded filename is never used. Each photo costs LLM credit,
  so uploads are rate-limited: one per second, one LLM call at a time, and
  500 per 24 hours (all configurable). The limit is checked after the token,
  so strangers cannot use up the real glasses' quota.
- **Communication channels (MQTT).** No anonymous clients. Each Pi has its
  own username (its device id) and password, and the ACL uses
  `pattern ... glasses/%u/...` so it can only use its own topics. Only the
  `server` account may send commands. Device ids may not contain MQTT
  wildcards. Every message is size-capped and validated (strict schema,
  realistic value ranges) before storage; bad ones are dropped and logged.
- **Database.** SQLite file, no network port. All queries use placeholders
  (no SQL injection). CHECK constraints as a second line of defence.
- **The IoT device.** Change the default Pi password, SSH keys only, keep
  the OS updated. The Pi holds only its own token and MQTT password, never
  the LLM API key. Commands from the broker are untrusted: only two exact
  command shapes are accepted, text is length-limited and cleaned, and
  nothing is passed to a shell (`subprocess` with a list, and `--` before
  text given to espeak-ng).
- **Server machine.** Security group opens only 22 (from my IP), 80, 443
  and 8883. The app runs in a container as a non-root user with a read-only
  filesystem and no Linux capabilities, on a private Docker network with no
  published port; only nginx (80/443) and Mosquitto (8883) are exposed.
  Nginx uses our own config instead of the image's default site, closes
  connections that don't ask for our domain, and hides its version.

## Secrets

All secrets come from `.env` files (git-ignored) and are checked at start:
the server refuses to start if one is missing, still the example value, or
too short. With the Claude backend (the default) it also refuses to start
without `ANTHROPIC_API_KEY`. `Settings` hides secrets from logs. LLM errors
are logged on the server but not shown on the dashboard. The git history
was checked for keys, tokens, certificates and `.env` files before
submission; none were ever committed.

## Known issues and limits

- The login and upload limiters live in memory, so they reset if the
  server restarts. The Anthropic console's spend limit is the final cap.
- One device token is shared by all devices of this server; per-device
  tokens would be better with many glasses.
- Readings are not encrypted at the field level (see above).
- If the Pi is stolen, its `.env` holds its token and MQTT password. The ACL
  limits the damage to that device's own topics; change both passwords to
  cut it off.
- Mosquitto has no per-client message rate limit; a misbehaving device
  could flood its own topics.

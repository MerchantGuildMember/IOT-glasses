# Deploying to AWS

The whole cloud side runs on one EC2 instance with Docker Compose:

| Container | Public port | Job |
|---|---|---|
| `nginx` | 80, 443 | HTTPS for the dashboard and the Pi's photo uploads; port 80 only redirects |
| `app` | none | FastAPI. Only nginx can reach it, over the private Docker network |
| `mosquitto` | 8883 | MQTT over TLS for the Pi. Plain MQTT (1883) is never opened |

The domain used below is **glasses.ksander.org**. The Let's Encrypt certificate
is used by both Nginx (HTTPS) and Mosquitto (MQTT over TLS), and certbot renews it
automatically.

Nothing secret is in git. Secrets live in two git-ignored files on the server
(`./.env` and `server/.env`, mode 600) and in `/etc/iot-glasses/mosquitto`
(owned by the broker's user, mode 600).

## 1. DNS and the EC2 instance

1. EC2 → **Launch instance**
   - Name `iot-glasses`, AMI **Ubuntu Server 24.04 LTS**, type `t3.micro` (or `t3.small`).
   - Key pair: create one (`iot-glasses.pem`) and keep it safe. Password SSH logins stay off.
   - Storage: 16 GiB gp3, open **Advanced** and set **Encrypted = Yes**
     (encryption at rest for the whole disk, on top of the app's own Fernet encryption).
   - Security group `iot-glasses-sg`, inbound rules only:

     | Type | Port | Source | Why |
     |---|---|---|---|
     | SSH | 22 | **My IP** | admin only |
     | HTTP | 80 | 0.0.0.0/0 | redirect to HTTPS, certificate checks |
     | HTTPS | 443 | 0.0.0.0/0 | dashboard and photo uploads |
     | Custom TCP | 8883 | 0.0.0.0/0 | the Pi's MQTT over TLS |

     Do **not** open 8000 (the app) or 1883 (plain MQTT).
2. EC2 → **Elastic IPs** → Allocate → Associate it with the instance, so the
   address never changes, even after a stop and start.
3. At the registrar where `ksander.org` is managed, add a DNS record:
   **Type A, host `glasses`, value = the Elastic IP**, TTL 300.
   Check it from your PC: `nslookup glasses.ksander.org` must print the Elastic IP
   before you do step 4.
4. Billing → **Budgets** → create a monthly cost budget (for example $15) with an
   email alert, so keeping the site live after submission never surprises you.

## 2. Install Docker and certbot

```bash
ssh -i iot-glasses.pem ubuntu@glasses.ksander.org
sudo apt update && sudo apt upgrade -y
sudo apt install -y docker.io docker-compose-v2 certbot git ufw unattended-upgrades
sudo systemctl enable --now docker
sudo ufw allow OpenSSH && sudo ufw allow 80,443,8883/tcp && sudo ufw --force enable
sudo timedatectl set-timezone Europe/Dublin
```

## 3. Get the code and write the settings

```bash
sudo git clone https://github.com/MerchantGuildMember/IOT-glasses /opt/iot-glasses
sudo chown -R ubuntu:ubuntu /opt/iot-glasses
cd /opt/iot-glasses
cp .env.example .env && chmod 600 .env
nano .env                      # DOMAIN=glasses.ksander.org
cp server/.env.example server/.env && chmod 600 server/.env
nano server/.env
```

Fill in `server/.env`. Generate every secret fresh on the server, never reuse examples:

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"     # SESSION_SECRET, then again for DEVICE_TOKEN
python3 -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"   # DATA_ENCRYPTION_KEY
python3 -c "import secrets; print(secrets.token_hex(16))"     # MQTT_PASSWORD (server), then again for the Pi
```

```
SESSION_SECRET=<64 hex chars>
DEVICE_TOKEN=<64 hex chars, the same value goes in pi/.env>
DATA_ENCRYPTION_KEY=<44 chars>
LLM_BACKEND=claude
ANTHROPIC_API_KEY=<your key>
DEVICE_ID=glasses-01
MQTT_USERNAME=server
MQTT_PASSWORD=<server MQTT password>
```

`MQTT_HOST`, `MQTT_PORT`, `HTTPS_ONLY` and `DATA_DIR` are set by
`docker-compose.yml`, so they are not needed here. Keep a copy of
`DATA_ENCRYPTION_KEY` somewhere safe (a password manager): without it the stored
photos cannot be read.

## 4. MQTT passwords

The broker stores only hashes of the passwords. Use the two MQTT passwords you generated:

```bash
sudo mkdir -p /etc/iot-glasses/mosquitto
sudo docker run --rm -it -v /etc/iot-glasses/mosquitto:/m eclipse-mosquitto:2.1-alpine \
  mosquitto_passwd -c /m/passwd server          # type the server's MQTT password
sudo docker run --rm -it -v /etc/iot-glasses/mosquitto:/m eclipse-mosquitto:2.1-alpine \
  mosquitto_passwd /m/passwd glasses-01          # type the Pi's MQTT password
```

## 5. HTTPS certificate (Let's Encrypt)

Certbot briefly answers on port 80 itself, so Nginx is stopped for those few
seconds. The hooks are saved, so every automatic renewal does the same and then
copies the new certificate to Mosquitto.

```bash
sudo certbot certonly --standalone -d glasses.ksander.org \
  -m <your email> --agree-tos --no-eff-email \
  --pre-hook  "docker compose -f /opt/iot-glasses/docker-compose.yml stop nginx" \
  --post-hook "docker compose -f /opt/iot-glasses/docker-compose.yml start nginx" \
  --deploy-hook /opt/iot-glasses/deploy/install-mosquitto-files.sh
```

On this first run the post-hook prints an error, because nginx does not exist
yet. That is expected. Check that the hook copied the files:

```bash
sudo ls -l /etc/iot-glasses/mosquitto /etc/iot-glasses/mosquitto/certs
# acl, passwd, certs/fullchain.pem, certs/privkey.pem: all owned by 1883, mode 600
```

## 6. Start everything

```bash
cd /opt/iot-glasses
sudo docker compose up -d --build
sudo docker compose ps                     # three services, all "Up"
sudo docker compose logs -f                # Ctrl+C to stop watching
```

The mosquitto log should show `New client connected ... u'server'` and
`negotiated TLSv1.3`: the app is on the broker over TLS.

Create the carer login (the password is typed at a hidden prompt and only a hash is stored):

```bash
sudo docker compose exec app python -m app.manage add-user carer
```

Open https://glasses.ksander.org and log in. Then check renewal works:

```bash
sudo certbot renew --dry-run
```

The containers restart on their own after a crash or a reboot (`restart: unless-stopped`).

## 7. Check the security (good for the screencast)

From your PC (with `mosquitto-clients` installed; Windows users can run these on the EC2 host):

```bash
curl -I http://glasses.ksander.org            # 301 to https
curl -I https://glasses.ksander.org           # 303 to /login, one HSTS header, "Server: nginx" with no version
curl -kI https://<Elastic IP>                 # handshake refused: the bare IP gets nothing
curl https://glasses.ksander.org/api/state    # 401: login required

mosquitto_sub -h glasses.ksander.org -p 8883 -t '#'                                  # refused: not authorised
mosquitto_sub -h glasses.ksander.org -p 1883 -t '#'                                  # refused: port closed
mosquitto_sub -h glasses.ksander.org -p 8883 -u server -P '<pw>' -t 'glasses/+/readings' -v
mosquitto_pub -h glasses.ksander.org -p 8883 -u glasses-01 -P '<pw>' -t glasses/glasses-02/readings -m x   # never arrives: ACL
```

You can also check the TLS grade at https://www.ssllabs.com/ssltest/.

## 8. The Pi

In `pi/.env` on the Pi:

```
SERVER_URL=https://glasses.ksander.org
DEVICE_TOKEN=<same as server/.env>
DEVICE_ID=glasses-01
MQTT_HOST=glasses.ksander.org
MQTT_PORT=8883
MQTT_PASSWORD=<the Pi's MQTT password>
MQTT_CA_FILE=
```

`MQTT_CA_FILE` stays empty: the Let's Encrypt certificate is trusted by the Pi
already. If the Pi's clock is wrong (college network blocks NTP), TLS fails until
you set the date. Then follow [pi/WIRING.md](../pi/WIRING.md), and optionally
install `deploy/systemd/glasses-pi.service` so it starts on boot.

## Updating later

```bash
cd /opt/iot-glasses && git pull
sudo docker compose up -d --build
```

If `deploy/mosquitto/acl` changed, run `sudo ./deploy/install-mosquitto-files.sh` too.

## Backups

The database and encrypted photos are in the Docker volume `iot-glasses_app-data`.
An EBS snapshot of the instance's disk (EC2 → Volumes → Create snapshot) backs up everything.

## Troubleshooting

| Symptom | Fix |
|---|---|
| certbot: "Timeout during connect" | DNS not pointing at the Elastic IP yet, or port 80 closed in the security group |
| nginx keeps restarting, "cannot load certificate" | Step 5 not done, or `DOMAIN` in `./.env` does not match the certificate name |
| app log: `MQTT connect refused: Not authorized` | `MQTT_PASSWORD` in `server/.env` differs from the one given to `mosquitto_passwd server` |
| app exits with a settings error | A secret in `server/.env` is missing, too short, or still a placeholder; the message names it |
| Pi: `CERTIFICATE_VERIFY_FAILED` | Pi clock is wrong: `sudo date -s "YYYY-MM-DD HH:MM"` |

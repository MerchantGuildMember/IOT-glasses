# Deploying to AWS

This puts the FastAPI server, Nginx and the Mosquitto broker on one EC2
instance behind your own HTTPS domain. Replace `glasses.example.com` with
your domain in every command and in the files under `deploy/`.

## 1. Create the server

1. EC2 → Launch instance: **Ubuntu 24.04**, `t3.micro` (free tier is fine).
2. Storage: tick **Encrypted** on the EBS volume (encryption at rest for the
   whole disk, on top of the app's own Fernet encryption).
3. Key pair: create one and keep the `.pem` file safe. Password SSH logins stay off.
4. Security group (the cloud firewall). Inbound rules only:

   | Port | From | Why |
   |---|---|---|
   | 22 (SSH) | **My IP** only | admin |
   | 80 (HTTP) | Anywhere | only redirects to HTTPS + certificate renewal |
   | 443 (HTTPS) | Anywhere | dashboard and photo uploads |
   | 8883 (MQTT over TLS) | Anywhere | the Pi's pub-sub connection |

   Do **not** open 8000 (the app) or 1883 (plain MQTT).
5. Allocate an **Elastic IP** and attach it, so the address never changes.
6. At your domain registrar (or Route 53), add an **A record**:
   `glasses.example.com → <Elastic IP>`.

## 2. Install the software

```bash
ssh -i mykey.pem ubuntu@glasses.example.com
sudo apt update && sudo apt upgrade -y
sudo apt install -y nginx mosquitto mosquitto-clients certbot python3-venv git ufw unattended-upgrades
sudo ufw allow OpenSSH && sudo ufw allow 80,443,8883/tcp && sudo ufw enable
```

## 3. HTTPS certificate

Get the first certificate with Nginx stopped (certbot briefly runs its own
web server on port 80). Later renewals use the webroot in our Nginx config.

```bash
sudo mkdir -p /var/www/certbot
sudo systemctl stop nginx
sudo certbot certonly --standalone -d glasses.example.com
sudo systemctl start nginx
# switch renewals to the webroot so they work while Nginx runs:
sudo sed -i 's/^authenticator = standalone/authenticator = webroot\nwebroot_path = \/var\/www\/certbot/' /etc/letsencrypt/renewal/glasses.example.com.conf
```

## 4. App

```bash
sudo useradd --system --create-home --home-dir /opt/iot-glasses --shell /usr/sbin/nologin glasses
sudo -u glasses git clone https://github.com/MerchantGuildMember/IOT-glasses /opt/iot-glasses   # or copy the files
cd /opt/iot-glasses/server
sudo -u glasses python3 -m venv .venv
sudo -u glasses .venv/bin/pip install -r requirements.txt
sudo -u glasses cp .env.example .env
sudo -u glasses chmod 600 .env
sudo -u glasses nano .env
```

Fill in `.env` (generate each secret fresh, never reuse the examples):

```
SESSION_SECRET=<python3 -c "import secrets; print(secrets.token_hex(32))">
DEVICE_TOKEN=<same command, also goes in pi/.env>
DATA_ENCRYPTION_KEY=<python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())">
HTTPS_ONLY=1
LLM_BACKEND=claude          # or none / local
ANTHROPIC_API_KEY=...       # only if claude
MQTT_HOST=glasses.example.com
MQTT_PORT=8883
MQTT_USERNAME=server
MQTT_PASSWORD=<the server password from step 5>
DEVICE_ID=glasses-01
```

Create the carer login (asks for the password at a hidden prompt):

```bash
sudo -u glasses mkdir -p data
sudo -u glasses .venv/bin/python -m app.manage add-user carer
```

## 5. Mosquitto

```bash
sudo cp /opt/iot-glasses/deploy/mosquitto/glasses.conf /etc/mosquitto/conf.d/
sudo cp /opt/iot-glasses/deploy/mosquitto/acl /etc/mosquitto/acl
sudo mosquitto_passwd -c /etc/mosquitto/passwd server       # asks for the server's MQTT password
sudo mosquitto_passwd /etc/mosquitto/passwd glasses-01      # asks for the Pi's MQTT password
sudo chown root:mosquitto /etc/mosquitto/passwd /etc/mosquitto/acl
sudo chmod 640 /etc/mosquitto/passwd /etc/mosquitto/acl
sudo cp /opt/iot-glasses/deploy/certbot-mosquitto-hook.sh /etc/letsencrypt/renewal-hooks/deploy/mosquitto.sh
sudo chmod 700 /etc/letsencrypt/renewal-hooks/deploy/mosquitto.sh
sudo /etc/letsencrypt/renewal-hooks/deploy/mosquitto.sh       # copies the cert now and restarts mosquitto
```

Test the ACL from your PC (should work, then be refused):

```bash
mosquitto_sub -h glasses.example.com -p 8883 -u server -P '<pw>' -t 'glasses/+/readings' -v
mosquitto_pub -h glasses.example.com -p 8883 -u glasses-01 -P '<pw>' -t 'glasses/glasses-02/readings' -m test   # silently dropped: not its topic
mosquitto_sub -h glasses.example.com -p 1883 -t '#'     # refused: port closed
mosquitto_sub -h glasses.example.com -p 8883 -t '#'     # refused: no login
```

## 6. Nginx and the service

```bash
sudo cp /opt/iot-glasses/deploy/nginx/glasses.conf /etc/nginx/sites-available/glasses
sudo ln -s /etc/nginx/sites-available/glasses /etc/nginx/sites-enabled/glasses
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx

sudo cp /opt/iot-glasses/deploy/systemd/glasses-server.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now glasses-server
journalctl -u glasses-server -f
```

Open https://glasses.example.com and log in.

## 7. The Pi

In `pi/.env`: `SERVER_URL=https://glasses.example.com`, the same
`DEVICE_TOKEN`, `DEVICE_ID=glasses-01`, `MQTT_HOST=glasses.example.com` and
the Pi's MQTT password. Then follow [pi/WIRING.md](../pi/WIRING.md) and
optionally install `deploy/systemd/glasses-pi.service` so it starts on boot.

## Updating later

```bash
cd /opt/iot-glasses && sudo -u glasses git pull
sudo -u glasses server/.venv/bin/pip install -r server/requirements.txt
sudo systemctl restart glasses-server
```

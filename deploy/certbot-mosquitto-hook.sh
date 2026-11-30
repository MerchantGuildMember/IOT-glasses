#!/bin/sh
# Certbot deploy hook: copies the renewed Let's Encrypt certificate to
# Mosquitto (which runs as its own user and cannot read /etc/letsencrypt)
# and restarts it. Install:
#   sudo cp certbot-mosquitto-hook.sh /etc/letsencrypt/renewal-hooks/deploy/mosquitto.sh
#   sudo chmod 700 /etc/letsencrypt/renewal-hooks/deploy/mosquitto.sh
# Replace glasses.example.com with your domain.
set -eu
DOMAIN=glasses.example.com
install -d -m 750 -o root -g mosquitto /etc/mosquitto/certs
install -m 640 -o root -g mosquitto /etc/letsencrypt/live/$DOMAIN/fullchain.pem /etc/mosquitto/certs/fullchain.pem
install -m 640 -o root -g mosquitto /etc/letsencrypt/live/$DOMAIN/privkey.pem /etc/mosquitto/certs/privkey.pem
systemctl restart mosquitto

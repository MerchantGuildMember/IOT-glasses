#!/bin/sh
# Copies the MQTT certificate, password file and ACL to
# /etc/iot-glasses/mosquitto, owned by the broker's user inside the container
# (uid 1883) and readable by nobody else, then restarts the broker.
#
# Also certbot's deploy hook (certbot ... --deploy-hook <this file>, see
# docs/DEPLOY.md), so renewed certificates reach Mosquitto automatically.
# Certbot sets RENEWED_LINEAGE; run by hand it reads DOMAIN from ./.env.
set -eu

REPO=/opt/iot-glasses
DEST=/etc/iot-glasses/mosquitto
MOSQ_UID=1883

if [ -z "${RENEWED_LINEAGE:-}" ]; then
    DOMAIN=$(sed -n 's/^DOMAIN=//p' "$REPO/.env")
    RENEWED_LINEAGE=/etc/letsencrypt/live/$DOMAIN
fi

install -d -m 700 -o $MOSQ_UID -g $MOSQ_UID "$DEST" "$DEST/certs"
install -m 600 -o $MOSQ_UID -g $MOSQ_UID "$RENEWED_LINEAGE/fullchain.pem" "$DEST/certs/fullchain.pem"
install -m 600 -o $MOSQ_UID -g $MOSQ_UID "$RENEWED_LINEAGE/privkey.pem"   "$DEST/certs/privkey.pem"
install -m 600 -o $MOSQ_UID -g $MOSQ_UID "$REPO/deploy/mosquitto/acl"     "$DEST/acl"
if [ -f "$DEST/passwd" ]; then
    chown $MOSQ_UID:$MOSQ_UID "$DEST/passwd" && chmod 600 "$DEST/passwd"
fi

# Restart only if the stack is already running (first install: it is not).
if docker compose -f "$REPO/docker-compose.yml" ps --status running --services 2>/dev/null | grep -qx mosquitto; then
    docker compose -f "$REPO/docker-compose.yml" restart mosquitto
fi

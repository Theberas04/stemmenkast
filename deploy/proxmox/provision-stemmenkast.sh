#!/usr/bin/env bash
# Installeert Stemmenkast in een bestaande LXC-container.
#
#   provision-stemmenkast.sh <ctid> [pakketmap]
#
# Het pakket staat standaard in /opt/stemmenkast-pakket (de bestanden die
# install.sh heeft opgehaald). Doet: pakketten installeren, app neerzetten,
# virtuele omgeving met torch bouwen, model ophalen, dienst starten.
set -euo pipefail

APP="stemmenkast"
CTID="${1:?gebruik: provision-${APP}.sh <ctid> [pakketmap]}"
PAKKET="${2:-/opt/${APP}-pakket}"
APP_DIR="/opt/${APP}"
DATA_DIR="/var/lib/${APP}"

zeg() { printf '\033[1;36m[stemmenkast]\033[0m %s\n' "$*"; }
fout() { printf '\033[1;31m[stemmenkast]\033[0m %s\n' "$*" >&2; }

command -v pct >/dev/null || { fout "pct niet gevonden."; exit 1; }
[ -f "$PAKKET/server.py" ] || { fout "Pakket niet gevonden in $PAKKET (draai eerst install.sh)."; exit 1; }

binnen() { pct exec "$CTID" -- bash -c "$1"; }

# 1. Systeempakketten ---------------------------------------------------------
if ! binnen "test -x /opt/${APP}/.venv/bin/python"; then
  zeg "Systeempakketten installeren"
  binnen "export DEBIAN_FRONTEND=noninteractive; apt-get update -qq && apt-get install -y -qq python3 python3-venv python3-pip ffmpeg curl ca-certificates >/dev/null"
else
  zeg "Virtuele omgeving bestaat al; pakketten overslaan"
fi

# 2. Gebruiker en mappen ------------------------------------------------------
zeg "Gebruiker en mappen"
binnen "id -u ${APP} >/dev/null 2>&1 || useradd -r -m -d /opt/${APP} -s /usr/sbin/nologin ${APP}"
binnen "mkdir -p ${APP_DIR} ${DATA_DIR} && chown -R ${APP}:${APP} ${APP_DIR} ${DATA_DIR}"

# 3. Bestanden in de container -------------------------------------------------
zeg "App-bestanden overzetten"
pct exec "$CTID" -- mkdir -p "${APP_DIR}"
if ! binnen "command -v tar >/dev/null"; then binnen "apt-get install -y -qq tar >/dev/null"; fi
tar -C "$PAKKET" -cf - . | pct exec "$CTID" -- tar -C "${APP_DIR}" -xf -

# 4. Virtuele omgeving + torch ------------------------------------------------
if ! binnen "test -x ${APP_DIR}/.venv/bin/python"; then
  zeg "Virtuele omgeving bouwen (torch CPU, kan enkele minuten duren)"
  binnen "python3 -m venv ${APP_DIR}/.venv && ${APP_DIR}/.venv/bin/pip install --quiet --upgrade pip"
  binnen "${APP_DIR}/.venv/bin/pip install --quiet numpy soundfile"
  binnen "${APP_DIR}/.venv/bin/pip install --quiet torch torchaudio --index-url https://download.pytorch.org/whl/cpu"
  binnen "${APP_DIR}/.venv/bin/pip install --quiet demucs"
  binnen "${APP_DIR}/.venv/bin/pip install --quiet --no-deps 'deformer @ git+https://github.com/facebookresearch/DeFormer.git@main'"
  binnen "${APP_DIR}/.venv/bin/python -c 'import torch, demucs; print(torch.__version__, demucs.__version__)'"
else
  zeg "Virtuele omgeving aanwezig"
fi

# 5. Model ophalen ------------------------------------------------------------
if ! binnen "test -s ${APP_DIR}/models/deformer_s.pt"; then
  zeg "Checkpoint ophalen (ca. 184 MB)"
  binnen "cd ${APP_DIR} && bash scripts/fetch-model.sh s"
else
  zeg "Checkpoint aanwezig"
fi

# 6. Dienst ------------------------------------------------------------------
zeg "Systemd-dienst installeren"
pct push "$CTID" "$PAKKET/deploy/proxmox/${APP}.service" "/etc/systemd/system/${APP}.service"
pct push "$CTID" "$PAKKET/deploy/proxmox/${APP}.env" "/etc/${APP}.env"
binnen "chmod 640 /etc/${APP}.env && chown root:${APP} /etc/${APP}.env"
binnen "chown -R ${APP}:${APP} ${APP_DIR} ${DATA_DIR}"
binnen "systemctl daemon-reload && systemctl enable --now ${APP}"

# 7. Controle -----------------------------------------------------------------
zeg "Wachten tot de app antwoordt"
OK=0
for _ in $(seq 1 60); do
  if binnen "curl -fsS -o /dev/null http://127.0.0.1:80/healthz"; then OK=1; break; fi
  sleep 2
done
if [ "$OK" != "1" ]; then
  fout "De app antwoordde niet. Laatste logregels:"
  binnen "systemctl status ${APP} --no-pager -n 25 || true"
  exit 1
fi

IP="$(binnen "hostname -I" | awk '{print $1}')"
zeg "Klaar. Open http://${IP}/ in de browser."

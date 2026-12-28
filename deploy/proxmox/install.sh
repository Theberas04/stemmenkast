#!/usr/bin/env bash
# Stemmenkast op een Proxmox-host: maakt een LXC-container en installeert de app.
#
# Draai dit op de Proxmox-host als root:
#   bash <(curl -fsSL https://raw.githubusercontent.com/Theberas04/stemmenkast/main/deploy/proxmox/install.sh)
#
# Of met een eigen container-id:
#   bash install.sh 140
#
# Handig bij het ontwikkelen (geen root nodig):
#   FETCH_ONLY=1 RAW_BASE=file://$PWD TARGET_DIR=/tmp/pakket bash deploy/proxmox/install.sh
set -euo pipefail

VERSIE="1.0.0"
APP="stemmenkast"
RAW_BASE="${RAW_BASE:-https://raw.githubusercontent.com/Theberas04/stemmenkast/main}"
TARGET_DIR="${TARGET_DIR:-/opt/${APP}-pakket}"
CTID="${1:-}"
FETCH_ONLY="${FETCH_ONLY:-0}"

# Elk bestand dat de container in moet. Houd deze lijst gelijk aan wat
# provision-$APP.sh nodig heeft; de test in test/test_server.py controleert dat
# elke regel hier ook echt in de repo bestaat.
FILES=(
  LICENSE
  ATTRIBUTION.md
  version.txt
  server.py
  worker/separate.py
  worker/zuinig.py
  worker/engines.py
  worker/bundel.py
  worker/modellen.py
  worker/proef.py
  paden.py
  public/index.html
  public/favicon.png
  public/assets/werdens-media-logo.png
  public/manifest.webmanifest
  public/sw.js
  public/icon-192.png
  public/icon-512.png
  public/icon-512-maskable.png
  public/apple-touch-icon.png
  scripts/fetch-model.sh
  deploy/proxmox/create-${APP}-lxc.sh
  deploy/proxmox/provision-${APP}.sh
  deploy/proxmox/${APP}.service
  deploy/proxmox/${APP}.env
  deploy/proxmox/update-from-github.sh
  deploy/proxmox/check-${APP}.sh
)

zeg() { printf '\033[1;36m[stemmenkast]\033[0m %s\n' "$*"; }
fout() { printf '\033[1;31m[stemmenkast]\033[0m %s\n' "$*" >&2; }

haal_bestand() {
  # $1 = relatief pad in de repo
  local rel="$1" doel="$TARGET_DIR/$1"
  case "$rel" in *" "*) fout "Interne fout: bestandsnaam met een spatie ($rel)."; exit 1;; esac
  mkdir -p "$(dirname "$doel")"
  if ! curl -fsSL --retry 3 --max-time 60 "$RAW_BASE/$rel?cb=$(date +%s)" -o "$doel"; then
    fout "Download mislukt: $rel (is de repository openbaar en staat $RAW_BASE goed?)"
    return 1
  fi
}

zeg "Stemmenkast $VERSIE -- pakket ophalen naar $TARGET_DIR"
mkdir -p "$TARGET_DIR"
for f in "${FILES[@]}"; do
  haal_bestand "$f"
  echo "  + $f"
done

if [ "$FETCH_ONLY" = "1" ]; then
  zeg "FETCH_ONLY: pakket compleet, gestopt voor het aanmaken van de container."
  exit 0
fi

if [ "$(id -u)" != "0" ]; then
  fout "Draai dit als root op de Proxmox-host."
  exit 1
fi

command -v pct >/dev/null || { fout "pct niet gevonden -- is dit een Proxmox-host?"; exit 1; }

zeg "Container aanmaken"
if [ -n "$CTID" ]; then
  bash "$TARGET_DIR/deploy/proxmox/create-${APP}-lxc.sh" "$CTID"
else
  CTID="$(bash "$TARGET_DIR/deploy/proxmox/create-${APP}-lxc.sh")"
fi
zeg "Container $CTID aangemaakt"

zeg "App installeren in container $CTID (dit duurt enkele minuten: torch wordt gedownload)"
bash "$TARGET_DIR/deploy/proxmox/provision-${APP}.sh" "$CTID" "$TARGET_DIR"

IP="$(pct exec "$CTID" -- hostname -I 2>/dev/null | awk '{print $1}')"
zeg "Klaar. Open http://${IP:-<container-ip>}/ in de browser."
zeg "Wachtwoord instellen: pct exec $CTID -- bash -c 'echo STEMKAST_WACHTWOORD=geheim >> /etc/${APP}.env && systemctl restart ${APP}'"

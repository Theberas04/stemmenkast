#!/usr/bin/env bash
# Werkt een bestaande Stemmenkast-container bij naar de nieuwste versie.
#
#   update-from-github.sh <ctid>
#
# Haalt de nieuwste boom op via codeload (geen API-limiet), zet de code en de
# pagina over, herstart de dienst en draait terug als de app niet antwoordt.
set -euo pipefail

APP="stemmenkast"
REPO="${REPO:-Theberas04/${APP}}"
BRANCH="${BRANCH:-main}"
CTID="${1:?gebruik: update-${APP}.sh <ctid>}"
APP_DIR="/opt/${APP}"

zeg() { printf '\033[1;36m[stemmenkast]\033[0m %s\n' "$*"; }
fout() { printf '\033[1;31m[stemmenkast]\033[0m %s\n' "$*" >&2; }

command -v pct >/dev/null || { fout "pct niet gevonden."; exit 1; }
binnen() { pct exec "$CTID" -- bash -c "$1"; }

WERK="$(mktemp -d)"
trap 'rm -rf "$WERK"' EXIT

zeg "Nieuwste versie ophalen van $REPO@$BRANCH"
if ! curl -fsSL --retry 3 "https://codeload.github.com/${REPO}/tar.gz/refs/heads/${BRANCH}" -o "$WERK/src.tar.gz"; then
  fout "Kon de repository niet downloaden."
  exit 1
fi
tar -C "$WERK" -xzf "$WERK/src.tar.gz"
SRC="$(find "$WERK" -maxdepth 1 -type d -name "${APP}-*" | head -1)"
[ -n "$SRC" ] || { fout "Onverwachte inhoud van het archief."; exit 1; }

NIEUW="$(cat "$SRC/version.txt" 2>/dev/null || echo '?')"
OUD="$(binnen "cat ${APP_DIR}/version.txt 2>/dev/null" || echo '?')"
zeg "Versie in de container: $OUD -- nieuw: $NIEUW"

# Reservekopie van de code (niet van de data of het model).
STAMP="$(date +%Y%m%d-%H%M%S)"
zeg "Reservekopie maken op de host"
mkdir -p "/opt/${APP}-backup/$STAMP"
pct exec "$CTID" -- tar -C "$APP_DIR" -cf - --exclude=models --exclude=.venv . \
  > "/opt/${APP}-backup/$STAMP/code.tar" || true

zeg "Code overzetten"
pct exec "$CTID" -- mkdir -p "$APP_DIR"
tar -C "$SRC" -cf - server.py worker public scripts LICENSE ATTRIBUTION.md version.txt \
  | pct exec "$CTID" -- tar -C "$APP_DIR" -xf -
binnen "chown -R ${APP}:${APP} ${APP_DIR}"

zeg "Dienst herstarten"
binnen "systemctl restart ${APP}"

zeg "Wachten tot de app antwoordt"
OK=0
for _ in $(seq 1 60); do
  if binnen "curl -fsS -o /dev/null http://127.0.0.1:80/healthz"; then OK=1; break; fi
  sleep 2
done

if [ "$OK" != "1" ]; then
  fout "De nieuwe versie antwoordt niet -- terugdraaien naar $STAMP."
  pct exec "$CTID" -- tar -C "$APP_DIR" -xf - < "/opt/${APP}-backup/$STAMP/code.tar" || true
  binnen "systemctl restart ${APP}"
  sleep 3
  if binnen "curl -fsS -o /dev/null http://127.0.0.1:80/healthz"; then
    zeg "Teruggedraaid; de oude versie draait weer."
  else
    fout "Ook de oude versie antwoordt niet. Laatste logregels:"
    binnen "journalctl -u ${APP} -n 30 --no-pager"
  fi
  exit 1
fi

zeg "Bijgewerkt naar $NIEUW."

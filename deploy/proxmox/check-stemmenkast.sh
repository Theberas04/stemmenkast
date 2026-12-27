#!/usr/bin/env bash
# Diagnose voor een Stemmenkast-container. Alleen lezen, verandert niets.
#
#   check-stemmenkast.sh <ctid>
set -uo pipefail

APP="stemmenkast"
CTID="${1:?gebruik: check-${APP}.sh <ctid>}"
APP_DIR="/opt/${APP}"
DATA_DIR="/var/lib/${APP}"

command -v pct >/dev/null || { echo "pct niet gevonden; draai dit op de Proxmox-host." >&2; exit 1; }
binnen() { pct exec "$CTID" -- bash -c "$1" 2>&1 | sed 's/^/    /'; }

echo "== Container $CTID =="
pct status "$CTID" 2>&1 | sed 's/^/    /'
pct config "$CTID" 2>/dev/null | grep -E '^(memory|swap|cores|rootfs|net0)' | sed 's/^/    /'

echo "== Netwerk =="
binnen "ip -4 -o addr show | awk '{print \$2, \$4}'"
binnen "ip route show default"

echo "== Dienst =="
binnen "systemctl is-active ${APP}; systemctl is-enabled ${APP} 2>/dev/null"
binnen "ss -ltnp | grep -E ':80 |:8787 ' || echo 'niets luistert op 80/8787'"

echo "== App =="
binnen "curl -fsS -o /dev/null -w 'healthz: %{http_code}\n' http://127.0.0.1:80/healthz || echo 'healthz faalt'"
binnen "cat ${APP_DIR}/version.txt 2>/dev/null || echo 'geen version.txt'"
binnen "ls -la ${APP_DIR} | head -20"
binnen "test -s ${APP_DIR}/models/deformer_s.pt && echo 'checkpoint aanwezig' || echo 'CHECKPOINT ONTBREEKT'"
binnen "test -x ${APP_DIR}/.venv/bin/python && ${APP_DIR}/.venv/bin/python -c 'import torch,deformer;print(\"torch\",torch.__version__)' || echo 'VENV/ TORCH ONTBREEKT'"
binnen "free -m | head -2"
binnen "df -h ${APP_DIR} ${DATA_DIR}"
binnen "ls -la ${DATA_DIR} 2>/dev/null | head"

echo "== Laatste logregels =="
binnen "journalctl -u ${APP} -n 30 --no-pager"

echo
echo "Wat nu?"
echo "  - Dienst niet actief  -> pct exec $CTID -- journalctl -u $APP -n 50 --no-pager"
echo "  - Checkpoint ontbreekt -> pct exec $CTID -- bash -c 'cd $APP_DIR && bash scripts/fetch-model.sh s'"
echo "  - Weinig geheugen     -> scheiden piekt boven 4 GB; geef de container minimaal 6 GB"
echo "  - Poort 80 bezet      -> pct exec $CTID -- ss -ltnp | grep ':80 '"

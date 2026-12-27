#!/usr/bin/env bash
# Maakt de LXC-container voor Stemmenkast. Print alleen het container-id op
# stdout; al het andere gaat naar stderr, zodat install.sh het id kan opvangen.
#
#   create-stemmenkast-lxc.sh [gewenst-id]
set -euo pipefail

APP="stemmenkast"
HOSTNAME_CT="${APP}"
MEMORY="${MEMORY:-12288}"
SWAP="${SWAP:-6144}"
CORES="${CORES:-2}"
SCHIJF_GB="${SCHIJF_GB:-20}"
BRIDGE="${BRIDGE:-vmbr0}"
DEBIAN_MAJOR="${DEBIAN_MAJOR:-13}"

zeg() { printf '\033[1;36m[stemmenkast]\033[0m %s\n' "$*" >&2; }
fout() { printf '\033[1;31m[stemmenkast]\033[0m %s\n' "$*" >&2; }

command -v pct >/dev/null || { fout "pct niet gevonden."; exit 1; }
command -v pvesm >/dev/null || { fout "pvesm niet gevonden."; exit 1; }

# Container-id: gebruik het meegegeven id, anders het volgende vrije.
if [ "${1:-}" != "" ]; then
  CTID="$1"
  if pct status "$CTID" >/dev/null 2>&1; then
    fout "Container $CTID bestaat al."
    exit 1
  fi
else
  CTID="$(pvesh get /cluster/nextid 2>/dev/null || true)"
  if [ -z "$CTID" ]; then fout "Kon geen vrij container-id bepalen."; exit 1; fi
fi
zeg "Container-id: $CTID"

# Opslag voor de schijf van de container.
OPSLAG="${OPSLAG:-$(pvesm status --content rootdir 2>/dev/null | awk 'NR==2{print $1}')}"
if [ -z "$OPSLAG" ]; then
  fout "Geen opslag met 'rootdir' gevonden. Stel OPSLAG=<naam> in."
  pvesm status >&2
  exit 1
fi
zeg "Containeropslag: $OPSLAG"

# Opslag voor sjablonen.
SJABLOON_OPSLAG="${SJABLOON_OPSLAG:-$(pvesm status --content vztmpl 2>/dev/null | awk 'NR==2{print $1}')}"
if [ -z "$SJABLOON_OPSLAG" ]; then
  fout "Geen opslag met 'vztmpl' gevonden. Stel SJABLOON_OPSLAG=<naam> in."
  exit 1
fi
zeg "Sjabloonopslag: $SJABLOON_OPSLAG"

# Sjabloon zoeken (of downloaden).
SJABLOON="$(pvesm list "$SJABLOON_OPSLAG" --content vztmpl 2>/dev/null \
  | awk -v m="debian-${DEBIAN_MAJOR}" '$1 ~ m {print $1}' | sort | tail -1)"
if [ -z "$SJABLOON" ]; then
  zeg "Geen Debian ${DEBIAN_MAJOR}-sjabloon gevonden; nieuwste beschikbare downloaden."
  BESCHIKBAAR="$(pveam available --section system 2>/dev/null | awk '/debian-[0-9]+-standard/ {print $2}' | sort | tail -1)"
  if [ -z "$BESCHIKBAAR" ]; then fout "Geen Debian-sjabloon beschikbaar."; exit 1; fi
  zeg "Downloaden: $BESCHIKBAAR"
  pveam download "$SJABLOON_OPSLAG" "$BESCHIKBAAR"
  SJABLOON="$SJABLOON_OPSLAG:vztmpl/$BESCHIKBAAR"
fi
zeg "Sjabloon: $SJABLOON"

# Bridge controleren.
if ! ip -o link show "$BRIDGE" >/dev/null 2>&1; then
  fout "Bridge $BRIDGE bestaat niet. Beschikbaar:"
  ip -o link show | awk -F': ' '/vmbr/ {print "  " $2}' >&2
  exit 1
fi

# Aanmaken, met herkansing als het id intussen bezet is.
maak() {
  pct create "$CTID" "$SJABLOON" \
    --hostname "$HOSTNAME_CT" \
    --cores "$CORES" --memory "$MEMORY" --swap "$SWAP" \
    --rootfs "$OPSLAG:$SCHIJF_GB" \
    --net0 "name=eth0,bridge=$BRIDGE,ip=dhcp" \
    --features nesting=1 \
    --unprivileged 1 \
    --onboot 1 \
    --start 1
}
if ! maak; then
  if [ "${1:-}" = "" ]; then
    zeg "Id $CTID intussen bezet; nieuw id proberen."
    CTID="$(pvesh get /cluster/nextid 2>/dev/null || true)"
    maak
  else
    fout "Aanmaken mislukt."
    exit 1
  fi
fi

# Wachten tot het netwerk er is.
zeg "Wachten op netwerk in de container"
for _ in $(seq 1 30); do
  IP="$(pct exec "$CTID" -- hostname -I 2>/dev/null | awk '{print $1}' || true)"
  [ -n "$IP" ] && break
  sleep 2
done
zeg "Container $CTID draait${IP:+ op $IP}"
echo "$CTID"

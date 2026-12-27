#!/usr/bin/env bash
# Haal een DeFormer-checkpoint op naar models/.
#
#   scripts/fetch-model.sh            # deformer_s.pt  (~184 MB, snelst op CPU)
#   scripts/fetch-model.sh m          # deformer_m.pt  (~610 MB, beste kwaliteit)
#   scripts/fetch-model.sh paper      # deformer_paper.pt (~623 MB)
#   scripts/fetch-model.sh paper_adv  # deformer_paper_adv.pt
#
# De gewichten zijn CC-BY-NC 4.0 (Meta FAIR & Hebrew University) -- zie ATTRIBUTION.md.
set -euo pipefail

KEUZE="${1:-s}"
case "$KEUZE" in
  s)         BESTAND="deformer_s.pt" ;;
  m)         BESTAND="deformer_m.pt" ;;
  paper)     BESTAND="deformer_paper.pt" ;;
  paper_adv) BESTAND="deformer_paper_adv.pt" ;;
  *) echo "Onbekende keuze '$KEUZE' (kies s, m, paper of paper_adv)." >&2; exit 1 ;;
esac

HIER="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DOEL="$HIER/models/$BESTAND"
mkdir -p "$HIER/models"
URL="https://huggingface.co/facebook/DeFormer/resolve/main/$BESTAND"

echo "Checkpoint ophalen: $BESTAND"
curl -fL --retry 3 --retry-delay 2 -o "$DOEL.tmp" "$URL"
mv "$DOEL.tmp" "$DOEL"
echo "Opgeslagen: $DOEL ($(du -h "$DOEL" | cut -f1))"

echo "Controleer tegen de officiele checksums..."
curl -fsSL "https://huggingface.co/facebook/DeFormer/resolve/main/checksums.sha256" -o /tmp/deformer-checksums.sha256 || true
if [ -f /tmp/deformer-checksums.sha256 ]; then
  VERWACHT="$(grep " $BESTAND\$" /tmp/deformer-checksums.sha256 | awk '{print $1}')"
  ACTUEEL="$(sha256sum "$DOEL" | awk '{print $1}')"
  if [ -n "$VERWACHT" ] && [ "$VERWACHT" != "$ACTUEEL" ]; then
    echo "LET OP: sha256 komt niet overeen!" >&2
    echo "  verwacht: $VERWACHT" >&2
    echo "  gekregen: $ACTUEEL" >&2
    exit 1
  fi
  echo "sha256 in orde."
fi
echo "Klaar. Start de app en voeg een nummer toe."

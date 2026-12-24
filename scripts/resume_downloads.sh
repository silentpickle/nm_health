#!/usr/bin/env bash
# Go on with every download that isn't finished: scripts/resume_downloads.sh
# Each line of SERVERS is one server's agencies, fetched in turn; the lines run side by side.
# Saved files are reused, so it can be stopped (Ctrl-C) and started again at any time.
set -euo pipefail
cd "$(dirname "$0")/.."

SERVERS=(
  "tulsa camden-county fargo washington-dc philadelphia"
  "kansas-city clay-county-mo weber-morgan-ut missoula-county gallatin-county flathead-county lewis-and-clark-county"
  "maricopa-county"
  "san-bernardino-county"
  "dayton"
  "ventura-county"
  "brazos-county"
  "sonoma-county"
)
LOGS=data/agencies/.work/logs
MOST_IDLE=6 # tries in a row that save nothing new before an agency is given up
FIRST_WAIT=120
MORE_WAIT=300

saved() {
  { ls "data/agencies/$1.partial" "data/agencies/$1.unfinished" 2>/dev/null || true; } | sort -u | wc -l
}

fetch_one() {
  local agency=$1 idle=0 most now
  most=$(saved "$agency")
  while ((idle < MOST_IDLE)); do
    echo "$(date +%H:%M) $agency: $((most)) files saved"
    if uv run --no-sync nm-health agencies fetch "$agency" >"$LOGS/$agency.log" 2>&1; then
      echo "$(date +%H:%M) $agency: finished" | tee -a "$LOGS/finished.txt"
      return
    fi
    echo "$(date +%H:%M) $agency stopped: $(tail -1 "$LOGS/$agency.log" | cut -c1-300)"
    now=$(saved "$agency")
    if ((now > most)); then idle=0; else idle=$((idle + 1)); fi
    most=$now
    sleep $((FIRST_WAIT + MORE_WAIT * idle))
  done
  echo "$agency: GAVE UP, see $LOGS/$agency.log"
}

fetch_line() {
  local agency
  for agency in $1; do
    if ! grep -q " $agency: finished" "$LOGS/finished.txt"; then fetch_one "$agency"; fi
  done
}

mkdir -p "$LOGS"
touch "$LOGS/finished.txt"
trap 'trap - TERM; kill 0' INT TERM
for line in "${SERVERS[@]}"; do fetch_line "$line" & done
wait

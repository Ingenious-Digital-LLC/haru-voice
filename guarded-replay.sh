#!/bin/bash
# Run from the repo root: bash guarded-replay.sh LOG INPUT [INPUT ...]
set -eu
log=$1
shift
free_percent() {
    memory_pressure | awk '/System-wide memory free percentage:/ {gsub(/%/, "", $NF); print $NF}'
}
check_memory() {
    local free swap
    free=$(free_percent)
    swap=$(sysctl -n vm.swapusage | awk '
        $4 == "used" && $5 == "=" && $6 ~ /^[0-9.]+[KMGT]$/ {
            unit = substr($6, length($6))
            scale = unit == "K" ? 1/1024 : unit == "M" ? 1 : unit == "G" ? 1024 : 1048576
            printf "%.3f\n", $6 * scale
        }')
    printf 'memory_pressure free: %s%%; swap used: %s MiB\n' "$free" "$swap" >> "$log.memory"
    [[ $free =~ ^[0-9]+$ && -n $swap ]] && (( free >= 12 )) &&
        awk -v swap="$swap" 'BEGIN { exit !(swap <= 2048) }'
}
: > "$log.memory"
check_memory || exit 25
pidfile=$(mktemp)
trap 'rm -f "$pidfile"' EXIT
HF_HUB_OFFLINE=1 /usr/bin/time -l /bin/bash -c '
    printf "%s\n" "$$" > "$1"
    shift
    exec .venv/bin/python -u replay.py samples/reference.wav call-card.txt "$@"
' _ "$pidfile" "$@" > "$log" 2>&1 &
timed=$!
while kill -0 "$timed" 2>/dev/null; do
    if [[ -s $pidfile ]] && ! check_memory; then
        read -r model < "$pidfile"
        kill -KILL "$model" 2>/dev/null || true
        wait "$timed" || true
        exit 25
    fi
    sleep 0.25
done
wait "$timed"

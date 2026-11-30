#!/usr/bin/env bash
set -uo pipefail

export TZ="${TZ:-Asia/Shanghai}"

SCRIPT="${NPS_SCRIPT:-/opt/scripts/sync_playlist.py}"
MUSIC_DIR="${NPS_MUSIC_DIR:-/opt/data/歌曲库2}"
LOG_DIR="${NPS_LOG_DIR:-/opt/scripts/logs}"
WORKERS="${NPS_CLEAN_WORKERS:-4}"
LOCK_FILE="${NPS_LOCK_FILE:-/run/navidrome-clean-lyrics.lock}"
DAY="$(date +%F)"
MODE="${1:-daily}"

if [[ "$MODE" == "--full" ]]; then
    SELECTION="full"
    LOG_PREFIX="clean-lyrics-full"
elif [[ "$MODE" == "daily" ]]; then
    SELECTION="changed_since"
    SINCE="${NPS_CLEAN_SINCE:-$(date -d 'today 00:00:00' +%s)}"
    LOG_PREFIX="clean-lyrics"
else
    printf 'usage: %s [--full]\n' "$0" >&2
    exit 64
fi

LOG_FILE="$LOG_DIR/$LOG_PREFIX-$DAY.log"
mkdir -p "$LOG_DIR" || exit 1
exec 9>"$LOCK_FILE" || exit 1
if ! flock -n 9; then
    printf '[%s] skipped: another cleaning process is running\n' "$(date -Is)" >> "$LOG_FILE"
    exit 0
fi

if [[ "$SELECTION" == "full" ]]; then
    printf '[%s] start target=%s selection=full workers=%s\n' \
        "$(date -Is)" "$MUSIC_DIR" "$WORKERS" >> "$LOG_FILE"
else
    printf '[%s] start target=%s selection=changed_since since=%s (%s) workers=%s\n' \
        "$(date -Is)" "$MUSIC_DIR" "$SINCE" "$(date -d "@$SINCE" -Is)" "$WORKERS" >> "$LOG_FILE"
fi

args=(clean-lyrics "$MUSIC_DIR" --workers "$WORKERS" --json)
if [[ "$SELECTION" == "changed_since" ]]; then
    args+=(--since "$SINCE")
fi

status=0
python3 "$SCRIPT" "${args[@]}" >> "$LOG_FILE" 2>&1 || status=$?

printf '[%s] finished exit_code=%s log=%s\n' "$(date -Is)" "$status" "$LOG_FILE" >> "$LOG_FILE"
exit "$status"

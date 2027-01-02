#!/system/bin/sh
# houji_iface_logger.sh - persist the v3 probe drain output to /data (root).
#
# The kernel probe only keeps records in per-group ring buffers. This script
# drains /proc/houji_iface_drain every few seconds and appends each kind to
# its own log file so nothing is lost on reboot.
#
# Usage (as root):
#   mkdir -p /data/local/tmp/houji_iface_logs
#   nohup sh /data/local/tmp/houji_iface_logger.sh \
#       >/data/local/tmp/houji_iface_logs/logger.out 2>&1 &
#   # or run in a root terminal without nohup:
#   sh /data/local/tmp/houji_iface_logger.sh &
#
# The output directory is created by the script, but create it first if you
# redirect stdout into it as shown above.
#
# Options (positional):
#   $1 output dir   (default /data/local/tmp/houji_iface_logs)
#   $2 poll seconds (default 2)
#   $3 rotate size  (default 8388608 bytes)
#   $4 source file  (default /proc/houji_iface_drain; for testing only)
#
# Files in output dir:
#   metis.log    metis_* and metis_link_* records
#   migt.log     migt_* records
#   xr.log       xr_fbt_* and perf_actuator_* records
#   param.log    param_show / param_store records
#   proc.log     proc_open / proc_read / proc_write records
#   other.log    anything else (should stay empty)
#   counters.log one line per drain: wall clock, uptime and cumulative counters
#   counters.txt latest header/counters/group stats (overwritten each drain)
#   drains.log   one line per drain with per-group record counts
#   meta.txt     wall clock <-> uptime mapping for the latest drain
# Stop:
#   kill $(cat /data/local/tmp/houji_iface_logs/logger.pid)

DIR="${1:-/data/local/tmp/houji_iface_logs}"
INTERVAL="${2:-2}"
MAXSIZE="${3:-8388608}"
SRC="${4:-/proc/houji_iface_drain}"
PIDFILE="$DIR/logger.pid"

if [ "$(id -u)" != "0" ]; then
    echo "houji_iface_logger: must run as root" >&2
    exit 1
fi

if [ ! -r "$SRC" ]; then
    echo "houji_iface_logger: $SRC not readable (is the v3 probe kernel running?)" >&2
    exit 1
fi

mkdir -p "$DIR" || exit 1
echo $$ > "$PIDFILE"

TMP="$DIR/.drain.tmp"

cleanup() {
    rm -f "$TMP" "$PIDFILE"
    exit 0
}
trap cleanup TERM INT HUP

echo "houji_iface_logger: started pid=$$ dir=$DIR interval=${INTERVAL}s maxsize=$MAXSIZE src=$SRC" >&2

while true; do
    if [ -r "$SRC" ]; then
        NOW=$(date +%s 2>/dev/null)
        UP=$(cut -d' ' -f1 /proc/uptime 2>/dev/null)

        if cat "$SRC" > "$TMP" 2>/dev/null && [ -s "$TMP" ]; then
            LINES=$(wc -l < "$TMP" 2>/dev/null)
            echo "now_epoch=$NOW uptime_s=$UP lines=$LINES" > "$DIR/meta.txt"

            grep '^# ' "$TMP" > "$DIR/counters.txt" 2>/dev/null
            grep '^metis' "$TMP" >> "$DIR/metis.log" 2>/dev/null
            grep '^migt' "$TMP" >> "$DIR/migt.log" 2>/dev/null
            grep '^xr_fbt' "$TMP" >> "$DIR/xr.log" 2>/dev/null
            grep '^perf_actuator' "$TMP" >> "$DIR/xr.log" 2>/dev/null
            grep '^param' "$TMP" >> "$DIR/param.log" 2>/dev/null
            grep '^proc' "$TMP" >> "$DIR/proc.log" 2>/dev/null
            grep -v '^#' "$TMP" 2>/dev/null | grep -v '^metis' \
                | grep -v '^migt' | grep -v '^xr_fbt' \
                | grep -v '^perf_actuator' | grep -v '^param' \
                | grep -v '^proc' >> "$DIR/other.log" 2>/dev/null

            LINE=$(sed -n 's/^# counter \([^ ]*\) \([1-9][0-9]*\)$/ \1=\2/p' "$TMP" \
                2>/dev/null | tr -d '\n')
            echo "$NOW uptime=$UP$LINE" >> "$DIR/counters.log"

            M=$(grep -c '^metis' "$TMP" 2>/dev/null)
            G=$(grep -c '^migt' "$TMP" 2>/dev/null)
            X=$(grep -c '^xr_fbt' "$TMP" 2>/dev/null)
            X2=$(grep -c '^perf_actuator' "$TMP" 2>/dev/null)
            P=$(grep -c '^param' "$TMP" 2>/dev/null)
            R=$(grep -c '^proc' "$TMP" 2>/dev/null)
            X=$((X + X2))
            echo "$NOW uptime=$UP lines=$LINES metis=$M migt=$G xr=$X param=$P proc=$R" \
                >> "$DIR/drains.log"
        fi
    fi

    # Rotate files that can grow without bound.
    for f in "$DIR"/metis.log "$DIR"/migt.log "$DIR"/xr.log \
             "$DIR"/param.log "$DIR"/proc.log "$DIR"/other.log \
             "$DIR"/counters.log "$DIR"/drains.log; do
        [ -f "$f" ] || continue
        SZ=$(stat -c %s "$f" 2>/dev/null)
        case "$SZ" in
            ''|*[!0-9]*) SZ=$(wc -c < "$f" 2>/dev/null) ;;
        esac
        case "$SZ" in
            ''|*[!0-9]*) SZ=0 ;;
        esac
        if [ "$SZ" -gt "$MAXSIZE" ]; then
            mv -f "$f" "$f.1"
        fi
    done

    sleep "$INTERVAL"
done

#!/system/bin/sh
# Manual control helper: su -c '/data/adb/modules/macos_on_snapdragon_host/ctl.sh [status|release|acquire]'
CMD="${1:-status}"
PID="$(pidof macos_thp_keeper 2>/dev/null)"

case "$CMD" in
    status)
        echo "=== Loaded Modules ==="
        lsmod | grep -E 'udmabuf|gunyah_host_share|nproc_guard'
        echo "=== nproc_guard ==="
        cat /sys/kernel/nproc_guard/status 2>/dev/null
        echo "=== macos_thp_keeper ==="
        cat /dev/macos_thp_keeper.status 2>/dev/null || echo "keeper not running"
        echo "=== buddyinfo ==="
        cat /proc/buddyinfo
        ;;
    release)
        [ -n "$PID" ] && kill -USR1 "$PID" && sleep 1
        cat /dev/macos_thp_keeper.status 2>/dev/null
        ;;
    acquire)
        [ -n "$PID" ] && kill -USR2 "$PID" && sleep 2
        cat /dev/macos_thp_keeper.status 2>/dev/null
        ;;
    *)
        echo "Usage: $0 {status|release|acquire}"
        exit 1
        ;;
esac

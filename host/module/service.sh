#!/system/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
cd "${0%/*}" || exit 1
exec >>/dev/macos_on_snapdragon_host.log 2>&1
set -e
[ "$(uname -r)" = "$(cat release)" ]
[ "$(sha256sum /sys/kernel/btf/vmlinux | cut -d' ' -f1)" = "$(cat btf.sha256)" ]
[ ! -d /data/adb/modules/oneplus13_droidvm_macos ]
[ ! -d /sys/module/gh_hugepage_reserve ]
[ -c /dev/gunyah ] && [ -c /dev/kgsl-3d0 ]
for mod in udmabuf gunyah_host_share; do
    [ -d "/sys/module/$mod" ] || insmod "$PWD/kmods/$mod.ko"
done
echo 1024 > /sys/module/udmabuf/parameters/size_limit_mb
kb=$(awk '/^MemTotal:/{print $2}' /proc/meminfo)
[ "$kb" -ge 13631488 ] || exit 1
mb=4096
if [ "$kb" -ge 20971520 ]; then mb=5504
elif [ "$kb" -ge 15000000 ]; then mb=4352; fi
if ! pidof macos_thp_keeper >/dev/null; then
    "$PWD/bin/macos_thp_keeper" --pool-mb "$mb" </dev/null &
fi
for i in $(seq 1 60); do
    uid=$(stat -c %u /data/data/cn.classfun.droidvm 2>/dev/null || true)
    if [ -n "$uid" ] && [ "$uid" -ge 10000 ]; then
        if [ ! -d /sys/module/nproc_guard ]; then
            insmod "$PWD/kmods/nproc_guard.ko" "uid=$uid"
        else
            echo "$uid" > /sys/module/nproc_guard/parameters/uid
        fi
        echo 1 > /sys/kernel/nproc_guard/reset
        exit 0
    fi
    sleep 2
done
echo 'DroidVM missing; UID guard not started'

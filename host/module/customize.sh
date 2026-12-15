# SPDX-License-Identifier: GPL-2.0-or-later
[ "$BOOTMODE" = true ] || abort "Install from the root manager, not recovery"
[ ! -d /data/adb/modules/oneplus13_droidvm_macos ] || abort "Remove the legacy module first"
[ "$(uname -r)" = "$(cat "$MODPATH/release")" ] || abort "Kernel mismatch"
[ "$(sha256sum /sys/kernel/btf/vmlinux | cut -d' ' -f1)" = "$(cat "$MODPATH/btf.sha256")" ] || abort "BTF mismatch"
set_perm_recursive "$MODPATH" 0 0 0755 0644
for file in service.sh ctl.sh bin/macos_thp_keeper; do set_perm "$MODPATH/$file" 0 0 0755; done

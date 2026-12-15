# Development History — `macos-on-snapdragon`

Chronological engineering log for running hardware-accelerated **macOS 27.2 (`26B8125` userland + `26B123` kexts + `xnu-12377.121.6` 4 KiB kernel)** on **Qualcomm Snapdragon 8 Elite (`SM8750`, OnePlus 13 `PJZ110`, 24 GB RAM, Android 15 `6.6.66-android15-8-g29d86c5fc9dd-abogki428889875-4k`)** via `DroidVM`, `Gunyah`, and `Mesa Turnip`.

---

## 1. Initial Bring-Up on OnePlus 13 (`2026-12-02`)

- **Android 15 Bionic `libc++` Shim (`host/runtime/`)**: Stock Android 15 `/system/lib64/libc++.so` lacks `__cxa_init_primary_exception` and `std::exception_ptr::__from_native_exception_pointer(void*)` required by prebuilt `crosvm`. Disassembled the phone's `libc++.so` to match its exact exception header and refcount layout and built a `67 KB` `LD_PRELOAD` shim (`libdroidvm-cxa-a15.so`) without touching `/system`.
- **UEFI & Offline Auto-KABI Kernel Modules (`guest/edk2.patch`, `host/kabi/`)**:
  - Built `4 MiB` `edk2-macos.fd` from `edk2-gunyah` (`59aca6f`) with `VIRTIO_GPU_ENABLE=FALSE` to eliminate `GunyahVirtioGpu` DXE conflict.
  - Exported `/proc/config.gz`, `5.8 MB` `/sys/kernel/btf/vmlinux`, `/proc/kallsyms`, and 495 on-device `.ko` CRCs, cross-checked against official ColorOS OTA `PKR110_15.0.0.871` `Image` (8,552 exported symbols, 8,719 unsigned allowlist entries). Built and verified `udmabuf.ko` (adapted for non-exported `shmem` seal checks) and `gunyah_host_share.ko`.
- **6-vCPU GIC Window, Adreno 830 (`GPU ID 6850`), Aqua Unlock & `gVisor` Networking**:
  - Matched 6-vCPU FDT to real GIC redistributor window `0x3ff30000+0xc0000` (leaving 2 big cores for Android composition).
  - Attached `data-store.img` (`51.5 GB` sparse single-container 7-volume APFS) and `boot.img` via `virtio-mmio`.
  - Captured 267 `loginwindow` stackshots all blocked in `SecKeychainLogin -> _SecLookupIndirectUnlockKey` (synchronous XPC waiting on absent SEP); disabled `Security/ProtectLoginKeychainWithDP` on the Data volume and installed LaunchDaemon `org.droidvm.local-directory` (`dscl` `LSPSearchPath` + `dscacheutil -flushcache` at boot) to resolve `launchctl print gui/501` error `125` and enter full Aqua Desktop (`WindowServer`, `Dock`, `Finder`, `SystemUIServer`).
  - Set `udmabuf` `size_limit_mb=1024` (avoiding 32-bit integer shift overflow `EINVAL` at `4096`) + `drm-host-mb=512`, and configured `gVisor` L3 user-mode network `macos-net` (`10.89.0.1/24`) to run `Safari` (`https://www.apple.com.cn`) alongside Android's active VPN/proxy without altering host routing tables.

---

## 2. Multi-Week Uptime Post-Mortem, Zero-Crash `2 MiB` THP Reservoir & `v0.1` Packaging (`2026-12-15`)

After 12 days and 21 hours of continuous daily phone uptime (`5.57 GB` physical RAM used by `16.35 GB` ZRAM swap), attempting to start macOS failed due to a three-way lockout:

1. **Bug 1 — Overnight `RLIMIT_NPROC` Negative Underflow (`-6` -> `EAGAIN`)**:
   - Symptom: `crosvm` exited immediately with `failed to spawn the snd backend: Try again (os error 11)`, and `su 10598 -c id` failed with `EAGAIN`.
   - Root cause: Frequent real-UID switches between `0` and `10598` inside `droidvmd` caused Linux 6.6 `ucounts->rlimit[UCOUNT_RLIMIT_NPROC]` accounting drift (`42 -> 41` observed within 70s of fresh boot, drifting to `-6` overnight).
   - Fix: Compiled `nproc_guard.ko` against OnePlus 13 stock KABI (verified all 17 `MODVERSIONS` CRCs, 7 `task_struct/cred/ucounts` BTF offsets, 3 indirect target `kCFI` hashes `kallsyms_lookup_name=0xaa7e236f`, `alloc_ucounts=0x5a446dd6`, `put_ucounts=0x9a1513a1`, and 5 callback `kCFI` hashes), restoring `uid=10598` `-6 -> 0` live without reboot.
2. **Bug 2 — Linux 6.6 `shmem` False Positives & Qualcomm Gunyah EL2 Stage-2 L3 Pool Limit (`0x9`)**:
   - After 12.9 days of uptime, `am kill-all` + `drop_caches` + `compact_memory` freed `8.52 GB` RAM, but `Zone Normal` had only `12` `order-9` (`2 MiB`) blocks (`24 MiB`) left due to scattered non-movable `zsmalloc` / `slab` pages.
   - Uncovered two Linux 6.6 `shmem` pitfalls in upstream `crosvm/mthp.rs`: (a) writing `always` to `hugepages-{16kB..1024kB}/enabled` only affects private anonymous memory, whereas `crosvm` guest RAM uses a shared `memfd` (`shmem`), which in Linux 6.6 only supports `2 MiB` PMD THPs or `4 KiB` pages; (b) `madvise(ptr, 1 MiB, MADV_COLLAPSE)` rounds `[start, end)` to `2 MiB` boundaries (`start >= end`) and returns `0` without collapsing, misleading `crosvm` into logging `1024KB: 4474 MB (100% coverage)` while `gunyah_share` observed `~30,000` scattered `4 KiB` runs per `256 MiB` chunk.
   - Splitting `SharedGuestRam` via `DROIDVM_SHIM_PARCEL_MB=256` into 13 parcels (`3,840 MiB` VM) passed host kernel `GHSM_SHARE_BLOB` (`1.44 s`), but Gunyah EL2 firmware rejected guest `MEM_ACCEPT` with `RM_ERROR_MAP_FAILED (0x9)` because EL2's fixed per-VM Stage-2 L3 page-table heap cannot map thousands of `4 KiB` runs — physical `2 MiB` (`order-9`) blocks mapped as Stage-2 L2 block descriptors are mandatory.
3. **Permanent Fix — Userspace `macos_thp_keeper` + Root Boot Module (`host/macos_thp_keeper.c`, `v0.1` `f4ca43a`)**:
   - Replaced crash-prone `gh_hugepage_reserve.ko` (online `kprobe` page-table scanning raced with ColorOS reclaim spinlocks on `12-02`) with a static `aarch64` userspace daemon `macos_thp_keeper` launched at early boot via KernelSU / Magisk / APatch `service.sh` (guarded by exact `uname -r` check for OTA safety).
   - Locks a `2 MiB`-aligned `shmem` `memfd` (`5,504 MiB` = `2,752 × 2 MiB` verified via `ShmemPmdMapped`, leaving `~18.1 GB` RAM + `16 GB` ZRAM for Android) with `setrlimit(RLIMIT_MEMLOCK, RLIM_INFINITY)` + `mlock`, sleeping at `0.00%` CPU on `inotify(IN_OPEN)` for `/dev/gunyah`.
   - Verified cold-boot & force-reboot handoff on OnePlus 13: opening `/dev/gunyah` releases all `2,752` `2 MiB` blocks in `~20 ms` (`1.35 s` before `crosvm` populates guest RAM), coalescing `4,586 MB` (`1,174,016` pages) into `1,208–1,346` contiguous runs (`state=VM_RUNNING`, `0 MiB` duplicate hold via `/proc/<pid>/exe` `/crosvm` tracking), and re-locks `5,504 MiB` `2.2 s` after VM stop.
   - Documented two UI/guest operational details: (a) keep `display_quarter_turns=0` (use middle `Screen orientation` toggle for landscape rather than `Turn display left/right`, which rotates the viewport box to `9:16` without rotating zero-copy `udmabuf` scanout); (b) `ArmDTPlatform` does not implement `PSCI SYSTEM_OFF` (`PE_halt_restart`), so stop the VM cleanly from the DroidVM VM list `Stop` button after exiting fullscreen.

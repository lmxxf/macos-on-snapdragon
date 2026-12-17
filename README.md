**English** | [简体中文](README_zh.md)

# macOS on Snapdragon — Native Gunyah + Adreno GPU Installer for Rooted Android Phones

A turnkey build and persistence toolkit for running **macOS 27.2 (`26B8125` Aqua Desktop, Finder, Terminal, and Safari networking)** with hardware-accelerated **Adreno GPU (`Turnip` + `NativeAdrenoMetal`)** inside [**DroidVM**](https://github.com/Droid-VM/DroidVM) on a rooted Qualcomm Snapdragon phone — **without flashing any boot or system partition**.

Built on top of the upstream [**Droid-VM/macOS-DroidVM**](https://github.com/Droid-VM/macOS-DroidVM) (`lateautumn233` and contributors), [**DroidVM**](https://github.com/Droid-VM/DroidVM), [**gunyah_host_mod**](https://github.com/Droid-VM/gunyah_host_mod), [**edk2-gunyah**](https://github.com/Droid-VM/edk2-gunyah), and [**UniXNU**](https://github.com/UniXNU) stack, this repository solves the four practical blockers that prevent daily reliable boots on production Android ROMs:

### Key Additions

1. **Zero-Crash Userspace `2 MiB` THP Reservoir (`macos_thp_keeper`)** — Qualcomm's Gunyah EL2 Hypervisor maintains a small fixed Stage-2 L3 page-table pool per VM, requiring guest RAM (`~4.6 GiB`) and DRM graphics pools (`512 MiB`) to be backed by physical `2 MiB` (`order-9`) blocks (otherwise `MEM_ACCEPT` fails with `RM_ERROR_MAP_FAILED 0x9` once Android ZRAM fragments memory after a day of uptime). Instead of using out-of-tree kernel page-table scanners (`gh_hugepage_reserve.ko`) that race with OEM memory reclaim spinlocks and cause spontaneous reboots, `macos_thp_keeper` locks a `2 MiB`-aligned `shmem` `memfd` (`5,504 MiB` on 24 GB phones / `4,096–4,352 MiB` on 16 GB phones) at early boot, sleeps at **0.00% CPU** via `inotify(IN_OPEN)` on `/dev/gunyah`, yields all `2 MiB` blocks in **~20 ms** the instant `crosvm` starts (`~1.35 s` before guest RAM allocation), and automatically re-locks the pool `2.2 s` after macOS shuts down.
2. **Overnight `RLIMIT_NPROC` Underflow Watchdog (`nproc_guard`)** — Frequent real-UID switches between `root` and the app UID inside `droidvmd` can drift Linux 6.6's per-UID `RLIMIT_NPROC` `ucounts` counter below zero (observed at `-6` overnight), causing the kernel to reject every `fork()` for DroidVM with `EAGAIN (os error 11)`. Our boot module auto-loads `nproc_guard.ko` bound dynamically to DroidVM's UID and reconciles the live task count every 30 seconds and across VM start/stop transitions.
3. **Partition-Free Auto-KABI Kernel Module Builder & Offline `BTF + kCFI` Auditor** — Production OEM kernels enable `MODVERSIONS` and Clang `kCFI`, rejecting generic GKI prebuilts. `host/kabi/` captures `/proc/config.gz`, `/sys/kernel/btf/vmlinux`, and symbol CRCs over ADB, builds exact-match `udmabuf.ko` (patched with `kvmalloc_array / kvfree` so large Metal texture blobs never fail with `ENOMEM` and cause display flicker once high-order `order-7..10` contiguous buddy blocks fragment after multi-day uptime), `gunyah_host_share.ko`, and `nproc_guard.ko`, and verifies **100% of symbol CRCs, BTF struct layouts, and kCFI target/callback hashes** offline before packaging a flashable **KernelSU / Magisk / APatch** module (ships with pre-audited binaries for OnePlus 13 `PJZ110` `6.6.66-android15-8-abogki428889875-4k`).
4. **Android 15 `libc++` Shim & Automated macOS 27.2 Aqua Unlock Pipeline** — Supplies a `67 KB` per-VM `LD_PRELOAD` shim (`libdroidvm-cxa-a15.so`) for stock Android 15 `libc++.so`, disables `Security/ProtectLoginKeychainWithDP` for no-SEP virtual machines (fixing the `loginwindow` `_SecLookupIndirectUnlockKey` hang), installs an `org.droidvm.local-directory` LaunchDaemon (`LSPSearchPath` + `dscacheutil -flushcache` to fix `gui/501` error `125`), configures a `512 MiB` DRM pool + `1,024 MiB` `udmabuf` cap (avoiding the `4,096 MiB` 32-bit shift overflow), and wires `gVisor` user-mode L3 networking (`10.89.0.1/24`) so Safari works without disturbing Android VPN/proxy routes.

---

## Requirements

| Component | Requirement |
|---|---|
| **Android Phone** | **Qualcomm Snapdragon 8 Elite (`SM8750`)** (verified on OnePlus 13 `PJZ110`, 24 GB RAM, ColorOS 15) or compatible **8 Gen 3 (`SM8650`)**; **16 GB–24 GB RAM**; Rooted (**KernelSU / Magisk / APatch**); `4 KiB` page ARM64 GKI kernel with `/dev/gunyah`, `/dev/kgsl-3d0`, `/sys/kernel/btf/vmlinux`, and `CONFIG_MODULE_SIG_FORCE` **not** set |
| **Android App** | Compatible **DroidVM** dev build installed (reference [`54005d7`](https://github.com/Droid-VM/DroidVM/tree/54005d71200d5432f67a0b1fa50c904df27251bc)), granted Root permission, and opened once |
| **Linux Build Host** | Ubuntu / Debian Linux (`Python 3.11+`, `git`, `adb`, `kmod`, `clang-18`, `lld-18`, `llvm-18`, `gcc-aarch64-linux-gnu`, `device-tree-compiler`, `acpica-tools`, `mtools`, `bpftool`); guest image assembly additionally uses upstream Linux/Darling tools, `sudo`, loop devices, and `linux-apfs-rw` (`x86_64` host recommended for pinned `ipsw` tooling) |
| **Apple Firmware** | **No Apple firmware or copyrighted binaries are distributed in this repo.** `build-guest` fetches required IPSW slices (`26B8125` & `26B123`) directly from Apple's official CDN on your machine |

---

## Quick Start (4 Steps)

Connect your rooted Snapdragon phone over USB (`adb devices`; set `export ANDROID_SERIAL=<serial>` if multiple devices are attached).

### 1. Run Read-Only Device Preflight & Build Host Support Package

```bash
git clone https://github.com/lmxxf/macos-on-snapdragon.git
cd macos-on-snapdragon

python3 macos_snapdragon.py doctor
python3 macos_snapdragon.py build-host
```

- `doctor` performs a strictly read-only check of SoC, RAM tier, `/dev/gunyah`, `/dev/kgsl-3d0`, BTF availability, `CONFIG_MODULE_SIG_FORCE`, and active THP / module status.
- `build-host` compiles the static `macos_thp_keeper` binary and `libdroidvm-cxa-a15.so` shim, selects or builds ABI/kCFI-verified `.ko` modules for your running kernel (see [`host/kabi/README.md`](host/kabi/README.md) when building for a new kernel release), and outputs `out/macos_on_snapdragon_host.zip`.

### 2. Install the KernelSU / Magisk / APatch Boot Module & Reboot Once

Flash `out/macos_on_snapdragon_host.zip` in your Root Manager app, **or** install directly over ADB:

```bash
python3 macos_snapdragon.py install-host --apply
adb reboot
```

After rebooting, unlock the phone and open **DroidVM** once so `droidvmd` initializes.

### 3. Build the macOS 27.2 Guest Image Locally

```bash
python3 macos_snapdragon.py build-guest --prepare-only
python3 out/guest/macOS-DroidVM/scripts/setup-env.py host
python3 macos_snapdragon.py build-guest
```

During the Data-volume staging step, you will be prompted to set a local password for the macOS administrator account `droid`.

### 4. Deploy to Phone & Boot

With all VMs stopped in DroidVM:

```bash
python3 macos_snapdragon.py deploy --apply
```

*(Omitting `--apply` performs a non-destructive dry-run preview.)*

Open **DroidVM** on your phone and tap **▶ (Start)** on the macOS 27.2 VM:
- If DroidVM shows a **"Kernel module not loaded"** preflight dialog (because the UI checks generic `*_gki_6.6` filenames while our exact-KABI modules are loaded as `udmabuf`, `gunyah_host_share`, and `nproc_guard`), tap **"Start anyway" (`仍要开机`)** — `macos_thp_keeper` automatically hands over the `2 MiB` hugepage pool in milliseconds and boots straight into the 1080p Golden Gate Bridge login screen.
- **Keyboard Input Tip (Chinese / CJK Android IMEs):** DroidVM's default `System keyboard` mode uses a hidden `EditText` that forwards `commitText` only and ignores CJK IME pre-edit `setComposingText` buffers (causing Chinese IMEs like Sogou/Baidu in Pinyin mode to swallow keystrokes invisibly). Tap the floating menu button (**`⋮`**) and switch Keyboard Mode to **`Laptop keyboard` (`笔记本键盘`)** for direct `evdev` physical scancode pass-through.

---

## Daily Operation & Memory Control

Check live module health, `nproc_guard` counter status, and `2 MiB` THP reservoir coverage at any time:

```bash
adb shell "su -c '/data/adb/modules/macos_on_snapdragon_host/ctl.sh status'"
```

When macOS is stopped, the reservoir holds `5,504 MiB` on 24 GB phones (`4,096–4,352 MiB` on 16 GB phones) so `2 MiB` physical blocks stay unfragmented across multi-week uptimes. While macOS is running (`state=VM_RUNNING`), the keeper holds `0 MiB`. If you temporarily want to return all reserved RAM to Android without disabling the module:

```bash
# Return reserved 2 MiB THPs to Android immediately
adb shell "su -c '/data/adb/modules/macos_on_snapdragon_host/ctl.sh release'"

# Re-lock 2 MiB THPs when free contiguous blocks are available
adb shell "su -c '/data/adb/modules/macos_on_snapdragon_host/ctl.sh acquire'"
```

---

## Engineering Notes & Known Limitations

- **Linux 6.6 `shmem` THP Behavior:** On Android 15 (`Linux 6.6`), per-size `hugepages-*/enabled` sysfs knobs only govern anonymous private memory, while `crosvm` guest RAM uses `memfd` (`shmem`), which only supports `2 MiB` PMD THPs or `4 KiB` base pages — and `madvise(MADV_COLLAPSE)` on sub-`2 MiB` ranges rounds to an empty PMD range and returns `0` without collapsing. Always verify actual `2 MiB` backing via `ShmemPmdMapped` (as `macos_thp_keeper` and `doctor` do).
- **External Portable Monitor Cursor Drift:** While native `1920×1080` touch and keyboard/mouse interaction on the phone screen work smoothly for `Finder`, `Terminal`, and `Safari`, connecting an external USB-C portable display currently exhibits virtual cursor coordinate drift between the Android display presenter and guest input devices. Treat this setup as a hardware virtualization and kernel engineering playground rather than a daily desktop replacement.

---

## Credits & License

- **Upstream Projects:** [**Droid-VM/macOS-DroidVM**](https://github.com/Droid-VM/macOS-DroidVM) (`lateautumn233` et al.), [**Droid-VM/DroidVM**](https://github.com/Droid-VM/DroidVM), [**Droid-VM/gunyah_host_mod**](https://github.com/Droid-VM/gunyah_host_mod), [**Droid-VM/edk2-gunyah**](https://github.com/Droid-VM/edk2-gunyah), [**UniXNU**](https://github.com/UniXNU), and [**Mesa Turnip / Freedreno**](https://gitlab.freedesktop.org/mesa/mesa).
- **License:** Kernel modules and host adaptations are released under [**GPL-2.0-or-later**](LICENSE); component-specific notices (`Apache-2.0 with LLVM Exceptions` for the Android 15 `libc++` shim, `BSD-2-Clause-Patent` for EDK2 patches) are documented in [`NOTICE.md`](NOTICE.md).

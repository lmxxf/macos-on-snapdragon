[简体中文](README_zh.md) · English

# macOS on Snapdragon · v0.1

Build a macOS 27.2 guest for **DroidVM on a rooted Android phone**, with a Linux build host. Android stays installed. The installer writes VM files and an optional root-manager module, never a boot partition. This is experimental kernel and virtualization work. Use a backed-up test device with a working recovery path.

**Built on [macOS-DroidVM](https://github.com/Droid-VM/macOS-DroidVM) by lateautumn233 and contributors, [DroidVM](https://github.com/Droid-VM/DroidVM), [gunyah_host_mod](https://github.com/Droid-VM/gunyah_host_mod), [edk2-gunyah](https://github.com/Droid-VM/edk2-gunyah) and [UniXNU](https://github.com/UniXNU).** This repository packages the phone adaptations. Gunyah runs the VM. The graphics path uses NativeAdreno, Turnip and the DRM2KGSL proxy to access the phone's Adreno GPU. Android still owns the physical device.

| What has been tested | Scope |
|---|---|
| Original phone bring-up | OnePlus 13 PJZ110, Snapdragon 8 Elite SM8750, 24 GB, Android 15, GKI 6.6.66. Finder, Dock and Safari were observed on 27.2 (26B8125 with the 26B123 kernel collection). |
| Installer validation | Read-only doctor on that live phone. Offline host rebuild, ABI checks, ZIP, pinned source patches, UEFI build and replay of a previously captured six-CPU FDT. No installation or VM restart during validation. |
| Still experimental | Clean-room Apple guest build, fresh deployment and flashing via each root manager. Other ROMs and 8 Gen 3 devices need independent verification. External-display virtual mouse coordinates may drift. |

## Before starting

- **Phone** — Snapdragon 8 Elite or a compatible 8 Gen 3 candidate, 16 or 24 GB RAM, root, ADB authorization, Gunyah exposed at `/dev/gunyah`, KGSL at `/dev/kgsl-3d0`, 4 KiB ARM64 kernel pages, BTF and loadable modules without forced signing. A matching SoC alone is insufficient. Install a compatible DroidVM build (reference source [54005d7](https://github.com/Droid-VM/DroidVM/tree/54005d71200d5432f67a0b1fa50c904df27251bc)), grant root and open the app.
- **Host** — Linux, Python 3.11+, git, adb, kmod, binutils, gcc-aarch64-linux-gnu, dtc/fdtget, patch, iasl. Guest builds additionally need the upstream Linux/Darling toolchain, matching kernel headers, sudo, loop devices and permission to load linux-apfs-rw on the **build host**. Prefer an isolated Linux VM. The pinned ipsw tool targets x86-64. A native ARM64 host may need a different guest build machine.
- **Inputs** — only use software you are authorized to run. Check the applicable Apple license and hardware restrictions. No Apple firmware or system images are shipped. Local builds request the selected IPSW members from Apple's CDN. SDKs, tools and other dependencies follow the upstream lock file. Network and disk requirements are substantial.

## Fresh installation

Run from the repository root. Select a single connected phone with `export ANDROID_SERIAL=...`. Never replace a working installation to try this recipe.

**1. Inspect and build.** Doctor reads status without opening Gunyah. On first use build-host copies config, BTF and the Android libc++ link input to `out/device`. Keep this directory private and use a new capture after any OTA.

```bash
python3 macos_snapdragon.py doctor
python3 macos_snapdragon.py build-host
```

**2. Install the host package.** Use the module manager in KernelSU, Magisk or APatch to install `out/macos_on_snapdragon_host.zip`. Alternatively use the direct ADB module directory installer below, **not both**. Reboot manually and open DroidVM again. If the legacy `oneplus13_droidvm_macos` module is already working, keep it. Do not install two keepers.

```bash
python3 macos_snapdragon.py install-host --apply
```

**3. Build the guest locally.** Preparation fetches pinned trees, applies patches and checks the Apple URLs. Read the upstream host dependency list and install the tools before running the full build. Stage prompts for the new guest administrator `droid` password. No default password is supplied.

```bash
python3 macos_snapdragon.py build-guest --prepare-only
python3 out/guest/macOS-DroidVM/scripts/setup-env.py host
python3 macos_snapdragon.py build-guest
```

**4. Deploy with all VMs stopped.** Without `--apply`, both write commands are dry runs. Deployment creates a fresh `MacOS-snapdragon` folder, registers the VM, briefly starts and stops its placeholder for the actual FDT, then builds and pushes its boot disk. Existing VM IDs or disks are refused. A partial install needs inspection before retrying. Do not delete an existing Data disk.

```bash
python3 macos_snapdragon.py deploy --apply
```

Start the new instance in DroidVM. If the UI reports “kernel module not loaded”, check the three modules and device nodes first. If present, choose **Start anyway**. The old kernel hugepage reserve module is intentionally absent.

## Daily operation

```bash
adb shell "su -c '/data/adb/modules/macos_on_snapdragon_host/ctl.sh status'"
```

Use `release` to give memory back to Android and pause automatic acquisition, `acquire` to resume when no VM is active. The service sets the system shmem THP policy to always, requests compaction and attempts to lock 5,504 MiB on 24 GB phones or 4,096/4,352 MiB on 16 GB phones. This consumes real Android memory. Disable the module in the manager and reboot to revert its boot behavior. VM files remain separate.

## What the installer changes

- The keeper aligns a memfd mapping to 2 MiB, advises huge pages, faults pages in and checks ShmemPmdMapped before mlock. It waits on IN_OPEN on Gunyah, yields on **any** open, watches crosvm through procfs and allows a 2.2 s reclamation interval after exit. The original phone showed roughly 1.35 s of lead time and about 20 ms to release. Timing and page reuse are not guaranteed. Two details in [crosvm mthp.rs](https://github.com/Droid-VM/crosvm/blob/849e05f12d5c8d4c36af8e15763986d242cd43b5/hypervisor/src/gunyah/mthp.rs) matter on Linux 6.6. Per-size anonymous THP knobs do not establish shmem coverage. A successful collapse request can include already-large pages, and the attempted sub-PMD sizes do not prove physical folio sizes. Check the actual mapping.
- The UID guard periodically reconciles DroidVM's NPROC count with live tasks, including on VM transitions. A negative count of −6 accompanied EAGAIN in the original session. This mitigates accounting drift, not its upstream cause. No hardcoded app UID.
- The guest uses six real vCPUs, a 512 MiB DRM host pool, 1,024 MiB udmabuf limit and two virtio-mmio disks. The measured GIC redistributor was 0x3ff30000 + 0xc0000. A 4,096 MiB limit can overflow a 32-bit shift. Android 15 uses a per-VM libc++ shim. DroidVM IPC configures the gVisor L3 network macos-net (10.89.0.1/24, DHCP, SNAT) without changing Android routes. VPN coexistence depends on the ROM.
- On the guest Data volume, the Security feature override disables ProtectLoginKeychainWithDP for this no-SEP environment. A LaunchDaemon applies LSPSearchPath and flushes directory caches at startup to address Aqua session error 125. Local password login remains required. The reduced guest protections make this unsuitable for sensitive accounts.

See [Auto-KABI and validation](host/kabi/README.md) and [licensing](NOTICE.md).

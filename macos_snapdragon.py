#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build on Linux. Only install-host and deploy can change a phone."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess as sp
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
PROFILE = ROOT / "prebuilt/oneplus13-6.6.66-abogki428889875"
HOST = ROOT / "host"
ID = "macos_on_snapdragon_host"
LEGACY = "oneplus13_droidvm_macos"
NAMES = ("udmabuf", "gunyah_host_share", "nproc_guard")
SHIM = "libdroidvm-cxa-a15.so"


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(cmd):
    return sp.check_output(cmd, text=True).strip()


class Phone:
    def __init__(self, serial):
        devices = [
            r.split()[0]
            for r in read(["adb", "devices"]).splitlines()[1:]
            if r.endswith("\tdevice")
        ]
        if not serial and len(devices) == 1:
            serial = devices[0]
        require(serial in devices, "Select exactly one authorized device with --serial")
        self.serial = serial
        self.cmd = ["adb", "-s", serial]

    def get(self, cmd):
        return sp.check_output(
            [*self.cmd, "exec-out", "su -c " + shlex.quote(cmd)], timeout=120
        )

    def text(self, cmd):
        return self.get(cmd).decode().strip()

    def snapshot(self, d, full=False):
        require(not d.exists(), f"{d} exists; choose a fresh --device directory")
        d.mkdir(mode=0o700, parents=True)
        for key, path in [
            ("config.gz", "/proc/config.gz"),
            ("vmlinux.btf", "/sys/kernel/btf/vmlinux"),
            ("libc++.so", "/system/lib64/libc++.so"),
        ]:
            (d / key).write_bytes(self.get("cat " + path))
        (d / "release").write_text(self.text("uname -r") + "\n")
        if full:
            (d / "kallsyms.txt").write_bytes(self.get("cat /proc/kallsyms"))
            names = self.text(
                'find /system_dlkm/lib/modules /vendor_dlkm/lib/modules -name "*.ko" 2>/dev/null'
            ).splitlines()
            for name in names:
                require(
                    re.fullmatch(
                        r"/(system|vendor)_dlkm/lib/modules/[\w./-]+\.ko", name
                    )
                    and ".." not in Path(name).parts,
                    "Unexpected module path",
                )
                target = d / name[1:]
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_bytes(self.get("cat " + shlex.quote(name)))
        return d


def doctor(phone):
    # Deliberately do not open the Gunyah device, connect to droidvmd or touch sysfs controls.
    require(phone.text("id -u") == "0", "Root via su is required")
    print(
        phone.text("""
echo "Model: $(getprop ro.product.model)   SoC: $(getprop ro.soc.model)   Android: $(getprop ro.build.version.release)"
echo "Kernel: $(uname -r)"
for dev in /dev/gunyah /dev/kgsl-3d0 /dev/gunyah_share /dev/udmabuf; do
    if [ -c "$dev" ]; then echo "  OK $dev"; else echo "  absent $dev"; fi
done
grep -E '^(MemTotal|MemAvailable|ShmemHugePages|ShmemPmdMapped|AnonHugePages):' /proc/meminfo
cat /sys/kernel/mm/transparent_hugepage/shmem_enabled
grep -E '^(udmabuf|gunyah_host_share|nproc_guard|gh_hugepage_reserve) ' /proc/modules | cut -d' ' -f1-5
for dir in /data/adb/modules/macos_on_snapdragon_host /data/adb/modules/oneplus13_droidvm_macos; do
    if [ -d "$dir" ]; then echo "Installed: $dir"; fi
done
for f in /dev/macos_thp_keeper.status /sys/kernel/nproc_guard/status; do
    if [ -r "$f" ]; then cat "$f"; fi
done
echo "BTF: $(sha256sum /sys/kernel/btf/vmlinux)"
""")
    )
    config = gzip.decompress(phone.get("cat /proc/config.gz"))
    for key in [
        "MODULES",
        "MODVERSIONS",
        "MODULE_SIG_FORCE",
        "CFI_CLANG",
        "TRANSPARENT_HUGEPAGE",
    ]:
        print(
            f"CONFIG_{key}:",
            "yes" if f"CONFIG_{key}=y".encode() in config.splitlines() else "no",
        )
    require(b"CONFIG_MODULE_SIG_FORCE=y" not in config, "Signed modules enforced")
    kb = phone.text("grep ^MemTotal: /proc/meminfo").split()[1]
    require(kb.isdigit() and int(kb) >= 13631488, "Needs 16 GB or more")
    require(
        phone.text(
            "test -c /dev/gunyah && test -c /dev/kgsl-3d0 && test -r /sys/kernel/btf/vmlinux && echo yes"
        )
        == "yes",
        "Missing host prerequisites",
    )
    print("Root + device nodes + BTF available. Eligibility is not a load test.")


def check_prebuilt(d):
    proof = json.loads((PROFILE / "checks.json").read_text())
    require(
        (d / "release").read_text().strip() == proof["release"]
        and sha(d / "vmlinux.btf") == proof["btf"],
        "No exact release/BTF match. Use capture and --source.",
    )
    for name in NAMES:
        ko = PROFILE / (name + ".ko")
        require(
            sha(ko) == proof["modules"][name]["sha256"], f"{name}: checksum mismatch"
        )
        require(
            read(["modinfo", "-F", "vermagic", ko]) == proof["vermagic"],
            "Wrong vermagic",
        )
        require(
            len(read(["modprobe", "--show-modversions", ko]).splitlines())
            == proof["modules"][name]["versions"],
            "CRC inventory changed",
        )
        print(
            name,
            "matches audited reference",
            proof["modules"][name]["versions"],
            "CRCs",
        )
    return PROFILE


def build(a):
    d = a.device
    if not d.exists():
        require(
            not (a.source or a.prepared),
            "Run capture --full and supply the matching Image first",
        )
        Phone(a.serial).snapshot(d)
    if a.serial:
        phone = Phone(a.serial)
        require(
            phone.text("uname -r") == (d / "release").read_text().strip()
            and phone.text("sha256sum /sys/kernel/btf/vmlinux").split()[0]
            == sha(d / "vmlinux.btf"),
            "Captured kernel does not match the selected device",
        )
    rel = (d / "release").read_text().strip()
    config = gzip.decompress((d / "config.gz").read_bytes())
    require(
        b"CONFIG_MODULE_SIG_FORCE=y" not in config
        and b"CONFIG_ARM64_4K_PAGES=y" in config,
        "Requires unsigned module support and 4K pages",
    )
    if a.source or a.prepared:
        require(
            (d / "Image").is_file(),
            "Place the matching decompressed kernel Image in the capture directory",
        )
        vermagic = {
            read(["modinfo", "-F", "vermagic", ko])
            for ko in d.glob("system_dlkm/**/*.ko")
        }
        exact = [v for v in vermagic if v.split()[0] == rel]
        require(len(exact) == 1, "Need matching system_dlkm donors from capture --full")
        (d / "vermagic").write_text(exact[0] + "\n")
        modules = OUT / "rebuild"
        sp.run(
            [
                sys.executable,
                HOST / "kabi/build.py",
                d,
                modules,
                "--source" if a.source else "--prepared",
                a.source or a.prepared,
            ],
            check=True,
        )
    else:
        modules = check_prebuilt(d)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        dest = Path(tmp) / ID
        shutil.copytree(HOST / "module", dest)
        (dest / "bin").mkdir()
        (dest / "kmods").mkdir()
        for n in NAMES:
            shutil.copyfile(modules / (n + ".ko"), dest / "kmods" / (n + ".ko"))
        (dest / "release").write_text(rel + "\n")
        (dest / "btf.sha256").write_text(sha(d / "vmlinux.btf") + "\n")
        cc = [a.cc, "-Wall", "-Wextra", "-Werror", "-O2"]
        sp.run(
            [
                *cc,
                "-static",
                "-s",
                HOST / "macos_thp_keeper.c",
                "-o",
                dest / "bin/macos_thp_keeper",
            ],
            check=True,
        )
        sp.run(
            [
                *cc,
                "-shared",
                "-fPIC",
                "-nostdlib",
                "-Wl,-z,defs",
                "-Wl,-soname," + SHIM,
                HOST / "runtime/cxa-init.c",
                HOST / "runtime/exception-ptr.S",
                d / "libc++.so",
                "-o",
                dest / "bin" / SHIM,
            ],
            check=True,
        )
        for f in (dest / "bin").iterdir():
            require("AArch64" in read(["readelf", "-h", f]), "Wrong compiler target")
        if (OUT / ID).exists():
            shutil.rmtree(OUT / ID)
        dest.rename(OUT / ID)
    (OUT / "host.json").write_text(
        json.dumps(
            {
                str(f.relative_to(OUT / ID)): sha(f)
                for f in (OUT / ID).rglob("*")
                if f.is_file()
            },
            indent=2,
        )
    )
    package()


def package():
    root = OUT / ID
    manifest = json.loads((OUT / "host.json").read_text())
    dest = OUT / (ID + ".zip")
    for f, digest in manifest.items():
        require(sha(root / f) == digest, f"Changed host artifact: {f}")
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(manifest):
            z.write(root / f, f)
    with zipfile.ZipFile(dest) as z:
        require(z.testzip() is None, "Bad ZIP")
    print(dest, sha(dest))


def main():
    os.umask(0o022)
    OUT.mkdir(exist_ok=True)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for cmd in [
        "doctor",
        "capture",
        "build-host",
        "package-module",
        "build-guest",
        "install-host",
        "deploy",
    ]:
        p = sub.add_parser(cmd)
        if cmd not in ("package-module", "build-guest"):
            p.add_argument("--serial", default=os.getenv("ANDROID_SERIAL"))
        if cmd in ("capture", "build-host"):
            p.add_argument("--device", type=Path, default=OUT / "device")
        if cmd == "capture":
            p.add_argument("--full", action="store_true")
        if cmd == "build-host":
            g = p.add_mutually_exclusive_group()
            g.add_argument("--source", type=Path)
            g.add_argument("--prepared", type=Path)
            p.add_argument("--cc", default="aarch64-linux-gnu-gcc")
        if cmd in ("deploy", "install-host"):
            p.add_argument("--apply", action="store_true")
        if cmd == "build-guest":
            p.add_argument("--plan", action="store_true")
            p.add_argument("--prepare-only", action="store_true")
    a = parser.parse_args()
    if a.cmd == "doctor":
        doctor(Phone(a.serial))
    elif a.cmd == "capture":
        Phone(a.serial).snapshot(a.device, a.full)
    elif a.cmd == "build-host":
        build(a)
    elif a.cmd == "package-module":
        package()
    else:
        from guest.pipeline import execute

        execute(a)


if __name__ == "__main__":
    main()

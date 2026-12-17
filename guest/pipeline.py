# SPDX-License-Identifier: GPL-2.0-or-later
"""Pinned guest recipe. All checkout modifications live under out/."""

import hashlib
import json
import os
import plistlib
import shutil
import subprocess as sp
import sys
from urllib.parse import urlsplit

from macos_snapdragon import ROOT, OUT, Phone, ID, LEGACY, SHIM, package, read, require

HERE = ROOT / "guest"
BASE = OUT / "guest"
MAC = BASE / "macOS-DroidVM"
EDK = BASE / "edk2-gunyah"
DISK = MAC / "artifacts/27.2/disk"
PRODUCT = [sys.executable, "scripts/product.py", "--product", "k27-oneplus-mmio"]
PINS = {
    MAC: ("Droid-VM/macOS-DroidVM", "524d27bf57ae92375aa39e3a81e11727c08973ff"),
    EDK: ("Droid-VM/edk2-gunyah", "59aca6fa1d3368fb288b4d70d8472890d39357ef"),
    BASE / "block": (
        "UniXNU/NativeVirtioBlock",
        "5f5881dd58ba039edaff5b1d850dd308bd93f89a",
    ),
    BASE / "storage": (
        "apple-oss-distributions/IOStorageFamily",
        "7edb88fbae296fb7c8ce2f64e115e116e566d51c",
    ),
    BASE / "network": (
        "apple-oss-distributions/IONetworkingFamily",
        "bb910e2b458939f6b1f53c0fa6907f258b431ea4",
    ),
}


def run(*cmd, cwd=MAC):
    print("+", *cmd, flush=True)
    sp.run(cmd, cwd=cwd, check=True)


def checkout(folder, repo, commit):
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / ".git").exists():
        run("git", "init", "-q", cwd=folder)
        run(
            "git",
            "remote",
            "add",
            "origin",
            f"https://github.com/{repo}.git",
            cwd=folder,
        )
    if sp.run(
        ["git", "rev-parse", "-q", "--verify", "HEAD"], cwd=folder, stdout=sp.DEVNULL
    ).returncode:
        run("git", "fetch", "--depth=1", "origin", commit, cwd=folder)
        run("git", "checkout", "-q", "--detach", commit, cwd=folder)
    require(
        read(["git", "-C", folder, "rev-parse", "HEAD"]) == commit,
        f"Wrong revision in {folder}",
    )


def patch(folder, name):
    cmd = ["git", "apply", "--whitespace=nowarn"]
    path = HERE / name
    if sp.run([*cmd, "-R", "--check", path], cwd=folder, stderr=sp.DEVNULL).returncode:
        run(*cmd, path, cwd=folder)


def aqua():
    flags = {"ProtectLoginKeychainWithDP": {"Enabled": False}}
    job = {
        "Label": "org.droidvm.local-directory",
        "RunAtLoad": True,
        "ProgramArguments": [
            "/bin/sh",
            "-c",
            "/usr/bin/dscl /Search -create / SearchPolicy dsAttrTypeStandard:LSPSearchPath && /usr/bin/dscacheutil -flushcache",
        ],
    }
    return {
        "Library/Preferences/FeatureFlags/Domain/Security.plist": flags,
        "Library/LaunchDaemons/org.droidvm.local-directory.plist": job,
    }


def prepare():
    for path, (repo, sha) in PINS.items():
        checkout(path, repo, sha)
    patch(EDK, "edk2.patch")
    patch(MAC, "mmio.patch")
    bridge = BASE / "ios/tools/droidvm-app.py"
    bridge.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HERE / "ipc.py", bridge)
    cfg = json.loads((HERE / "product.json").read_text())
    for item in cfg["inputs"]["ipsws"]:
        url = urlsplit(json.loads((MAC / item["profile"]).read_text())["ipsw"]["url"])
        require(
            url.scheme == "https" and url.hostname == "updates.cdn-apple.com",
            "Unexpected firmware origin",
        )
    # Stage the plists on the mounted Data volume, before the store bitmap is finalized.
    stage = MAC / "scripts/stage-gpu-plugin.py"
    src = stage.read_text()
    marker = "                home_job = mount / USER_HOME_JOB"
    if "# Snapdragon Aqua" not in src:
        require(src.count(marker) == 1, "Stage layout changed")
        src = src.replace(
            marker,
            """                # Snapdragon Aqua
                for rel in ('Library/Preferences/FeatureFlags/Domain/Security.plist',
                            'Library/LaunchDaemons/org.droidvm.local-directory.plist'):
                    subprocess.run(['sudo','install','-D','-o','0','-g','0','-m','644',
                                    str(ROOT/'out/aqua'/rel),str(mount/rel)],check=True)
"""
            + marker,
        )
        src = src.replace(
            "    args = parser.parse_args()",
            """    args = parser.parse_args()
    if args.user == "droid:ASK":
        import getpass
        secret = getpass.getpass("New guest login password for droid: ")
        if not secret or secret != getpass.getpass("Confirm: "):
            raise SystemExit("Empty password or mismatch")
        args.user = "droid:" + secret""",
        )
        stage.write_text(src)
    for rel, values in aqua().items():
        f = MAC / "out/aqua" / rel
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_bytes(plistlib.dumps(values))
    cfg["disk"]["user"] = "droid:ASK"
    (MAC / "configs/product-k27-oneplus-mmio.json").write_text(
        json.dumps(cfg, indent=2)
    )
    return cfg


def board_inputs():
    """Extra MMIO devices not present in the upstream PCI product."""
    inc = MAC / "out/x12377/phone-headers"
    (inc / "IOKit").mkdir(parents=True, exist_ok=True)
    for name in ("network", "storage"):
        link = inc / "IOKit" / name
        if not link.exists():
            link.symlink_to(BASE / name, target_is_directory=True)
    (inc / "TargetConditionals.h").touch()
    patched = inc / "NativeVirtioBlock.cpp"
    run(
        "patch",
        "-s",
        "-o",
        patched,
        BASE / "block/NativeVirtioBlock.cpp",
        "overlay/kext/NativeVirtioBlock.patch",
    )
    # NativeRamBlock's upstream helper defaults to the earlier e-obj build.
    helper = MAC / "scripts/build-native-ram-block.py"
    s = helper.read_text()
    if "'--obj', 'k27-obj'" not in s:
        old = "'-I', str(ROOT / 'out/x12377/storage-abi/include')"
        require(old in s, "Storage helper changed")
        helper.write_text(
            s.replace(
                old, "'--obj', 'k27-obj', '-I', str(ROOT / 'out/x12377/phone-headers')"
            )
        )
    return inc


def build_guest(a):
    if a.plan:
        for path, (repo, rev) in PINS.items():
            print(repo, rev)
        print(
            "edk2 (no GPU driver) → toolchain → x12377 → sources → Apple inputs → disk → kernel → kexts → KC → GPU → Aqua"
        )
        return
    cfg = prepare()
    inc = board_inputs()
    if a.prepare_only:
        run(*PRODUCT, "env")
        return
    require(
        not (DISK / "data-store.img").exists(),
        "Existing guest disk. Move it aside before a new build.",
    )
    run("bash", HERE / "uefi.sh", cwd=EDK)
    shutil.copyfile(EDK / "edk2-gunyah.fd", BASE / "edk2-macos.fd")
    for step in ["toolchain", "x12377", "sources"]:
        run(sys.executable, "scripts/setup-env.py", step)
    run(*PRODUCT, "inputs")
    run(*PRODUCT, "kernel")
    run(*PRODUCT, "kexts")
    run(sys.executable, "scripts/build-native-ram-block.py")
    for name, source, headers, extra in [
        (
            "NativeVirtioBlock",
            inc / "NativeVirtioBlock.cpp",
            BASE / "block",
            ["-D", "U:TARGET_OS_OSX", "-D", "TARGET_OS_OSX=1"],
        ),
        (
            "DroidVMEthernet",
            "overlay/kext/DroidVMEthernet.cpp",
            MAC / "overlay/droidvm/drivers/NativeVirtioBlock",
            [],
        ),
    ]:
        run(
            sys.executable,
            "scripts/build-native-kext.py",
            name,
            source,
            "overlay/kext/NativeKextGlue.cpp",
            "--obj",
            "k27-obj",
            "-I",
            headers,
            "-I",
            inc,
            *extra,
        )
    run(*PRODUCT, "kc")
    run(*PRODUCT, "gpu", "--deps")
    run(*PRODUCT, "disk", cfg["disk"]["dir"])
    run(*PRODUCT, "stage", "--user", "droid:ASK")
    (BASE / "staged").write_text((DISK / "disk.json").read_text())


def validate_fdt(fdt):
    def children(node):
        return read(["fdtget", "-l", fdt, node]).splitlines()

    def reg(node):
        return [
            int(i, 16) for i in read(["fdtget", "-t", "x", fdt, node, "reg"]).split()
        ]

    require(
        len([x for x in children("/cpus") if x.startswith("cpu@")]) == 6,
        "Expected six real vCPUs",
    )
    values = reg("/intc")
    require(
        len(values) >= 8 and values[6:8] == [0, 6 * 0x20000],
        "Wrong GIC redistributor span",
    )
    require(values[5] + values[7] == values[1], "Unexpected GIC layout")
    pools = [
        reg("/reserved-memory/" + n)
        for n in children("/reserved-memory")
        if n.startswith("drm2kgsl_host@")
    ]
    require(
        len(pools) == 1 and pools[0][-2:] == [0, 512 << 20], "DRM host pool mismatch"
    )
    print(f"FDT: 6 CPUs, GICR {values[5]:#x}+{values[7]:#x}, DRM 512 MiB")


def network(app, ipc):
    import uuid

    name = "macos-net"
    ipv4 = {
        "cidr": "10.89.0.1/24",
        "snat": True,
        "dhcp": {"enabled": True, "offset_start": 100, "offset_end": 200},
    }
    net = {
        "schema": 2,
        "id": str(uuid.uuid4()),
        "name": name,
        "bridge_name": name,
        "auto_up": True,
        "bridge_type": "gvisor",
        "uplink_mode": "l3",
        "l3": {"vlans": [{"vlan_id": 0, "ipv4": ipv4}]},
    }
    folder = app.ios.APP + "/files/networks.json"
    raw = app.sh(f"if [ -f {folder} ]; then cat {folder}; fi")
    found = [
        n
        for n in (json.loads(raw)["networks"] if raw.strip() else [])
        if name in (n.get("name"), n.get("bridge_name"))
    ]
    if found:
        old = found[0]
        require(
            len(found) == 1
            and old.get("bridge_type") == "gvisor"
            and old.get("uplink_mode") != "l2"
            and any(
                v.get("ipv4", {}).get("cidr") == ipv4["cidr"]
                and v["ipv4"].get("snat")
                and v["ipv4"].get("dhcp", {}).get("enabled")
                for v in old["l3"]["vlans"]
            ),
            "Incompatible macos-net already exists",
        )
    else:
        app.ios.require_success(
            "network_create", ipc.call("network_create", config=net)
        )
    # droidvmd starts the gVisor network when the NIC attaches.
    return app.network_id()


def install_host(phone):
    package()
    path = "/data/adb/modules/" + ID
    require(
        phone.text(
            f"test ! -e {path} && test ! -e {path}.new && test ! -e /data/adb/modules/{LEGACY} && echo yes"
        )
        == "yes",
        "An existing module or staging directory must be dealt with first",
    )
    root = OUT / ID
    archive = sp.check_output(["tar", "-cf", "-", "-C", root, "."])
    import shlex

    cmd = f"set -e; mkdir -m 755 {path}.new; cd {path}.new; tar xf -; chmod 755 service.sh ctl.sh bin/macos_thp_keeper; cd ..; mv {ID}.new {ID}"
    sp.run(
        [*phone.cmd, "shell", "-T", "su -c " + shlex.quote(cmd)],
        input=archive,
        check=True,
    )
    print("Host module installed. Reboot manually, then open DroidVM.")


def deploy(phone):
    import importlib.util

    package()
    require(
        (BASE / "staged").read_bytes() == (DISK / "disk.json").read_bytes(),
        "Finish build-guest first",
    )
    cfg = json.loads((HERE / "product.json").read_text())
    uid = phone.text("stat -c %u /data/data/cn.classfun.droidvm")
    require(
        uid.isdigit() and int(uid) >= 10000, "Install DroidVM and open the app first"
    )
    for dev in ("gunyah", "gunyah_share", "udmabuf", "kgsl-3d0"):
        require(
            phone.text(f"test -c /dev/{dev} && echo yes") == "yes",
            f"Missing /dev/{dev}",
        )
    # A fresh instance never claims an existing macOS VM's UUID, folder or disks.
    os.environ.update(
        cfg["env"],
        ANDROID_SERIAL=phone.serial,
        DROIDVM_SERIAL=phone.serial,
        DROIDVM_A15_COMPAT="1"
        if phone.text("getprop ro.build.version.sdk") == "35"
        else "0",
        MACOS_INSTANCE="snapdragon",
        MACOS_OWNER=uid + ":media_rw",
        MACOS_ROOT_UUID=json.loads((DISK / "disk.json").read_text())["system"]["uuid"],
        MACOS_MEM_MB="5120" if ram_kb(phone) >= 20971520 else "4096",
    )
    os.environ.pop("MACOS_FDT", None)
    spec = importlib.util.spec_from_file_location("product", MAC / "scripts/product.py")
    product = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(product)
    config, env = product.load_config("k27-oneplus-mmio")
    app = product.product_app(env)
    ipc = app.ios.Ipc()
    require(
        not app.ios.find_vm(ipc)
        and app.sh(f"test ! -e {app.FOLDER} && echo yes").strip() == "yes",
        "Existing VM or folder: refusing to overwrite",
    )
    firmware = BASE / "edk2-macos.fd"
    require(
        firmware.is_file() and (MAC / config["kc"]["output"]).is_file(),
        "Missing guest build",
    )
    network(app, ipc)
    if os.environ["DROIDVM_A15_COMPAT"] == "1":
        shim = OUT / ID / "bin" / SHIM
        remote = app.ios.APP + "/usr/lib/" + SHIM
        if app.sh(f"test -f {remote} && echo yes", check=False).strip() != "yes":
            import shlex

            cmd = f"set -e; set -C; cat > {remote}; chmod 644 {remote}"
            sp.run(
                [*phone.cmd, "shell", "-T", "su -c " + shlex.quote(cmd)],
                input=shim.read_bytes(),
                check=True,
            )
        require(
            app.sh(f"sha256sum {remote}").split()[0]
            == hashlib.sha256(shim.read_bytes()).hexdigest(),
            "Different shim installed",
        )
    app.sh(f"mkdir -p {app.FOLDER}")
    app.adb("push", str(firmware), app.FIRMWARE)
    app.fix_owner(app.FIRMWARE)
    from argparse import Namespace

    args = Namespace(dir=str(DISK))
    app.install(args)
    app.push_images(args)
    app.ios.register(args)
    # Only the just-created placeholder instance may be started/stopped here.
    app.dump_fdt()
    import time

    for _ in range(45):
        row = app.ios.find_vm(ipc)
        if row and row.get("state") == "STOPPED":
            break
        time.sleep(1)
    else:
        raise SystemExit("Placeholder did not stop; no boot disk written")
    fdt = BASE / "phone.dtb"
    app.adb("pull", app.DTB, str(fdt))
    validate_fdt(fdt)
    os.environ["MACOS_FDT"] = str(fdt)
    run(*PRODUCT, "boot")
    run(*PRODUCT, "deploy")
    prefs = app.ios.APP + "/shared_prefs/droidvm_prefs.xml"
    app.sh(
        f'if [ -z "$(pidof cn.classfun.droidvm || true)" ] && [ -f {prefs} ]; then '
        f"if grep -q 'name=\"display_keyboard_mode\"' {prefs}; then "
        f'sed -i \'s#<string name="display_keyboard_mode">[^<]*</string>#<string name="display_keyboard_mode">LAPTOP</string>#g\' {prefs}; '
        f"else "
        f'sed -i \'s#</map>#    <string name="display_keyboard_mode">LAPTOP</string>\\n</map>#\' {prefs}; '
        f"fi; fi"
    )
    print(
        "Start the snapdragon instance from DroidVM (use 'Laptop keyboard' in the floating menu for direct evdev key input)."
    )


def ram_kb(phone):
    return int(phone.text("grep ^MemTotal: /proc/meminfo").split()[1])


def execute(a):
    if a.cmd == "build-guest":
        return build_guest(a)
    if not a.apply:
        print(
            f"Dry run: {a.cmd}. No ADB calls. Select --serial SERIAL --apply to write."
        )
        return
    require(a.serial, "Explicit --serial or ANDROID_SERIAL required")
    phone = Phone(a.serial)
    require(
        phone.text("id -u") == "0" and ram_kb(phone) >= 13631488,
        "Requires root and a 16/24 GB phone",
    )
    require(
        phone.text("uname -r") == (OUT / ID / "release").read_text().strip(),
        "Kernel mismatch",
    )
    require(
        phone.text("sha256sum /sys/kernel/btf/vmlinux").split()[0]
        == (OUT / ID / "btf.sha256").read_text().strip(),
        "BTF mismatch",
    )
    require(not phone.text("pidof crosvm crosvm-mmio || true"), "Stop all VMs first")
    return (install_host if a.cmd == "install-host" else deploy)(phone)

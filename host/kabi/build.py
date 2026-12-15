"""Build external modules for an ARM64 GKI 6.6 tree and compare with stock evidence."""

from pathlib import Path
import argparse, gzip, os, shutil, subprocess, sys
from audit import struct_layouts

HERE = Path(__file__).resolve().parent
NAMES = ("udmabuf", "gunyah_host_share", "nproc_guard")


def run(*cmd, cwd=None, output=None):
    print("+", *cmd, flush=True)
    if output:
        with output.open("wb") as f:
            subprocess.run(cmd, cwd=cwd, stdout=f, check=True)
    else:
        subprocess.run(cmd, cwd=cwd, check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("device", type=Path)
    p.add_argument("output", type=Path)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--source", type=Path, help="matching, clean kernel source")
    source.add_argument("--prepared", type=Path, help="matching existing Kbuild output")
    a = p.parse_args()
    if not __debug__ or os.getenv("PYTHONOPTIMIZE"):
        sys.exit("Run without Python optimization: assertions are audit checks")
    d, w = a.device.resolve(), a.output.resolve()
    release = (d / "release").read_text().strip()
    config = gzip.decompress((d / "config.gz").read_bytes())
    if not release.startswith("6.6.") or b"CONFIG_MODULE_SIG_FORCE=y" in config:
        sys.exit("Requires GKI 6.6 without enforced module signatures")
    for key in ("ARM64", "CFI_CLANG", "MODVERSIONS", "DEBUG_INFO_BTF_MODULES"):
        if f"CONFIG_{key}=y".encode() not in config.splitlines():
            sys.exit("Missing CONFIG_" + key)
    w.mkdir(exist_ok=True, parents=True)
    for name in ["src", "cfi"]:
        shutil.copytree(HERE / name, w / name, dirs_exist_ok=True)
    if not (d / "vmlinux.elf").is_file():
        run("vmlinux-to-elf", d / "Image", d / "vmlinux.elf")
    if b"Linux version " + release.encode() + b" " not in (d / "Image").read_bytes():
        sys.exit("Image does not match the captured kernel release")
    for name in ["Image", "vmlinux.elf", "vmlinux.btf"]:
        path = w / name
        path.unlink(missing_ok=True)
        path.symlink_to((d / name).resolve(strict=True))
    run(sys.executable, HERE / "stock_symbols.py", cwd=w)
    make = ["make", "ARCH=arm64", "LLVM=-18", "-j4"]
    if a.source:
        k = w / "kernel"
        k.mkdir(exist_ok=True)
        (k / ".config").write_bytes(config)
        run(*make, "-C", a.source.resolve(), f"O={k}", "olddefconfig")
        run(*make, "-C", a.source.resolve(), f"O={k}", "modules_prepare")
        shutil.copyfile(w / "Module.symvers", k / "Module.symvers")
        run(
            "llvm-objcopy-18",
            "--add-section",
            f".BTF={d / 'vmlinux.btf'}",
            d / "vmlinux.elf",
            k / "vmlinux",
        )
    else:
        k = a.prepared.resolve()
    if (k / "include/config/kernel.release").read_text().strip() != release:
        sys.exit(
            "Kernel release mismatch. Use the original vendor build config and source."
        )
    if (w / "Module.symvers").read_bytes() != (k / "Module.symvers").read_bytes():
        sys.exit("Prepared tree must use the matching stock Module.symvers")
    for sub, targets in [("src", ["modules"]), ("cfi", ["share.o", "nproc.o"])]:
        run(*make, "-C", k, f"M={w / sub}", *targets)
    files = [w / "src" / f"{n}.ko" for n in NAMES]
    run(
        "bpftool",
        "btf",
        "dump",
        "file",
        d / "vmlinux.btf",
        "format",
        "raw",
        output=w / "stock.raw",
    )
    # gunyah_host_share uses three private offsets, not just exported KMI.
    layouts = struct_layouts(w / "stock.raw")
    offsets = {"vmid": 0, "rm": 504, "vm_status": 536}
    entries = layouts.get(("STRUCT", "gunyah_vm"), set())
    if len(entries) != 1:
        sys.exit("Missing or ambiguous gunyah_vm BTF")
    fields = {name: int(bits) for name, bits, _ in next(iter(entries))[1]}
    for name, byte in offsets.items():
        if fields.get(name) != byte * 8:
            sys.exit("Unsupported gunyah_vm field offset: " + name)
    for ko in files:
        # A split .BTF alone omits types shared with the kernel. Regenerate
        # standalone layouts from DWARF before stripping the shipping file.
        btf = ko.with_suffix(".btf")
        run("pahole", f"--btf_encode_detached={btf}", ko)
        run(
            "bpftool",
            "btf",
            "dump",
            "file",
            btf,
            "format",
            "raw",
            output=Path(str(ko) + ".btf.raw"),
        )
        run(
            "bpftool",
            "-B",
            d / "vmlinux.btf",
            "btf",
            "dump",
            "file",
            ko,
            "format",
            "raw",
            output=ko.with_suffix(".split"),
        )
    run(
        sys.executable,
        HERE / "audit.py",
        d,
        w / "stock.raw",
        *files,
        output=w / "audit.json",
    )
    run(
        sys.executable,
        HERE / "verify_modules.py",
        w / "Module.symvers",
        w / "stock-unprotected.txt",
        w / "audit.json",
        *files,
        output=w / "verified.json",
    )
    run(
        sys.executable,
        HERE / "verify_kcfi.py",
        d / "Image",
        d / "vmlinux.elf",
        w,
        output=w / "kcfi.txt",
    )
    print((w / "kcfi.txt").read_text())
    for ko in files:
        run("llvm-strip-18", "--strip-debug", "-o", w / ko.name, ko)
    print("PASS: BTF, MODVERSIONS, kCFI")


if __name__ == "__main__":
    main()

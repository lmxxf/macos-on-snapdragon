#!/usr/bin/env python3
"""Compare private kernel calls and probe callbacks with stock Image kCFI words."""

from pathlib import Path
import argparse
import re
import struct

from audit import command


def kcfi_prefixes(module):
    section_offsets = {
        match[1]: int(match[2], 16)
        for match in re.finditer(
            r"^\s*\[ *\d+\]\s+(\S+)\s+PROGBITS\s+[0-9a-f]+\s+([0-9a-f]+)",
            command("readelf", "-SW", str(module)),
            re.M,
        )
    }
    data = module.read_bytes()
    return {
        match[3]: struct.unpack_from(
            "<I", data, section_offsets[match[2]] + int(match[1], 16) - 4
        )[0]
        for match in re.finditer(
            r"^([0-9a-f]+)\s+[lg]\s+F\s+(\S+)\s+[0-9a-f]+\s+(\S+)",
            command("llvm-objdump-18", "-t", str(module)),
            re.M,
        )
        if int(match[1], 16) >= 4 and match[2] in section_offsets
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("vmlinux", type=Path)
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    image = args.image.read_bytes()
    sym = {
        name: int(address, 16)
        for address, _, name in map(
            str.split, command("llvm-nm-18", "-n", str(args.vmlinux)).splitlines()
        )
    }

    def stock_call_hashes(symbol):
        start = sym[symbol]
        stop = min(value for value in sym.values() if value > start)
        dis = command(
            "llvm-objdump-18",
            "-d",
            f"--start-address={start}",
            f"--stop-address={stop}",
            str(args.vmlinux),
        )
        return {
            int(upper, 16) << 16 | int(lower, 16)
            for lower, upper in re.findall(
                r"\bmovk\s+w17, #(0x[0-9a-f]+)\s*\n[^\n]*\bmovk\s+w17, #(0x[0-9a-f]+), lsl #16",
                dis,
            )
        }

    for rel, minimum in [("cfi/nproc.o", 3), ("cfi/share.o", 7)]:
        target = args.workspace / rel
        pairs = re.findall(
            r"^([\da-f]+)\s+\S\s+__kcfi_typeid_(\S+)$",
            command("llvm-nm-18", str(target)),
            re.M,
        )
        assert len(pairs) == minimum, rel
        for expected, name in pairs:
            actual = struct.unpack_from("<I", image, sym[name] - sym["_text"] - 4)[0]
            assert int(expected, 16) == actual, (rel, name, expected, actual)
            print(f"{rel} {name} 0x{actual:08x} OK")

    for name in ("nproc_guard", "gunyah_host_share", "udmabuf"):
        module = args.workspace / "src" / (name + ".ko")
        prefixes = kcfi_prefixes(module)
        calls = {
            "init_module": "do_one_initcall",
            "cleanup_module": "__arm64_sys_delete_module",
        }
        if name == "nproc_guard":
            calls.update(
                {
                    "reset_show": "kobj_attr_show",
                    "status_show": "kobj_attr_show",
                    "reset_store": "kobj_attr_store",
                }
            )
        for callback, caller in calls.items():
            value = prefixes[callback]
            assert value in stock_call_hashes(caller), (name, callback, caller, value)
            print(f"{name} {callback} {caller} 0x{value:08x} OK")


if __name__ == "__main__":
    main()

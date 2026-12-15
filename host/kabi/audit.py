#!/usr/bin/env python3
"""Compare reference module objects with captured phone data, without loading code."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import subprocess


def command(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.PIPE)


def load_crcs(modules):
    crc_by_release = defaultdict(lambda: defaultdict(set))
    counts = Counter()
    for module in modules:
        release = command("modinfo", "-F", "vermagic", str(module)).strip()
        if not release:
            raise ValueError(f"missing vermagic: {module}")
        counts[release] += 1
        for line in command("modprobe", "--show-modversions", str(module)).splitlines():
            crc, symbol = line.split()
            crc_by_release[release][symbol].add(crc.lower())
    return counts, crc_by_release


def struct_layouts(path):
    header = re.compile(r"^\[\d+\] (STRUCT|UNION) '([^']+)' size=(\d+) vlen=\d+")
    field = re.compile(
        r"^\s+'([^']+)' type_id=\d+ bits_offset=(\d+)(?: bitfield_size=(\d+))?"
    )
    layouts = defaultdict(set)
    name = None

    def finish():
        if name and name != "(anon)":
            layouts[kind, name].add((size, tuple(fields)))

    for line in path.read_text().splitlines():
        if line.startswith("["):
            finish()
            name = None
            match = header.match(line)
            if match:
                kind, name, size = match.groups()
                fields = []
        else:
            match = field.match(line)
            if name and match:
                fields.append(match.groups())
    finish()
    return layouts


def layout_diff(candidate, stock):
    common = candidate.keys() & stock.keys()
    return {
        "shared_named_types": len(common),
        "missing_named_types": sorted(
            " ".join(key) for key in candidate.keys() - stock.keys()
        ),
        "different_layouts": {
            " ".join(key): {
                "candidate": sorted(candidate[key], key=repr),
                "stock": sorted(stock[key], key=repr),
            }
            for key in sorted(common)
            if candidate[key] - stock[key]
        },
    }


def elf_inventory(path):
    section_text = command("readelf", "-SW", str(path))
    sections = re.findall(r"^\s*\[\s*\d+\]\s+([^\s]+)\s+(\S+)", section_text, re.M)
    relocations = Counter(
        re.findall(r"\bR_AARCH64_[A-Z0-9_]+\b", command("readelf", "-Wr", str(path)))
    )
    symbols = command("llvm-nm-18", str(path))
    kcfi_ids = dict(
        re.findall(r"^([\da-f]+)\s+\S\s+__kcfi_typeid_(\S+)$", symbols, re.M)
    )
    machine = command("readelf", "-h", str(path))
    return {
        "elf": [
            line.strip()
            for line in machine.splitlines()
            if re.search(r"Class:|Data:|Type:|Machine:|Flags:", line)
        ],
        "sections": dict(sections),
        "module_layout_section": re.search(
            r"\.gnu\.linkonce\.this_module\s+PROGBITS\s+\w+\s+\w+\s+(\w+)\s+\w+\s+WA\s+0\s+0\s+(\d+)",
            section_text,
        ).groups(),
        "relocations": dict(sorted(relocations.items())),
        "kcfi_typeids": {symbol: value for value, symbol in kcfi_ids.items()},
        "gnu_notes": command("readelf", "-n", str(path)).strip(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kabi", type=Path)
    parser.add_argument("stock_btf_raw", type=Path)
    parser.add_argument("objects", nargs="+", type=Path)
    args = parser.parse_args()
    exact = (args.kabi / "vermagic").read_text().strip()
    exported = set()
    all_names = set()
    for line in (args.kabi / "kallsyms.txt").read_text().splitlines():
        sym = line.split()[2]
        all_names.add(sym)
        if sym.startswith("__ksymtab_"):
            exported.add(sym.removeprefix("__ksymtab_"))
    cohorts, crcs = load_crcs(
        sorted(
            (
                *args.kabi.glob("system_dlkm/**/*.ko"),
                *args.kabi.glob("vendor_dlkm/**/*.ko"),
            )
        )
    )
    stock_layout = struct_layouts(args.stock_btf_raw)
    result = {
        "vermagic": exact,
        "cohorts": dict(cohorts),
        "crc_symbols_per_cohort": {key: len(values) for key, values in crcs.items()},
        "stock_module_layout_crc": sorted(crcs[exact]["module_layout"]),
        "modules": {},
    }
    for obj in args.objects:
        names = {
            line.split()[-1]
            for line in command("llvm-nm-18", "-u", str(obj)).splitlines()
        }
        names.discard("__this_module")  # created by modpost, not an imported symbol
        versions = {}
        for name in sorted(names | {"module_layout"}):
            versions[name] = {
                "in_kallsyms": name in all_names,
                "ksymtab": name in exported,
                "crc_by_release": {
                    release: sorted(values[name])
                    for release, values in crcs.items()
                    if name in values
                },
            }
        result["modules"][obj.stem] = {
            "inventory": elf_inventory(obj),
            "symbols": versions,
            "layouts": layout_diff(
                struct_layouts(Path(str(obj) + ".btf.raw")), stock_layout
            ),
        }
    references = {}
    for release in cohorts:
        modules = sorted(
            (
                *args.kabi.glob("system_dlkm/**/*.ko"),
                *args.kabi.glob("vendor_dlkm/**/*.ko"),
            )
        )
        representative = next(
            module
            for module in modules
            if command("modinfo", "-F", "vermagic", str(module)).strip() == release
        )
        references[release] = {
            "file": str(representative.relative_to(args.kabi)),
            "inventory": elf_inventory(representative),
        }
    result["representative_stock_elf"] = references
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

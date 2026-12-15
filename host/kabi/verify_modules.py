#!/usr/bin/env python3
"""Fail closed on incomplete kernel module metadata and stock CRC coverage."""

from pathlib import Path
import argparse
import hashlib
import json
import re

from audit import command


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock_symvers", type=Path)
    parser.add_argument("stock_unprotected", type=Path)
    parser.add_argument("audit", type=Path)
    parser.add_argument("modules", nargs="+", type=Path)
    args = parser.parse_args()
    stock = {}
    for line in args.stock_symvers.read_text().splitlines():
        crc, name, _, export, namespace = line.split("\t")
        stock[name] = (crc, export, namespace)
    allow = set(args.stock_unprotected.read_text().splitlines())
    audit = json.loads(args.audit.read_text())
    VERMAGIC = audit["vermagic"]
    donor = audit["representative_stock_elf"][VERMAGIC]["inventory"]
    report = {}
    for module in args.modules:
        name = module.stem
        metadata = audit["modules"][name]
        elf = metadata["inventory"]
        assert command("modinfo", "-F", "name", str(module)).strip() == name
        assert command("modinfo", "-F", "vermagic", str(module)).strip() == VERMAGIC
        assert elf["elf"] == donor["elf"], (name, elf["elf"])
        note_pattern = r"^\s*Properties: AArch64 feature: .+$"
        notes = re.findall(note_pattern, donor["gnu_notes"], re.M)
        assert notes and re.findall(note_pattern, elf["gnu_notes"], re.M) == notes, (
            name,
            "GNU property",
        )
        for section in (
            "__versions",
            ".modinfo",
            ".gnu.linkonce.this_module",
            ".rela.gnu.linkonce.this_module",
            ".BTF",
            ".note.gnu.property",
        ):
            assert elf["sections"][section] == donor["sections"][section], (
                name,
                section,
            )
        assert elf["module_layout_section"] == donor["module_layout_section"], name
        und = {
            line.split()[-1]
            for line in command("llvm-nm-18", "-u", str(module)).splitlines()
        }
        pairs = [
            tuple(line.split())
            for line in command(
                "modprobe", "--show-modversions", str(module)
            ).splitlines()
        ]
        crc = {symbol: value for value, symbol in pairs}
        assert len(crc) == len(pairs) and set(crc) == und | {"module_layout"}, name
        assert set(crc) <= allow, (name, set(crc) - allow)
        namespaces = set(
            command("modinfo", "-F", "import_ns", str(module)).splitlines()
        )
        donor_count = 0
        for sym, value in crc.items():
            assert metadata["symbols"][sym]["in_kallsyms"], (name, sym, "kallsyms")
            assert metadata["symbols"][sym]["ksymtab"], (name, sym, "ksymtab")
            actual, _, namespace = stock[sym]
            assert value == actual, (name, sym, value, actual)
            assert not namespace or namespace in namespaces, (name, sym, namespace)
            cohort = metadata["symbols"][sym]["crc_by_release"].get(VERMAGIC)
            if cohort:
                assert cohort == [actual], (name, sym, cohort)
                donor_count += 1
        layouts = metadata["layouts"]
        assert layouts["shared_named_types"] > 0, (name, "no overlapping BTF layouts")
        assert not layouts["different_layouts"], (
            name,
            list(layouts["different_layouts"]),
        )
        report[name] = {
            "sha256": hashlib.sha256(module.read_bytes()).hexdigest(),
            "bytes": module.stat().st_size,
            "versions": len(crc),
            "system_dlkm_crosschecks": donor_count,
            "missing_stock_named_layouts": layouts["missing_named_types"],
            "matching_named_layouts": layouts["shared_named_types"],
            "distinct_relocations": list(elf["relocations"]),
            "relocation_types_absent_in_sample_stock_module": sorted(
                set(elf["relocations"]) - set(donor["relocations"])
            ),
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

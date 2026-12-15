from pathlib import Path
import struct
import subprocess

image = Path("Image").read_bytes()
table = {}
for line in subprocess.check_output(
    ["llvm-nm-18", "-n", "vmlinux.elf"], text=True
).splitlines():
    address, _, name = line.split()
    table.setdefault(name, []).append(int(address, 16))

(base,) = table["_text"]


def addr(name):
    (value,) = table[name]
    return value - base


def string(offset):
    return image[offset : image.index(0, offset)].decode("ascii")


btf = Path("vmlinux.btf").read_bytes()
assert image[addr("__start_BTF") : addr("__stop_BTF")] == btf
namespace = {}
for suffix, kind in [("", "EXPORT_SYMBOL"), ("_gpl", "EXPORT_SYMBOL_GPL")]:
    ksym_start, ksym_end = [
        addr(f"__{bound}___ksymtab{suffix}") for bound in ("start", "stop")
    ]
    crc_start, crc_end = [
        addr(f"__{bound}___kcrctab{suffix}") for bound in ("start", "stop")
    ]
    assert (ksym_end - ksym_start) % 12 == 0
    assert (ksym_end - ksym_start) // 3 == crc_end - crc_start
    for index, pos in enumerate(range(ksym_start, ksym_end, 12)):
        value, name, ns = struct.unpack_from("<iii", image, pos)
        symbol = string(pos + 4 + name)
        ns = string(pos + 8 + ns) if ns else ""
        (crc,) = struct.unpack_from("<I", image, crc_start + index * 4)
        assert addr("__ksymtab_" + symbol) == pos, symbol
        assert symbol not in namespace
        namespace[symbol] = (f"0x{crc:08x}", kind, ns)
print(len(namespace), "exports", flush=True)
Path("Module.symvers").write_text(
    "".join(
        f"{crc}\t{name}\tvmlinux\t{kind}\t{ns}\n"
        for name, (crc, kind, ns) in sorted(namespace.items())
    )
)

start = addr("gki_unprotected_symbols")
limit = addr("modules_proc_ops")
after_first = image.index(0, start)
stride = after_first - start
while not image[start + stride]:
    stride += 1
symbols = []
for offset in range(start, limit - stride + 1, stride):
    raw = image[offset : offset + stride]
    name, _, padding = raw.partition(b"\x00")
    assert not any(padding) and name and all(32 <= byte < 127 for byte in name), (
        offset,
        raw,
    )
    symbols.append(name.decode())
assert symbols == sorted(set(symbols))
assert not any(image[start + len(symbols) * stride : limit])
print(len(symbols), "unprotected symbols, stride", stride)
Path("stock-unprotected.txt").write_text("\n".join(symbols) + "\n")

# Auto-KABI · 离线模块审计

[English guide](../../README.md) · [中文指南](../../README_zh.md)

The reference profile is for **6.6.66-android15-8-g29d86c5fc9dd-abogki428889875-4k** only. The normal fast path checks the captured release and BTF digest, module hashes, vermagic and version inventory against [the audit record](../../prebuilt/oneplus13-6.6.66-abogki428889875/checks.json). It does not repeat the source audit. No Apple or Android kernel images are included.

For a full audit use a Linux build host with Python 3.11+, GNU make and kernel build dependencies, LLVM/Clang/lld 18, kmod, binutils, bpftool, pahole with DWARF support, and an AArch64 GNU compiler. Use a clean build directory per device. Do not use Python optimization flags.

1. Capture kernel metadata and stock donor modules read-only. The full capture also contains kallsyms. Keep the output private. Supply the **decompressed arm64 Image from the exact installed release** and its symbolized ELF, named as below. When the ELF is missing the builder calls [vmlinux-to-elf](https://github.com/marin-m/vmlinux-to-elf). This does not extract an Android boot partition.
2. Build against the corresponding vendor tree or an already prepared kernel output. Kbuild must produce the exact release. The prepared route requires stock Module.symvers and a vmlinux with the phone's BTF. The extraction script reads the stock export tables and unprotected symbol list, and checks the embedded BTF. Vendor layouts may differ. Unsupported layouts, release drift and missing evidence stop the build.
3. Review the reports before installing. Do not rename the kernel release to force a match.

```bash
python3 macos_snapdragon.py capture --full --device out/phone
cp /path/to/Image out/phone/Image
cp /path/to/vmlinux.elf out/phone/vmlinux.elf
python3 macos_snapdragon.py build-host --device out/phone --source /path/to/vendor-kernel
# Alternative to the previous line
python3 macos_snapdragon.py build-host --device out/phone --prepared /path/to/kernel-output
python3 macos_snapdragon.py package-module
```

The OnePlus reference used [OnePlusOSS common SM8750](https://github.com/OnePlusOSS/android_kernel_common_oneplus_sm8750/tree/9920459dfb0080dd8a81c41d95701483857f804a) as a compatible source base with stock device metadata. The original release commit was unavailable. The prepared-output route was exercised locally. Stock KMI, layouts and type hashes are necessary checks and cannot prove runtime safety.

| Module | CRC entries | Shared named BTF layouts | kCFI probe references | Callback checks |
|---|---:|---:|---:|---:|
| udmabuf | 38 | 369 | — | 2 |
| gunyah_host_share | 52 | 277 | 7 | 2 |
| nproc_guard | 17 | 248 | 3 | 5 |

`out/rebuild/verified.json` reports all undefined imports plus module_layout, export presence, namespace and CRC checks, as well as unmatched local types. We generate standalone BTF from DWARF to avoid an empty comparison against split BTF. The share driver also needs gunyah_vm.vmid/rm/vm_status at byte offsets 0/504/536. `out/rebuild/kcfi.txt` records the typed references and callback hashes checked against the Image and disassembled call sites. Only the packaged copies are stripped.

**中文速记**：普通模式只认精确版本、BTF 摘要和已审计模块指纹。换内核后，用上面的完整采集流程，另备同版本解压内核 Image 和带符号 ELF；已有准备好的内核输出树可选 `--prepared`。完整校验检查系统模块对照、符号白名单和 CRC、BTF 布局、私有字段偏移及 kCFI。缺证据立即停止，不能保证任意 GKI 6.6 都能编译或安全加载。不要上传采集目录。

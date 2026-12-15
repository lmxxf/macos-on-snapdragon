# Source and licensing

Original installer code and the keeper are GPL-2.0-or-later. See [LICENSE](LICENSE). Upstream files retain their terms.

* [Droid-VM/gunyah_host_mod at 44e8ae5](https://github.com/Droid-VM/gunyah_host_mod/tree/44e8ae5a088a3a35290a5cacb205640cff187b99) supplies GKI6.6 gunyah_share_mod.c (renamed gunyah_host_share.c), nproc_guard and the Linux-derived udmabuf. See [upstream licensing](host/kabi/src/LICENSING.md) and [additional permissions](host/kabi/src/ADDITIONAL-PERMISSIONS). The first two are GPL-2.0-or-later. Linux udmabuf remains GPL-2.0-only. The GKI patch is included for review and already applied to the supplied source.
* The three reference modules have debug sections removed. Corresponding sources, build rules and ABI checks are under [host/kabi](host/kabi/README.md).
* Android compatibility sources follow [LLVM libc++abi](https://github.com/llvm/llvm-project/tree/llvmorg-20.1.8/libcxxabi) under [Apache-2.0 WITH LLVM-exception](host/runtime/LICENSE.TXT).
* The [edk2-gunyah](https://github.com/Droid-VM/edk2-gunyah/tree/59aca6fa1d3368fb288b4d70d8472890d39357ef) patch retains the [EDK II terms](guest/EDK2-LICENSE). The MMIO changes target [lateautumn233's macOS-DroidVM revision](https://github.com/Droid-VM/macOS-DroidVM/tree/524d27bf57ae92375aa39e3a81e11727c08973ff). The [DroidVM](https://github.com/Droid-VM/DroidVM) app, daemon, crosvm, guest source trees and third-party SDKs are separate dependencies.
* Apple, Android, Snapdragon, Adreno and OnePlus names identify compatibility targets. No affiliation or endorsement is implied.

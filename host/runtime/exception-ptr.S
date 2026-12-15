// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
// AArch64 passes the return storage for a nontrivial exception_ptr in x8.
.text
.p2align 2
.global _ZNSt13exception_ptr31__from_native_exception_pointerEPv
.type _ZNSt13exception_ptr31__from_native_exception_pointerEPv, %function
_ZNSt13exception_ptr31__from_native_exception_pointerEPv:
    str x0, [x8]
    b __cxa_increment_exception_refcount
.size _ZNSt13exception_ptr31__from_native_exception_pointerEPv, .-_ZNSt13exception_ptr31__from_native_exception_pointerEPv
.section .note.GNU-stack,"",%progbits

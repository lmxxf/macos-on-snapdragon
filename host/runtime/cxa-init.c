// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
// Primary-exception initialization follows LLVM libcxxabi cxa_exception.cpp.
// The header offsets are checked against this phone's Android 15 libc++.so.
#include <stddef.h>
#include <stdint.h>
#include <unwind.h>

typedef void (*handler_t)(void);
typedef void (*destructor_t)(void *);

extern handler_t get_unexpected(void) __asm__("_ZSt14get_unexpectedv");
extern handler_t get_terminate(void) __asm__("_ZSt13get_terminatev");
extern void __cxa_decrement_exception_refcount(void *);

struct primary_exception {
    void *reserve;
    size_t references;
    void *type;
    destructor_t destructor;
    handler_t unexpected;
    handler_t terminate;
    unsigned char catch_state[48];
    struct _Unwind_Exception unwind;
};

_Static_assert(sizeof(struct primary_exception) == 128, "AArch64 libc++abi header");
_Static_assert(offsetof(struct primary_exception, unwind) == 96, "AArch64 unwind header");

static void cleanup(_Unwind_Reason_Code reason, struct _Unwind_Exception *unwind)
{
    struct primary_exception *header =
        (void *)((char *)unwind - offsetof(struct primary_exception, unwind));
    if (reason != _URC_FOREIGN_EXCEPTION_CAUGHT) {
        header->terminate();
        __builtin_trap();
    }
    __cxa_decrement_exception_refcount(header + 1);
}

struct primary_exception *__cxa_init_primary_exception(
    void *object, void *type, destructor_t destructor)
{
    struct primary_exception *header = (struct primary_exception *)object - 1;
    header->references = 0;
    header->type = type;
    header->destructor = destructor;
    header->unexpected = get_unexpected();
    header->terminate = get_terminate();
    header->unwind.exception_class = UINT64_C(0x434c4e47432b2b00);
    header->unwind.exception_cleanup = cleanup;
    return header;
}

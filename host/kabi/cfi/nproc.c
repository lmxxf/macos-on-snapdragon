#include "../src/nproc_guard.c"
extern typeof(*ng_lookup_name) cfi_target_kallsyms_lookup_name __asm__("kallsyms_lookup_name");
static typeof(&cfi_target_kallsyms_lookup_name) const __used cfi_ref_kallsyms_lookup_name = &cfi_target_kallsyms_lookup_name;
extern typeof(*ng_alloc_ucounts) cfi_target_alloc_ucounts __asm__("alloc_ucounts");
static typeof(&cfi_target_alloc_ucounts) const __used cfi_ref_alloc_ucounts = &cfi_target_alloc_ucounts;
extern typeof(*ng_put_ucounts) cfi_target_put_ucounts __asm__("put_ucounts");
static typeof(&cfi_target_put_ucounts) const __used cfi_ref_put_ucounts = &cfi_target_put_ucounts;

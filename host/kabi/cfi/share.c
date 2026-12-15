#include "../src/gunyah_host_share.c"
extern typeof(*p_rm_mem_share) cfi_target_gunyah_rm_mem_share __asm__("gunyah_rm_mem_share");
static typeof(&cfi_target_gunyah_rm_mem_share) const __used cfi_ref_gunyah_rm_mem_share = &cfi_target_gunyah_rm_mem_share;
extern typeof(*p_rm_mem_reclaim) cfi_target_gunyah_rm_mem_reclaim __asm__("gunyah_rm_mem_reclaim");
static typeof(&cfi_target_gunyah_rm_mem_reclaim) const __used cfi_ref_gunyah_rm_mem_reclaim = &cfi_target_gunyah_rm_mem_reclaim;
extern typeof(*p_rm_get_vmid) cfi_target_gunyah_rm_get_vmid __asm__("gunyah_rm_get_vmid");
static typeof(&cfi_target_gunyah_rm_get_vmid) const __used cfi_ref_gunyah_rm_get_vmid = &cfi_target_gunyah_rm_get_vmid;
extern typeof(*p_rm_get) cfi_target_gunyah_rm_get __asm__("gunyah_rm_get");
static typeof(&cfi_target_gunyah_rm_get) const __used cfi_ref_gunyah_rm_get = &cfi_target_gunyah_rm_get;
extern typeof(*p_rm_put) cfi_target_gunyah_rm_put __asm__("gunyah_rm_put");
static typeof(&cfi_target_gunyah_rm_put) const __used cfi_ref_gunyah_rm_put = &cfi_target_gunyah_rm_put;
extern typeof(*p_fput_sync) cfi_target___fput_sync __asm__("__fput_sync");
static typeof(&cfi_target___fput_sync) const __used cfi_ref___fput_sync = &cfi_target___fput_sync;

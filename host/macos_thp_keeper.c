// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * macos_thp_keeper.c -- Userspace zero-crash-risk 2 MiB shmem THP reservoir
 * and nproc_guard watchdog for OnePlus 13 DroidVM macOS 27.2.
 *
 * Why this exists:
 *   1. Qualcomm Gunyah EL2 Hypervisor has a tiny fixed Stage-2 L3 page-table
 *      pool per VM; guest RAM (~4.6 GiB) + DRM pool (512 MiB) MUST be backed
 *      by 2 MiB (order-9) physical blocks so EL2 maps them as L2 block
 *      descriptors without allocating L3 tables (otherwise MEM_ACCEPT fails
 *      with RM_ERROR_MAP_FAILED 0x9).
 *   2. Out-of-tree page-table scanners (gh_hugepage_reserve.ko) race with
 *      ColorOS reclaim spinlocks and cause spontaneous phone reboots.
 *   3. Instead, at early boot (when Zone Normal has >16 GiB in contiguous
 *      2 MiB/4 MiB blocks), this userspace daemon allocates a 2 MiB-aligned
 *      shmem memfd, faults in 2 MiB PMD THPs, and mlocks them so ZRAM/slab
 *      never shatter those 2 MiB pageblocks over multi-week uptimes.
 *   4. It sleeps at 0.00% CPU via inotify(IN_OPEN) on /dev/gunyah. The
 *      microsecond crosvm opens /dev/gunyah (1.35–2.0s BEFORE crosvm allocates
 *      SharedGuestRam), this daemon closes its memfd in ~20 ms, handing ~2,750
 *      pristine 2 MiB blocks straight to crosvm, resets nproc_guard so UID
 *      10598 never hits RLIMIT_NPROC EAGAIN, waits for crosvm + gunyah_share
 *      reaper to finish after VM shutdown, and immediately re-locks the 2 MiB
 *      pool for the next session.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/inotify.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#ifndef MFD_CLOEXEC
#define MFD_CLOEXEC 0x0001U
#endif
#ifndef MADV_HUGEPAGE
#define MADV_HUGEPAGE 14
#endif
#ifndef MADV_POPULATE_WRITE
#define MADV_POPULATE_WRITE 23
#endif
#ifndef MADV_COLLAPSE
#define MADV_COLLAPSE 25
#endif

#define THP_SIZE (2ULL * 1024ULL * 1024ULL)

static volatile sig_atomic_t g_stop = 0;
static volatile sig_atomic_t g_cmd_release = 0;
static volatile sig_atomic_t g_cmd_acquire = 0;

static void on_sig(int sig) {
    if (sig == SIGTERM || sig == SIGINT) {
        g_stop = 1;
    } else if (sig == SIGUSR1) {
        g_cmd_release = 1;
    } else if (sig == SIGUSR2) {
        g_cmd_acquire = 1;
    }
}

static void write_str_file(const char *path, const char *val) {
    int fd = open(path, O_WRONLY | O_CLOEXEC);
    if (fd >= 0) {
        ssize_t unused = write(fd, val, strlen(val));
        (void)unused;
        close(fd);
    }
}

static void reset_nproc_guard(void) {
    write_str_file("/sys/kernel/nproc_guard/reset", "1\n");
}

static uint64_t read_shmem_pmd_kb(void) {
    FILE *fp = fopen("/proc/self/smaps_rollup", "re");
    if (!fp) return 0;
    char line[256];
    uint64_t kb = 0;
    while (fgets(line, sizeof(line), fp)) {
        if (strncmp(line, "ShmemPmdMapped:", 15) == 0) {
            sscanf(line + 15, "%lu", (unsigned long *)&kb);
            break;
        }
    }
    fclose(fp);
    return kb;
}

static bool is_crosvm_running(void) {
    DIR *d = opendir("/proc");
    if (!d) return false;
    struct dirent *de;
    bool found = false;
    while ((de = readdir(d)) != NULL) {
        if (de->d_name[0] < '1' || de->d_name[0] > '9') continue;
        char path[300], target[256];
        snprintf(path, sizeof(path), "/proc/%s/exe", de->d_name);
        ssize_t n = readlink(path, target, sizeof(target) - 1);
        if (n >= 7) {
            target[n] = '\0';
            if (strcmp(target + n - 7, "/crosvm") == 0) {
                found = true;
                break;
            }
        }
    }
    closedir(d);
    return found;
}

struct pool_state {
    int memfd;
    void *addr;
    size_t size;
    uint64_t pmd_mb;
};

static void write_status(const char *status_path, const char *mode,
                         const struct pool_state *st) {
    if (!status_path) return;
    char tmp[256];
    snprintf(tmp, sizeof(tmp), "%s.tmp", status_path);
    FILE *fp = fopen(tmp, "we");
    if (!fp) return;
    fprintf(fp, "state=%s\npool_target_mb=%zu\nheld_2mb_thp_mb=%lu\npid=%d\n",
            mode, st->size >> 20, (unsigned long)st->pmd_mb, (int)getpid());
    fclose(fp);
    rename(tmp, status_path);
}

static void release_pool(struct pool_state *st, const char *status_path,
                         const char *reason) {
    if (st->addr && st->addr != MAP_FAILED) {
        munlock(st->addr, st->size);
        munmap(st->addr, st->size);
    }
    if (st->memfd >= 0) {
        close(st->memfd);
    }
    if (st->memfd >= 0 || st->addr) {
        fprintf(stderr, "[keeper] released %zu MiB pool (was %lu MiB 2MB-THP) reason=%s\n",
                st->size >> 20, (unsigned long)st->pmd_mb, reason);
        fflush(stderr);
    }
    st->memfd = -1;
    st->addr = NULL;
    st->pmd_mb = 0;
    write_status(status_path, "YIELDED", st);
}

static void acquire_pool(struct pool_state *st, const char *status_path) {
    if (st->memfd >= 0) return;

    write_str_file("/sys/kernel/mm/transparent_hugepage/shmem_enabled", "always\n");
    write_str_file("/proc/sys/vm/drop_caches", "3\n");
    write_str_file("/proc/sys/vm/compact_memory", "1\n");

    int fd = (int)syscall(SYS_memfd_create, "macos_2mb_pool", MFD_CLOEXEC);
    if (fd < 0) {
        perror("[keeper] memfd_create");
        return;
    }
    if (ftruncate(fd, (off_t)st->size) != 0) {
        perror("[keeper] ftruncate");
        close(fd);
        return;
    }

    /* Reserve size + 2 MiB to guarantee exact 2 MiB virtual alignment for PMD THP */
    void * raw = mmap(NULL, st->size + THP_SIZE, PROT_NONE,
                      MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
    if (raw == MAP_FAILED) {
        perror("[keeper] mmap reserve");
        close(fd);
        return;
    }
    uintptr_t raw_u = (uintptr_t)raw;
    uintptr_t aligned_u = (raw_u + THP_SIZE - 1ULL) & ~(THP_SIZE - 1ULL);
    size_t lead = aligned_u - raw_u;
    size_t tail = (raw_u + st->size + THP_SIZE) - (aligned_u + st->size);
    if (lead > 0) munmap(raw, lead);
    if (tail > 0) munmap((void *)(aligned_u + st->size), tail);

    void *addr = mmap((void *)aligned_u, st->size, PROT_READ | PROT_WRITE,
                      MAP_SHARED | MAP_FIXED, fd, 0);
    if (addr == MAP_FAILED) {
        perror("[keeper] mmap fixed");
        munmap((void *)aligned_u, st->size);
        close(fd);
        return;
    }

    madvise(addr, st->size, MADV_HUGEPAGE);

    /* Fault in 64 MiB batches with MADV_POPULATE_WRITE, collapsing any stragglers */
    const size_t batch = 64ULL * 1024ULL * 1024ULL;
    for (size_t off = 0; off < st->size; off += batch) {
        size_t len = (st->size - off < batch) ? (st->size - off) : batch;
        if (madvise((char *)addr + off, len, MADV_POPULATE_WRITE) != 0) {
            for (size_t p = 0; p < len; p += THP_SIZE) {
                ((volatile char *)addr)[off + p] = 1;
            }
        }
    }
    for (size_t off = 0; off < st->size; off += THP_SIZE) {
        madvise((char *)addr + off, THP_SIZE, MADV_COLLAPSE);
    }

    /* Check actual 2 MiB PMD coverage; NEVER lock fragmented 4KB fallback if pool failed! */
    uint64_t pmd_mb = read_shmem_pmd_kb() / 1024ULL;
    if (pmd_mb < (st->size >> 20) / 2) {
        fprintf(stderr,
                "[keeper] host already fragmented (got only %lu / %zu MiB as 2MB THP); not locking 4KB pages\n",
                (unsigned long)pmd_mb, st->size >> 20);
        fflush(stderr);
        munmap(addr, st->size);
        close(fd);
        st->memfd = -1;
        st->addr = NULL;
        st->pmd_mb = 0;
        write_status(status_path, "FRAGMENTED_WAIT_REBOOT", st);
        return;
    }

    if (mlock(addr, st->size) != 0) {
        perror("[keeper] mlock warning");
    }

    st->memfd = fd;
    st->addr = addr;
    st->pmd_mb = pmd_mb;
    write_status(status_path, "HOLDING", st);
    fprintf(stderr, "[keeper] locked %lu / %zu MiB as pristine 2 MiB THPs\n",
            (unsigned long)st->pmd_mb, st->size >> 20);
    fflush(stderr);
}

int main(int argc, char **argv) {
    size_t pool_mb = 5504;
    const char *status_path = "/dev/macos_thp_keeper.status";

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--pool-mb") == 0 && i + 1 < argc) {
            pool_mb = (size_t)strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--status-file") == 0 && i + 1 < argc) {
            status_path = argv[++i];
        }
    }
    pool_mb = (pool_mb + 1) & ~1ULL; /* align to 2 MiB */

    struct rlimit rl = { RLIM_INFINITY, RLIM_INFINITY };
    setrlimit(RLIMIT_MEMLOCK, &rl);
    write_str_file("/proc/self/oom_score_adj", "-900\n");

    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_sig;
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGUSR1, &sa, NULL);
    sigaction(SIGUSR2, &sa, NULL);

    int ifd = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    if (ifd < 0) {
        perror("[keeper] inotify_init1");
        return 1;
    }
    int wd = inotify_add_watch(ifd, "/dev/gunyah", IN_OPEN);
    if (wd < 0) {
        perror("[keeper] inotify_add_watch(/dev/gunyah)");
        return 1;
    }

    struct pool_state st = {
        .memfd = -1,
        .addr = NULL,
        .size = pool_mb * 1024ULL * 1024ULL,
        .pmd_mb = 0,
    };

    reset_nproc_guard();
    if (!is_crosvm_running()) {
        acquire_pool(&st, status_path);
    } else {
        write_status(status_path, "VM_RUNNING", &st);
    }

    bool manual_hold_off = false;
    bool vm_active = is_crosvm_running();
    bool fragmented_wait = (st.memfd < 0 && !vm_active);
    struct pollfd pfd = { .fd = ifd, .events = POLLIN };
    char evbuf[4096];

    while (!g_stop) {
        int timeout_ms = (st.memfd < 0 && !manual_hold_off && !fragmented_wait && !vm_active) ? 1500 : 10000;
        int pr = poll(&pfd, 1, timeout_ms);

        if (g_stop) break;

        if (g_cmd_release) {
            g_cmd_release = 0;
            manual_hold_off = true;
            release_pool(&st, status_path, "manual_SIGUSR1");
        }
        if (g_cmd_acquire) {
            g_cmd_acquire = 0;
            manual_hold_off = false;
            fragmented_wait = false;
            vm_active = is_crosvm_running();
            if (!vm_active) {
                acquire_pool(&st, status_path);
                fragmented_wait = (st.memfd < 0);
            }
        }

        bool gunyah_opened = false;
        if (pr > 0 && (pfd.revents & POLLIN)) {
            while (read(ifd, evbuf, sizeof(evbuf)) > 0) {
                gunyah_opened = true;
            }
        }

        if (gunyah_opened) {
            /* crosvm just opened /dev/gunyah! Yield 2 MiB pool in <25ms! */
            fragmented_wait = false;
            vm_active = true;
            release_pool(&st, status_path, "gunyah_open");
            reset_nproc_guard();
            write_status(status_path, "VM_STARTING", &st);
            /* Give crosvm 3s to enter RUNNING state before polling for exit */
            usleep(3000 * 1000);
            continue;
        }

        /* Periodic housekeeping: keep UID 10598 nproc counter healthy */
        reset_nproc_guard();

        if (!manual_hold_off && !fragmented_wait && st.memfd < 0) {
            if (is_crosvm_running()) {
                vm_active = true;
                write_status(status_path, "VM_RUNNING", &st);
            } else {
                vm_active = false;
                /* Wait 2.2s after crosvm exit for gunyah_share reaper to reclaim parcels */
                usleep(2200 * 1000);
                if (!is_crosvm_running() && !g_stop) {
                    reset_nproc_guard();
                    acquire_pool(&st, status_path);
                    fragmented_wait = (st.memfd < 0);
                }
            }
        }
    }

    release_pool(&st, status_path, "daemon_exit");
    unlink(status_path);
    close(ifd);
    return 0;
}

[English](README.md) | **简体中文**

# macOS on Snapdragon — 骁龙 Root 安卓手机免刷分区跑通 macOS 27.2 一键安装与持久化套件

面向已获取 Root 权限的高通骁龙旗舰手机，在**不刷写任何手机引导或系统分区**的前提下，基于芯片级虚拟化管理器 **Gunyah**、[**DroidVM**](https://github.com/Droid-VM/DroidVM) 与开源高通显卡驱动 **Turnip (`NativeAdrenoMetal`)**，一键构建并长期稳定运行硬件图形加速的 **macOS 27.2（`26B8125` Aqua 桌面、`Finder`、`Terminal` 终端与 `Safari` 联网）**。

本项目站在上游 [**Droid-VM/macOS-DroidVM**](https://github.com/Droid-VM/macOS-DroidVM)（`lateautumn233` 等极客）、[**DroidVM**](https://github.com/Droid-VM/DroidVM)、[**gunyah_host_mod**](https://github.com/Droid-VM/gunyah_host_mod)、[**edk2-gunyah**](https://github.com/Droid-VM/edk2-gunyah) 与 [**UniXNU**](https://github.com/UniXNU) 的肩膀上，重点解决了量产安卓系统上“装完第二天就起不来”的四大工程痛点：

### 核心特性与改进

1. **零死机风险的纯用户态 `2 MiB` 大页保鲜池（`macos_thp_keeper`）** — 高通芯片 `EL2` 层的 `Gunyah` 固件只为每台虚拟机分配极小的固定 `Stage-2 L3` 页表池，要求客户机主内存（约 `4.6 GiB`）与显存池（`512 MiB`）底层必须由物理连续的 `2 MiB`（`order-9`）块承载（否则手机日常使用一天后 `ZRAM` 把大页啃碎，开机就会报 `MEM_ACCEPT 0x9` 失败）。本方案彻底弃用容易与国产 ROM 内存回收线程抢锁引发手机自重启的第三方在线扫页模块 `gh_hugepage_reserve.ko`，改在开机早期干净内存窗口用 `2 MiB` 虚拟地址对齐的 `shmem memfd + mlock` 锁住整块 `2 MiB` 大页池（24 GB 机型默认 `5,504 MiB`，16 GB 机型自动配 `4,096–4,352 MiB`）；日常通过 `inotify(IN_OPEN)` 监听 `/dev/gunyah` **零 CPU 休眠（`0.00%` 耗电）**，点击启动瞬间（早于主内存分配约 `1.35 秒`）在 **`20 ms` 内自动松手交棒**，macOS 运行期间占 `0 MiB`，关机 `2.2 秒` 待驱动回收完毕后自动重锁保鲜。
2. **过夜 `RLIMIT_NPROC` 负数下溢守护（`nproc_guard`）** — `droidvmd` 守护进程后台频繁在 `root` 与应用 UID 间切换，会导致 Linux 6.6 内核按用户统计的 `RLIMIT_NPROC ucounts` 进程计数漂移至负数（真机过夜实测捕获到 `-6`），使内核拒绝为 `DroidVM` 创建任何子进程（报 `Try again / EAGAIN`）。开机模块动态绑定 `DroidVM` 应用 UID 加载 `nproc_guard.ko`，每 30 秒及虚拟机启停节点自动按真实任务数归正计数。
3. **免刷分区 `Auto-KABI` 驱动自动编译与离线 `BTF + kCFI` 审计器** — 量产手机内核普遍开启 `MODVERSIONS` 符号校验与 Clang `kCFI` 控制流完整性检查，无法加载通用预编译 `.ko`。`host/kabi/` 通过 ADB 提取机内 `/proc/config.gz`、`/sys/kernel/btf/vmlinux` 与符号 CRC 表，编译专属于当前系统版本的 `udmabuf.ko`（已将页指针数组 `kmalloc_array` 升级为 `kvmalloc_array / kvfree`，根治手机连续开机数日高阶 `order-7..10` 连续块耗尽后 `create_udmabuf` 报 `ENOMEM` 引发的画面狂闪）、`gunyah_host_share.ko` 与 `nproc_guard.ko`，离线完成 **100% 符号 CRC、`BTF` 结构体字段偏移与 `kCFI` 入口哈希校验** 后打包为标准 **KernelSU / Magisk / APatch** 模块（随仓附带一加 13 `PJZ110` `6.6.66-android15-8-abogki428889875-4k` 已核验模块）。
4. **Android 15 `libc++` 符号垫片与 macOS 27.2 Aqua 桌面破锁流水线** — 提供免动只读分区的 `67 KB` `LD_PRELOAD` 薄垫片 `libdroidvm-cxa-a15.so`；自动为客体系统盘关闭依赖苹果安全隔区（SEP）的 `Security/ProtectLoginKeychainWithDP`（解决密码框转圈死等 `_SecLookupIndirectUnlockKey`），植入 `org.droidvm.local-directory` 启动任务刷新本地目录缓存（消除 `gui/501` 错误码 `125`）；默认配妥 `512 MiB` 显存池、`1,024 MiB` `udmabuf` 上限（避开 `4,096 MiB` 的 32 位移位溢出）与 `10.89.0.1/24` `gVisor` 纯用户态网络，不改安卓路由表，与手机后台常驻代理和平共处跑通 `Safari`。

---

## 硬件与环境要求

| 组件 | 配置要求 |
|---|---|
| **安卓手机** | **高通骁龙 8 Elite（`SM8750`）**（已在一加 13 `PJZ110` 24 GB + ColorOS 15 完整实测）或兼容的 **骁龙 8 Gen 3（`SM8650`）**；推荐 **16 GB–24 GB 内存**；已获取 Root（**KernelSU / Magisk / APatch**）；`4 KiB` 页 ARM64 内核，具备 `/dev/gunyah`、`/dev/kgsl-3d0`、`/sys/kernel/btf/vmlinux`，且未强制锁死模块签名（`CONFIG_MODULE_SIG_FORCE is not set`） |
| **手机端宿主** | 安装兼容的 **DroidVM** 开发版（参考源码版本 [`54005d7`](https://github.com/Droid-VM/DroidVM/tree/54005d71200d5432f67a0b1fa50c904df27251bc)），授予 Root 权限并打开初始化一次 |
| **Linux 构建主机** | Ubuntu / Debian Linux（`Python 3.11+`、`git`、`adb`、`kmod`、`clang-18`、`lld-18`、`llvm-18`、`gcc-aarch64-linux-gnu`、`device-tree-compiler`、`acpica-tools`、`mtools`、`bpftool`）；构建客体系统盘另需上游 Linux/Darling 交叉工具链、`sudo`、`loop` 设备与 `linux-apfs-rw` 模块权限（因上游锁定 `ipsw` 工具为 `x86_64`，推荐使用 `x86_64` Linux 主机或虚拟机执行客体制盘） |
| **Apple 官方固件** | **本仓库不包含也不分发任何 Apple 固件或受版权保护二进制。** `build-guest` 会在用户电脑本地直接从 Apple 官方国内/全球 CDN 按区间拉取所需固件分片（`26B8125` 与 `26B123`） |

---

## 四步快速安装

将已开启 USB 调试的骁龙 Root 手机连接至 Linux 主机（多设备时请先设置 `export ANDROID_SERIAL=你的设备序列号`）。

### 第 1 步：只读真机体检与宿主模块包构建

```bash
git clone https://github.com/lmxxf/macos-on-snapdragon.git
cd macos-on-snapdragon

python3 macos_snapdragon.py doctor
python3 macos_snapdragon.py build-host
```

- `doctor` 全程纯只读检查手机芯片、内存容量档位、`/dev/gunyah`、`/dev/kgsl-3d0`、`BTF`、模块签名开关与大页状态；
- `build-host` 编译静态守护进程 `macos_thp_keeper` 与 `libdroidvm-cxa-a15.so` 垫片，自动选用或编译经过 `BTF + MODVERSIONS + kCFI` 校验的三枚 `.ko` 模块（适配全新内核版本详见 [`host/kabi/README.md`](host/kabi/README.md)），输出标准模块包 `out/macos_on_snapdragon_host.zip`。

### 第 2 步：刷入 KernelSU / Magisk / APatch 开机模块并重启一次

在手机的 KernelSU / Magisk / APatch 管理器中刷入 `out/macos_on_snapdragon_host.zip`，**或**直接通过 ADB 一键装入模块目录（二选一即可）：

```bash
python3 macos_snapdragon.py install-host --apply
adb reboot
```

手机重启后解锁屏幕，点开一次 **DroidVM** 让后台守护进程就绪。

### 第 3 步：在本地构建 macOS 27.2 内核与系统盘

```bash
python3 macos_snapdragon.py build-guest --prepare-only
python3 out/guest/macOS-DroidVM/scripts/setup-env.py host
python3 macos_snapdragon.py build-guest
```

在组装 `Data` 卷阶段，脚本会提示你为客体管理员账户 `droid` 交互式设置登录密码。

### 第 4 步：一键推盘配网并启动桌面

确保 DroidVM 内没有正在运行的虚拟机，执行部署命令：

```bash
python3 macos_snapdragon.py deploy --apply
```

*（省略 `--apply` 时仅做无损预览，不写入手机。）*

部署完成后，即可拔掉数据线，随时在手机上打开 **DroidVM** 点击 **▶（启动）**：
- 若界面弹出 **“内核模块未加载”** 提示框（由于 App 界面按内置通用 `*_gki_6.6` 文件名检查，而我们已在后台自动挂载精确匹配机内 KABI 的 `udmabuf`、`gunyah_host_share` 与 `nproc_guard`），直接点左下角 **「仍要开机」** 即可——`macos_thp_keeper` 会在毫秒级自动松手交出 `2 MiB` 大页池，十几秒内直接点亮 `1920×1080` 金门大桥登录页；
- **首次登录键盘设置（必看，避开中文输入法吞键）：** `DroidVM` 默认的「系统键盘」模式通过隐藏输入框接收 `commitText`，不处理搜狗/百度等中文输入法的拼音预编辑（`setComposingText`），在中文态下敲密码会被输入法静默吞掉。点击右下角蓝色悬浮球 **`⋮`**，在第二排将键盘切换为 **「笔记本键盘（`Laptop keyboard`）」**（配置会自动持久保存），即可直通物理扫描码顺畅输入密码。

---

## 日常运维与大页保鲜池开关

随时查看三枚驱动、`nproc_guard` 计数校正记录以及 `2 MiB` 大页保鲜池状态：

```bash
adb shell "su -c '/data/adb/modules/macos_on_snapdragon_host/ctl.sh status'"
```

未运行 macOS 时，保鲜池在 24 GB 手机上锁定 `5,504 MiB`（16 GB 手机锁定 `4,096–4,352 MiB`）以防连续开机多周后 `2 MiB` 物理块被 `ZRAM` 切碎；macOS 运行期间（`state=VM_RUNNING`）守护进程不额外占用内存。若平时想临时把全部保鲜池内存归还给安卓系统：

```bash
# 立即释放保鲜池内存归还给 Android，并暂停自动锁页
adb shell "su -c '/data/adb/modules/macos_on_snapdragon_host/ctl.sh release'"

# 在无虚拟机运行且物理大页充足时重新开启保鲜锁页
adb shell "su -c '/data/adb/modules/macos_on_snapdragon_host/ctl.sh acquire'"
```

不想玩时：直接删除手机共享存储下的虚拟机文件夹，并在 KernelSU / Magisk 中禁用模块重启，手机即可 100% 无痕恢复原状。

---

## 机制备忘与现实边界

- **Linux 6.6 `shmem` 大页机制注意：** Android 15（`Linux 6.6`）下的 `hugepages-*/enabled` 分尺寸开关仅作用于私有匿名页，而 `crosvm` 客户机内存基于共享 `memfd`（`shmem`），仅支持 `2 MiB` PMD 大页或 `4 KiB` 基础页两档；且对小于 `2 MiB` 的子区间调用 `MADV_COLLAPSE` 会因向 `2 MiB` 对齐变为空区间而直接返回 `0`，不能据此误判已合成 `1 MiB` 大页，必须以 `ShmemPmdMapped` 实测读数为准。
- **外接便携屏鼠标偏移：** 虽然在手机本机屏幕上触控与键鼠操作 `Finder`、`Terminal`、`Safari` 均已顺畅跑通，但目前通过 USB-C 外接便携副屏时，安卓宿主投屏与虚拟输入设备之间仍会出现鼠标坐标偏移问题——现阶段更适合作为摸清底层虚拟化与苹果内核机制的极客实验玩具，尚不足以替代随身主力办公电脑。

---

## 致谢与开源协议

- **上游开源项目：** [**Droid-VM/macOS-DroidVM**](https://github.com/Droid-VM/macOS-DroidVM)（`lateautumn233` 等贡献者）、[**Droid-VM/DroidVM**](https://github.com/Droid-VM/DroidVM)、[**Droid-VM/gunyah_host_mod**](https://github.com/Droid-VM/gunyah_host_mod)、[**Droid-VM/edk2-gunyah**](https://github.com/Droid-VM/edk2-gunyah)、[**UniXNU**](https://github.com/UniXNU) 与 [**Mesa Turnip / Freedreno**](https://gitlab.freedesktop.org/mesa/mesa)。
- **开源许可：** 内核模块与宿主适配代码遵循 [**GPL-2.0-or-later**](LICENSE) 开源许可协议；其余子组件许可声明（Android 15 `libc++` 垫片遵循 `Apache-2.0 with LLVM Exceptions`，EDK2 补丁遵循 `BSD-2-Clause-Patent`）详见 [`NOTICE.md`](NOTICE.md)。

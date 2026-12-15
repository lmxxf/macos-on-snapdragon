简体中文 · [English](README.md)

# macOS on Snapdragon · v0.1

在 Linux 主机上构建 macOS 27.2 客体，用已取得 Root 权限的骁龙手机运行。保留原有 Android，不刷写启动分区。安装会写入虚拟机文件，宿主模块会更改内核运行状态，请使用已备份、能自行恢复的测试机。

**特别感谢 lateautumn233 等贡献者的 [macOS-DroidVM](https://github.com/Droid-VM/macOS-DroidVM)，以及 [DroidVM](https://github.com/Droid-VM/DroidVM)、[gunyah_host_mod](https://github.com/Droid-VM/gunyah_host_mod)、[edk2-gunyah](https://github.com/Droid-VM/edk2-gunyah) 与 [UniXNU](https://github.com/UniXNU)。** 本仓库整理了手机端适配和安装流程。Gunyah 负责虚拟化，NativeAdreno 与 Turnip 经 DRM2KGSL 代理访问 Adreno，物理显卡仍由 Android 管理。

| 验证范围 | 结果 |
|---|---|
| 前期实机 | 一加 13 PJZ110，骁龙 8 Elite SM8750，24 GB，Android 15，GKI 6.6.66。macOS 27.2 系统盘用 26B8125，内核集合来自 26B123，已见 Finder、Dock 和 Safari 联网。 |
| 本安装器 | 在运行中的手机上只做只读体检。主机完成模块重编与 ABI 核验、ZIP、上游补丁、UEFI 构建及历史真机 FDT 检查。没有重启或安装到这台手机。 |
| 尚待验收 | 从零构建整套 Apple 客体、首次部署、三种管理器分别安装。8 Gen 3 和其他 ROM 需独立验证。外接便携屏可能出现虚拟鼠标坐标偏移。 |

## 准备

- 手机建议骁龙 8 Elite、16 或 24 GB。8 Gen 3 可先体检。需要 Root、ADB 授权、4 KiB 页 ARM64 内核、BTF、未强制模块签名，且存在 `/dev/gunyah` 和 `/dev/kgsl-3d0`。先安装兼容的 DroidVM（[参考版本](https://github.com/Droid-VM/DroidVM/tree/54005d71200d5432f67a0b1fa50c904df27251bc)），授予 Root 并打开一次。
- Linux 主机准备 Python 3.11+、git、adb、kmod、binutils、gcc-aarch64-linux-gnu、device-tree-compiler、patch、acpica-tools。客体构建还要上游 Linux/Darling 工具链、宿主内核头、sudo、loop 设备及加载 linux-apfs-rw 的权限。建议隔离 Linux 虚拟机。上游锁定的 ipsw 工具为 x86-64，ARM64 主机可能需要单独的客体构建环境。
- 仓库不含 Apple 固件、系统盘或手机内核镜像。构建时从 Apple 官方 CDN 按需拉取 IPSW 成员，工具和 SDK 依上游锁定清单获取。请确认软件使用授权和硬件许可限制，预留足够磁盘及网络流量。

## 四步安装

在仓库根目录执行。先用 `adb devices` 确认目标，设置 `export ANDROID_SERIAL=你的设备序列号`。已有可用系统请勿重复安装。

**1. 只读体检和主机编译。** 体检不打开 Gunyah 设备。首次构建会把配置、BTF 和 Android libc++ 链接输入读到本机 `out/device`。OTA 后重新采集。内核不匹配时按 [Auto-KABI 指南](host/kabi/README.md) 操作。

```bash
python3 macos_snapdragon.py doctor
python3 macos_snapdragon.py build-host
```

**2. 安装宿主模块。** 通过 KernelSU、Magisk 或 APatch 管理器安装 `out/macos_on_snapdragon_host.zip`，或用以下 ADB 目录直装命令，二选一。手动重启手机，打开 DroidVM。旧版 `oneplus13_droidvm_macos` 已经正常工作的设备保留原模块，勿叠装。

```bash
python3 macos_snapdragon.py install-host --apply
```

**3. 在 Linux 上构建客体。** 首条命令只获取固定版本源码、打补丁、检查固件地址。按第二条输出准备依赖后再执行完整构建。制作 Data 卷时为客体管理员 `droid` 交互设置密码，无内置默认密码。

```bash
python3 macos_snapdragon.py build-guest --prepare-only
python3 out/guest/macOS-DroidVM/scripts/setup-env.py host
python3 macos_snapdragon.py build-guest
```

**4. 关闭所有虚拟机后部署。** 两条写手机的命令省略 `--apply` 时仅预览。部署新建 `MacOS-snapdragon` 目录并注册独立实例，短暂启动和停止新实例以获取真实 FDT，再制作并推送启动盘。遇到同名目录或实例会停止。中途失败请先检查已有数据，勿删除在用磁盘。

```bash
python3 macos_snapdragon.py deploy --apply
```

之后在 DroidVM 界面启动新实例。如果提示“内核模块未加载”，先核实三枚模块和设备节点都在，再点“仍要开机”。本方案刻意不加载旧的内核大页预留模块。

## 日常操作

```bash
adb shell "su -c '/data/adb/modules/macos_on_snapdragon_host/ctl.sh status'"
```

把 `status` 换成 `release` 可归还内存并暂停自动占用，换成 `acquire` 可在没有虚拟机时重新锁页。模块会设置全局 shmem 大页策略、请求内存整理，24 GB 机尝试锁住 5,504 MiB，16 GB 档按可见内存选择 4,096 或 4,352 MiB。安卓应用可用内存会相应减少。要撤销开机行为，在管理器禁用模块并重启，虚拟机文件独立保留。

## 实现与限制

- 保鲜池用 2 MiB 对齐的 memfd、MADV_HUGEPAGE 与 MADV_POPULATE_WRITE，检查 ShmemPmdMapped 再 mlock。inotify 监听 Gunyah 的任何打开事件，释放内存后从 procfs 跟踪 crosvm，退出后留 2.2 秒回收窗口。原机测得大约提前 1.35 秒收到通知，释放约 20 毫秒，时延及回收率不保证。[上游 mthp.rs](https://github.com/Droid-VM/crosvm/blob/849e05f12d5c8d4c36af8e15763986d242cd43b5/hypervisor/src/gunyah/mthp.rs) 在 Linux 6.6 上有两个易误读之处。匿名页分尺寸开关不能证明 shmem 已采用大页；MADV_COLLAPSE 成功也可能命中已有大页，不能按尝试的子 PMD 尺寸反推实际物理页大小。
- DroidVM 频繁切 UID 后曾捕获 NPROC 计数为 −6 并出现 EAGAIN。守护进程在空闲时约每 30 秒及启停节点请求 nproc_guard 按实际任务数校正。动态读取应用 UID。这是缓解措施，仍需上游解决计数漂移。
- 六核配置从真机 FDT 读取中断窗口，已测 GIC redistributor 为 0x3ff30000 + 0xc0000。双 virtio-mmio 盘，DRM 池 512 MiB，udmabuf 上限 1,024 MiB，避免 4,096 MiB 的 32 位移位溢出。Android 15 通过单台 VM 的 LD_PRELOAD 加兼容层，不改 system。gVisor L3 网络 macos-net 使用 10.89.0.1/24、DHCP 与 SNAT，不改 Android 路由。VPN 共存仍受 ROM 影响。
- 客体无 SEP，Data 卷中关闭 ProtectLoginKeychainWithDP，并用 LaunchDaemon 在启动时应用 LSPSearchPath 和刷新目录缓存，处理 Aqua 会话错误 125。仍需本地密码登录。客体保护有所降低，请勿用作敏感账号的主力办公机。

[来源与许可证](NOTICE.md)

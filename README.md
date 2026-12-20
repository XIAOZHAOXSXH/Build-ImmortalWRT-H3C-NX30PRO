# H3C Magic NX30 Pro · ImmortalWrt 24.10 · 112 MiB NMBM

[手动构建](../../actions/workflows/build.yml) · [下载 Release](../../releases) · [精简配置](.config) · [源码补丁](patches/nx30-pro.patch)

适配 MT7981B、128 MiB SPI-NAND、256 MiB RAM，使用官方 `mediatek/filogic` 的 `h3c_magic-nx30-pro-nmbm`。开源 mt76、opkg、fw4、nftables、中文 LuCI。初始 LAN 为 **192.168.6.1/24**，LuCI → 状态 → 概览显示 **Powered By 小赵先生**。

## 选择默认主题

打开 **[Actions → Build NX30 Pro](../../actions/workflows/build.yml) → Run workflow**，在 **默认 LuCI 主题**（`default_theme`）下拉框里三选一。需要发布时勾选 `publish_release`，然后点击绿色的 Run workflow。

| 选项 | 固件包含的主题 | 首次启动选择 |
| --- | --- | --- |
| **Vantage（默认）** | [Vantage v1.3.9](https://github.com/anothaDev/luci-theme-vantage/tree/4dca7bc5b0530abe214e2c14494243b6ca3ad2ad/luci-theme-vantage)、简体中文语言包、Bootstrap | `/luci-static/vantage` |
| **Argon** | 官方 LuCI feed 的 Argon、Bootstrap | `/luci-static/argon` |
| **Bootstrap** | 仅 LuCI 自带的 Bootstrap | `/luci-static/bootstrap` |

Bootstrap 是上游 luci-light 的必需依赖，可用作备用主题。选 Argon 或 Bootstrap 时跳过 Vantage 仓库。所有选项都不带 Argon 配置插件、额外壁纸源、Vantage 仪表盘或代理套件。主题选择不改变分区、网口或 Python 依赖。首次启动脚本设置默认值，之后仍可在 LuCI 的系统设置里换肤。

运行标题、Artifact 名称、Release 标题和标签均标明所选主题。固件内用 `uci get luci.main.mediaurlbase` 查看实际选择。

只想验证依赖时可以运行 [Check all themes](../../actions/workflows/check-themes.yml)。它会分别检出源码、应用补丁，验证三种组合的 `make defconfig`、内核选项和首次启动脚本，不编译固件，也不发 Release。

## 先核对，再刷机

仅适用已确认 **NMBM + immortalwrt-112m** 的多布局 U-Boot。未获取目标机器的实测分区输出，构建通过不表示在你的 NAND 上完成了实刷。不要在原厂、64M、114M、ubootmod、非 NMBM 布局直接使用。先备份整片、BL2、FIP、环境、Factory 校准数据、原厂分区和 LAN/WAN MAC 到机外，保留可用的恢复方式。原厂 YAFFS 区曾有[坏块误标风险报告](https://github.com/hanwckf/immortalwrt-mt798x/issues/112)，遇到新增坏块、NMBM 映射或 UBI attach 报错先停止，不强刷、不整片擦除。

| 文件后缀 | 使用位置 |
| --- | --- |
| **h3c_magic-nx30-pro-nmbm-squashfs-factory.bin** | 支持完整 UBI 镜像的多布局 U-Boot → 固件升级。确认布局后使用，勿选 Bootloader / FIP 写入页 |
| h3c_magic-nx30-pro-nmbm-squashfs-sysupgrade.bin | 已运行相同 112M NMBM 系统时用 LuCI 或 sysupgrade 升级。首次迁移不要保留配置，不加 -F |
| h3c_magic-nx30-pro-nmbm-initramfs-kernel.bin | 仅限支持该格式的 RAM 临时引导，可先检查分区、网口、内核日志。不能代替 factory |
| kmods.tar.gz | 本次构建的整个目标 packages/，含同批可选 IPK 和索引，不是固件 |

[U-Boot 布局表](https://github.com/Yuzhii0718/bl-mt798x-dhcpd/blob/master/document/mtd_layout_summary.md) 中应为
`nmbm0:1024k(bl2),512k(u-boot-env),2048k(Factory),2048k(fip),112M(ubi)`。
核对 U-Boot 页面或串口的 mtdparts，另在当前 Linux 下执行以下只读命令。

```sh
cat /proc/mtd
for p in /sys/class/mtd/mtd[0-9]*; do
    [ "$(cat "$p/name")" = ubi ] || continue
    printf '%s size=0x%x\n' "$p" "$(cat "$p/size")"
    if [ -r "$p/offset" ]; then printf 'offset=0x%x\n' "$(cat "$p/offset")"; fi
done
dmesg | grep -Ei 'nmbm|bad block|0x.*ubi|ubi[0-9]|ubifs'
ip link
```

`/proc/mtd` 只显示大小和擦除块大小，不直接列偏移。ubi 应为 `07000000`，擦除块通常为 `00020000`。用 sysfs 的 offset、启动日志或 U-Boot 分区表复核起点 `0x580000`。区间为 `[0x580000, 0x7580000)`，前四区占 5.5 MiB，128 MiB 尾部留下 10.5 MiB。上游 NMBM 限制为 64 个 128 KiB 块，实际映射和可用空间以本机为准。Linux 输出取决于当前运行内核的设备树，应与 U-Boot 独立核对。

## 构建和复现

源码默认跟踪 [openwrt-24.10](https://github.com/immortalwrt/immortalwrt/tree/openwrt-24.10)，也可填 v24.10.x 正式标签或该分支完整的 40 位提交 SHA。勾选 `publish_release` 才会在手动编译成功后发布。缺少 NMBM 启动修复的早期版本会被拒绝。日常推送不触发固件编译或发布。

* 四个官方 feed 固定在 [feeds.lock](feeds.lock)，并复核实际 SHA。选用 Vantage 时另由 [vantage.commit](vantage.commit) 锁定，只从该版本提取 luci-theme-vantage 子目录，不改动路由器的软件源。源码提交记录在 immortalwrt.commit，构建仓库提交在 builder.commit。重建时使用同一仓库版本、源码 SHA 和主题选项。Ubuntu 镜像、系统包和自动生成的签名密钥可变化，不承诺逐字节相同。
* 严格应用补丁并输出完整 git diff。先用 dtc 编译真实分区节点及 NMBM 覆盖段，验证合并后的分区表和启动属性。完整 SoC 设备树随内核构建，再从最终镜像中二次验证。根据所选主题生成 .config 和首次启动脚本，make defconfig 后逐项检查模板、主题、内核 Kconfig 合并结果。缓存 dl，校验下载后并行编译，失败在同一步自动单线程输出详细日志。
* 读取实际 factory 的两份 UBI 卷表，比对 sysupgrade 内核和根文件系统，检查 rootfs_data 自动扩容、两个 FIT 中的 DTB、内核配置、SquashFS 文件及安装清单。逐个核对离线 kmod 的 SHA-256、内核版本和 vermagic。校验失败时不发布。
* 该设备保留上游 `UBINIZE_OPTS := -E 5`。按 ImmortalWrt 的 [libubigen 实现](https://github.com/immortalwrt/immortalwrt/blob/24a662bd8309844ccf51aba419de4978f4de3876/tools/mtd-utils/patches/200-libubigen-add-ubigen_write_terminator-function.patch)，只有最后五个擦除块能用 EOF 标记代替 VID 头，EC 头之后必须全为 `0xff`。校验器核对位置、数量、几何参数、CRC 和填充。编译前运行 `python3 scripts/test_ubi.py`，覆盖合法尾块和损坏样本。
* 固件 Artifact 包含隐藏文件 .config。Release 中 config.full 是同一文件的副本。下载同目录全部对应资产后使用 `sha256sum -c sha256sums`、`sha256sum -c kmods.sha256`。sha256sums.upstream 保留上游原清单。

## 三份参考的取舍

| 仓库 | 基线与 Profile | 112M 改法与取舍 |
| --- | --- | --- |
| [HeartSprinkles](https://github.com/HeartSprinkles/nx30pro-112m-build/tree/19cd2aaaa24128347e170f88e82143580184a3de) | chasey-dev/immortalwrt-mt798x-rebase 25.12，新增 -112m | 独立 -112m.dts 省去尾四区，追加 114688k 设备，闭源 mt_wifi、FIT/itb。只借鉴清单复查和 MAC 兜底 |
| [52sanmao](https://github.com/52sanmao/nx30pro-immortalwrt-112m/tree/d6fa267ea2e43df220d943033d8c758a039787ad) | 官方 v25.12.2，普通 h3c_magic-nx30-pro | Python 修改基础 .dts、删除尾四区，原设备 65536k 改 114688k。借鉴定向修改和失败退出 |
| [parkes-mimir](https://github.com/parkes-mimir/nx30pro-112m-build/tree/1d16b891f0023a2340b189c5257ca80c7ecde70d) | 官方 openwrt-24.10，新增 -112m | 单独 -112m.dts 继承 -nmbm.dts，覆盖 &ubi 并删除四区，追加 114688k 设备。沿用 NMBM、mt76 和 UBI 方案，去掉 Nikki、主题附加插件、壁纸和额外 feed |

三个项目都用 mediatek/filogic、起点 0x580000、大小 0x7000000。均未另带 24.10 NMBM 内核修复。本仓库直接改 `target/linux/mediatek/dts/mt7981b-h3c-magic-nx30-pro-nmbm.dts`，继承基础 .dts，仅在 NMBM 变体覆盖 ubi 并删除 pdt_data、pdt_data_1、exp、plugin。只调整 `target/linux/mediatek/image/filogic.mk` 原 NMBM 设备的 IMAGE_SIZE。保留上游 [#1735 修复](https://github.com/immortalwrt/immortalwrt/commit/a24bf67935a7069bc3091a195c0d4f49c24febd6)，去掉继承的 bootargs-append、rootdisk 和 fit volumes，避免错误挂载 /dev/fit0。保留 NMBM、SPI 校准、MTK BMT、UBI 和原 compatible。MAC 从 Factory、U-Boot 环境或 eth1 尝试读取，最终可随机生成，无法保证恢复原 MAC。

## 启动后验证

接 LAN 口重新获取 DHCP，打开 http://192.168.6.1 ，设置管理员密码。保留旧配置可能沿用旧 IP。本项目只修改 config_generate 的 LAN 默认地址，保留掩码 255.255.255.0 和 DHCP 配置。zram 随系统启动，默认逻辑容量约为 MemTotal 的一半，按需占用内存。

```sh
uci show network.lan
cat /proc/swaps
df -h /overlay
python3 -c 'import sys, aiohttp, ctypes; assert sys.version_info >= (3,10); print(sys.version, aiohttp.__version__, ctypes.CDLL("libnetfilter_queue.so.1"))'
opkg list-installed | grep -E 'nfnetlink-queue|nft-queue|libnetfilter-queue|zram'
nft list ruleset
```

预装运行依赖，未内置 cf-radar 客户端或 Python NetfilterQueue 绑定。客户端约需 35 MB，请实测 /overlay 并留出日志、升级余量。未自动添加拦截规则。客户端若需全流量排队，请按其文档核对流量卸载设置。

解压 `tar -xzf kmods.tar.gz` 后仅复制需要的 IPK 和缺少的依赖至路由器 /tmp，使用 `opkg install /tmp/具体文件.ipk`。对照 `opkg status kernel` 与 packages/Packages 的依赖，避免跨批混装或强制忽略依赖。可选模块见 .config 的 =m 项，未编译模块不在包内。

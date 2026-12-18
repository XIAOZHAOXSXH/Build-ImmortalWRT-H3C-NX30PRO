#!/usr/bin/env python3
"""Verification shared by preflight and artifact checks. Run from the source tree."""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
DEVICE = 'h3c_magic-nx30-pro-nmbm'
BOARD = 'h3c,magic-nx30-pro-nmbm'
DTS = 'mt7981b-h3c-magic-nx30-pro'
MTK = Path('target/linux/mediatek')
PARTS = {
    'BL2': (0, 0x100000), 'u-boot-env': (0x100000, 0x80000),
    'Factory': (0x180000, 0x200000), 'FIP': (0x380000, 0x200000),
    'ubi': (0x580000, 0x7000000),
}
DROP = {'pdt_data': (0x4580000, 0x600000), 'pdt_data_1': (0x4b80000, 0x600000),
        'exp': (0x5180000, 0x100000), 'plugin': (0x5280000, 0x2580000)}
FORBIDDEN = re.compile(r'^(?:luci-(?:app|i18n)-)?(?:docker|containerd|passwall|openclash|homeproxy|nikki|mihomo|sing-box|xray|shadowsocks|ssr-plus|luci-theme-argon|luci-app-argon-config|luci-app-vantage|kmod-mt_wifi|mtwifi|apk-mbedtls|apk-openssl)')
MODULES = ('kmod-tun', 'kmod-dummy', 'kmod-inet-diag', 'kmod-nft-socket', 'kmod-nft-tproxy')


def require(ok, message):
    if not ok:
        raise SystemExit('::error::' + str(message))


def exactly(text, token):
    require(text.count(token) == 1, f'Expected exactly once: {token!r}')


def check_layout():
    base = (MTK / 'dts' / (DTS + '.dts')).read_text()
    nmbm = (MTK / 'dts' / (DTS + '-nmbm.dts')).read_text()
    mk = (MTK / 'image/filogic.mk').read_text()
    # Validate the inherited map too: dtc tolerates deletion of a nonexistent node.
    old = {**PARTS, 'ubi': (0x580000, 0x4000000), **DROP}
    nodes = re.findall(r'partition@([\da-f]+)\s*\{\s*label = "([^"]+)";\s*'
                       r'reg = <(0x[\da-f]+) (0x[\da-f]+)>;', base)
    require(len(nodes) == base.count('partition@') == len(old), 'Unexpected base partition count')
    actual = {label: (int(start, 16), int(length, 16)) for addr, label, start, length in nodes
              if int(addr, 16) == int(start, 16)}
    require(actual == old, f'Changed upstream partition map: {actual}')
    for token in ('ubi: partition@580000 {', 'spi_nand: spi_nand@0 {', 'chosen: chosen {',
                  'compatible = "linux,ubi";'):
        exactly(base, token)
    for token in (f'#include "{DTS}.dts"', f'compatible = "{BOARD}", "mediatek,mt7981";',
                  'mediatek,nmbm;', 'mediatek,bmt-max-ratio = <1>;',
                  'mediatek,bmt-max-reserved-blocks = <64>;', '/delete-property/ bootargs-append;',
                  '/delete-property/ rootdisk;', '&ubi {\n\t/delete-node/ volumes;\n\treg = <0x0580000 0x7000000>;\n};'):
        exactly(nmbm, token)
    require(nmbm.count('reg =') == 1 and nmbm.count('partition@') == len(DROP), 'Unexpected DTS override')
    for start, _ in DROP.values():
        exactly(nmbm, f'/delete-node/ partition@{start:x};')
    end = sum(PARTS['ubi'])
    require(end == 0x7580000 and end <= 0x8000000 - 64 * 0x20000, 'NMBM tail would be overwritten')
    exactly(mk, f'define Device/{DEVICE}\n')
    exactly(mk, f'TARGET_DEVICES += {DEVICE}\n')
    body = mk.split(f'define Device/{DEVICE}\n')[1].split('\nendef')[0]
    for line in ('DEVICE_DTS := ' + DTS + '-nmbm', 'IMAGE_SIZE := 114688k', 'KERNEL_IN_UBI := 1',
                 'BLOCKSIZE := 128k', 'PAGESIZE := 2048', 'IMAGES += factory.bin',
                 'IMAGE/factory.bin := append-ubi | check-size $$$$(IMAGE_SIZE)',
                 'IMAGE/sysupgrade.bin := sysupgrade-tar | append-metadata'):
        exactly(body, '  ' + line + '\n')
    require(len(re.findall(r'^\s*IMAGE_SIZE\s*[:+?]?=', body, re.M)) == 1, 'Multiple IMAGE_SIZE values')
    kernel = (MTK / 'filogic/config-6.6').read_text()
    for flag in ('MTD_NAND_MTK_BMT', 'MTD_UBI', 'MTD_UBI_BLOCK', 'UBIFS_FS'):
        exactly(kernel, 'CONFIG_' + flag + '=y\n')
    exactly(Path('target/linux/generic/files/drivers/mtd/nand/mtk_bmt.c').read_text(), '"mediatek,nmbm"')
    lan = Path('package/base-files/files/bin/config_generate').read_text()
    for token in ('lan) ipad=${ipaddr:-"192.168.6.1"}', 'netm=${netmask:-"255.255.255.0"}',
                  "set network.$1.netmask='$netm'"):
        exactly(lan, token)
    mac = (MTK / 'filogic/base-files/etc/board.d/02_network').read_text().split(BOARD + ')\n')[-1].split(';;')[0]
    for token in ('mtd_get_mac_ascii Factory ethaddr', 'fw_printenv -n ethaddr', 'macaddr_random'):
        exactly(mac, token)
    print(f'OK: {DEVICE} / UBI [0x580000, {end:#x}) / 112 MiB / 114688k / 10.5 MiB tail')


def assignments(path):
    result = {}
    for line in Path(path).read_text().splitlines():
        if line.startswith('CONFIG_'):
            name, value = line.split('=', 1)
            require(name not in result, 'Duplicate: ' + name)
            result[name] = value
    return result


def required_packages():
    return {k.removeprefix('CONFIG_PACKAGE_') for k, v in assignments(HERE / '.config').items()
            if k.startswith('CONFIG_PACKAGE_') and v == 'y'}


def check_config():
    config = assignments('.config')
    want = assignments(HERE / '.config')
    want['CONFIG_TARGET_PROFILE'] = f'"DEVICE_{DEVICE}"'
    failures = [f'{k} needs {v}, got {config.get(k, "missing")}' for k, v in want.items()
                if config.get(k) != v]
    for k, v in config.items():
        if v != 'y':
            continue
        if k in ('CONFIG_TARGET_MULTI_PROFILE', 'CONFIG_USE_APK') or (
            k.startswith('CONFIG_PACKAGE_') and '_INCLUDE_' not in k
            and FORBIDDEN.match(k.removeprefix('CONFIG_PACKAGE_'))
        ) or (k.startswith('CONFIG_TARGET_mediatek_filogic_DEVICE_') and k != 'CONFIG_TARGET_mediatek_filogic_DEVICE_' + DEVICE):
            failures.append('Unexpected ' + k)
    require(not failures, ' | '.join(failures))
    print('Verified final .config:', *sorted(required_packages()))
    print('Verified optional offline modules:', *MODULES)


if __name__ == '__main__':
    require(sys.argv[1:] in (['layout'], ['config']), 'usage: check.py layout|config')
    check_layout() if sys.argv[1] == 'layout' else check_config()

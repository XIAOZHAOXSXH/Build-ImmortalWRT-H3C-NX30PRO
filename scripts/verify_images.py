#!/usr/bin/env python3
"""Read the final UBI, FIT and SquashFS, not just the patched sources."""
import hashlib
import re
import struct
import subprocess
import tarfile
import tempfile
from pathlib import Path
from check import (BOARD, DEVICE, PARTS, MODULES, THEME, THEME_ID, THEME_FILE,
                   require, required_packages, unexpected, check_config, check_layout)

TARGET = Path('bin/targets/mediatek/filogic')
PEB = 128 * 1024


def one(paths, description):
    found = list(paths)
    require(len(found) == 1, f'Expected one {description}, found {found}')
    return found[0]


def verify_ubi(image, kernel, root):
    require(0 < len(image) <= PARTS['ubi'][1] and len(image) % PEB == 0, 'Bad UBI size')
    streams = {0: {}, 1: {}}
    layouts = []
    for pos in range(0, len(image), PEB):
        block = image[pos:pos + PEB]
        require(block[:4] == b'UBI#', f'Bad EC header at {pos}')
        vid, data = struct.unpack_from('>II', block, 16)
        require((vid, data) == (2048, 4096) and block[vid:vid+4] == b'UBI!', 'Unexpected UBI geometry')
        vol, number = struct.unpack_from('>II', block, vid + 8)
        if vol == 0x7fffefff:
            layouts.append(block[data:data + 3 * 172])
        elif vol in streams:
            require(number not in streams[vol], 'Duplicate UBI LEB')
            streams[vol][number] = block[data:]
        else:
            require(vol == 2, f'Unexpected UBI volume ID {vol}')
    require(len(layouts) == 2 and layouts[0] == layouts[1], 'Invalid UBI volume tables')
    for index, name in enumerate((b'kernel', b'rootfs', b'rootfs_data')):
        record = layouts[0][index*172:(index+1)*172]
        require(record[16:144].split(b'\0')[0] == name, f'Missing {name} in UBI')
        if index == 2:
            require(record[144] & 1, 'No rootfs_data autoresize')
    # sysupgrade-tar.sh uses dd conv=sync (zeroes to 1 KiB), ubinize pads
    # to a LEB with 0xff. Compare every byte of the actual SquashFS payload.
    require(root[:4] == b'hsqs' and len(root) >= 96, 'Missing SquashFS superblock')
    used, = struct.unpack_from('<Q', root, 40)
    require(96 <= used <= len(root) and len(root) - used < 1024 and not any(root[used:]),
            'Invalid sysupgrade SquashFS size or padding')
    for index, expected in enumerate((kernel, root[:used])):
        blocks = streams[index]
        actual = b''.join(blocks[n] for n in range(len(blocks)))
        require(actual.startswith(expected), f'Factory and sysupgrade disagree on volume {index}')
    print(f'Factory: {len(image)/2**20:.2f} MiB, matching kernel/rootfs and autoresize rootfs_data')


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def verify_fit(fit, dtb):
    config = '/configurations/' + output('fdtget', fit, '/configurations', 'default')
    ref = output('fdtget', fit, config, 'fdt').split()[0]
    data = output('fdtget', '-t', 'bx', fit, '/images/' + ref, 'data')
    dtb.write_bytes(bytes(int(x, 16) for x in data.split()))
    verify_dtb(dtb, fit.name)


def verify_dtb(dtb, label_for_log):
    require(output('fdtget', '-t', 's', dtb, '/', 'compatible').split()[0] == BOARD, 'Wrong compatible')
    props = output('fdtget', '-p', dtb, '/chosen').split()
    require(not {'bootargs-append', 'rootdisk'}.intersection(props), 'Wrong FIT root boot arguments')
    tree = output('dtc', '-q', '-q', '-q', '-I', 'dtb', '-O', 'dts', dtb)
    require('/dev/fit0' not in tree and 'ubi-volume-fit' not in tree, 'FIT root inherited')
    # Determine the real bus path from the compiled tree, independent of SoC unit addresses.
    stack, nand = [], []
    for raw in tree.splitlines():
        line = raw.strip()
        if line.endswith(' {'):
            name = line.split()[0]
            stack.append(name)
            if name == 'spi_nand@0':
                nand.append('/' + '/'.join(stack[1:]))
        elif line == '};':
            stack.pop()
    spi = one(nand, 'SPI NAND node')
    require('mediatek,nmbm' in output('fdtget', '-p', dtb, spi).split(), 'NMBM not enabled')
    for prop, expected in [('bmt-max-ratio', '1'), ('bmt-max-reserved-blocks', '64')]:
        require(output('fdtget', '-t', 'u', dtb, spi, 'mediatek,' + prop) == expected, 'Changed ' + prop)
    partitions = spi + '/partitions'
    nodes = output('fdtget', '-l', dtb, partitions).split()
    require(len(nodes) == len(PARTS), f'Unexpected partitions: {nodes}')
    for label, values in PARTS.items():
        node = partitions + '/partition@' + format(values[0], 'x')
        require(output('fdtget', dtb, node, 'label') == label, 'Wrong partition ' + label)
        reg = output('fdtget', '-t', 'x', dtb, node, 'reg')
        require(tuple(int(n, 16) for n in reg.split()) == values, f'Wrong {label} reg: {reg}')
        if label == 'ubi':
            require(output('fdtget', dtb, node, 'compatible') == 'linux,ubi', 'Missing UBI attach')
            require(not output('fdtget', '-l', dtb, node), 'Unexpected subnodes in UBI')
    print(f'{label_for_log}: DTB verifies NMBM, 5 partitions, 112 MiB UBI and chosen properties')


def verify_root(root, manifest):
    def read(path):
        return output('unsquashfs', '-cat', root, path)

    packages = {line.split(' - ', 1)[0] for line in manifest.read_text().splitlines() if line}
    for pkg in required_packages():
        # The library Makefile sets ABI_VERSION=1; opkg uses libnetfilter-queue1.
        present = pkg in packages or (pkg == 'libnetfilter-queue' and 'libnetfilter-queue1' in packages)
        require(present, 'Manifest missing ' + pkg)
    unwanted = sorted(p for p in packages if unexpected(p))
    require(not unwanted, f'Unwanted packages in image: {unwanted}')
    version = re.search(r'^python3 - (\d+)\.(\d+)', manifest.read_text(), re.M)
    require(version and tuple(map(int, version.groups())) >= (3, 10), 'CPython < 3.10')
    inventory = output('unsquashfs', '-ls', root)
    for pattern in (r'/nfnetlink_queue\.ko', r'/nft_queue\.ko', r'/libnetfilter_queue\.so\.1',
                    r'/aiohttp/__init__\.py', r'/_ctypes\..*\.so', r'/etc/init.d/zram',
                    r'/etc/rc.d/S15zram', r'/usr/bin/python3', r'/usr/sbin/dnsmasq'):
        require(re.search(pattern, inventory), f'Missing in SquashFS: {pattern}')
    lan = read('bin/config_generate')
    for token in ('192.168.6.1', '255.255.255.0', "set network.$1.netmask='$netm'"):
        require(token in lan, 'Missing LAN setting ' + token)
    css = {'vantage': 'vantage.css', 'argon': 'css/cascade.css', 'bootstrap': 'cascade.css'}
    for name, stylesheet in css.items():
        present = f'/www/luci-static/{name}/{stylesheet}' in inventory
        require(present == (name in ('bootstrap', THEME_ID)), f'Wrong theme files: {name}')
    if THEME == 'Vantage':
        for entry in ('/www/luci-static/resources/menu-vantage.js',
                      '/usr/share/ucode/luci/template/themes/vantage/header.ut'):
            require(entry in inventory, 'Missing Vantage file: ' + entry)
    require(f'luci.main.mediaurlbase=/luci-static/{THEME_ID} || exit 1' in read(str(THEME_FILE)),
            f'Missing {THEME} default')
    require('Powered By 小赵先生' in read('www/luci-static/resources/view/status/include/09_nx30.js'),
            'Missing LuCI credit')
    require('/etc/init.d/zram enable' in read('etc/uci-defaults/99-zz-nx30-zram'), 'Missing zram default')
    print(f'{len(packages)} packages; CPython {version[1]}.{version[2]}, aiohttp, ctypes, NFQUEUE, LAN, LuCI and zram OK')


def main():
    check_layout()
    check_config()
    hashes = {line.split()[1].lstrip('*'): line.split()[0] for line in (TARGET/'sha256sums').read_text().splitlines()}
    def image(suffix):
        path = one(TARGET.glob(f'*-{DEVICE}-{suffix}.bin'), suffix)
        require(hashlib.sha256(path.read_bytes()).hexdigest() == hashes.get(path.name), 'SHA mismatch: ' + path.name)
        return path
    factory, upgrade, initrd = map(image, ('squashfs-factory', 'squashfs-sysupgrade', 'initramfs-kernel'))
    manifest = one(TARGET.glob('*.manifest'), 'manifest')
    with tarfile.open(upgrade) as archive:
        def read(name):
            member = one((m for m in archive if m.isfile() and m.name.endswith('/' + name)), name)
            return archive.extractfile(member).read()
        kernel, root = read('kernel'), read('root')
    verify_ubi(factory.read_bytes(), kernel, root)
    with tempfile.TemporaryDirectory() as tmp:
        fit, squash, dtb = (Path(tmp) / f for f in ('kernel.fit', 'root.squashfs', 'device.dtb'))
        fit.write_bytes(kernel)
        squash.write_bytes(root)
        verify_fit(fit, dtb)
        verify_fit(initrd, dtb)
        verify_root(squash, manifest)
    kernel_cfg = one(Path('build_dir').glob('target-*/linux-mediatek_filogic/linux-6.6.*/.config'), 'kernel config')
    flags = kernel_cfg.read_text().splitlines()
    for k in ('MTD_NAND_MTK_BMT', 'MTD_UBI', 'MTD_UBI_BLOCK', 'UBIFS_FS', 'SWAP'):
        require(f'CONFIG_{k}=y' in flags, f'Kernel missing {k}')
    for k in ('NFT_QUEUE', 'NETFILTER_NETLINK_QUEUE', 'ZRAM'):
        require(f'CONFIG_{k}=m' in flags, f'Kernel module missing {k}')
    for pkg in (*MODULES, 'kmod-nft-queue', 'kmod-nfnetlink-queue', 'kmod-zram'):
        one((TARGET / 'packages').glob(pkg + '_*.ipk'), pkg)
    print('Linux kernel config and offline IPKs verified.')


if __name__ == '__main__':
    main()

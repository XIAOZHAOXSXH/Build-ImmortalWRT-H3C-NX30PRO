#!/usr/bin/env python3
"""Read the final UBI, FIT and SquashFS, not just the patched sources."""
import hashlib
import re
import struct
import subprocess
import tarfile
import tempfile
import zlib
from pathlib import Path
from check import (BOARD, DEVICE, EOF_MARKERS, PARTS, MODULES, THEME, THEME_ID, THEME_FILE,
                   require, required_packages, unexpected, check_config, check_layout)

TARGET = Path('bin/targets/mediatek/filogic')
PEB = 128 * 1024
ERASED = b'\xff' * PEB
RECORD_SIZE = 172
TABLE_SIZE = 128 * RECORD_SIZE


def one(paths, description):
    found = list(paths)
    require(len(found) == 1, f'Expected one {description}, found {found}')
    return found[0]


def check_crc(record, label):
    # mtd_crc32 starts with all ones and omits the final XOR used by zlib.
    crc = zlib.crc32(record[:-4]) ^ 0xffffffff
    require(crc == int.from_bytes(record[-4:], 'big'), f'Bad {label} CRC')


def verify_ubi(image, kernel, root):
    end = len(image) - EOF_MARKERS * PEB
    require(end > 0 and len(image) <= PARTS['ubi'][1] and len(image) % PEB == 0, 'Bad UBI size')
    streams = {0: {}, 1: {}}
    layouts = {}
    for pos in range(0, len(image), PEB):
        block = image[pos:pos + PEB]
        label = f'PEB {pos // PEB} at {pos:#x}'
        require(block[:5] == b'UBI#\x01', f'Bad EC header in {label}')
        check_crc(block[:64], f'EC in {label}')
        vid, data = struct.unpack_from('>II', block, 16)
        require((vid, data) == (2048, 4096), f'Unexpected UBI geometry {vid}/{data} in {label}')
        require(block[24:28] == image[24:28], f'Mixed UBI image sequences in {label}')
        # ImmortalWrt tools/mtd-utils patches 200/201 implement ubinize -E.
        # Only the last five PEBs may omit VID, and only with this EC marker.
        if pos >= end:
            require(block[5:8] == b'EOF' and block[64:] == ERASED[64:], f'Invalid EOF in {label}')
            continue
        require(block[5:8] == b'\0' * 3, f'Unexpected EC padding or early EOF in {label}')
        require(block[vid:vid+6] == b'UBI!\x01\x01', f'Bad dynamic VID header in {label}')
        check_crc(block[vid:vid+64], f'VID in {label}')
        vol, number = struct.unpack_from('>II', block, vid + 8)
        if vol == 0x7fffefff:
            require(number in (0, 1) and number not in layouts, f'Bad layout LEB in {label}')
            layouts[number] = block[data:data + TABLE_SIZE]
        elif vol in streams:
            require(number not in streams[vol], 'Duplicate UBI LEB')
            streams[vol][number] = block[data:]
        else:
            require(False, f'Unexpected data in UBI volume {vol} in {label}')
    require(len(layouts) == 2 and layouts[0] == layouts[1], 'Invalid UBI volume tables')
    names = (b'kernel', b'rootfs', b'rootfs_data')
    for index in range(TABLE_SIZE // RECORD_SIZE):
        record = layouts[0][index*RECORD_SIZE:(index+1)*RECORD_SIZE]
        check_crc(record, f'volume record {index}')
        if index >= len(names):
            require(not any(record[:-4]), f'Unexpected UBI volume {index}')
            continue
        name = names[index]
        count, = struct.unpack_from('>I', record)
        require(count > 0 and record[12] == 1 and record[16:144].split(b'\0')[0] == name,
                f'Invalid {name} volume')
        require(record[144] == int(index == 2), f'Wrong autoresize flag on {name}')
        if index in streams:
            require(sorted(streams[index]) == list(range(len(streams[index]))) and
                    count == len(streams[index]), f'Missing {name} LEB')
    # sysupgrade-tar.sh uses dd conv=sync (zeroes to 1 KiB), ubinize pads
    # to a LEB with 0xff. Compare every byte of the actual SquashFS payload.
    require(root[:4] == b'hsqs' and len(root) >= 96, 'Missing SquashFS superblock')
    used, = struct.unpack_from('<Q', root, 40)
    require(96 <= used <= len(root) and len(root) - used < 1024 and not any(root[used:]),
            'Invalid sysupgrade SquashFS size or padding')
    for index, expected in enumerate((kernel, root[:used])):
        blocks = streams[index]
        actual = b''.join(blocks[n] for n in range(len(blocks)))
        padding = len(actual) - len(expected)
        require(0 <= padding < PEB - 4096 and actual.startswith(expected) and
                actual[len(expected):] == ERASED[:padding], f'Factory and sysupgrade disagree on volume {index}')
    print(f'Factory: {len(image)/2**20:.2f} MiB, {end//PEB} verified PEBs + {EOF_MARKERS} EOF, '
          'matching kernel/rootfs and autoresize rootfs_data')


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


def verify_modules(manifest, kernel_cfg):
    version = one((line[9:] for line in manifest.read_text().splitlines()
                   if line.startswith('kernel - ')), 'kernel version')
    vermagic = kernel_cfg.with_name('.vermagic').read_text().strip()
    require(re.fullmatch(r'[a-f0-9]{32}', vermagic) and f'~{vermagic}-' in version,
            f'Kernel ABI mismatch: {version} / {vermagic}')
    packages = TARGET / 'packages'
    indexed = set()
    for entry in (packages / 'Packages').read_text().strip().split('\n\n'):
        info = dict(line.split(': ', 1) for line in entry.splitlines()
                    if not line.startswith(' ') and ': ' in line)
        pkg = info['Package']
        if not pkg.startswith('kmod-'):
            continue
        require(f'kernel (={version})' in info['Depends'].split(', '), f'Kernel mismatch: {pkg}')
        path = one(packages.glob(pkg + '_*.ipk'), pkg)
        require(path.name == info['Filename'] and hashlib.sha256(path.read_bytes()).hexdigest()
                == info['SHA256sum'], f'IPK mismatch: {pkg}')
        indexed.add(path)
    require(indexed == set(packages.glob('kmod-*.ipk')), 'Unindexed kmod IPK')
    for pkg in (*MODULES, 'kmod-nft-queue', 'kmod-nfnetlink-queue', 'kmod-zram'):
        one(packages.glob(pkg + '_*.ipk'), pkg)
    print(f'Kernel {version}, {len(indexed)} kmod IPKs verified against ABI and package hashes.')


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
    require(hashlib.sha256(manifest.read_bytes()).hexdigest() == hashes.get(manifest.name),
            'SHA mismatch: ' + manifest.name)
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
    verify_modules(manifest, kernel_cfg)


if __name__ == '__main__':
    main()

"""Regression tests for the NX30 ubinize -E 5 layout, with no build dependencies."""
import contextlib
import io
import struct
import unittest
import zlib

from verify_images import PEB, verify_ubi


def with_crc(data):
    return data + struct.pack('>I', zlib.crc32(data) ^ 0xffffffff)


def record(name):
    if not name:
        return with_crc(bytes(168))
    header = struct.pack('>IIIBBH128sB', 1, 1, 0, 1, 0, len(name), name, name == b'rootfs_data')
    return with_crc(header.ljust(168, b'\0'))


def block(vol=None, number=0, data=b''):
    marker = b'EOF' if vol is None else bytes(3)
    ec = struct.pack('>4sB3sQIII', b'UBI#', 1, marker, 0, 2048, 4096, 17)
    buf = with_crc(ec.ljust(60, b'\0'))
    if vol is not None:
        vid = struct.pack('>4sBBBBII', b'UBI!', 1, 1, 0, 5 if vol == 0x7fffefff else 0, vol, number)
        buf = buf.ljust(2048, b'\xff') + with_crc(vid.ljust(60, b'\0'))
        buf = buf.ljust(4096, b'\xff') + data
    return buf.ljust(PEB, b'\xff')


class UbiTest(unittest.TestCase):
    kernel = b'kernel payload'
    root = b'hsqs' + bytes(36) + struct.pack('<Q', 96) + bytes(48)

    def setUp(self):
        table = record(b'kernel') + record(b'rootfs') + record(b'rootfs_data') + record(b'') * 125
        self.image = (block(0x7fffefff, 0, table) + block(0x7fffefff, 1, table) +
                      block(0, 0, self.kernel) + block(1, 0, self.root) + block() * 5)

    def check(self, image):
        # Keep synthetic fixture sizes out of the build log.
        with contextlib.redirect_stdout(io.StringIO()):
            verify_ubi(image, self.kernel, self.root.ljust(1024, b'\0'))

    def test_valid_eof_only_at_tail(self):
        self.check(self.image)
        for image in (self.image[:-PEB], self.image + block(), block() + self.image[PEB:]):
            with self.assertRaisesRegex(SystemExit, 'EOF'):
                self.check(image)

    def test_reject_corruption(self):
        for offset, reason in ((-1, 'EOF'), (-PEB + 60, 'EC'), (2048, 'VID'),
                               (2048 + 60, 'CRC'), (4096, 'tables'),
                               (2 * PEB + 4096, 'disagree'), (3 * PEB + 4096, 'disagree'),
                               (-5 * PEB - 1, 'disagree')):
            with self.subTest(offset=offset):
                damaged = bytearray(self.image)
                damaged[offset] ^= 1
                with self.assertRaisesRegex(SystemExit, reason):
                    self.check(damaged)


if __name__ == '__main__':
    unittest.main()

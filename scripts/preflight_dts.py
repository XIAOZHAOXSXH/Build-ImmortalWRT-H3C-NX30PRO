#!/usr/bin/env python3
"""Compile the flash and boot portions before downloading or building Linux."""
import re
import subprocess
import tempfile
from pathlib import Path

from check import DTS, MTK, require
from verify_images import verify_dtb


def node(source, name):
    """Get a complete node from the board DTS, including all nested volumes."""
    matches = re.findall(r'(?ms)^\t' + re.escape(name) + r' \{.*?^\t\};', source)
    require(len(matches) == 1, 'Expected one node: ' + name)
    return matches[0]


def render():
    base = (MTK / 'dts' / (DTS + '.dts')).read_text()
    override = (MTK / 'dts' / (DTS + '-nmbm.dts')).read_text()
    # No kernel headers are available yet. Isolate the real chosen, flash and
    # pinctrl nodes under a minimal bus. Only a pin-bias macro needs a stand-in.
    body = '/ {\n' + node(base, 'chosen: chosen') + '\n'
    body += node(base, 'spi0_flash_pins: spi0-pins') + '\n'
    body += 'spi { #address-cells = <1>; #size-cells = <0>;\n'
    body += node(base, 'spi_nand: spi_nand@0') + '\n};\n};\n'
    overlay = override.replace(f'#include "{DTS}.dts"', body)
    return overlay.replace('MTK_PUPD_SET_R1R0_11', '3')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        dtb = Path(tmp) / 'flash.dtb'
        subprocess.run(['dtc', '-@', '-I', 'dts', '-O', 'dtb', '-o', dtb, '-'],
                       input=render(), text=True, check=True)
        verify_dtb(dtb, 'Preflight')

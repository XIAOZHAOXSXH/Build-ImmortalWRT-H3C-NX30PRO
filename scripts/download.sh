#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../openwrt"
# The top-level download recipe runs multiple submakes in one shell. Also
# invoke each goal separately so an early failed submake cannot be masked.
make download -j8 || make download -j1 V=s
for stage in tools toolchain package target; do
    make -j8 "$stage/download" || make -j1 V=s "$stage/download"
done
test -n "$(find dl -maxdepth 1 -type f -print -quit)"
if find dl -type f \( -size 0 -o -name '*.dl' -o -name '*.part' -o -name '*.tmp' \) -print | grep .; then
    echo '::error::Incomplete source download' >&2
    exit 1
fi
# Source hashes are checked by the build system. Also test compressed streams,
# including any restored from the runner cache. Small valid files are allowed.
find dl -maxdepth 1 -type f -print0 | xargs -0 -r -n1 -P4 bash -ec '
    case "$1" in
        *.gz|*.tgz) gzip -t -- "$1" ;;
        *.bz2) bzip2 -t -- "$1" ;;
        *.xz) xz -t -- "$1" ;;
        *.zst) zstd -qt -- "$1" ;;
        *.zip) unzip -tq "$1" >/dev/null ;;
    esac
' verify
du -sh dl

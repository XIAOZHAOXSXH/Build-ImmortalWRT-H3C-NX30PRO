#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
top=$PWD
fw=$top/out/firmware
modules=$top/out/modules
mkdir -p "$fw" "$modules"
cd openwrt
target=bin/targets/mediatek/filogic
python3 -u "$top/scripts/verify_images.py" | tee "$fw/verification.txt"
cp .config "$fw/.config"
cp .config "$fw/config.full"
cp "$top/feeds.lock" "$fw/"
printf '%s\n' "${DEFAULT_THEME:-Vantage}" > "$fw/default-theme.txt"
if [[ ${DEFAULT_THEME:-Vantage} == Vantage ]]; then cp "$top/vantage.commit" "$fw/"; fi
cp "$target"/*-h3c_magic-nx30-pro-nmbm-*.bin "$target"/*.manifest "$fw/"
cp "$target/sha256sums" "$fw/sha256sums.upstream"
for f in "$target"/*.buildinfo "$target"/profiles.json; do
    if [[ -f $f ]]; then cp "$f" "$fw/"; fi
done
cp build_dir/target-*/linux-mediatek_filogic/linux-6.6.*/.config "$fw/kernel.config"
cp build_dir/target-*/linux-mediatek_filogic/linux-6.6.*/.vermagic "$fw/kernel.vermagic"
git -C "$top" rev-parse HEAD > "$fw/builder.commit"
tar --sort=name --mtime="@$(git show -s --format=%ct)" --owner=0 --group=0 --numeric-owner \
    -czf "$modules/kmods.tar.gz" -C "$target" packages
tar -tzf "$modules/kmods.tar.gz" > "$fw/kmods.list"
(
    cd "$modules"
    sha256sum kmods.tar.gz > kmods.sha256
    sha256sum -c kmods.sha256
)
(
    cd "$fw"
    # GitHub normalizes leading dots on release assets. config.full is byte-for-byte .config.
    sha256sum -- * > sha256sums
    sha256sum -c sha256sums
    cmp .config config.full
    ls -lhA
)

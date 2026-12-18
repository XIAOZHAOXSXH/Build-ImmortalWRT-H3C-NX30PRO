#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
top=$PWD
ref=${1:-openwrt-24.10}
export DEFAULT_THEME=${DEFAULT_THEME:-Vantage}
case "$DEFAULT_THEME" in
    Vantage|Argon|Bootstrap) ;;
    *) echo '::error::Unknown default theme' >&2; exit 1 ;;
esac
if ! [[ "$ref" =~ ^(openwrt-24\.10|v24\.10\.[0-9]+|[0-9a-f]{40})$ ]]; then
    echo '::error::Expected openwrt-24.10, v24.10.x or a full 24.10 commit SHA' >&2
    exit 1
fi
git clone --no-tags --filter=blob:none --no-checkout --single-branch -b openwrt-24.10 \
    https://github.com/immortalwrt/immortalwrt.git openwrt
cd openwrt
if [[ $ref == v* ]]; then
    git fetch --no-tags origin "refs/tags/$ref:refs/tags/$ref"
    git checkout --detach "refs/tags/$ref"
else
    git merge-base --is-ancestor "$ref" origin/openwrt-24.10
    git checkout --detach "$ref"
fi
grep -Eq '^VERSION_NUMBER:=.*,[[:space:]]*24\.10([.-]|\))' include/version.mk
grep -qx 'KERNEL_PATCHVER:=6.6' target/linux/mediatek/Makefile
git log -1 --format='ImmortalWrt %H %cs %s'
mkdir -p "$top/out/firmware"
git rev-parse HEAD > "$top/out/firmware/immortalwrt.commit"
cp "$top/feeds.lock" feeds.conf
./scripts/feeds update -a
while read -r type feed source; do
    sha=$(git -C "feeds/$feed" rev-parse HEAD)
    echo "feed $feed: $sha"
    [[ $type == src-git && $sha == "${source##*^}" ]]
done < feeds.conf
./scripts/feeds install -a
# Unlink only unused feed entries in this build tree. PassWall exposes default-y
# suboptions even when disabled. Four unrelated recipes here cause Kconfig cycles.
for link in package/feeds/luci/luci-app-passwall package/feeds/packages/{dnsdist,knot-resolver,openappid,snort3}; do
    if [[ -L "$link" ]]; then unlink "$link"; fi
done

if [[ "$DEFAULT_THEME" == Vantage ]]; then
    # Import just the pinned theme. No dashboard, telemetry add-ons or extra opkg feed.
    vantage=$(cat "$top/vantage.commit")
    [[ $vantage =~ ^[0-9a-f]{40}$ ]]
    tmp=$(mktemp -d)
    trap 'rm -rf -- "$tmp"' EXIT
    git -C "$tmp" init -q
    git -C "$tmp" fetch --depth=1 --no-tags https://github.com/anothaDev/luci-theme-vantage.git "$vantage"
    [[ $(git -C "$tmp" rev-parse FETCH_HEAD) == "$vantage" ]]
    test ! -e package/luci-theme-vantage
    git -C "$tmp" archive "$vantage" luci-theme-vantage | tar -xf - -C package
    test -s package/luci-theme-vantage/htdocs/luci-static/vantage/vantage.css
    grep -Fx 'LUCI_DEPENDS:=+luci-base' package/luci-theme-vantage/Makefile
    echo "Vantage theme: $vantage"
fi

git apply --check "$top/patches/nx30-pro.patch"
git apply "$top/patches/nx30-pro.patch"
git --no-pager diff --no-color | tee "$top/out/firmware/changes.diff"
git diff --check
python3 "$top/scripts/check.py" layout
python3 "$top/scripts/preflight_dts.py"
sh -n package/base-files/files/bin/config_generate
sh -n target/linux/mediatek/filogic/base-files/etc/board.d/02_network
cp -a "$top/files/." files/
chmod 755 files/etc/uci-defaults/99-zz-nx30-*
python3 "$top/scripts/check.py" seed
make defconfig
python3 "$top/scripts/check.py" config
# nft-core defaults NFT_QUEUE to n. Confirm the selected queue packages override it.
./scripts/package-metadata.pl kconfig tmp/.packageinfo .config 6.6 > "$top/out/firmware/kernel-overrides.txt"
for key in NETFILTER_NETLINK_QUEUE NFT_QUEUE ZRAM; do
    grep -Ex "CONFIG_${key}=[my]" "$top/out/firmware/kernel-overrides.txt" || {
        echo "::error::Kernel override for $key missing" >&2
        exit 1
    }
done

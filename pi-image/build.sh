#!/usr/bin/env bash
# Build from a verified OS Lite image. Only regular files are accepted.
set -euo pipefail
base=${1:?Supply the decompressed Pi OS image}
output=${2:?Supply a new output file}
[[ -f $base && ! -e $output && ! -L $output ]]
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
offset=$(python3 - "$base" <<'PY'
import struct, sys
with open(sys.argv[1], 'rb') as image:
    mbr = image.read(512)
    if mbr[510:] != b'\x55\xaa' or mbr[466] != 0x83:
        raise SystemExit('Expected Linux root partition 2')
    print(struct.unpack_from('<I', mbr, 470)[0]*512)
PY
)
git clone -q --depth=1 --no-local --branch development . "$stage/source"
git -C "$stage/source" remote set-url origin https://github.com/brorgustav/bgw-sampi.git
rm -rf "$stage/source/.git/logs" "$stage/source/.git/hooks"
git -C "$stage/source" config core.ignorecase false
git -C "$stage/source" config --unset-all core.precomposeunicode || true
git -C "$stage/source" fsck --full
COPYFILE_DISABLE=1 tar -czf "$stage/source.tar.gz" -C "$stage/source" .
cp "$base" "$output"
root="$output?offset=$offset"
for name in /opt/sampi-source.tar.gz /etc/profile.d/sampi.sh; do
    if debugfs -R "stat $name" "$root" 2>/dev/null | grep -q Inode; then
        echo "Existing $name in base image" >&2
        exit 1
    fi
done
debugfs -w -R "write $stage/source.tar.gz /opt/sampi-source.tar.gz" "$root"
debugfs -w -R "write pi-image/first-login.sh /etc/profile.d/sampi.sh" "$root"
debugfs -R "dump /opt/sampi-source.tar.gz $stage/check.tar.gz" "$root"
debugfs -R "dump /etc/profile.d/sampi.sh $stage/check.sh" "$root"
cmp "$stage/source.tar.gz" "$stage/check.tar.gz"
cmp pi-image/first-login.sh "$stage/check.sh"

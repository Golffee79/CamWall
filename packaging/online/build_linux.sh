#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
root=$(pwd)
out=$(realpath -m "$1")
mkdir -p "$out"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/app"
cp -r camwall "$tmp/app/"
find "$tmp/app" -type d -name __pycache__ -prune -exec rm -rf {} +
mkdir -p "$tmp/app/packaging/online"
cp packaging/online/bootstrap.py packaging/online/requirements.txt packaging/online/README.md packaging/online/runtime.c packaging/online/NSIS-NOTICES.txt "$tmp/app/packaging/online/"
cp LICENSE THIRD_PARTY_NOTICES.md "$tmp/app/"
cp packaging/online/AppRun "$tmp/app/AppRun"
chmod +x "$tmp/app/AppRun"
printf '[Desktop Entry]\nType=Application\nName=CamWall\nExec=AppRun\nIcon=camwall\nCategories=Utility;\n' > "$tmp/app/camwall.desktop"
printf '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="12" fill="#172b45"/><rect x="10" y="14" width="44" height="36" rx="4" fill="#60a5fa"/><path d="M32 14V50M10 32H54" stroke="#172b45" stroke-width="4"/></svg>' > "$tmp/app/camwall.svg"
gcc -O2 -Wall -Wextra -Werror packaging/online/runtime.c -o "$tmp/runtime"
offset=$("$tmp/runtime" --appimage-offset)
test "$offset" = "$(stat -c %s "$tmp/runtime")"
printf '\101\111\002' | dd of="$tmp/runtime" bs=1 seek=8 conv=notrunc status=none
mksquashfs "$tmp/app" "$tmp/payload" -noappend -all-root -comp gzip -processors 2 -quiet
cat "$tmp/runtime" "$tmp/payload" > "$out/CamWall-Online-x86_64.AppImage"
chmod +x "$out/CamWall-Online-x86_64.AppImage"
"$out/CamWall-Online-x86_64.AppImage" --appimage-version

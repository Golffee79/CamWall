#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
out=$(realpath -m "$1")
mkdir -p "$out"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
pkg="$tmp/pkg"
app="$pkg/usr/share/camwall"
mkdir -p "$pkg/DEBIAN" "$pkg/usr/bin" "$app/packaging/online" "$app/packaging/debian" "$pkg/usr/share/applications" "$pkg/usr/share/icons/hicolor/scalable/apps" "$pkg/usr/share/doc/camwall"
cp -r camwall "$app/"
find "$app" -type d -name __pycache__ -prune -exec rm -rf {} +
cp packaging/online/bootstrap.py packaging/online/requirements.txt "$app/packaging/online/"
cp packaging/debian/launcher.py "$app/packaging/debian/"
cp LICENSE THIRD_PARTY_NOTICES.md "$app/"
cp LICENSE "$pkg/usr/share/doc/camwall/copyright"
cp packaging/online/camwall.svg "$pkg/usr/share/icons/hicolor/scalable/apps/camwall.svg"
cp packaging/debian/camwall.desktop "$pkg/usr/share/applications/"
printf '#!/bin/sh\nexec /usr/bin/python3 /usr/share/camwall/packaging/debian/launcher.py "$@"\n' > "$pkg/usr/bin/camwall"
chmod 755 "$pkg/usr/bin/camwall"
cat > "$pkg/DEBIAN/control" <<'EOF'
Package: camwall
Version: 0.1.0~rc3
Section: video
Priority: optional
Architecture: all
Maintainer: CamWall contributors <126460491+Golffee79@users.noreply.github.com>
Depends: python3 (>= 3.12), python3 (<< 3.14), python3-venv, python3-tk, libegl1, libopengl0, libxkbcommon-x11-0, libxcb-cursor0
Homepage: https://github.com/Golffee79/CamWall
Description: Local CCTV wall viewer (online desktop edition)
 CamWall source-based desktop package. First launch downloads Python
 dependencies into the user's local virtual environment.
EOF
dpkg-deb --root-owner-group --build "$pkg" "$out/CamWall-Online-Desktop.deb"

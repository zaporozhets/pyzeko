#!/usr/bin/env bash
# Build pyzeko-<version>-<arch>.AppImage in the project root.
# Needs: python with PyQt6 + pyinstaller on PATH (or $PYTHON), curl, and the Data/ tables.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PYTHON="${PYTHON:-python3}"
ARCH="${ARCH:-$(uname -m)}"
VERSION="$("$PYTHON" -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')"
OUT="pyzeko-${VERSION}-${ARCH}.AppImage"
TOOL=".tools/appimagetool-${ARCH}.AppImage"

ls Data/*ZST.000 >/dev/null  # fail early without tables

echo "== PyInstaller"
rm -rf build dist AppDir "$OUT"
"$PYTHON" -m PyInstaller --noconfirm --clean --onedir --windowed --name pyzeko \
    --distpath dist --workpath build/pyinstaller --specpath build \
    --add-data "$ROOT/Data:Data" \
    --add-data "$ROOT/pyzeko/i18n/*.json:pyzeko/i18n" \
    packaging/entry.py

echo "== AppDir"
mkdir -p AppDir/usr/bin AppDir/usr/share/applications AppDir/usr/share/icons/hicolor/256x256/apps
cp -a dist/pyzeko/. AppDir/usr/bin/
cp packaging/pyzeko.desktop AppDir/pyzeko.desktop
cp packaging/pyzeko.desktop AppDir/usr/share/applications/
cp packaging/pyzeko.png AppDir/pyzeko.png  # rendered from pyzeko.svg; .DirIcon must be PNG
cp packaging/pyzeko.png AppDir/usr/share/icons/hicolor/256x256/apps/
ln -sf pyzeko.png AppDir/.DirIcon
cat > AppDir/AppRun <<'RUN'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/pyzeko" "$@"
RUN
chmod +x AppDir/AppRun

echo "== appimagetool"
if [ ! -x "$TOOL" ]; then
    mkdir -p .tools
    curl -fsSL -o "$TOOL" \
        "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-${ARCH}.AppImage"
    chmod +x "$TOOL"
fi
ARCH="$ARCH" "$TOOL" --appimage-extract-and-run --no-appstream AppDir "$OUT"

echo "== smoke test"
./"$OUT" --appimage-extract-and-run decode 53410000-W 00000A000C00C4C0-S 0000002445-U | tee build/smoke.txt
grep -q "DD41" build/smoke.txt
grep -q "Automatic air conditioning" build/smoke.txt
echo "built $OUT"

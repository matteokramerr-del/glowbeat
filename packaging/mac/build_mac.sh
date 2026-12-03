#!/bin/bash
# Builds Glowbeat-<version>-mac-<arch>.dmg in packaging/mac/dist. Run on a Mac with Python 3.12:
#   pip install -r requirements-mac.txt pyinstaller pillow && bash packaging/mac/build_mac.sh
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
VERSION=$(python3 -c "import re;print(re.search(r'APP_VERSION = \"([^\"]+)\"',open('$ROOT/glowbeat/__init__.py').read()).group(1))")
ARCH=$(uname -m)
[ "$ARCH" = "arm64" ] && ARCH=apple-silicon || ARCH=intel

python3 -c "from PIL import Image; Image.open('$ROOT/glowbeat.ico').save('glowbeat.icns', sizes=[(16,16),(32,32),(64,64),(128,128),(256,256)])"
rm -rf build dist dmg
python3 -m PyInstaller --noconfirm --clean glowbeat.spec
APP="dist/Glowbeat.app"

# PyObjC's CoreMedia looks for Apple's Swift libraries through @rpath. Inside the app that search
# path can miss /usr/lib/swift (it did on Intel Macs), so add it wherever a library needs it.
while IFS= read -r -d '' lib; do
  if otool -L "$lib" | grep -q "@rpath/libswift"; then
    if ! otool -l "$lib" | grep -q "path /usr/lib/swift "; then
      install_name_tool -add_rpath /usr/lib/swift "$lib"
      echo "added /usr/lib/swift to the search path of ${lib#$APP/}"
    fi
  fi
done < <(find "$APP" \( -name "*.so" -o -name "*.dylib" \) -print0)

# no Apple Developer ID here: an ad hoc signature, which Apple Silicon needs to run the app at all
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"

# the built app must start: every library loads and both views draw
"$APP/Contents/MacOS/Glowbeat" --selftest "$PWD/selftest.txt" || { cat selftest.txt; exit 1; }
cat selftest.txt

mkdir dmg
cp -R "$APP" dmg/
ln -s /Applications dmg/Applications
cp "How to open Glowbeat.txt" dmg/
DMG="dist/Glowbeat-$VERSION-mac-$ARCH.dmg"
hdiutil create -volname "Glowbeat $VERSION" -srcfolder dmg -ov -format UDZO "$DMG"
echo "built $DMG ($(du -h "$DMG" | cut -f1))"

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
# path can miss /usr/lib/swift (it did on Intel Macs). Add it where there's room in the library;
# where there isn't, put a small stand in for each Swift library in Contents/Frameworks (which the
# app's own search path covers) that hands everything on to macOS's copy.
SDK="$(xcrun --show-sdk-path)"
SWIFT_LIBS=""
while IFS= read -r -d '' lib; do
  needs=$(otool -L "$lib" | awk '/@rpath\/libswift/ {print $1}' | sed 's#@rpath/##')
  [ -z "$needs" ] && continue
  otool -l "$lib" | grep -q "path /usr/lib/swift " && continue
  if install_name_tool -add_rpath /usr/lib/swift "$lib" 2>/dev/null; then
    echo "added /usr/lib/swift to the search path of ${lib#$APP/}"
  else
    echo "no room for a search path in ${lib#$APP/}, its search paths are:"
    otool -l "$lib" | awk '/LC_RPATH/ {getline; getline; print "   " $2}'
    SWIFT_LIBS="$SWIFT_LIBS $needs"
  fi
done < <(find "$APP" \( -name "*.so" -o -name "*.dylib" \) -print0)
for name in $(echo $SWIFT_LIBS | tr ' ' '\n' | sort -u); do
  stem="${name#lib}"; stem="${stem%.dylib}"
  # Intel's PyObjC also expects the framework's plain C functions (CoreMedia's) to come through here
  fw="${stem#swift}"; extra=""
  [ -d "$SDK/System/Library/Frameworks/$fw.framework" ] && extra="-Wl,-reexport_framework,$fw"
  echo "" | clang -x c - -dynamiclib -arch "$(uname -m)" -mmacosx-version-min=13.0 -isysroot "$SDK" \
    -o "$APP/Contents/Frameworks/$name" -install_name "@rpath/$name" \
    -L"$SDK/usr/lib/swift" -Wl,-reexport-l"$stem" $extra
  echo "made a stand in for $name in Contents/Frameworks (passing on $stem ${extra:+and $fw.framework})"
done
echo "the app's own search paths:"
otool -l "$APP/Contents/MacOS/Glowbeat" | awk '/LC_RPATH/ {getline; getline; print "   " $2}'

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

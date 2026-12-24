#!/bin/bash
# TestEngine.xcframework (iPhone + simulator), already prepared for hooks by tools/instrument.py. Only on macOS with Xcode.
set -euo pipefail
cd "$(dirname "$0")"; root="$PWD/../../.."; out="$root/out/engine-ios"; rm -rf "$out"; mkdir -p "$out"; min=16.0; parts=()
for target in "iphoneos arm64-apple-ios$min iPhoneOS" "iphonesimulator arm64-apple-ios$min-simulator iPhoneSimulator"; do
  set -- $target; dir="$out/$1/TestEngine.framework"; mkdir -p "$dir"
  xcrun -sdk "$1" clang -target "$2" -dynamiclib -O2 -Wall -Wextra -Werror -fobjc-arc -fvisibility=hidden -Wl,-headerpad,0x1000 \
    -install_name @rpath/TestEngine.framework/TestEngine -framework Foundation engine.c engine_ios.m -o "$out/$1/raw"
  python3 "$root/tools/instrument.py" "$out/$1/raw" "$dir/TestEngine" --game; rm "$out/$1/raw"
  sed "s/PLATFORM/$3/; s/MINIMUM/$min/" Info.plist > "$dir/Info.plist"; codesign -s - -f "$dir"; parts+=(-framework "$dir")
done
xcodebuild -create-xcframework "${parts[@]}" -output "$out/TestEngine.xcframework"

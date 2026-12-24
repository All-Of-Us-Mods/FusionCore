#!/bin/bash
# Builds fusion.xcframework (iPhone + simulator). Only runs on macOS with Xcode.
set -euo pipefail
cd "$(dirname "$0")"; out="${1:-../../out/fusion}"; rm -rf "$out"; mkdir -p "$out"; min=16.0
frameworks=()
for target in "iphoneos arm64-apple-ios$min" "iphonesimulator arm64-apple-ios$min-simulator"; do
  set -- $target; dir="$out/$1/fusion.framework"; mkdir -p "$dir"
  xcrun -sdk "$1" clang -target "$2" -dynamiclib -O2 -Wall -Wextra -Werror -fobjc-arc -fvisibility=hidden \
    -install_name @rpath/fusion.framework/fusion -framework Foundation -framework UIKit fusion.c bridge.S unity_host.m -o "$dir/fusion"
  platform=$([ "$1" = iphoneos ] && echo iPhoneOS || echo iPhoneSimulator)
  cat > "$dir/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>fusion</string><key>CFBundleIdentifier</key><string>com.unityrecomp.fusion</string>
<key>CFBundleName</key><string>fusion</string><key>CFBundlePackageType</key><string>FMWK</string>
<key>CFBundleShortVersionString</key><string>1.0.0</string><key>CFBundleVersion</key><string>1</string>
<key>MinimumOSVersion</key><string>$min</string><key>CFBundleSupportedPlatforms</key><array><string>$platform</string></array>
</dict></plist>
P
  frameworks+=(-framework "$dir")
done
xcodebuild -create-xcframework "${frameworks[@]}" -output "$out/fusion.xcframework"

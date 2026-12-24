#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
test -d out/fusion/fusion.xcframework
test -d out/engine-ios/TestEngine.xcframework
dotnet workload install ios --skip-manifest-update
dotnet build src/App -c Release -r ios-arm64 -p:EnableCodeSigning=false
temp=$(mktemp -d "$PWD/out/staging.XXXXXX")
trap 'rm -rf "$temp"' EXIT
mkdir "$temp/Payload"
app="$temp/Payload/FusionCoreIOS.app"
cp -R src/App/bin/Release/net11.0-ios/ios-arm64/FusionCoreIOS.app "$app"
rm -rf "$app/_CodeSignature"
if [[ "${IDROID:-false}" == true ]]; then python3 tools/patch_cpu.py "$app"; fi
for f in FusionCoreIOS Info.plist Assets.car engine/BepInEx-ios.zip engine/selftest/plugins/TestMod.dll engine/selftest/interop/TestGame.dll Frameworks/fusion.framework/fusion Frameworks/TestEngine.framework/TestEngine; do
  test -s "$app/$f" || { echo "Missing: $f"; exit 1; }
done
test "$(plutil -extract CFBundleIdentifier raw "$app/Info.plist")" = com.unityrecomp.fusioncore.ios
for b in FusionCoreIOS Frameworks/fusion.framework/fusion Frameworks/TestEngine.framework/TestEngine; do test "$(lipo -archs "$app/$b")" = arm64; done
nm -gU "$app/Frameworks/fusion.framework/fusion" > "$temp/fusion.txt"
for s in hook fusioncore_unity_run fusion_check_runtime fusion_last_failure fusion_hook_stats; do grep -q " _$s\$" "$temp/fusion.txt" || { echo "fusion does not export $s"; exit 1; }; done
# Signs a copy, only to check that the app can be signed. The .ipa itself stays unsigned.
cp -R "$app" "$temp/signed.app"
for x in "$temp/signed.app/Frameworks/"*; do codesign -s - -f "$x"; done
codesign -s - -f "$temp/signed.app"
codesign --verify --strict --deep "$temp/signed.app"
for f in fusioncore-game.json engine/loader engine/mods Frameworks/UnityFramework.framework; do test ! -e "$app/$f"; done
(cd "$temp" && zip -qry FusionCore-iOS.ipa Payload)
mv "$temp/FusionCore-iOS.ipa" out/
shasum -a 256 out/FusionCore-iOS.ipa

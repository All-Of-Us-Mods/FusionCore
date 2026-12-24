#!/bin/bash
# Builds the test mod and the DLLs that imitate the interop into out/selftest. Uses the Android BepInEx in out/bepinex-android.
set -euo pipefail
cd "$(dirname "$0")"; root="$PWD/../.."; dotnet="${FUSIONCORE_DOTNET:-dotnet}"; rm -rf "$root/out/selftest"
for p in TestMscorlib TestUnity TestGame; do $dotnet build $p -c Release -v q -nologo -o ../../out/selftest/interop; done
$dotnet build TestMod -c Release -v q -nologo -o ../../out/selftest/plugins
find "$root/out/selftest" -type f ! -name '*.dll' -delete; find "$root/out/selftest/plugins" -type f ! -name 'TestMod.dll' -delete; ls "$root/out/selftest"/*

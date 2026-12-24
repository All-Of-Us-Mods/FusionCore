#!/bin/bash
# Test engine for Windows (tests/test_engine.py). Needs the NDK clang: FUSIONCORE_CLANG=.../clang.exe
set -euo pipefail
mkdir -p "$1"; out="$(cd "$1" && pwd -W)"; cd "$(dirname "$0")"; bin="$(dirname "$FUSIONCORE_CLANG")"
for f in engine fusion_windows; do "$FUSIONCORE_CLANG" -target x86_64-pc-windows-msvc -ffreestanding -fno-stack-protector -mno-stack-arg-probe -O2 -falign-functions=16 -Wall -Wextra -Werror -c $f.c -o "$out/$f.obj"; done
cp "$bin/ld.lld.exe" "$out/lld-link.exe"; cp "$bin"/libxml2*.dll "$out/" # the same program: its name selects the format
"$out/lld-link.exe" -nologo -dll -noentry -nodefaultlib -machine:x64 "-out:$out/engine.dll" "$out/engine.obj" "$out/fusion_windows.obj"

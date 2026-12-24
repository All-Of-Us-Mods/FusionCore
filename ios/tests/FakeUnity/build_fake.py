"""Builds fake_unity.c into an iOS arm64 dylib, without a Mac: the NDK's lld also links Mach-O when it is named ld64.lld."""
import shutil, subprocess
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / 'fake_unity.c'


def ld64(clang, folder):
    bin_, suffix = Path(clang).parent, Path(clang).suffix; ld = Path(folder) / ('ld64.lld' + suffix)
    if not ld.exists():
        shutil.copy2(bin_ / ('ld.lld' + suffix), ld)
        for dll in bin_.glob('libxml2*.dll'): shutil.copy2(dll, folder)
    return ld


def build(clang, folder, *defines, source=SOURCE):
    folder = Path(folder); o, output = folder / 'u.o', folder / 'FakeUnity.dylib'
    subprocess.run([clang, '--target=arm64-apple-ios16.0', '-O2', '-Wall', '-Wextra', '-Werror', '-ffreestanding', '-fno-inline', *defines, '-c', source, '-o', o], check=True)
    subprocess.run([ld64(clang, folder), '-dylib', '-arch', 'arm64', '-platform_version', 'ios', '16.0', '16.0', '-install_name', '@rpath/FakeUnity', '-headerpad', '0x1000', '-o', output, o], check=True)
    return output.read_bytes()

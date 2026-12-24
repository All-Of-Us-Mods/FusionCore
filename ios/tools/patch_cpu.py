"""Two CoreCLR adjustments that let it also run on iDroid. On an iPhone, neither changes what the app does.

1. NEON. At startup, CoreCLR asks for hw.optional.AdvSIMD and, if there is no answer, for hw.optional.arm.AdvSIMD. Without either one it
closes the app ("The current CPU is missing ... AdvSimd"). iDroid 0.11.0 only knows hw.optional.neon, which is the same feature. Here the second
query uses that name instead; the first one, which iPhones answer, stays the same.

2. x18. Apple reserves this register, but RtlRestoreContext (the end of a handled exception) writes the saved context value into it. iDroid
keeps the address of the thread data there, and libobjc crashed right after (signal 11 in objc_autoreleaseReturnValue). Now only x19 is restored.

Only that string, that instruction and the hashes of their pages in the signature change.

usage: patch_cpu.py input.ipa output.ipa   |   patch_cpu.py path/FusionCoreIOS.app   (before signing)"""
import hashlib, os, struct, sys, zipfile
from pathlib import Path

BEFORE, AFTER = b"hw.optional.arm.AdvSIMD\0", b"hw.optional.neon\0"
RESTORE, WITHOUT_X18 = struct.pack("<I", 0xA949CE12), struct.pack("<I", 0xF9405213)  # ldp x18,x19,[x16,#0x98]  ->  ldr x19,[x16,#0xa0]
TARGET = "Frameworks/libcoreclr.framework/libcoreclr"


def patch(b: bytes) -> bytes:
    if struct.unpack("<I", b[:4])[0] != 0xFEEDFACF:
        raise ValueError("expected a 64-bit Mach-O with a single architecture")
    if b.count(b"hw.optional.AdvSIMD\0") != 1:
        raise ValueError("the first CoreCLR query changed: check minipal_getcpufeatures before using this")
    if b.count(BEFORE) != 1:
        raise ValueError("hw.optional.arm.AdvSIMD not found (already patched, or another .NET version)")
    x = [i for i in range(0, len(b) - 3, 4) if b[i:i + 4] == RESTORE] if b.count(RESTORE) else []
    if len(x) != 1:
        raise ValueError("RtlRestoreContext changed: check what writes to x18 before using this")
    r = bytearray(b)
    for o, new in ((b.index(BEFORE), AFTER.ljust(len(BEFORE), b"\0")), (x[0], WITHOUT_X18)):
        r[o:o + len(new)] = new; rebuild_hash(r, o, o + len(new))
    return bytes(r)


def rebuild_hash(r: bytearray, start: int, end: int) -> int:
    """Updates the hashes of the changed pages in each CodeDirectory. A CMS signature stops being valid: the app is signed again later."""
    n = struct.unpack_from("<I", r, 16)[0]; p = 32; sig = None; done = 0
    for _ in range(n):
        c, s = struct.unpack_from("<II", r, p)
        if c == 0x1D: sig = struct.unpack_from("<I", r, p + 8)[0]
        p += s
    if sig is None: return 0
    for k in range(struct.unpack_from(">I", r, sig + 8)[0]):
        cd = sig + struct.unpack_from(">I", r, sig + 16 + 8 * k)[0]
        if struct.unpack_from(">I", r, cd)[0] != 0xFADE0C02: continue
        h0, _, _, nc, lim = struct.unpack_from(">5I", r, cd + 16); size, kind, _, log2 = struct.unpack_from("4B", r, cd + 36); pg = 1 << log2; f = {1: hashlib.sha1, 2: hashlib.sha256}[kind]
        for i in range(start // pg, (end - 1) // pg + 1):
            if i < nc: r[cd + h0 + i * size:cd + h0 + (i + 1) * size] = f(r[i * pg:min((i + 1) * pg, lim)]).digest()[:size]; done += 1
    return done


def main() -> int:
    e = Path(sys.argv[1])
    if e.is_dir(): a = e / TARGET; a.write_bytes(patch(a.read_bytes())); print("patched:", a); return 0
    s = Path(sys.argv[2]); t = s.with_suffix(".tmp"); n = 0
    with zipfile.ZipFile(e) as z, zipfile.ZipFile(t, "w", zipfile.ZIP_DEFLATED) as o:
        for i in z.infolist():
            b = z.read(i)
            if i.filename.endswith(".app/" + TARGET): b = patch(b); n += 1
            o.writestr(i, b, compress_type=i.compress_type)
    if n != 1: t.unlink(); raise SystemExit(TARGET + " not found in the .ipa")
    os.replace(t, s); print("patched:", s); return 0


if __name__ == "__main__": raise SystemExit(main())

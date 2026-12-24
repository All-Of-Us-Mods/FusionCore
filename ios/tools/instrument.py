"""Prepares an arm64 Mach-O (UnityFramework) to take hooks on iOS WITHOUT writing code at runtime.

On Android, Dobby rewrites the start of the function in memory. iOS forbids that (code pages are signed). Here the
detour goes in BEFORE signing: the 1st instruction of each function becomes `b trampoline`, and the trampoline reads a table in
data memory. Empty table = original function; setting a hook = writing a pointer (src/Fusion/fusion.c).

    adrp x16, slot            ; x16/x17 may be used at the entry of any function (AAPCS64)
    ldr  x16, [x16, #slot]
    cbz  x16, original
    br   x16
  original:
    <1st instruction, rebuilt if it depended on its address>
    b    function + 4

The file gets two new segments before __LINKEDIT:
  __FCORETX (r-x): header, sorted function table (u32, offset from the base), the original 1st instruction of each one
                   (u32, so anything reading code from memory sees what the game had) and a 32-byte trampoline per function
  __FCOREDT (rw-): one 8-byte slot per function; it starts zeroed and takes no space in the file

Usage: python instrument.py INPUT OUTPUT [--sections __text,il2cpp]   only these sections (otherwise, all the code)
       python instrument.py INPUT OUTPUT --game                       what the app uses: il2cpp section + BepInEx targets (hook_targets.py)
The old signature stops being valid: sign the result (codesign, zsign, Sideloadly, AltStore...)."""
import argparse, struct, sys
from bisect import bisect_right
from pathlib import Path
from macho import *

MAGIC = b'FCOREHK2'
HEADER, STRIDE = 64, 32
TEXT_NAME, DATA_NAME = '__FCORETX', '__FCOREDT'
B_RANGE = 1 << 27
NOP = 0xD503201F


def sext(v, bits): return v - (1 << bits) if v >> (bits - 1) & 1 else v


def b(src, dst, link=False):
    d = dst - src
    if d & 3 or not -B_RANGE <= d < B_RANGE: raise OverflowError
    return (0x94000000 if link else 0x14000000) | (d >> 2 & 0x3FFFFFF)


def adrp(rd, src, dst):
    d = (dst >> 12) - (src >> 12)
    if not -(1 << 20) <= d < 1 << 20: raise OverflowError
    return 0x90000000 | (d & 3) << 29 | (d >> 2 & 0x7FFFF) << 5 | rd


def relocate(ins, src, at):
    """Instructions equivalent to `ins` (which was at src) that run at `at`; execution continues at src+4."""
    back = lambda i: b(at + 4 * i, src + 4)
    if ins & 0x7C000000 == 0x14000000:  # b / bl
        dst = src + sext(ins & 0x3FFFFFF, 26) * 4
        return [b(at, dst, True), back(1)] if ins >> 31 else [b(at, dst)]
    cond = ins & 0xFF000000 == 0x54000000
    if cond or ins & 0x7E000000 == 0x34000000:  # b.cond, bc.cond, cbz, cbnz
        dst = src + sext(ins >> 5 & 0x7FFFF, 19) * 4
        return [ins & ~(0x7FFFF << 5) | 2 << 5, back(1), b(at + 8, dst)]
    if ins & 0x7E000000 == 0x36000000:  # tbz, tbnz
        dst = src + sext(ins >> 5 & 0x3FFF, 14) * 4
        return [ins & ~(0x3FFF << 5) | 2 << 5, back(1), b(at + 8, dst)]
    if ins & 0x1F000000 == 0x10000000:  # adr / adrp
        rd, imm = ins & 31, sext((ins >> 5 & 0x7FFFF) << 2 | ins >> 29 & 3, 21)
        if ins >> 31: return [adrp(rd, at, (src & ~0xFFF) + (imm << 12)), back(1)]
        dst = src + imm
        return [adrp(rd, at, dst), 0x91000000 | (dst & 0xFFF) << 10 | rd << 5 | rd, back(2)]
    if ins & 0x3B000000 == 0x18000000:  # ldr literal
        opc, simd, rt, dst = ins >> 30, ins >> 26 & 1, ins & 31, src + sext(ins >> 5 & 0x7FFFF, 19) * 4
        if simd: base, scale = {0: (0xBD400000, 2), 1: (0xFD400000, 3), 2: (0x3DC00000, 4)}[opc]
        else: base, scale = {0: (0xB9400000, 2), 1: (0xF9400000, 3), 2: (0xB9800000, 2), 3: (0xF9800000, 3)}[opc]
        if dst & ((1 << scale) - 1): raise OverflowError
        return [adrp(17, at, dst), base | ((dst & 0xFFF) >> scale) << 10 | 17 << 5 | rt, back(2)]
    return [ins, back(1)]


def read_as_data(m, code):
    """Addresses (in steps of 4) that some literal `ldr` reads from inside the code: changing the instruction there would change data."""
    out = set()
    for s in code:
        o = m.offset(s.addr); words = memoryview(bytes(m.data[o:o + s.size // 4 * 4])).cast('I')
        for k, w in enumerate(words):
            if w & 0x3B000000 == 0x18000000:
                d = s.addr + 4 * k + sext(w >> 5 & 0x7FFFF, 19) * 4
                out.update(range(d, d + (16 if w >> 26 & 1 else 8), 4))
    return out


def shifted_fixups(blob):
    """Fixup table with room for the two new segments (dyld checks the count)."""
    blob = bytearray(blob)
    starts = struct.unpack_from('<I', blob, 4)[0]
    count = struct.unpack_from('<I', blob, starts)[0]
    offs = list(struct.unpack_from(f'<{count}I', blob, starts + 4))
    if offs[-1]: raise MachOError('unexpected fixups in __LINKEDIT')
    grow = 8
    new = struct.pack(f'<{count + 3}I', count + 2, *[o + grow if o else 0 for o in offs[:-1]], 0, 0, 0)
    end = starts + 4 + 4 * count
    out = blob[:starts] + new + blob[end:]
    for field in (8, 12):  # imports_offset, symbols_offset
        value = struct.unpack_from('<I', out, field)[0]
        if value >= end: struct.pack_into('<I', out, field, value + grow)
    return bytes(out)


def instrument(data, sections=None, extras=()):
    """`sections`: only prepare these sections. `extras`: function starts in other sections that also get a hook point."""
    m = MachO(data)
    if m.encrypted: raise MachOError('this file still has App Store protection (FairPlay) and cannot be used')
    if m.segment(TEXT_NAME): raise MachOError('this file was already prepared')
    link = m.segment('__LINKEDIT')
    if link is not m.segments[-1]: raise MachOError('__LINKEDIT is not the last segment')
    code = [s for g in m.segments for s in g.sections if s.executable and s.name not in ('__stubs', '__stub_helper', '__auth_stubs')
            and not s.name.startswith('__objc_stubs')]
    if sections: chosen = {s.name for s in code} & set(sections)
    else: chosen = {s.name for s in code}
    if not chosen: raise MachOError('no code section: ' + ', '.join(s.name for g in m.segments for s in g.sections))
    code.sort(key=lambda s: s.addr); begins = [s.addr for s in code]

    def section_of(a):
        i = bisect_right(begins, a) - 1
        return code[i] if i >= 0 and a < code[i].addr + code[i].size else None
    extras = set(extras); listed = m.function_starts(); lost = extras - {a for a in listed if section_of(a)}
    if lost: raise MachOError('not the start of a function: ' + ', '.join(f'{a:#x}' for a in sorted(lost)))
    starts = sorted({a for a in listed if (s := section_of(a)) and (s.name in chosen or a in extras)})
    if not starts: raise MachOError('the file has no function list (LC_FUNCTION_STARTS)')

    # Remove the old signature: it sits at the end of __LINKEDIT and its load command is the last one.
    signature = m.command(LC_CODE_SIGNATURE)
    link_end = link.fileoff + link.filesize
    if signature:
        at, size = signature
        off = struct.unpack_from('<I', m.data, at + 8)[0]
        if at + size != 32 + m.sizeofcmds:
            tail = m.data[at + size:32 + m.sizeofcmds]; m.data[at:at + len(tail)] = tail
        m.data[32 + m.sizeofcmds - size:32 + m.sizeofcmds] = bytes(size)
        link_end = off; m.data = m.data[:off]
        struct.pack_into('<II', m.data, 16, m.ncmds - 1, m.sizeofcmds - size)
        fixed = bytearray(m.data)
        struct.pack_into('<Q', fixed, link.at + 48, off - link.fileoff) if link.at < at else None
        m = MachO(bytes(fixed)); link = m.segment('__LINKEDIT')
    # 144 bytes for the two segments + 16 for whoever signs it to add LC_CODE_SIGNATURE back
    if m.header_room < 160: raise MachOError(f'no room in the header ({m.header_room} bytes free, 160 needed)')

    n, skipped, data_words = len(starts), [], read_as_data(m, code)
    tramp0 = align(HEADER + 8 * n, STRIDE)
    text_size = align(tramp0 + STRIDE * n)
    data_size = align(8 * n)
    tx = link.vmaddr; dt = tx + text_size
    text = bytearray(text_size)
    struct.pack_into(f'<{n}I', text, HEADER, *[a - m.base for a in starts])
    for i, f in enumerate(starts):
        at, slot = tx + tramp0 + STRIDE * i, dt + 8 * i
        off = m.offset(f); ins = struct.unpack_from('<I', m.data, off)[0]
        struct.pack_into('<I', text, HEADER + 4 * n + 4 * i, ins)
        try:
            if ins == 0 or f in data_words: raise OverflowError  # not code
            body = relocate(ins, f, at + 16)
            enter = b(f, at)
            words = [adrp(16, at, slot), 0xF9400000 | ((slot & 0xFFF) >> 3) << 10 | 16 << 5 | 16, 0xB4000000 | 2 << 5 | 16, 0xD61F0200, *body]
        except OverflowError:
            skipped.append(f); words = []; enter = None
        words += [NOP] * (8 - len(words))
        struct.pack_into('<8I', text, tramp0 + STRIDE * i, *words)
        if enter is None: struct.pack_into('<I', text, tramp0 + STRIDE * i, 0)  # marker: no hook
        else: struct.pack_into('<I', m.data, off, enter)
    struct.pack_into('<8sIIIIQI', text, 0, MAGIC, n, tramp0, STRIDE, len(skipped), dt - tx, HEADER + 4 * n)

    # __LINKEDIT moves: fix every offset that points into it.
    old_link = bytes(m.data[link.fileoff:link_end])
    fix = m.linkedit_blob(LC_DYLD_CHAINED_FIXUPS); grow_at, grow = None, 0
    if fix:
        new = shifted_fixups(old_link[fix[0] - link.fileoff:fix[0] - link.fileoff + fix[1]])
        new += bytes(-len(new) % 8)
        grow_at = fix[0] + fix[1]; grow = align(len(new) - fix[1], 8)
        new += bytes(fix[1] + grow - len(new))
        old_link = old_link[:fix[0] - link.fileoff] + new + old_link[grow_at - link.fileoff:]
    move = lambda o: o + text_size + (grow if grow_at is not None and o >= grow_at else 0) if o else 0
    out = bytearray(m.data)

    def bump(at):
        struct.pack_into('<I', out, at, move(struct.unpack_from('<I', out, at)[0]))
    for cmd, at, _ in m.commands:
        if cmd in LINKEDIT_DATA:
            bump(at + 8)   # also when the table is empty: Apple's strip checks the address
        elif cmd == LC_SYMTAB: bump(at + 8); bump(at + 16)
        elif cmd == LC_DYSYMTAB:
            for o in (32, 40, 48, 56, 64, 72): bump(at + o)
        elif cmd in (LC_DYLD_INFO, LC_DYLD_INFO_ONLY):
            for o in (8, 16, 24, 32, 40):
                bump(at + o)
        elif cmd == LC_NOTE: raise MachOError('LC_NOTE is not supported')
    if fix: struct.pack_into('<I', out, m.command(LC_DYLD_CHAINED_FIXUPS)[0] + 12, fix[1] + grow)
    struct.pack_into('<QQQQ', out, link.at + 24, dt + data_size, align(len(old_link)), link.fileoff + text_size, len(old_link))
    seg = lambda name, vm, vs, fo, fs, prot: struct.pack('<II16sQQQQiiII', LC_SEGMENT_64, 72, name.encode(), vm, vs, fo, fs, prot, prot, 0, 0)
    extra = seg(TEXT_NAME, tx, text_size, link.fileoff, text_size, 5) + seg(DATA_NAME, dt, data_size, link.fileoff + text_size, 0, 3)
    end = 32 + m.sizeofcmds
    out[link.at:end + len(extra)] = extra + out[link.at:end]  # before __LINKEDIT, so the index of the others does not change
    struct.pack_into('<II', out, 16, m.ncmds + 2, m.sizeofcmds + len(extra))
    return bytes(out[:link.fileoff]) + bytes(text) + old_link, {'functions': n, 'unhookable': len(skipped), 'unhookable_at': skipped, 'growth': text_size,
                                                                         'extras': sum(section_of(a).name not in chosen for a in starts)}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input'); ap.add_argument('output'); ap.add_argument('--sections', default=''); ap.add_argument('--game', action='store_true')
    a = ap.parse_args()
    try:
        if a.game:
            import hook_targets
            result, info = hook_targets.prepare(Path(a.input).read_bytes()); print('\n'.join(hook_targets.describe(info)))
        else: result, info = instrument(Path(a.input).read_bytes(), set(a.sections.split(',')) - {''}); print(f"{info['functions']} functions prepared ({info['unhookable']} without a hook), +{info['growth'] / 1048576:.1f} MB")
    except MachOError as e: sys.exit(f'ERROR: {e}')
    Path(a.output).write_bytes(result)

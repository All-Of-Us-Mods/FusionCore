"""Only for tests: puts the contents of a libil2cpp.so (Android) into an arm64 Mach-O with pointers as chained fixups, like Xcode does.

Useful to try the interop generator and instrument.py with a real game's code without having the .ipa. It does not run on an iPhone.
    python elf_to_macho.py libil2cpp.so UnityFramework
"""
import struct, sys
from pathlib import Path

PAGE = 0x4000
align = lambda v: (v + PAGE - 1) & ~(PAGE - 1)


def convert(elf: bytes) -> bytes:
    import lief
    e = lief.ELF.parse(list(elf)); R = lief.ELF.Relocation.TYPE
    loads = [s for s in e.segments if s.type == lief.ELF.Segment.TYPE.LOAD]
    text = next(s for s in e.sections if s.name == '.text'); more = [s for s in e.sections if s.name == 'il2cpp']
    size = align(max(s.virtual_address + s.physical_size for s in loads)); image = bytearray(size)
    for s in loads:
        part = elf[s.file_offset:s.file_offset + s.physical_size]; image[s.virtual_address:s.virtual_address + len(part)] = part
    for s in e.sections:   # ELF tables: they do not exist in a Mach-O, and the addresses inside them confuse the Cpp2IL search
        if s.name in ('.rela.dyn', '.rela.plt', '.dynsym', '.dynstr', '.hash', '.gnu.hash', '.gnu.version'): image[s.virtual_address:s.virtual_address + s.size] = bytes(s.size)
    pointers = {}
    for r in e.relocations:
        if r.type == R.AARCH64_RELATIVE: pointers[r.address] = r.addend or struct.unpack_from('<Q', image, r.address)[0]
        elif r.has_symbol and r.symbol.value and r.type in (R.AARCH64_ABS64, R.AARCH64_GLOB_DAT, R.AARCH64_JUMP_SLOT): pointers[r.address] = r.symbol.value + r.addend
    ro_end = align(max(s.virtual_address + s.virtual_size for s in loads if not int(s.flags) & 2))   # everything that is not writable
    data_at = min(s.virtual_address for s in loads if int(s.flags) & 2) & ~(PAGE - 1)
    if data_at < max(s.virtual_address + s.physical_size for s in loads if not int(s.flags) & 2): raise SystemExit('ELF segments share the same page')
    bss = align(max(s.virtual_address + s.virtual_size for s in loads))

    # Chained fixups, DYLD_CHAINED_PTR_64_OFFSET (6): target 36 bits, high8, 7 free, next 12 bits (stride 4), bind 0.
    pages = [0xFFFF] * ((size - data_at) // PAGE); order = sorted(a for a in pointers if data_at <= a < size)
    if any(a % 8 for a in order): raise SystemExit('misaligned pointer')
    for i, a in enumerate(order):
        page = (a - data_at) // PAGE; near = order[i + 1] if i + 1 < len(order) and (order[i + 1] - data_at) // PAGE == page else a
        if pages[page] == 0xFFFF: pages[page] = (a - data_at) % PAGE
        struct.pack_into('<Q', image, a, pointers[a] & (1 << 36) - 1 | ((near - a) // 4) << 51)
    seg_starts = struct.pack('<IHHQIH', 22 + 2 * len(pages), PAGE, 6, data_at, 0, len(pages)) + struct.pack(f'<{len(pages)}H', *pages)
    starts = struct.pack('<4I', 3, 0, 16, 0) + seg_starts; starts += bytes(-len(starts) % 8)
    fixups = struct.pack('<7I', 0, 32, 32 + len(starts), 32 + len(starts), 0, 1, 0) + bytes(4) + starts + bytes(8)

    # LC_FUNCTION_STARTS, from the sorted table in .eh_frame_hdr
    hdr = next(s for s in e.sections if s.name == '.eh_frame_hdr'); raw = bytes(hdr.content)
    count = struct.unpack_from('<I', raw, 8)[0]
    begin = sorted({hdr.virtual_address + v for v in struct.unpack_from('<' + 'ii' * count, raw, 12)[::2]})
    code = [(s.name, s.virtual_address, s.size) for s in (text, *more)]
    begin = [a for a in begin if any(x <= a < x + n for _, x, n in code)]
    trie, last = bytearray(), 0
    for a in begin:
        d = a - last; last = a
        while d > 0x7F: trie.append(d & 0x7F | 0x80); d >>= 7
        trie.append(d)
    trie += bytes(8 - len(trie) % 8)
    # The functions BepInEx starts from (tools/hook_targets.py), in a single-level export trie.
    uleb = lambda v: bytes([v & 0x7F | (0x80 if v > 0x7F else 0)]) + (uleb(v >> 7) if v > 0x7F else b'')
    wanted = ('il2cpp_init', 'il2cpp_runtime_invoke', 'il2cpp_class_from_il2cpp_type', 'il2cpp_class_from_name', 'il2cpp_field_static_get_value', 'il2cpp_object_get_virtual_method')
    found = {s.name: s.value for s in e.dynamic_symbols if s.name in wanted and s.value}
    size = 2 + sum(len(n) + 2 + 2 for n in found); root, nodes = bytes([0, len(found)]), b''     # offsets always take 2 bytes
    for n, v in found.items():
        at = size + len(nodes); root += b'_' + n.encode() + bytes([0, at & 0x7F | 0x80, at >> 7]); data = bytes([0]) + uleb(v); nodes += bytes([len(data)]) + data + bytes([0])
    exports = root + nodes; exports += bytes(-len(exports) % 8)
    link = fixups + exports + bytes(trie)

    sect = lambda n, s, a, z, flags: struct.pack('<16s16sQQIIIIIIII', n, s, a, z, a, 4, 0, 0, flags, 0, 0, 0)
    seg = lambda n, a, vs, fs, prot, secs: struct.pack('<II16sQQQQiiII', 0x19, 72 + 80 * len(secs), n, a, vs, a, fs, prot, prot, len(secs), 0) + b''.join(secs)
    first = 0x800; low = min(a for _, a, _ in code); high = max(a + n for _, a, n in code)
    body = [sect(b'__const', b'__TEXT', first, low - first, 0)]
    body += [sect(b'__text' if n == '.text' else n.encode(), b'__TEXT', a, z, 0x80000400) for n, a, z in sorted(code, key=lambda c: c[1])]
    if ro_end > high and data_at > high: body.append(sect(b'__gcc_except_tab', b'__TEXT', high, data_at - high, 0))
    cmds = [seg(b'__TEXT', 0, data_at, data_at, 5, body), seg(b'__DATA', data_at, bss - data_at, size - data_at, 3, [sect(b'__data', b'__DATA', data_at, size - data_at, 0)]),
            struct.pack('<II16sQQQQiiII', 0x19, 72, b'__LINKEDIT', bss, align(len(link)), size, len(link), 1, 1, 0, 0),
            struct.pack('<IIII', 0x80000034, 16, size, len(fixups)), struct.pack('<IIII', 0x80000033, 16, size + len(fixups), len(exports)),
            struct.pack('<IIII', 0x26, 16, size + len(fixups) + len(exports), len(trie))]
    blob = b''.join(cmds); head = struct.pack('<8I', 0xFEEDFACF, 0x0100000C, 0, 6, len(cmds), len(blob), 0x100085, 0) + blob
    if len(head) + 160 > first: raise SystemExit('header too large')
    image[:first] = head + bytes(first - len(head))
    return bytes(image) + link


if __name__ == '__main__':
    out = convert(Path(sys.argv[1]).read_bytes()); Path(sys.argv[2]).write_bytes(out); print(f'{len(out) / 1048576:.0f} MB')

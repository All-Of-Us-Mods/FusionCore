"""Reads and rewrites arm64 Mach-O files (only what FusionCore iOS needs). No dependencies."""
import struct

LC_SEGMENT_64, LC_SYMTAB, LC_DYSYMTAB, LC_LOAD_DYLIB, LC_ID_DYLIB = 0x19, 0x2, 0xB, 0xC, 0xD
LC_CODE_SIGNATURE, LC_SEGMENT_SPLIT_INFO, LC_FUNCTION_STARTS, LC_DATA_IN_CODE = 0x1D, 0x1E, 0x26, 0x29
LC_ENCRYPTION_INFO_64, LC_DYLD_INFO, LC_DYLD_INFO_ONLY = 0x2C, 0x22, 0x80000022
LC_DYLIB_CODE_SIGN_DRS, LC_LINKER_OPTIMIZATION_HINT = 0x2B, 0x2E
LC_DYLD_EXPORTS_TRIE, LC_DYLD_CHAINED_FIXUPS = 0x80000033, 0x80000034
LC_BUILD_VERSION, LC_UUID, LC_NOTE = 0x32, 0x1B, 0x31
LINKEDIT_DATA = {LC_CODE_SIGNATURE, LC_SEGMENT_SPLIT_INFO, LC_FUNCTION_STARTS, LC_DATA_IN_CODE, LC_DYLIB_CODE_SIGN_DRS,
                 LC_LINKER_OPTIMIZATION_HINT, LC_DYLD_EXPORTS_TRIE, LC_DYLD_CHAINED_FIXUPS}
PAGE = 0x4000
S_ZEROFILL = {1, 12, 18}


class MachOError(Exception):
    pass


def align(v, a=PAGE):
    return (v + a - 1) & ~(a - 1)


def thin_arm64(data: bytes) -> bytes:
    """The arm64 slice of a universal file, or the file itself."""
    magic = struct.unpack_from('>I', data)[0]
    if magic in (0xCAFEBABE, 0xCAFEBABF):
        wide = magic == 0xCAFEBABF
        for i in range(struct.unpack_from('>I', data, 4)[0]):
            if wide: cpu, sub, off, size, _, _ = struct.unpack_from('>IIQQII', data, 8 + 32 * i)
            else: cpu, sub, off, size, _ = struct.unpack_from('>IIIII', data, 8 + 20 * i)
            if cpu == 0x0100000C and sub & 0xFFFFFF != 2: return data[off:off + size]
        raise MachOError('the file has no arm64 slice')
    return data


class Section:
    def __init__(self, raw):
        n, s, self.addr, self.size, self.offset, self.align, self.reloff, self.nreloc, self.flags = struct.unpack_from('<16s16sQQIIIII', raw)
        self.name, self.segname = n.rstrip(b'\0').decode(), s.rstrip(b'\0').decode()

    @property
    def executable(self): return bool(self.flags & 0x80000400)


class Segment:
    def __init__(self, raw, at):
        self.at = at  # position of the load command
        (n, self.vmaddr, self.vmsize, self.fileoff, self.filesize, self.maxprot, self.initprot, self.nsects, self.flags) = \
            struct.unpack_from('<16sQQQQiiII', raw, at + 8)
        self.name = n.rstrip(b'\0').decode()
        self.sections = [Section(raw[at + 72 + 80 * i:at + 152 + 80 * i]) for i in range(self.nsects)]


class MachO:
    def __init__(self, data: bytes):
        self.data = data = bytearray(thin_arm64(data))
        magic, self.cpu, self.sub, self.filetype, self.ncmds, self.sizeofcmds, self.flags, _ = struct.unpack_from('<8I', data)
        if magic != 0xFEEDFACF or self.cpu != 0x0100000C: raise MachOError('not an arm64 Mach-O')
        self.commands, at = [], 32
        for _ in range(self.ncmds):
            cmd, size = struct.unpack_from('<II', data, at)
            if size < 8 or at + size > 32 + self.sizeofcmds: raise MachOError('invalid load command')
            self.commands.append((cmd, at, size)); at += size
        self.segments = [Segment(data, a) for c, a, _ in self.commands if c == LC_SEGMENT_64]

    def segment(self, name): return next((s for s in self.segments if s.name == name), None)
    def command(self, cmd): return next(((a, n) for c, a, n in self.commands if c == cmd), None)

    @property
    def base(self): return self.segment('__TEXT').vmaddr

    @property
    def encrypted(self):
        """True while it still has App Store FairPlay protection."""
        c = self.command(LC_ENCRYPTION_INFO_64)
        return bool(c and struct.unpack_from('<I', self.data, c[0] + 16)[0])

    @property
    def header_room(self):
        """Free bytes between the load commands and the first section."""
        first = min(s.offset for g in self.segments for s in g.sections if s.offset and s.flags & 0xFF not in S_ZEROFILL)
        return first - 32 - self.sizeofcmds

    def offset(self, vmaddr):
        for s in self.segments:
            if s.vmaddr <= vmaddr < s.vmaddr + s.filesize: return vmaddr - s.vmaddr + s.fileoff
        raise MachOError(f'address {vmaddr:#x} is outside the file')

    def linkedit_blob(self, cmd):
        c = self.command(cmd)
        if not c: return None
        off, size = struct.unpack_from('<II', self.data, c[0] + 8)
        return off, size

    def function_starts(self):
        blob = self.linkedit_blob(LC_FUNCTION_STARTS)
        if not blob: return []
        out, addr, i, end = [], self.base, blob[0], blob[0] + blob[1]
        while i < end:
            value = shift = 0
            while True:
                b = self.data[i]; i += 1
                value |= (b & 0x7F) << shift; shift += 7
                if not b & 0x80: break
            if value == 0: break
            addr += value; out.append(addr)
        return out

    def exports(self):
        """{name: address}, from the export trie."""
        blob = self.linkedit_blob(LC_DYLD_EXPORTS_TRIE)
        if not blob:
            c = self.command(LC_DYLD_INFO_ONLY) or self.command(LC_DYLD_INFO)
            if not c: return {}
            blob = struct.unpack_from('<II', self.data, c[0] + 40)
        if not blob[1]: return {}
        t = self.data[blob[0]:blob[0] + blob[1]]; out = {}

        def uleb(p):
            v = s = 0
            while True:
                b = t[p]; p += 1; v |= (b & 0x7F) << s; s += 7
                if not b & 0x80: return v, p
        stack = [(0, b'')]
        while stack:
            p, prefix = stack.pop()
            size, p = uleb(p)
            if size:
                flags, q = uleb(p)
                if not flags & 0x18: out[prefix.decode('utf-8', 'replace')] = self.base + uleb(q)[0]
            p += size
            for _ in range(t[p]):
                p += 1; e = t.index(0, p); label = bytes(t[p:e]); child, p = uleb(e + 1); p -= 1
                stack.append((child, prefix + label))
        return out

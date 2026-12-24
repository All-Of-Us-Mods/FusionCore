"""Runs the real fusion.c/bridge.S (built for ARM64) together with a prepared iOS binary, in the emulator."""
import os, random, struct, subprocess, sys
from pathlib import Path
import lief, pytest
from unicorn import *
from unicorn.arm64_const import *
sys.path[:0] = [str(Path(__file__).resolve().parent.parent / 'tools'), str(Path(__file__).resolve().parent)]
from instrument import instrument, HEADER, STRIDE
from macho import *

ROOT = Path(__file__).resolve().parent.parent
LIBS, CLANG = os.environ.get('FUSIONCORE_IOS_LIBS', ''), os.environ.get('FUSIONCORE_CLANG', '')
pytestmark = pytest.mark.skipif(not (LIBS and CLANG), reason='set FUSIONCORE_IOS_LIBS and FUSIONCORE_CLANG (NDK clang)')
GAME, FUSION, STACK, HEAP, STOP, HOST = 0x1_0000_0000, 0x3_0000_0000, 0x7000_0000, 0x6000_0000, 0x5000_0000, 0x5001_0000
X = [UC_ARM64_REG_X0 + i for i in range(29)]
LIBC = '''
typedef unsigned long size_t; static char *top = (char *)0x60000000UL;
void *malloc(size_t n) { char *p = top; top += (n + 15) & ~15UL; return p; }
void *memcpy(void *d, const void *s, size_t n) { for (volatile size_t i = 0; i < n; i++) ((char *)d)[i] = ((const char *)s)[i]; return d; }
int strcmp(const char *a, const char *b) { while (*a && *a == *b) a++, b++; return *a - *b; }
void *memset(void *d, int c, size_t n) { for (volatile size_t i = 0; i < n; i++) ((char *)d)[i] = c; return d; }
'''


class Machine:
    def __init__(self, tmp, raw=None, prepare=lambda b: instrument(b)[0]):
        self.raw = raw or Path(LIBS, 'libSystem.Native.dylib').read_bytes()
        self.old = MachO(self.raw); self.new = MachO(prepare(self.raw))
        (tmp / 'libc.c').write_text(LIBC)
        so = tmp / 'fusion.so'
        subprocess.run([CLANG, '--target=aarch64-linux-android29', '-DFUSION_TEST', '-O2', '-Wall', '-Wextra', '-Werror', '-ffreestanding', '-fno-builtin', '-nostdlib', '-fuse-ld=lld',
                        '-shared', '-Wl,--no-undefined', '-I', ROOT / 'src/Fusion', ROOT / 'src/Fusion/fusion.c', ROOT / 'src/Fusion/bridge.S', tmp / 'libc.c', '-o', so], check=True)
        uc = self.uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        for s in self.new.segments:
            uc.mem_map(GAME + s.vmaddr, align(s.vmsize)); uc.mem_write(GAME + s.vmaddr, bytes(self.new.data[s.fileoff:s.fileoff + s.filesize]))
        elf = lief.ELF.parse(str(so)); size = max(s.virtual_address + s.virtual_size for s in elf.segments)
        uc.mem_map(FUSION, align(size))
        for s in elf.segments:
            if s.type == lief.ELF.Segment.TYPE.LOAD: uc.mem_write(FUSION + s.virtual_address, bytes(s.content))
        for r in elf.relocations:
            if r.type in (lief.ELF.Relocation.TYPE.AARCH64_RELATIVE,): uc.mem_write(FUSION + r.address, struct.pack('<Q', FUSION + r.addend))
            elif r.has_symbol: uc.mem_write(FUSION + r.address, struct.pack('<Q', FUSION + r.symbol.value + r.addend))
        self.symbols = {s.name: FUSION + s.value for s in elf.dynamic_symbols if s.value}
        for a in (STACK, HEAP, STOP, HOST): uc.mem_map(a, 0x100000 if a in (STACK, HEAP) else 0x10000)
        self.fp = uc.reg_read(UC_ARM64_REG_CPACR_EL1); uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)
        t = self.new.segment('__FCORETX').fileoff
        self.n, self.tramp = struct.unpack_from('<II', self.new.data, t + 8)
        self.rvas = struct.unpack_from(f'<{self.n}I', self.new.data, t + HEADER)
        assert self.call('fusion_attach', GAME) == 0

    def call(self, name, *args, keep=False):
        uc = self.uc; address = name if isinstance(name, int) else self.symbols[name]
        uc.reg_write(UC_ARM64_REG_SP, STACK + 0xF0000)
        for i, a in enumerate(args): uc.reg_write(UC_ARM64_REG_X0 + i, a)
        uc.reg_write(UC_ARM64_REG_X30, STOP)
        uc.emu_start(address, STOP, count=3_000_000)
        assert uc.reg_read(UC_ARM64_REG_PC) == STOP
        assert uc.reg_read(UC_ARM64_REG_SP) == STACK + 0xF0000
        return uc.reg_read(UC_ARM64_REG_X0)


    def text(self, name, *args):
        at = self.call(name, *args); raw = bytes(self.uc.mem_read(at, 600)); return raw[:raw.index(0)].decode()

    def log(self):
        """Turns on the fusion log and returns the list where the messages will show up."""
        lines, stub = [], HOST + 0x8000; self.uc.mem_write(stub, struct.pack('<I', 0xD65F03C0))
        def saw(uc, *_):
            raw = bytes(uc.mem_read(uc.reg_read(UC_ARM64_REG_X1), 512)); lines.append((uc.reg_read(UC_ARM64_REG_X0), raw[:raw.index(0)].decode()))
        self.uc.hook_add(UC_HOOK_CODE, saw, begin=stub, end=stub); self.call('fusion_set_callbacks', stub, 0, 0); return lines


@pytest.fixture(scope='module')
def box(tmp_path_factory): return Machine(tmp_path_factory.mktemp('fusion'))


def put(box, at, *words): box.uc.mem_write(at, struct.pack(f'<{len(words)}I', *words)); return at


def test_attach_refuses_an_unprepared_binary(box):
    box.uc.mem_write(HEAP + 0x80000, box.raw[:0x4000])
    assert box.call('fusion_attach', HEAP + 0x80000) == 1
    assert box.call('fusion_attach', GAME) == 0
    assert box.call('fusion_hookable_count') == box.n


def test_hook_original_and_unhook(box):
    """SystemNative_ConvertErrorPlatformToPal: a pure function, with no calls; compares it with and without a hook."""
    f = GAME + box.old.exports()['_SystemNative_ConvertErrorPlatformToPal']
    plain = [box.call(f, v) for v in range(1, 60)]
    assert len(set(plain)) > 20
    detour = put(box, HOST + 0x100, 0xD2800AE0, 0xD65F03C0)  # mov x0, #0x57 ; ret
    original = box.call('hook', f, detour, 0)
    assert original and box.call('hook', f, detour, 0) == 0, 'a second hook on the same function must be refused'
    assert [box.call(f, v) for v in range(1, 60)] == [0x57] * 59
    assert [box.call(original, v) for v in range(1, 60)] == plain
    box.call('unhook', f)
    assert [box.call(f, v) for v in range(1, 60)] == plain


def test_hook_refuses_what_is_not_a_function(box):
    f = GAME + box.rvas[10]
    for bad, reason in ((f + 4, 4), (FUSION + 0x100, 3), (0x1000, 3), (0, 1)):
        assert box.call('hook', bad, HOST, 0) == 0 and box.call('fusion_hook_check', bad) == reason
        assert f'[reason {reason}]' in box.text('fusion_last_failure')
    assert box.call('hook', f, 0, 0) == 0 and box.call('fusion_hook_check', f) == 0


def test_code_view_shows_the_code_before_the_change(box):
    changed = 0
    for f in random.Random(3).sample(box.rvas, 60):
        for start, size in ((f, 1000), (f - 40, 200), (f + 4, 400)):
            view = box.call('fusion_code_view', GAME + start, size)
            assert bytes(box.uc.mem_read(view, size)) == bytes(box.old.data[box.old.offset(start):box.old.offset(start) + size])
            changed += bytes(box.uc.mem_read(GAME + start, size)) != bytes(box.uc.mem_read(view, size))
    assert changed > 100
    assert box.call('fusion_code_view', FUSION, 100) == FUSION, 'outside the game: returns the address itself'
    f = GAME + box.rvas[5]; assert box.call('fusion_code_view', f, 64) == box.call('fusion_code_view', f, 64)


def test_return_buffer_survives_nested_hooks(box):
    """Hook A (x8=bufA) calls function B, which is also hooked (x8=bufB). At the end, A must still get bufA."""
    get = box.symbols['GetReturnBuffer']; a, b = GAME + box.rvas[20], GAME + box.rvas[21]
    lit = lambda n, r: 0x58000000 | n << 5 | r
    # B: gets its own buffer, writes 0xBB to it and returns the buffer
    detour_b = put(box, HOST + 0x1000, 0xA9BF7BFD, lit(6, 16), 0xD63F0200, 0xD2801761, 0xF9000001, 0xA8C17BFD, 0xD65F03C0, *struct.unpack('<2I', struct.pack('<Q', get)))
    # A: x8 = bufB ; calls B ; gets its own buffer ; writes 0xAA
    words = [0xA9BF7BFD, lit(11, 8), lit(12, 16), 0xD63F0200, lit(12, 16), 0xD63F0200, 0xD2801541, 0xF9000001, 0xA8C17BFD, 0xD65F03C0, 0xD503201F, 0xD503201F]
    buf_a, buf_b = HEAP + 0x90000, HEAP + 0x91000
    detour_a = put(box, HOST + 0x2000, *words, *struct.unpack('<6I', struct.pack('<3Q', buf_b, b, get)))
    assert box.call('hook', a, detour_a, 1) and box.call('hook', b, detour_b, 1)
    for _ in range(300):  # more than the maximum depth: proves that every return pops
        box.uc.mem_write(buf_a, bytes(8)); box.uc.mem_write(buf_b, bytes(8))
        box.uc.reg_write(UC_ARM64_REG_X8, buf_a)
        assert box.call(a) == buf_a
        assert struct.unpack('<Q', box.uc.mem_read(buf_a, 8))[0] == 0xAA and struct.unpack('<Q', box.uc.mem_read(buf_b, 8))[0] == 0xBB
    assert box.call('GetReturnBuffer') == 0
    box.call('unhook', a); box.call('unhook', b)


def test_bridge_keeps_every_argument(box):
    f = GAME + box.rvas[30]; probe = put(box, HOST + 0x3000, 0xD65F03C0)
    assert box.call('hook', f, probe, 1)
    r = random.Random(9); want = {UC_ARM64_REG_X0 + i: r.getrandbits(64) for i in range(8)} | {UC_ARM64_REG_Q0 + i: r.getrandbits(128) for i in range(8)} | {UC_ARM64_REG_X8: HEAP + 0x500, UC_ARM64_REG_X29: 0x1234}
    seen = {}
    box.uc.hook_add(UC_HOOK_CODE, lambda uc, *_: seen.update({k: uc.reg_read(k) for k in want}), begin=probe, end=probe)
    for k, v in want.items(): box.uc.reg_write(k, v)
    box.call(f)
    assert seen == want


def test_runs_after_il2cpp_init(box):
    f = GAME + box.old.exports()['_SystemNative_ConvertErrorPlatformToPal']
    flag = HEAP + 0xA0000
    after = put(box, HOST + 0x4000, 0x58000080, 0xD2800021, 0xF9000001, 0xD65F03C0, *struct.unpack('<2I', struct.pack('<Q', flag)))
    plain = box.call(f, 2)
    box.uc.mem_write(flag, bytes(8)); assert box.call('fusion_run_after_il2cpp_init', f, after) & 1
    assert box.call(f, 2) & 0xFFFFFFFF == plain & 0xFFFFFFFF and struct.unpack('<Q', box.uc.mem_read(flag, 8))[0] == 1
    box.uc.mem_write(flag, bytes(8)); box.call(f, 2); assert struct.unpack('<Q', box.uc.mem_read(flag, 8))[0] == 0, 'only the first time'


def test_same_source_compiles_for_apple(tmp_path):
    """There is no Apple SDK on Windows: checks the generated C/ASM code as Mach-O (without linking)."""
    for source in ('fusion.c', 'bridge.S'):
        out = tmp_path / (source + '.o')
        subprocess.run([CLANG, '--target=arm64-apple-ios16.0', '-DFUSION_TEST', '-O2', '-Wall', '-Wextra', '-Werror', '-ffreestanding', '-c', ROOT / 'src/Fusion' / source, '-o', out], check=True)
        assert lief.MachO.parse(str(out)).at(0).header.cpu_type == lief.MachO.Header.CPU_TYPE.ARM64

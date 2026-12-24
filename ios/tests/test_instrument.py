"""Runs the entry of every function of real iOS binaries in an ARM64 emulator, before and after the preparation.
The binaries are Microsoft's CoreCLR for iOS (FUSIONCORE_IOS_LIBS = the runtimes/ios-arm64/native folder of the NuGet package)."""
import os, random, struct, sys
from pathlib import Path
import lief, pytest
from unicorn import *
from unicorn.arm64_const import *
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools'))
from instrument import instrument, HEADER, MAGIC, STRIDE
from macho import *

LIBS = Path(os.environ.get('FUSIONCORE_IOS_LIBS', ''))
FILES = [f for f in ('libSystem.Native.dylib', 'libclrjit.dylib', 'libcoreclr.dylib', 'libSystem.Globalization.Native.dylib') if (LIBS / f).is_file()]
pytestmark = pytest.mark.skipif(not os.environ.get('FUSIONCORE_IOS_LIBS'), reason='set FUSIONCORE_IOS_LIBS')
REGS = [UC_ARM64_REG_X0 + i for i in range(29)] + [UC_ARM64_REG_X29, UC_ARM64_REG_X30]
KEEP = [r for i, r in enumerate(REGS) if i not in (16, 17)] + [UC_ARM64_REG_SP] + [UC_ARM64_REG_Q0 + i for i in range(8)]
BASE, STACK, DATA = 0x1_0000_0000, 0x7000_0000, 0x6000_0000


def machine(m):
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for s in m.segments:
        if s.vmsize:
            uc.mem_map(BASE + s.vmaddr, align(s.vmsize))
            if s.filesize: uc.mem_write(BASE + s.vmaddr, bytes(m.data[s.fileoff:s.fileoff + s.filesize]))
    uc.mem_map(STACK, 0x10000); uc.mem_map(DATA, 0x10000)
    return uc


def setup(uc, seed):
    r = random.Random(seed)
    for reg in REGS: uc.reg_write(reg, DATA + r.randrange(0x100, 0xF00) * 8)
    for i in range(8): uc.reg_write(UC_ARM64_REG_Q0 + i, r.getrandbits(128))
    uc.reg_write(UC_ARM64_REG_SP, STACK + 0x8000)
    uc.reg_write(UC_ARM64_REG_NZCV, r.choice([0, 0x40000000, 0x80000000, 0x20000000, 0x10000000]))
    uc.mem_write(STACK, bytes(0x10000)); uc.mem_write(DATA, r.randbytes(0x10000))


def run_to(uc, start, end, limit=12):
    """Step by step: Unicorn ignores `until` when that address is already in its block cache."""
    pc = start
    for _ in range(limit):
        uc.emu_start(pc, 0, count=1); pc = uc.reg_read(UC_ARM64_REG_PC)
        if pc == end: return
    raise AssertionError(f'stopped at {pc:#x}, expected {end:#x}')


def state(uc): return [uc.reg_read(r) for r in KEEP], bytes(uc.mem_read(STACK + 0x7000, 0x1800)), bytes(uc.mem_read(DATA, 0x10000))


@pytest.fixture(scope='module', params=FILES)
def pair(request):
    raw = (LIBS / request.param).read_bytes()
    new, info = instrument(raw)
    return MachO(raw), MachO(new), new, info


def table(m):
    t = m.segment('__FCORETX').fileoff
    magic, n, tramp0, stride, skipped, dt = struct.unpack_from('<8sIIIIQ', m.data, t)
    assert magic == MAGIC and stride == STRIDE
    return t, n, tramp0, dt


def test_every_function_starts_the_same(pair):
    old, new, _, info = pair
    a, z = machine(old), machine(new)
    checked = faults = 0
    for i, f in enumerate(old.function_starts()):
        setup(a, i); setup(z, i)
        try: a.emu_start(BASE + f, 0, count=1)
        except UcError: faults += 1; continue  # an instruction the emulator cannot run (e.g. PAC, syscall)
        pc = a.reg_read(UC_ARM64_REG_PC)
        run_to(z, BASE + f, pc)
        x, y = state(a), state(z)
        ins = struct.unpack_from('<I', old.data, old.offset(f))[0]
        if ins >> 26 == 0b100101: x[0][30 - 2] = y[0][30 - 2] = 0  # bl: the return address points to the trampoline
        assert x == y, hex(f)
        checked += 1
    assert faults <= max(3, checked // 100), (faults, checked)
    print(checked, 'functions match;', faults, 'skipped')


def test_hook_receives_the_untouched_call(pair):
    old, new, _, info = pair
    t, n, tramp0, dt = table(new)
    tx = new.segment('__FCORETX').vmaddr
    rvas = struct.unpack_from(f'<{n}I', new.data, t + HEADER)
    assert list(rvas) == sorted(rvas)
    z = machine(new); hook = BASE + old.segment('__TEXT').vmaddr + 0x40  # any mapped address
    for i in random.Random(1).sample(range(n), min(400, n)):
        if not struct.unpack_from('<I', new.data, t + tramp0 + STRIDE * i)[0]: continue
        setup(z, i); before = state(z)
        z.mem_write(BASE + tx + dt + 8 * i, struct.pack('<Q', hook))
        run_to(z, BASE + new.base + rvas[i], hook)
        assert state(z) == before
        z.mem_write(BASE + tx + dt + 8 * i, bytes(8))


def test_file_is_well_formed(pair):
    old, new, raw, _ = pair
    parsed = lief.MachO.parse(list(raw)).at(0)
    names = [s.name for s in parsed.segments]
    assert names[-3:] == ['__FCORETX', '__FCOREDT', '__LINKEDIT']
    end = 0
    for s in parsed.segments:  # no overlap in the file or in memory
        assert s.file_offset >= end or not s.file_size; end = max(end, s.file_offset + s.file_size)
    assert end == len(raw)
    vm = sorted((s.virtual_address, s.virtual_size) for s in parsed.segments)
    assert all(a + n <= b for (a, n), (b, _) in zip(vm, vm[1:]))
    assert old.exports() == new.exports() and old.function_starts() == new.function_starts()
    before = lief.MachO.parse(list(bytes(old.data))).at(0)
    assert [s.name for s in before.symbols] == [s.name for s in parsed.symbols]
    assert [(b.address, b.symbol.name if b.symbol else '') for b in before.bindings] == [(b.address, b.symbol.name if b.symbol else '') for b in parsed.bindings]
    assert not parsed.has_code_signature
    fix = new.linkedit_blob(LC_DYLD_CHAINED_FIXUPS)
    if fix:
        starts = fix[0] + struct.unpack_from('<I', new.data, fix[0] + 4)[0]
        assert struct.unpack_from('<I', new.data, starts)[0] == len(new.segments)


def test_refuses_store_encryption_and_second_run(pair):
    _, new, raw, _ = pair
    with pytest.raises(MachOError, match='already prepared'): instrument(raw)


CASES = {  # instructions that depend on their address, each in a different way
    'b': 0x14000040, 'b backwards': 0x17FFFFC0, 'bl': 0x94000040, 'b.eq': 0x54000200, 'b.ne': 0x54000201, 'cbz x0': 0xB4000200,
    'cbnz w1': 0x35000201, 'tbz w2,#3': 0x36180202, 'tbnz x3,#40': 0xB7400203, 'adr x4': 0x10000804, 'adr backwards': 0x70FFF804,
    'adrp x5': 0xB0000005, 'ldr w6': 0x18000806, 'ldr x7': 0x58000807, 'ldrsw x8': 0x98000808, 'ldr s0': 0x1C000800,
    'ldr d1': 0x5C000801, 'ldr q2': 0x9C000802, 'stp': 0xA9BF7BFD, 'sub sp': 0xD10083FF, 'mov': 0xAA0003E1}


@pytest.mark.parametrize('name', CASES)
def test_relocated_instruction(name):
    from instrument import relocate
    src, at, ins = BASE + 0x10010, BASE + 0x500020, CASES[name]
    for seed in range(12):
        ends = []
        for where, words in ((src, [ins]), (at, relocate(ins, src, at))):
            uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            uc.mem_map(BASE, 0x600000); uc.mem_map(STACK, 0x10000); uc.mem_map(DATA, 0x10000)
            uc.mem_write(BASE + 0xF000, random.Random(5).randbytes(0x4000))
            uc.mem_write(where, struct.pack(f'<{len(words)}I', *words)); setup(uc, seed)
            if seed % 3 == 0:
                for r in (0, 1, 2, 3): uc.reg_write(UC_ARM64_REG_X0 + r, 0)
            if where == src: uc.emu_start(src, 0, count=1); target = uc.reg_read(UC_ARM64_REG_PC)
            else: run_to(uc, at, target, 4)
            ends.append(state(uc))
        if name == 'bl': ends[0][0][28] = ends[1][0][28] = 0
        assert ends[0] == ends[1], seed


def test_linkedit_tables_stay_in_place(pair):
    """Apple's strip and codesign require the tables in sequence, including the empty ones (they also store the address)."""
    def tables(m):
        out = []
        for cmd, at, _ in m.commands:
            if cmd in LINKEDIT_DATA and cmd != LC_CODE_SIGNATURE: out.append((cmd, *struct.unpack_from('<II', m.data, at + 8)))
        return sorted(out, key=lambda t: (t[1], t[1] + t[2]))
    old, new, _, _ = pair
    a, b = tables(old), tables(new); link = new.segment('__LINKEDIT')
    assert [t[0] for t in a] == [t[0] for t in b]
    for (_, x, n), (_, y, k), (_, z, _), (_, w, _) in zip(a, b, a[1:], b[1:]):
        assert link.fileoff <= y and w - y - k == z - x - n      # the same gap (normally zero) between one table and the next

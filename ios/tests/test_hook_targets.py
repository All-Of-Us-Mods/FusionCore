"""The preparation applied to games (il2cpp section + BepInEx targets) on a fake UnityFramework, with the real fusion.c
running in the ARM64 emulator. Reproduces code 22 and checks that it does not come back. Only needs the NDK clang (FUSIONCORE_CLANG)."""
import os, struct, subprocess, sys
from pathlib import Path
import lief, pytest
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent / 'FakeUnity'), str(Path(__file__).resolve().parent.parent / 'tools')]
import hook_targets
from build_fake import SOURCE, build
from instrument import instrument
from macho import *
from test_fusion import CLANG, GAME, HEAP, HOST, LIBS, Machine, put

pytestmark = pytest.mark.skipif(not CLANG, reason='set FUSIONCORE_CLANG (NDK clang)')
TARGETS = {'il2cpp_init': 'il2cpp_init', 'Runtime::Invoke': 'Runtime_Invoke', 'Class::FromIl2CppType': 'Class_FromIl2CppType', 'Class::FromName': 'Class_FromName',
         'Class::GetFieldDefaultValue': 'Class_GetFieldDefaultValue', 'GenericMethod::GetMethod': 'GenericMethod_GetMethod'}
EXPORTED = dict(zip(TARGETS, ('il2cpp_init', 'il2cpp_runtime_invoke', 'il2cpp_class_from_il2cpp_type', 'il2cpp_class_from_name', 'il2cpp_field_static_get_value', 'il2cpp_object_get_virtual_method')))
ONLY_IL2CPP = lambda b: instrument(b, {'il2cpp'})[0]
AS_GAME = lambda b: hook_targets.prepare(b)[0]


def symbols(raw): return {s.name[1:]: s.value for s in lief.MachO.parse(list(raw)).at(0).symbols if s.name.startswith('_') and s.value}


@pytest.fixture(scope='module')
def unity(tmp_path_factory): return build(CLANG, tmp_path_factory.mktemp('unity'))


@pytest.fixture(scope='module')
def names(unity): return symbols(unity)


@pytest.fixture
def machine(tmp_path, unity): return lambda prepare: Machine(tmp_path, unity, prepare)


def test_reproduces_code_22(machine, names):
    """Only the il2cpp section prepared: il2cpp_init lives in __text and gets no hook point."""
    m = machine(ONLY_IL2CPP); lines = m.log(); init, invoke = (GAME + names[n] for n in ('il2cpp_init', 'il2cpp_runtime_invoke'))
    assert m.call('fusion_run_after_il2cpp_init', init, HOST) & 0xFF == 0
    assert m.call('fusion_check_runtime', init, invoke) & 0xFFFFFFFF == 22
    errors = [t for level, t in lines if level == 6]
    assert [t.split(':')[0] for t in errors] == ['hook', 'il2cpp_init', 'Runtime']
    for t in errors: assert '[reason 4]' in t and 'section __text, with 0 prepared functions' in t
    assert f"rva {names['il2cpp_init']:#x}" in errors[1] and f"rva {names['Runtime_Invoke']:#x}" in errors[2]
    assert m.call('fusion_hook_check', GAME + names['method_add']) == 0, 'the game methods did accept hooks'


def test_mods_start_with_the_game_preparation(machine, names):
    m = machine(AS_GAME); lines = m.log(); init, invoke = (GAME + names[n] for n in ('il2cpp_init', 'il2cpp_runtime_invoke'))
    assert m.call('fusion_check_runtime', init, invoke) == 0
    flag = HEAP + 0xA0000; m.uc.mem_write(flag, bytes(8))
    after = put(m, HOST + 0x4000, 0x58000080, 0xD2800021, 0xF9000001, 0xD65F03C0, *struct.unpack('<2I', struct.pack('<Q', flag)))
    assert m.call('fusion_run_after_il2cpp_init', init, after) & 0xFF == 1
    assert m.call(init, 5) & 0xFFFFFFFF == 1 and struct.unpack('<Q', m.uc.mem_read(flag, 8))[0] == 1, 'BepInEx starts right after il2cpp_init'
    assert [t for _, t in lines][-2:] == ['il2cpp_init: called by the game', 'il2cpp_init: returned 1'] and not [t for n, t in lines if n == 6]


@pytest.mark.parametrize('name', TARGETS)
def test_each_bepinex_target(machine, unity, names, name):
    """The target found is the right function, and its hook catches the call made by the exported function, with the original still working."""
    found = next(a for a in hook_targets.find_targets(MachO(unity)) if a.name == name)
    assert found.problem is None and found.address == names[TARGETS[name]]
    m = machine(AS_GAME); exported, target = GAME + names[EXPORTED[name]], GAME + found.address
    before = m.call(exported, 7); original = m.call('hook', target, put(m, HOST + 0x100, 0xD2824680, 0xD65F03C0), 0)     # mov x0, #0x1234 ; ret
    assert original and m.call(exported, 7) - 0x1234 in range(4) and m.call(exported, 7) != before
    m.call('unhook', target); assert m.call(exported, 7) == before


def test_the_rest_of_the_runtime_is_untouched(unity, names):
    new, info = hook_targets.prepare(unity); a, b = MachO(unity), MachO(new); t = next(s for s in a.segment('__TEXT').sections if s.name == '__text')
    changed = {t.addr + i for i in range(0, t.size, 4) if a.data[a.offset(t.addr) + i:][:4] != b.data[b.offset(t.addr) + i:][:4]}
    assert changed == {names[n] for n in TARGETS.values()} and info['extras'] == 6 and info['sections'] == ['il2cpp']


def test_why_not_prepare_all_of_text(machine, names):
    """Handwritten code may use x16 on entry, and the trampoline overwrites it. Only the chosen preparation keeps the result."""
    f = GAME + names['call_handwritten']
    assert machine(AS_GAME).call(f, 41) == 42
    assert machine(lambda b: instrument(b)[0]).call(f, 41) != 42


def test_duplicate_hook_and_counters(machine, names):
    m = machine(AS_GAME); f = GAME + names['method_add']; assert m.call('hook', f, HOST, 0) and m.call('hook', f, HOST, 0) == 0
    assert '[reason 6]' in m.text('fusion_last_failure')
    m.call('fusion_hook_stats', HEAP + 0x90000, HEAP + 0x90004); assert struct.unpack('<2I', m.uc.mem_read(HEAP + 0x90000, 8)) == (1, 1)


def test_message_fits_any_size(machine, names):
    m = machine(AS_GAME); buf = HEAP + 0x90000; full = None
    for n in (512, 200, 40, 5, 1):
        m.uc.mem_write(buf, b'\xEE' * 600); m.call('fusion_describe', GAME + names['other_runtime_function'], buf, n); raw = bytes(m.uc.mem_read(buf, 600)); text = raw[:raw.index(0)]
        full = full or text; assert len(text) == min(n - 1, len(full)) and full.startswith(text) and raw[n:] == b'\xEE' * (600 - n)


@pytest.mark.skipif(not LIBS, reason='set FUSIONCORE_IOS_LIBS')
def test_fusion_and_the_builder_see_the_same_jump(tmp_path):
    """fusion_first_jump (on the device) and jumps (on the PC) on the functions of a real library, with the 1st instruction already replaced."""
    m = Machine(tmp_path); matched = 0
    for f in m.old.function_starts():
        found = hook_targets.jumps(m.old, f); result = m.call('fusion_first_jump', GAME + f)
        assert result == (GAME + found[0] if found else 0); matched += bool(found)
    assert matched > 100


@pytest.mark.parametrize('change, message', [(('{ return Runtime_Invoke(a); }', '{ return a; }'), r'Runtime::Invoke \(no jump'),
                                          (('int il2cpp_init(', 'int another_name('), r'il2cpp_init \(il2cpp_init is not exported')])
def test_the_builder_warns_before_building(tmp_path, change, message):
    """Instead of an app that only shows code 22 on the phone, the build stops on the PC and says what is missing."""
    source = tmp_path / 'u.c'; text = SOURCE.read_text('utf8'); assert text.count(change[0]) == 1; source.write_text(text.replace(*change), 'utf8')
    with pytest.raises(MachOError, match=message): hook_targets.prepare(build(CLANG, tmp_path, source=source))


def test_an_optional_target_only_warns(tmp_path):
    source = tmp_path / 'u.c'; source.write_text(SOURCE.read_text('utf8').replace('{ return Class_FromName(a); }', '{ return a; }'), 'utf8')
    info = hook_targets.prepare(build(CLANG, tmp_path, source=source))[1]
    assert [n for n, a in info['targets'].items() if a['problem']] == ['Class::FromName'] and any('NO HOOK' in l for l in hook_targets.describe(info))


def test_command_line(tmp_path, unity):
    (tmp_path / 'e').write_bytes(unity); script = Path(hook_targets.__file__).with_name('instrument.py')
    r = subprocess.run([sys.executable, '-X', 'utf8', script, tmp_path / 'e', tmp_path / 's', '--game'], capture_output=True, text=True, encoding='utf8')
    assert r.returncode == 0 and 'Runtime::Invoke' in r.stdout and (tmp_path / 's').read_bytes() == hook_targets.prepare(unity)[0]

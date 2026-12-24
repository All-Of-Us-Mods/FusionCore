"""Finds which `__text` functions need a hook point for BepInEx, and prepares the UnityFramework used by the app.

The iPhone binary has two code sections: `il2cpp` (the game's methods, where Harmony applies patches) and `__text` (the Unity
engine and the il2cpp runtime). Preparing all of `__text` crashes the game; preparing none of it leaves BepInEx without
il2cpp_init, and the app stops with code 22. So this prepares the `il2cpp` section plus only the `__text` functions BepInEx hooks.

Il2CppInterop finds the internal functions by following the jumps from the exported ones (XrefScannerLowLevel.JumpTargets).
`jumps` and `chains` repeat that search with the same rules, so each hook point is exactly where it is going to look.

Usage: python hook_targets.py UnityFramework          (only shows what would be prepared)"""
import struct, sys
from collections import namedtuple
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from instrument import instrument, sext
from macho import *

GAME = 'il2cpp'         # section with the game's methods
LIMIT = 250             # instructions Il2CppInterop reads from each function
Target = namedtuple('Target', 'name address required problem')


def jumps(m, a, to_the_end=False, limit=LIMIT):
    """XrefScannerLowLevel.JumpTargets: destination of each b/bl/br/blr, in order, up to the first ret."""
    try: o = m.offset(a)
    except MachOError: return []
    out = []
    for k in range(min(limit, (len(m.data) - o) // 4)):
        w = struct.unpack_from('<I', m.data, o + 4 * k)[0]
        if w & 0xFFFFFC1F == 0xD65F0000 and not to_the_end: break                                 # ret
        if w & 0x7C000000 == 0x14000000: out.append(a + 4 * k + sext(w & 0x3FFFFFF, 26) * 4)       # b, bl
        elif w & 0xFFDFFC1F == 0xD61F0000: out.append(a + 4 * k)                                  # br, blr: Il2CppInterop reads destination 0
    return out


class NotFound(Exception):
    pass


def chains(m):
    """[(name, required, function that returns the address)], one for each hook BepInEx sets when it starts or registers classes."""
    exported = m.exports()

    def exp(name):
        if '_' + name not in exported: raise NotFound(f'{name} is not exported')
        return exported['_' + name]

    def pick(items, i=0):
        if not items: raise NotFound('no jump where Il2CppInterop looks for one')
        return items[i]
    first = lambda name: pick(jumps(m, exp(name)))

    def class_from_name():
        a = first('il2cpp_class_from_name'); more = jumps(m, a, limit=1)
        return more[0] if more else a

    def default_value():
        items = jumps(m, pick(jumps(m, first('il2cpp_field_static_get_value')), -1))
        return pick(items, -1 if len(items) == 3 else 0)

    def generic_method():
        a = first('il2cpp_object_get_virtual_method'); items = jumps(m, a)
        if not items: return pick(jumps(m, a, True), -1)
        return pick(jumps(m, items[-1])[:2], -1)           # metadata v29 or later: there is a shim function in between
    return [('il2cpp_init', True, lambda: exp('il2cpp_init')),
            ('Runtime::Invoke', True, lambda: first('il2cpp_runtime_invoke')),
            ('Class::FromIl2CppType', False, lambda: first('il2cpp_class_from_il2cpp_type')),
            ('Class::FromName', False, class_from_name),
            ('Class::GetFieldDefaultValue', False, default_value),
            ('GenericMethod::GetMethod', False, generic_method)]


def find_targets(m):
    """The targets in the ORIGINAL binary. `problem` says why a target cannot be hooked (None = it can)."""
    starts = set(m.function_starts()); code = [s for g in m.segments for s in g.sections if s.executable]; out = []
    for name, required, find in chains(m):
        a = problem = None
        try:
            a = find()
            if not any(s.addr <= a < s.addr + s.size for s in code): problem = 'the destination is outside the code'
            elif a not in starts: problem = 'the destination is not the start of a function'
        except NotFound as e: problem = str(e)
        out.append(Target(name, a, required, problem))
    return out


def section_of(m, a):
    return next((s.name for g in m.segments for s in g.sections if a is not None and s.addr <= a < s.addr + s.size), None)


def prepare(data):
    """(prepared binary, report). MachOError when something the mods cannot start without would be missing."""
    m = MachO(data)
    if m.encrypted: raise MachOError('this file still has App Store protection (FairPlay) and cannot be used')
    targets = find_targets(m); has_game = any(s.name == GAME and s.executable for g in m.segments for s in g.sections)
    new, info = instrument(data, {GAME} if has_game else None, [a.address for a in targets if not a.problem])
    unhookable = set(info['unhookable_at'])
    targets = [a._replace(problem='the first instruction cannot be moved') if a.address in unhookable else a for a in targets]
    missing = [f'{a.name} ({a.problem})' for a in targets if a.required and a.problem]
    if missing: raise MachOError('mods would not start with this binary: ' + '; '.join(missing))
    return new, {'sections': [GAME] if has_game else [], 'functions': info['functions'], 'unhookable': info['unhookable'], 'extras': info['extras'],
                 'targets': {a.name: {'rva': f'{a.address - m.base:#x}' if a.address is not None else None, 'section': section_of(m, a.address), 'problem': a.problem} for a in targets}}


def describe(report):
    where = f"section {report['sections'][0]} + {report['extras']} runtime functions" if report['sections'] else 'all the code (this binary has no il2cpp section)'
    lines = [f"{report['functions']} functions prepared for mods ({report['unhookable']} without a hook): {where}"]
    return lines + [f"  {n:<28} {a['rva'] or '-':>12} {a['section'] or '-':<8} {'ok' if not a['problem'] else 'NO HOOK: ' + a['problem']}" for n, a in report['targets'].items()]


if __name__ == '__main__':
    if len(sys.argv) != 2: sys.exit(__doc__)
    try: print('\n'.join(describe(prepare(Path(sys.argv[1]).read_bytes())[1])))
    except MachOError as e: sys.exit(f'ERROR: {e}')

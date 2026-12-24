"""build_ipa.py with fake .ipa files: the "game" uses the fake UnityFramework (tests/FakeUnity).
With FUSIONCORE_ANDROID_GAME (a folder with lib/arm64-v8a/libil2cpp.so and assets/bin/Data/...), it also runs the whole path with the code of a
real game converted to Mach-O, interop included. None of this runs on an iPhone: it only checks the build."""
import functools, json, os, plistlib, struct, sys, tempfile, zipfile
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools')); sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_ipa
from macho import MachO, LC_ENCRYPTION_INFO_64

sys.path.insert(0, str(Path(__file__).resolve().parent / 'FakeUnity'))
from build_fake import build as compile_fake
CLANG = os.environ.get('FUSIONCORE_CLANG')
REAL = os.environ.get('FUSIONCORE_ANDROID_GAME')
pytestmark = pytest.mark.skipif(not CLANG, reason='set FUSIONCORE_CLANG (NDK clang)')
UF, META = build_ipa.UNITY + 'UnityFramework', build_ipa.METADATA
FAKE_INTEROP = lambda *a: {'Assembly-CSharp.dll': b'MZ-interop'}


@functools.lru_cache
def fake():
    with tempfile.TemporaryDirectory() as t: return compile_fake(CLANG, t)


def ipa(path, app, files, info):
    with zipfile.ZipFile(path, 'w') as z:
        for name, data in {**files, 'Info.plist': plistlib.dumps(info, fmt=plistlib.FMT_BINARY)}.items():
            i = zipfile.ZipInfo(f'Payload/{app}.app/{name}'); i.create_system = 3
            i.external_attr = (0o100000 | (0o755 if name == info['CFBundleExecutable'] else 0o644)) << 16; z.writestr(i, data)
    return path


def launcher(tmp, **more):
    return ipa(tmp / 'l.ipa', 'FusionCoreIOS', {'FusionCoreIOS': b'exe', 'Assets.car': b'icons', 'engine/BepInEx-ios.zip': b'zip', 'Frameworks/fusion.framework/fusion': b'f', '_CodeSignature/CodeResources': b'x', **more},
               {'CFBundleExecutable': 'FusionCoreIOS', 'CFBundleIdentifier': 'com.unityrecomp.fusioncore.ios', 'MinimumOSVersion': '16.0', 'NSMicrophoneUsageDescription': 'voice'})


def game(tmp, unity=None, **more):
    files = {'mygame': b'exe', UF: unity or fake(), META: b'\xaf\x1b\xb1\xfa' + bytes(100), 'Data/globalgamemanagers': bytes(48) + b'2022.3.62f1\0', 'Data/level0': b'level',
                'Frameworks/UnityFramework.framework/Info.plist': b'uf', 'Assets.car': b'from the game', 'Google.bundle/Assets.car': b'from google', 'AppIcon60x60@2x.png': b'i', '_CodeSignature/CodeResources': b'x',
                'SC_Info/mygame.sinf': b's', 'pt.lproj/InfoPlist.strings': b'name', 'pt.lproj/Store.strings': b'store', 'PlugIns/w.appex/w': b'w', **more}
    return ipa(tmp / 'j.ipa', 'mygame', files, {'CFBundleExecutable': 'mygame', 'CFBundleDisplayName': 'My Game', 'CFBundleIdentifier': 'com.example.mygame', 'CFBundleShortVersionString': '2025.1', 'MinimumOSVersion': '13.0',
        'CFBundleURLTypes': [{'CFBundleURLSchemes': ['mygame']}], 'NSMicrophoneUsageDescription': 'game', 'NSCameraUsageDescription': 'QR', 'UIBackgroundModes': ['fetch'], 'GIDClientID': 'x'})


def test_merges_both(tmp_path):
    build_ipa.build(launcher(tmp_path), game(tmp_path), tmp_path / 'f.ipa', interop=FAKE_INTEROP)
    r = build_ipa.Ipa(tmp_path / 'f.ipa'); names = set(r.files)
    assert r.app == 'Payload/FusionCoreIOS.app/' and len(names) == len([n for n in r.zip.namelist()])
    assert r.read('Assets.car') == b'icons' and r.read('Google.bundle/Assets.car') == b'from google' and r.read('Data/level0') == b'level'
    assert {'interop/Assembly-CSharp.dll', META, 'pt.lproj/Store.strings', 'Frameworks/UnityFramework.framework/Info.plist', 'Frameworks/fusion.framework/fusion'} <= names
    assert not {n for n in names if any(x in n for x in ('_CodeSignature', 'SC_Info', 'PlugIns', 'AppIcon', 'InfoPlist'))} and 'mygame' not in names
    assert MachO(r.read(UF)).segment('__FCORETX') and r.files['FusionCoreIOS'].external_attr >> 16 & 0o111
    assert r.info['CFBundleIdentifier'] == 'com.unityrecomp.fusioncore.ios' and r.info['MinimumOSVersion'] == '16.0' and r.info['NSMicrophoneUsageDescription'] == 'voice'
    assert r.info['NSCameraUsageDescription'] == 'QR' and r.info['GIDClientID'] == 'x' and 'UIBackgroundModes' not in r.info and r.info['CFBundleURLTypes'][0]['CFBundleURLSchemes'] == ['mygame']
    m = json.loads(r.read('fusioncore-game.json')); assert (m['format'], m['game_name'], m['game_version'], m['unity_version']) == (1, 'My Game', '2025.1', '2022.3.62f1')
    p = m['preparation']; assert p['sections'] == ['il2cpp'] and p['extras'] == 6 and not [a for a in p['targets'].values() if a['problem'] or a['section'] != '__text']
    with pytest.raises(build_ipa.BuildError, match='already has a game'): build_ipa.build(tmp_path / 'f.ipa', game(tmp_path), tmp_path / 'g.ipa', interop=FAKE_INTEROP)


def encrypted():
    """Marks a binary as protected (cryptid 1) by replacing a load command that is not needed here."""
    m = MachO(fake()); at = next(a for c, a, n in m.commands if n >= 24 and c not in (0x19, 0x2, 0xB)); struct.pack_into('<I', m.data, at, LC_ENCRYPTION_INFO_64); struct.pack_into('<I', m.data, at + 16, 1)
    return bytes(m.data)


def without_runtime():
    """A UnityFramework that does not export il2cpp_init: this used to show up only on the phone, as code 21 or 22."""
    m = fake(); assert m.count(b'il2cpp_init\0') >= 1; return m.replace(b'init\0', b'inix\0')


@pytest.mark.parametrize('change, message', [({'unity': encrypted}, 'FairPlay'), ({'Frameworks/Other.framework/Other': encrypted}, 'FairPlay'), ({META: b'another format'}, 'metadata'), ({'unity': without_runtime}, 'mods would not start'),
                                            ({'Data/globalgamemanagers': b'nothing'}, 'Unity version'), ({'interop/x.dll': b'x'}, 'modified')])
def test_refuses(tmp_path, change, message):
    change = {k: v() if callable(v) else v for k, v in change.items()}
    with pytest.raises(build_ipa.BuildError, match=message): build_ipa.build(launcher(tmp_path), game(tmp_path, **change), tmp_path / 'f.ipa', interop=FAKE_INTEROP)
    assert not list(tmp_path.glob('f.ipa*'))       # never leaves a half-written .ipa


@pytest.mark.skipif(not REAL, reason='set FUSIONCORE_ANDROID_GAME')
def test_real_game_converted(tmp_path):
    from elf_to_macho import convert
    d = Path(REAL); data = d / 'assets/bin/Data'
    game_ipa = game(tmp_path, convert((d / 'lib/arm64-v8a/libil2cpp.so').read_bytes()), **{META: (data / 'Managed/Metadata/global-metadata.dat').read_bytes()})
    build_ipa.build(launcher(tmp_path), game_ipa, tmp_path / 'f.ipa', unity_libs=os.environ.get('FUSIONCORE_UNITY_LIBS'))
    r = build_ipa.Ipa(tmp_path / 'f.ipa')
    assert len([n for n in r.files if n.startswith('interop/') and n.endswith('.dll')]) > 100 and r.files['interop/Assembly-CSharp.dll'].file_size > 5_000_000

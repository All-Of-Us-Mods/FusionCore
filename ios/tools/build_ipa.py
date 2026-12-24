"""Merges YOUR Unity IL2CPP game (an .ipa without App Store protection) into FusionCore iOS and prepares it for mods.

    python build_ipa.py --launcher FusionCore-iOS.ipa --game MyGame.ipa --output FusionCore-with-game.ipa

The result has to be signed (Sideloadly, AltStore, SideStore, Xcode) and is only for your own device: it contains the game, do not share it.
Needs .NET 10 or later (it generates the interop with the same Cpp2IL/Il2CppInterop that ships in the app's BepInEx).
"""
import argparse, hashlib, json, os, plistlib, re, shutil, struct, subprocess, sys, tempfile, urllib.request, zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from macho import MachO, MachOError
import hook_targets

ROOT = Path(__file__).resolve().parent.parent
UNITY = 'Frameworks/UnityFramework.framework/'
METADATA = 'Data/Managed/Metadata/global-metadata.dat'
MANIFEST = 'fusioncore-game.json'
# Parts of the game's app that must not go into the launcher: signature, executable, extensions, icons and launch screen.
LEFT_OUT = re.compile(r'(^|/)(_CodeSignature|SC_Info)/|^(PlugIns|Extensions|Watch|META-INF)/|^(AppIcon|LaunchScreen|LaunchImage)|^[^/]+\.lproj/(InfoPlist\.strings|LaunchScreen)|'
                      r'^(embedded\.mobileprovision|PkgInfo|Info\.plist|Assets\.car|iTunesMetadata\.plist|PrivacyInfo\.xcprivacy)$')
# Keys of the game's Info.plist that the launcher decides on its own.
LAUNCHER_KEYS = re.compile(r'^(CFBundle|DT|BuildMachine|MinimumOSVersion|LSRequires|UILaunch|UIMain|UIApplicationSceneManifest|UISupportedInterface|UIRequired|UIDeviceFamily|UIBackgroundModes|BGTask|UIStatusBar|UIViewController|UIUserInterfaceStyle|ITS|SKAd|NSUserTracking|UIFileSharing|LSSupportsOpening|NSExtension)')
MACHO = (b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf')


class BuildError(Exception):
    pass


class Ipa:
    def __init__(self, path):
        try: self.zip = zipfile.ZipFile(path)
        except (OSError, zipfile.BadZipFile) as e: raise BuildError(f'could not open {path}: {e}')
        apps = {m.group(1) for n in self.zip.namelist() if (m := re.match(r'(Payload/[^/]+\.app/)', n))}
        if len(apps) != 1: raise BuildError(f'{Path(path).name} is not a valid .ipa (expected one app in Payload/)')
        self.app = apps.pop()
        self.files = {i.filename[len(self.app):]: i for i in self.zip.infolist() if i.filename.startswith(self.app) and not i.is_dir()}
        self.info = plistlib.loads(self.read('Info.plist'))

    def read(self, name):
        if name not in self.files: raise BuildError(f'{name} is missing from {Path(self.zip.filename).name}')
        return self.zip.read(self.files[name])


def unity_version(game):
    for name in ('Data/globalgamemanagers', 'Data/data.unity3d', 'Data/globalgamemanagers.assets'):
        if name in game.files:
            with game.zip.open(game.files[name]) as f: found = re.search(rb'(?<![\d.])(\d{4}\.\d+\.\d+[abfp]\d+)', f.read(4096))
            if found: return found.group(1).decode()
    raise BuildError('could not find the Unity version in the game files')


def name_of(game):
    """The name shown under the icon."""
    return next((v.strip() for c in ('CFBundleDisplayName', 'CFBundleName', 'CFBundleExecutable') if isinstance(v := game.info.get(c), str) and v.strip()), 'Game')


def check_game(game):
    """Only accepts what can be used: not encrypted, with regular IL2CPP. Nothing here removes any protection."""
    if UNITY + 'UnityFramework' not in game.files: raise BuildError('this .ipa has no UnityFramework: it is not a Unity game that can be used')
    locked = []
    for name, item in game.files.items():
        if LEFT_OUT.search(name) or item.file_size < 32: continue
        with game.zip.open(item) as f: magic = f.read(4)
        if magic not in MACHO: continue
        if name == game.info.get('CFBundleExecutable'): continue
        try:
            if MachO(game.zip.read(item)).encrypted: locked.append(name)
        except MachOError as e: raise BuildError(f'{name}: {e}')
    if locked: raise BuildError('the game still has App Store protection (FairPlay) and cannot be used: ' + ', '.join(locked[:3]))
    if game.read(METADATA)[:4] != b'\xaf\x1b\xb1\xfa': raise BuildError("the game's global-metadata.dat is in a format BepInEx cannot read")


def merge_info(launcher, game):
    """The app is still FusionCore; the game adds what it needs to work (permissions, URL schemes, fonts...)."""
    final = dict(launcher)
    for key, value in game.items():
        if key not in final and not LAUNCHER_KEYS.match(key): final[key] = value
    for key in ('CFBundleURLTypes', 'LSApplicationQueriesSchemes', 'UIAppFonts'):
        both = list(launcher.get(key, [])) + [v for v in game.get(key, []) if v not in launcher.get(key, [])]
        if both: final[key] = both
    number = lambda v: tuple(int(p) for p in re.findall(r'\d+', str(v or '0')))
    final['MinimumOSVersion'] = max(launcher.get('MinimumOSVersion', '0'), game.get('MinimumOSVersion', '0'), key=number)
    return final


def download_unity(version, folder):
    base = re.match(r'\d+\.\d+\.\d+', version).group(0); target = folder / f'{base}.zip'
    if not target.exists():
        folder.mkdir(parents=True, exist_ok=True); print(f'Downloading the Unity {base} libraries...'); partial = target.with_suffix('.partial')
        # The same address BepInEx uses.
        request = urllib.request.Request(f'https://unity.bepinex.dev/libraries/{base}.zip', headers={'User-Agent': 'BepInEx'})
        with urllib.request.urlopen(request, timeout=60) as r, open(partial, 'wb') as f: shutil.copyfileobj(r, f)
        if not zipfile.is_zipfile(partial): raise BuildError('the Unity libraries download is corrupted')
        partial.replace(target)
    return target


def generate_interop(binary: bytes, metadata: bytes, unity: str, unity_libs=None) -> dict:
    """{DLL name: bytes}. Cached in out/interop by content: building again with the same game does not generate it twice."""
    folder = ROOT / 'out/interop' / hashlib.sha256(hashlib.sha256(binary).digest() + metadata + unity.encode()).hexdigest()[:32]
    if not (folder / 'done').exists():
        dotnet = os.environ.get('FUSIONCORE_DOTNET') or shutil.which('dotnet')
        if not dotnet: raise BuildError('install .NET 10 (https://dotnet.microsoft.com) or point FUSIONCORE_DOTNET to dotnet')
        libs = Path(unity_libs).resolve() if unity_libs else download_unity(unity, ROOT / 'out/unity-libs')
        program = ROOT / 'out/generator/InteropGenerator.dll'
        with tempfile.TemporaryDirectory(prefix='fusioncore-interop-') as t:
            t = Path(t); (t / 'UnityFramework').write_bytes(binary); (t / 'global-metadata.dat').write_bytes(metadata)
            if not program.exists():
                extract_core()
                run([dotnet, 'build', str(ROOT / 'src/InteropGenerator'), '-c', 'Release', '-v', 'q', '-nologo', '-o', str(program.parent)], 'build the interop generator')
            print('Generating the interop for your game (about half a minute and 2.5 GB of memory)...')
            run([dotnet, str(program), str(t / 'UnityFramework'), str(t / 'global-metadata.dat'), unity, str(libs), str(t / 'interop')], 'generate the interop')
            shutil.rmtree(folder, ignore_errors=True); shutil.copytree(t / 'interop', folder); (folder / 'done').write_text('ok')
    return {f.name: f.read_bytes() for f in sorted(folder.iterdir()) if f.name != 'done'}


def extract_core():
    """The generator is built against the BepInEx DLLs that already ship in the launcher."""
    folder = ROOT / 'out/bepinex-android/core'
    if folder.exists(): return
    folder.mkdir(parents=True)
    with zipfile.ZipFile(ROOT / 'packages/BepInEx-ios.zip') as z:
        for n in z.namelist():
            if n.endswith('.dll') and '/core/' in '/' + n: (folder / Path(n).name).write_bytes(z.read(n))


def run(command, what):
    # Outside the project folder: global.json here asks for .NET 11 (for the app), and the generator accepts 10.
    r = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=tempfile.gettempdir())
    if r.returncode: raise BuildError(f'could not {what}:\n' + r.stdout.decode('utf-8', 'replace')[-3000:])


def build(launcher_path, game_path, output, interop=generate_interop, unity_libs=None):
    launcher, game = Ipa(launcher_path), Ipa(game_path)
    if 'engine/BepInEx-ios.zip' not in launcher.files: raise BuildError('the launcher .ipa is incomplete or from another version (BepInEx is missing)')
    if MANIFEST in launcher.files: raise BuildError('this launcher already has a game; use the original FusionCore-iOS.ipa')
    check_game(game); unity = unity_version(game); version = str(game.info.get('CFBundleShortVersionString', '?'))
    game_name = name_of(game); print(f'{game_name} {version}, Unity {unity}')
    original = bytes(MachO(game.read(UNITY + 'UnityFramework')).data)      # only the arm64 slice
    # Only the il2cpp section and the BepInEx targets. If a required one is missing, stop here instead of building an app that ends in code 22.
    try: prepared, preparation = hook_targets.prepare(original)
    except MachOError as e: raise BuildError(str(e)) from e
    print('\n'.join(hook_targets.describe(preparation)))
    dlls = interop(original, game.read(METADATA), unity, unity_libs)
    if not any(n.endswith('.dll') for n in dlls): raise BuildError('the generated interop is empty')

    executable = game.info.get('CFBundleExecutable'); taken = {n.lower() for n in launcher.files}; repeated = []
    output = Path(output); partial = output.with_name(output.name + '.partial')
    try:
        with zipfile.ZipFile(partial, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            def put(name, content, mode=0o644):
                i = zipfile.ZipInfo(launcher.app + name, (2026, 1, 1, 0, 0, 0)); i.create_system = 3; i.external_attr = (0o100000 | mode) << 16; i.compress_type = zipfile.ZIP_DEFLATED
                if isinstance(content, bytes): z.writestr(i, content); return
                origin, item = content; i.file_size = item.file_size
                with origin.zip.open(item) as source, z.open(i, 'w') as target: shutil.copyfileobj(source, target, 1 << 20)
            for name, item in launcher.files.items():
                if name == 'Info.plist' or re.search(r'^(_CodeSignature/|embedded\.mobileprovision$)', name): continue
                put(name, (launcher, item), item.external_attr >> 16 & 0o777 or 0o644)
            put('Info.plist', plistlib.dumps(merge_info(launcher.info, game.info), fmt=plistlib.FMT_BINARY))
            for name, item in game.files.items():
                if name == executable or LEFT_OUT.search(name) or name == UNITY + 'UnityFramework': continue
                if name.startswith('interop/') or name == MANIFEST: raise BuildError(f'the game was already modified ({name})')
                if name.lower() in taken: repeated.append(name); continue
                put(name, (game, item), item.external_attr >> 16 & 0o777 or 0o644)
            put(UNITY + 'UnityFramework', prepared, 0o755)
            for name, content in dlls.items(): put('interop/' + name, content)
            put(MANIFEST, json.dumps({'format': 1, 'game_name': game_name, 'game_version': version, 'unity_version': unity, 'original_sha256': hashlib.sha256(original).hexdigest(), 'preparation': preparation}, indent=1).encode())
        partial.replace(output)
    finally: partial.unlink(missing_ok=True)
    if repeated: print("Kept the launcher's version of these files: " + ', '.join(repeated[:8]))
    print(f'Done: {output} ({output.stat().st_size / 1048576:.0f} MB). It still has to be signed before you install it. This file contains your game: do not share it.')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--launcher', required=True, help='FusionCore-iOS.ipa, without a game'); ap.add_argument('--game', required=True, help='your copy of the game (.ipa)'); ap.add_argument('--output', required=True, help='the .ipa to create')
    ap.add_argument('--unity-libs', help="folder or .zip with the UnityEngine.*.dll files for the game's Unity version, to skip the download")
    a = ap.parse_args()
    try: build(a.launcher, a.game, a.output, unity_libs=a.unity_libs)
    except (BuildError, MachOError) as e: sys.exit(f'ERROR: {e}')

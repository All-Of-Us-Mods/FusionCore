"""Local checks without Xcode or game files."""
import sys, plistlib, unittest, tempfile, zipfile, struct, re
from pathlib import Path
from xml.etree import ElementTree as ET
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_ipa as ipa

class Port(unittest.TestCase):
    def test_app(self):
        project = ET.parse(ROOT/'src/App/App.csproj')
        self.assertEqual(project.findtext('.//ApplicationId'), 'com.unityrecomp.fusioncore.ios')
        self.assertEqual(project.findtext('.//AssemblyName'), 'FusionCoreIOS')
        info = plistlib.loads((ROOT/'src/App/Info.plist').read_bytes())
        self.assertEqual(info['CFBundleDisplayName'], 'FusionCore iOS')
        icon = (ROOT/'src/App/Assets.xcassets/AppIcon.appiconset/icon1024.png').read_bytes()
        self.assertEqual(struct.unpack('>II',icon[16:24]), (1024,1024))

    def test_resources(self):
        project = ET.parse(ROOT/'src/App/App.csproj')
        resources = [x.attrib['LogicalName'] for x in project.findall('.//BundleResource')]
        self.assertEqual(len(resources),2)
        self.assertIn('engine/BepInEx-ios.zip',resources)
        self.assertTrue(any(n.startswith('engine/selftest/') for n in resources))
        with zipfile.ZipFile(ROOT/'packages/BepInEx-ios.zip') as z:
            self.assertIsNone(z.testzip())
            self.assertTrue(any(n.endswith('core/BepInEx.Unity.IL2CPP.dll') for n in z.namelist()))
            self.assertFalse(any('/plugins/' in '/'+n and n.endswith('.dll') for n in z.namelist()))
        for f in ['plugins/TestMod.dll','interop/TestGame.dll','interop/Il2Cppmscorlib.dll','interop/UnityEngine.CoreModule.dll']:
            self.assertEqual((ROOT/'packages/selftest'/f).read_bytes()[:2],b'MZ')

    def test_native_names(self):
        native = '\n'.join(p.read_text() for p in (ROOT/'src/Fusion').glob('*') if p.suffix in ['.c','.m','.h'])
        names = re.findall(r'public static partial \S+ (\w+)\(', (ROOT/'src/App/Game/Fusion.cs').read_text())
        self.assertGreaterEqual(len(names),8)
        for name in names: self.assertIn(name+'(',native)

    def test_merge(self):
        a = dict(CFBundleIdentifier='com.unityrecomp.fusioncore.ios',CFBundleExecutable='FusionCoreIOS', MinimumOSVersion='16.0')
        b = dict(CFBundleIdentifier='game',CFBundleExecutable='other', MinimumOSVersion='17.1')
        out = ipa.merge_info(a,b)
        self.assertEqual(out['CFBundleIdentifier'],a['CFBundleIdentifier'])
        self.assertEqual(out['CFBundleExecutable'],a['CFBundleExecutable'])
        self.assertEqual(out['MinimumOSVersion'],'17.1')

    def test_empty_app(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'empty.ipa'
            with zipfile.ZipFile(path,'w') as z:
                z.writestr('Payload/FusionCoreIOS.app/Info.plist', (ROOT/'src/App/Info.plist').read_bytes())
            obj = ipa.Ipa(path)
            try:
                self.assertEqual(obj.info['CFBundleDisplayName'],'FusionCore iOS')
                with self.assertRaises(ipa.BuildError): ipa.check_game(obj)
            finally: obj.zip.close()

if __name__ == '__main__':
    unittest.main(verbosity=2)

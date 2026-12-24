"""Adapted BepInEx + a real mod, on Windows, with the test engine instead of a game (src/SelfTest).

Needs FUSIONCORE_CLANG (NDK clang) and the .NET 11 SDK in FUSIONCORE_DOTNET. Uses the Android package from this repository, or the one in FUSIONCORE_BEPINEX.
"""
import os, pathlib, subprocess, zipfile
import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CLANG = os.environ.get("FUSIONCORE_CLANG")
PACKAGE = pathlib.Path(os.environ.get("FUSIONCORE_BEPINEX") or ROOT.parent / "fusionApp/src/main/assets/BepInEx-arm64.zip")
DOTNET = pathlib.Path(os.environ.get("FUSIONCORE_DOTNET") or ROOT / ".tools/dotnet11/dotnet.exe")
BASH = r"C:\Program Files\Git\bin\bash.exe"
pytestmark = pytest.mark.skipif(not (os.name == "nt" and CLANG and PACKAGE.exists() and DOTNET.exists()), reason="only on Windows, with FUSIONCORE_CLANG and FUSIONCORE_DOTNET")


def run(*command, **extra):
    r = subprocess.run([str(c) for c in command], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                       env={**os.environ, "DOTNET_ROOT": str(DOTNET.parent), "FUSIONCORE_DOTNET": DOTNET.as_posix(), "DOTNET_CLI_TELEMETRY_OPTOUT": "1"}, **extra)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    return r.stdout


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    with zipfile.ZipFile(PACKAGE) as z:
        for n in z.namelist():
            if n.endswith(".dll"):
                destination = ROOT / "out/bepinex-android" / n.split("BepInEx/", 1)[-1]; destination.parent.mkdir(parents=True, exist_ok=True); destination.write_bytes(z.read(n))
    run(BASH, "src/SelfTest/Engine/build_windows.sh", "out/engine-windows"); run(BASH, "src/SelfTest/build.sh")
    run(DOTNET, "build", "src/IosBridge", "-c", "Release", "-v", "q", "-nologo")
    run(DOTNET, "run", "--project", "src/Adapter", "--", PACKAGE, "out/BepInEx-ios.zip")
    run(DOTNET, "build", "tests/EngineRunner", "-c", "Release", "-v", "q", "-nologo")
    return run(DOTNET, "tests/EngineRunner/bin/Release/net11.0/FusionCoreEngineTest.dll", "out/engine-windows/engine.dll", "out/BepInEx-ios.zip", "out/selftest", tmp_path_factory.mktemp("game"))


def test_bepinex_starts_and_loads_the_mod(result):
    assert "START|ok" in result and "Loading [Test mod 1.0.0]" in result and "Test mod finished" in result
    assert [l for l in result.splitlines() if l.startswith("STAGE|")] == ["STAGE|0", "STAGE|1", "STAGE|2"]


def test_every_patch_of_the_mod(result):
    items = [l.split("|") for l in result.splitlines() if l.startswith(("OK|", "FAIL|"))]
    assert len(items) == 10 and not [i for i in items if i[0] == "FAIL"], items


def test_the_iphone_engine_goes_through_the_game_preparation(tmp_path):
    """The same engine.c, built for iOS, with the preparation a game gets: methods in the il2cpp section, runtime in __text."""
    import sys; sys.path[:0] = [str(ROOT / "tests/FakeUnity"), str(ROOT / "tools"), str(ROOT / "tests")]
    import hook_targets
    from build_fake import build as build_fake
    from macho import MachO
    from test_fusion import GAME, HOST, Machine
    raw = build_fake(CLANG, tmp_path, source=ROOT / "src/SelfTest/Engine/engine.c"); names = MachO(raw).exports(); m = Machine(tmp_path, raw, lambda b: hook_targets.prepare(b)[0])
    assert m.call("fusion_check_runtime", *(GAME + names["_" + n] for n in ("il2cpp_init", "il2cpp_runtime_invoke"))) == 0
    for n in ("engine_add", "engine_move", "engine_join", "engine_invoke"): assert m.call("hook", GAME + names["_" + n], HOST, 0), n
    assert m.n == 5


def test_nothing_failed(result):
    assert not [l for l in result.splitlines() if l.startswith(("LOG6|", "LOG7|"))]
    assert "Patch skipped: TestMod.Mod.FromMod" in result

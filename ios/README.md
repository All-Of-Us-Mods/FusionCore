# FusionCore iOS 0.1.2 (experimental)

An iOS port of FusionCore: BepInEx mods for Unity IL2CPP games on ARM64, iOS 16 or later. The interface uses UIKit and .NET 11.

It is not tied to any game: the name and version come from the .ipa you use. Each game may still need its own adjustments. There is no MelonLoader support.

**Status**

- Opens in iDroid and passes the built-in engine test, which runs without a game (checked with 0.1.1; 0.1.2 has the same features with everything renamed to English).
- Not tested yet on a physical iPhone.

This repository contains no game files, and the tools refuse games that still have App Store protection.

## How it works

iOS does not let an app change code in memory, so hooks cannot be written while the game runs, as they are on Android. Here the hook points are added on a PC, before the app is signed:

1. `tools/build_ipa.py` merges your own copy of the game into the app, adds a hook point to the game's functions, and generates the interop assemblies.
2. At runtime, setting a hook only means writing a pointer into data memory (`src/Fusion`).
3. BepInEx runs inside the app, with .NET code interpreted.

One limit follows from this: mods can patch **game methods**, but not .NET code (their own or another mod's). Those patches are skipped with a line in the log.

## Build the app (without a game)

**On GitHub:** open Actions → FusionCore iOS → Run workflow. Leave `idroid` checked for the iDroid compatibility patch. The unsigned `FusionCore-iOS.ipa` and `FusionCore-XCFramework.zip` are stored in a draft release. The workflow uses the `xcode-27` runner and Xcode 27.2.

**On a Mac** with the SDK from `global.json` and Xcode, inside `ios`:

```bash
python3 -B tests/verify.py
bash src/Fusion/build.sh
bash src/SelfTest/Engine/build.sh
IDROID=true bash build.sh
```

## Test the engine

1. Install the app without a game, signed for your device.
2. Tap **Test engine without a game**. It uses a synthetic engine and its own test mod. Look for `RESULT: PASSED`.
3. If it fails, `Test.txt` and `FusionCore.log` are in the app's Documents folder.
4. Close the app completely before opening a game.

## Add a game

You need your own authorized copy of the game as an .ipa without App Store protection, Python 3, and .NET 10 or later. In PowerShell, inside `ios`:

```powershell
python .\tools\build_ipa.py --launcher "$env:USERPROFILE\Downloads\FusionCore-iOS.ipa" --game "C:\path\to\your-game.ipa" --output "$env:USERPROFILE\Desktop\FusionCore-local.ipa"
```

Sign the result and install it. Try **Play without mods** first, then close the app and try **Play with mods**.

**Do not share the resulting .ipa: it contains the game.** Always use the `build_ipa.py` from the same version as the app.

## Mods

- **Import DLLs** copies mods into the app. New mods start off; tap a mod to turn it on or off.
- Importing a DLL with the same name replaces the old one and keeps it on or off.
- Import managed dependencies separately.
- A mod's code runs inside the app. Only use sources you trust.

Logs are in `Documents/Startup.log` and `Documents/FusionCore.log`. **View latest logs** also shows the end of BepInEx's `LogOutput.log` from the last session with mods.

## Folders

| Folder | Contents |
|---|---|
| `src/App` | The iOS app |
| `src/Core` | Files, BepInEx setup and startup log |
| `src/Fusion` | Native hooks and the Unity host (`fusion.framework`) |
| `src/Adapter`, `src/IosBridge` | Adapt the Android BepInEx package to iOS |
| `src/InteropGenerator` | Generates the interop assemblies on the PC |
| `src/SelfTest` | Test engine and test mod |
| `tools` | PC tools (`build_ipa.py` and what it uses) |
| `tests` | Automated tests |
| `packages` | Prebuilt BepInEx and test mod |

## Tests

`python -B tests/verify.py` only needs Python. The rest run on Windows with `pytest`, `lief` and `unicorn`, and skip themselves when something is missing:

| Variable | Points to |
|---|---|
| `FUSIONCORE_CLANG` | `clang` from the Android NDK |
| `FUSIONCORE_IOS_LIBS` | `runtimes/ios-arm64/native` from the `Microsoft.NETCore.App.Runtime.ios-arm64` NuGet package |
| `FUSIONCORE_DOTNET` | `dotnet` from the .NET 11 SDK |

To rebuild `packages/BepInEx-ios.zip` from the Android package in this repository:

```bash
dotnet run --project src/Adapter -- ../fusionApp/src/main/assets/BepInEx-arm64.zip packages/BepInEx-ios.zip
```

## Credits and licenses

- Based on [FusionCore](https://github.com/All-Of-Us-Mods/FusionCore) by All-Of-Us-Mods, from commit [`bf4c69d`](https://github.com/All-Of-Us-Mods/FusionCore/tree/bf4c69d9d4724e4eff058664a5be0a1d9cfd4e61). The app icon is a resized version of the original one. This is an unofficial fork: please do not report iOS problems to the original project.
- The code in this folder is under the same license as the rest of the repository ([GPL-3.0](../LICENSE)).
- `packages/BepInEx-ios.zip` contains FusionCore's build of BepInEx and its libraries (Il2CppInterop, HarmonyX, MonoMod, Cpp2IL and others), which keep their own licenses. The changes made to them are in `src/Adapter`.

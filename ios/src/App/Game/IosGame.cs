using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using FusionCore.Core;

namespace FusionCore.App;

/// <summary>
/// Opens the game bundled in the app, inside this process (iOS has no separate process for an app), and starts BepInEx right
/// after il2cpp_init, at the same point where libfusion does it on Android. One game per app launch: Unity cannot restart.
/// </summary>
static unsafe class IosGame
{
    static GameRuntime? _runtime; static LoadingStages _stages = new();
    /// <summary>Every startup step, on disk: it tells where it stopped even when the app closes by itself.</summary>
    public static StartupTrace? Trace { get; set; }
    public static bool IsOpen { get; private set; }
    public static string? Error { get; private set; }

    public static event Action<Stage>? Progressed;
    /// <summary>null = the mods loaded; text = what went wrong (the game goes on without mods).</summary>
    public static event Action<string?>? Finished;

    /// <summary>null runtime = game without mods. Only returns after Unity takes over the screen.</summary>
    public static void Open(GameInstall game, GameRuntime? runtime, IReadOnlyDictionary<string, string>? extras)
    {
        if (IsOpen) throw new LaunchException("The game was already opened. Close the app (swipe it away from the recent apps) and open it again.");
        if (!Fusion.IsPresent) throw new LaunchException("fusion.framework is not in the app. Install the app again.");
        _runtime = runtime; _stages = new(); Error = null; Fusion.RegisterResolvers(); Trace?.Begin(runtime is null ? "without mods" : "with mods");
        try { OpenGame(game, runtime, extras); }
        catch (Exception e) { Trace?.Failed(e.Message); throw; }
    }

    static void OpenGame(GameInstall game, GameRuntime? runtime, IReadOnlyDictionary<string, string>? extras)
    {
        Progressed?.Invoke(_stages.Advance(LoadingStages.Engine));
        Fusion.fusion_set_callbacks(&OnLog, &OnStage, &OnMessage);
        var r = Fusion.fusioncore_unity_load(game.Framework); AppLog.Write($"UnityFramework: {r}, prepared functions: {Fusion.fusion_hookable_count()}");
        if (r is 1 or 2 && runtime is null) r = 0; // without mods the preparation is not needed
        if (r != 0) throw new LaunchException(r switch
        {
            1 => "The game in this app was not prepared for mods. Build the .ipa again with build_ipa.",
            2 => "The game was prepared by another version of build_ipa. Build the .ipa again.",
            11 => "The iPhone refused UnityFramework. This is almost always the signature: sign the whole .ipa again, with every framework.",
            _ => $"Could not load the game engine (code {r}).",
        });
        Trace?.Step($"UnityFramework loaded ({Fusion.fusion_hookable_count()} prepared functions)");
        if (runtime is not null)
        {
            if (File.Exists(Path.Combine(game.BundleDir, GameInstall.ManifestName))) // the test engine has none
            {
                var preparation = GamePreparation.Read(game.BundleDir); AppLog.Write("Game preparation: " + preparation.Text);
                foreach (var problem in preparation.Problems) AppLog.Write("Game preparation, warning: " + problem);
            }
            ModEngine.Prepare(runtime, game, Path.GetTempPath(), extras); Trace?.Step("BepInEx environment ready");
        }
        IsOpen = true;
        r = Fusion.fusioncore_unity_run(game.Framework, runtime is null ? null : &AfterIl2cppInit);
        if (r != 0)
        {
            IsOpen = false; // codes 20 to 25: Unity has not started yet, so you can try again, with or without mods, without closing the app
            AppLog.Write($"fusioncore_unity_run: code {r}. {Fusion.LastFailure}");
            throw new LaunchException(r switch
            {
                20 => "The game engine was not loaded (code 20). Close the app and open it again.",
                21 => "The game in this app has no il2cpp_init function (code 21). This game file does not work with mods.",
                22 or 25 => $"Mods cannot start in this game (code {r}).\n\n{Fusion.LastFailure}\n\nBuild the .ipa again with this version of build_ipa. You can still play without mods.",
                23 or 24 => $"UnityFramework opened but did not return the engine (code {r}).",
                _ => $"The game engine did not open (code {r}).",
            });
        }
        if (runtime is null) { Trace?.Finished(); Finished?.Invoke(null); }
    }

    [UnmanagedCallersOnly(CallConvs = [typeof(CallConvCdecl)])]
    static void AfterIl2cppInit()
    {
        try
        {
            var error = ModEngine.Start(_runtime!, t => Trace?.Step(t)); var (installed, refused) = Fusion.Hooks;
            AppLog.Write($"BepInEx: started={error is null}, hooks set {installed}, refused {refused}" + (refused > 0 ? "; last: " + Fusion.LastFailure : ""));
            if (error is null) { Trace?.Step("BepInEx started, waiting for the first scene"); return; }
            AppLog.Write("BepInEx, report: " + ModEngine.ErrorDetails(_runtime!)); Failed(error);
        }
        catch (Exception e) { AppLog.Write("BepInEx: " + e); Failed($"{e.GetType().Name}: {e.Message}"); }
    }

    static void Failed(string reason) { Error = reason; Trace?.Failed(reason); AppLog.Write("Mods not loaded: " + reason); Finished?.Invoke(reason); }

    // These three are called from native code: an exception escaping from here would close the app.
    [UnmanagedCallersOnly(CallConvs = [typeof(CallConvCdecl)])]
    static void OnLog(int level, byte* text)
    {
        try
        {
            if (level < 5) return; var t = Marshal.PtrToStringUTF8((nint)text) ?? ""; AppLog.Write("Fusion: " + t);
            if (level == 5 && (t.StartsWith("il2cpp_init:", StringComparison.Ordinal) || t.StartsWith("Unity:", StringComparison.Ordinal))) Trace?.Step(t);
        }
        catch { }
    }

    [UnmanagedCallersOnly(CallConvs = [typeof(CallConvCdecl)])]
    static void OnStage(byte stage) { try { if (stage == 2 && Error is null) { Trace?.Finished(); Progressed?.Invoke(_stages.Advance(LoadingStages.Ready)); Finished?.Invoke(null); } } catch (Exception e) { AppLog.Write(e.Message); } }

    [UnmanagedCallersOnly(CallConvs = [typeof(CallConvCdecl)])]
    static void OnMessage(byte* text){ try { var t = Marshal.PtrToStringUTF8((nint)text) ?? ""; Trace?.Step("BepInEx: " + t); Progressed?.Invoke(_stages.FromBepInEx(t)); } catch (Exception e) { AppLog.Write(e.Message); } }
}

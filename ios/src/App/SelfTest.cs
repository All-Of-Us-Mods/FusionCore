using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;
using FusionCore.Core;
using Foundation;

namespace FusionCore.App;

/// <summary>
/// Tests the mod system: BepInEx starts on this device with the test engine instead of a game and loads a mod that applies
/// real patches. It tells whether the device and the signature let mods run, without needing a game.
/// </summary>
sealed partial class MainScreen
{
    static string TestFramework => Path.Combine(AppPaths.BundlePath, "Frameworks", "TestEngine.framework");

    async Task<string> RunSelfTest()
    {
        var runtime = new GameRuntime(Path.Combine(AppPaths.Support, "SelfTest")); var t = new StringBuilder(); string? error = "the engine did not answer"; var clock = System.Diagnostics.Stopwatch.StartNew();
        try
        {
            if (Directory.Exists(runtime.Directory)) Directory.Delete(runtime.Directory, true);
            var game = new GameInstall(TestFramework, AppPaths.BundlePath, "test", "2022.3.44f1", AppPaths.Engine("selftest/interop"), "");
            await Task.Run(() => { runtime.InstallCore(AppPaths.Engine("BepInEx-ios.zip")); runtime.Configure(game, unityLog: false); foreach (var dll in Directory.GetFiles(AppPaths.Engine("selftest/plugins"), "*.dll")) File.Copy(dll, Path.Combine(runtime.Plugins, Path.GetFileName(dll)), true); });
            void OnFinished(string? e) => error = e; IosGame.Finished += OnFinished;
            try { IosGame.Open(game, runtime, null); } finally { IosGame.Finished -= OnFinished; }
        }
        catch (Exception e) { error = $"{e.GetType().Name}: {e.Message}"; AppLog.Write("Engine test: " + e); }
        var items = SelfTestItem.Read(runtime); var failures = items.Count(i => i.Status == "FAIL"); var passed = items.Count(i => i.Status == "OK"); var success = error is null && failures == 0 && passed >= 10;
        t.AppendLine(success ? "RESULT: PASSED" : "RESULT: FAILED").AppendLine($"{passed} of {passed + failures} checks passed in {clock.Elapsed.TotalSeconds:0.0} s"); if (error is not null) t.AppendLine("Error: " + error); t.AppendLine();
        foreach (var i in items) t.AppendLine(i.Status switch { "MEASURE" => $"[measure] {i.Name}: {i.Actual}", "OK" => $"[ok] {i.Name}", _ => $"[FAILED] {i.Name}: got {i.Actual}, expected {i.Expected}" });
        t.AppendLine().AppendLine($"{RuntimeInformation.FrameworkDescription}, {RuntimeInformation.RuntimeIdentifier}").AppendLine($"iOS {UIDevice.CurrentDevice.SystemVersion}, {NSProcessInfo.ProcessInfo.ProcessorCount} cores, {NSProcessInfo.ProcessInfo.PhysicalMemory / 1048576} MB of memory")
            .AppendLine($"Dynamic code: {(RuntimeFeature.IsDynamicCodeSupported ? "yes" : "no")}, compiled at runtime: {(RuntimeFeature.IsDynamicCodeCompiled ? "yes" : "no (interpreted)")}").AppendLine($"Functions with a hook point: {(Fusion.IsPresent ? Fusion.fusion_hookable_count() : 0)}");
        if (!success && File.Exists(runtime.LogFile)) t.AppendLine().AppendLine("---- LogOutput.log").Append(Tail(runtime.LogFile, 12000));
        var text = t.ToString(); AppLog.Write("Engine test: " + text.Split('\n')[0]); return text;
    }

}

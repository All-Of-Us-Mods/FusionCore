using System.Reflection;
using System.Runtime.Loader;

namespace FusionCore.Core;

/// <summary>Starts BepInEx inside this process, like libfusion does on Android right after il2cpp_init.</summary>
public static unsafe class ModEngine
{
    static readonly HashSet<string> LoadedCores = [];

    static string ErrorFile(GameRuntime p) => Path.Combine(p.BepInEx, "startup-error.log");

    /// <summary>Variables and DLL folder. Call this before the game starts.</summary>
    public static void Prepare(GameRuntime runtime, GameInstall game, string temp, IReadOnlyDictionary<string, string>? extras)
    {
        foreach (var (name, value) in runtime.Environment(game, runtime.Directory, temp).Concat(extras ?? new Dictionary<string, string>())) Environment.SetEnvironmentVariable(name, value);
        Environment.SetEnvironmentVariable("BEPINEX_PRELOADER_LOG", ErrorFile(runtime)); File.Delete(ErrorFile(runtime));
        if (!LoadedCores.Add(runtime.Core)) return;
        AssemblyLoadContext.Default.Resolving += (context, name) => Path.Combine(runtime.Core, name.Name + ".dll") is var dll && File.Exists(dll) ? context.LoadFromAssemblyPath(dll) : null;
    }

    /// <summary>The full report BepInEx leaves when it fails to start.</summary>
    public static string ErrorDetails(GameRuntime runtime) { try { return File.Exists(ErrorFile(runtime)) ? File.ReadAllText(ErrorFile(runtime)) : ""; } catch (IOException e) { return e.Message; } }

    /// <summary>null = BepInEx started; plugins load later, when the game changes scene. `step` receives each step already done.</summary>
    public static string? Start(GameRuntime runtime, Action<string>? step = null)
    {
        step?.Invoke("BepInEx: opening the DLLs");
        var bepinex = Assembly.LoadFrom(Path.Combine(runtime.Core, "BepInEx.Unity.IL2CPP.dll"));
        var start = bepinex.GetType("BepInEx.Unity.IL2CPP.FusionCoreEntrypoint", true)!.GetMethod("Start", BindingFlags.Public | BindingFlags.Static)!;
        step?.Invoke("BepInEx: DLLs open, starting");
        ((delegate* unmanaged[Cdecl]<void*, void>)start.MethodHandle.GetFunctionPointer())(null);
        return File.Exists(ErrorFile(runtime)) ? File.ReadLines(ErrorFile(runtime)).FirstOrDefault() ?? "error without a description" : null;
    }
}

/// <summary>Result from the test mod (src/SelfTest/TestMod), which runs on the test engine instead of a game.</summary>
public sealed record SelfTestItem(string Status, string Name, string Actual, string Expected)
{
    public static List<SelfTestItem> Read(GameRuntime runtime)
    {
        var file = Path.Combine(runtime.BepInEx, "selftest-results.txt");
        return File.Exists(file) ? [.. File.ReadLines(file).Select(l => l.Split('|')).Where(p => p.Length == 4).Select(p => new SelfTestItem(p[0], p[1], p[2], p[3]))] : [];
    }
}

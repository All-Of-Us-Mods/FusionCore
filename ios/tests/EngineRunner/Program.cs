using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Runtime.Loader;
using FusionCore.Core;

// FusionCoreEngineTest engine.dll BepInEx-ios.zip selftest-folder work-folder
unsafe
{
    var engine = NativeLibrary.Load(Path.GetFullPath(args[0]));
    AssemblyLoadContext.Default.ResolvingUnmanagedDll += (_, name) => name is "fusion" or "GameAssembly" or "libil2cpp" or "libil2cpp.so" ? engine : 0;
    ((delegate* unmanaged[Cdecl]<void*, void*, void*, void>)NativeLibrary.GetExport(engine, "fusion_set_callbacks"))((delegate* unmanaged[Cdecl]<int, byte*, void>)&Output.Log, (delegate* unmanaged[Cdecl]<byte, void>)&Output.Stage, (delegate* unmanaged[Cdecl]<byte*, void>)&Output.Message);
    var runtime = new GameRuntime(Path.GetFullPath(args[3])); runtime.InstallCore(args[1]);
    // The binary is only read for its hash; the engine is already loaded.
    var game = new GameInstall(Path.Combine(Path.GetFullPath(args[3]), "TestEngine.framework"), Path.GetFullPath(args[3]), "test", "2022.3.44f1", Path.Combine(Path.GetFullPath(args[2]), "interop"), "");
    Directory.CreateDirectory(game.Framework); File.Copy(args[0], game.Binary, true);
    runtime.Configure(game, unityLog: false); // the test engine has no Unity log
    foreach (var dll in Directory.GetFiles(Path.Combine(args[2], "plugins"))) File.Copy(dll, Path.Combine(runtime.Plugins, Path.GetFileName(dll)), true);
    ModEngine.Prepare(runtime, game, Path.GetTempPath(), null);
    Console.WriteLine("START|" + (ModEngine.Start(runtime) ?? "ok"));
    ((delegate* unmanaged[Cdecl]<void>)NativeLibrary.GetExport(engine, "engine_change_scene"))();
    foreach (var i in SelfTestItem.Read(runtime)) Console.WriteLine($"{i.Status}|{i.Name}|{i.Actual}|{i.Expected}");
}

static unsafe class Output
{
    [UnmanagedCallersOnly(CallConvs = [typeof(CallConvCdecl)])] public static void Log(int level, byte* t) => Console.WriteLine($"LOG{level}|{Marshal.PtrToStringUTF8((nint)t)}");
    [UnmanagedCallersOnly(CallConvs = [typeof(CallConvCdecl)])] public static void Stage(byte e) => Console.WriteLine($"STAGE|{e}");
    [UnmanagedCallersOnly(CallConvs = [typeof(CallConvCdecl)])] public static void Message(byte* t) => Console.WriteLine($"MESSAGE|{Marshal.PtrToStringUTF8((nint)t)}");
}

using System.Runtime.InteropServices;
using System.Runtime.Loader;

namespace FusionCore.App;

/// <summary>fusion.framework (src/Fusion): the same names as the Android libfusion for BepInEx, plus what the app uses.</summary>
static unsafe partial class Fusion
{
    [LibraryImport("fusion", StringMarshalling = StringMarshalling.Utf8)] public static partial int fusioncore_unity_load(string framework);
    [LibraryImport("fusion", StringMarshalling = StringMarshalling.Utf8)] public static partial int fusioncore_unity_run(string framework, delegate* unmanaged[Cdecl]<void> afterInit);
    [LibraryImport("fusion")] public static partial nint fusioncore_unity_library();
    [LibraryImport("fusion")] public static partial void fusioncore_unity_lifecycle(int lifecycleEvent);
    [LibraryImport("fusion")] public static partial int fusion_attach(nint image);
    [LibraryImport("fusion")] public static partial uint fusion_hookable_count();
    [LibraryImport("fusion")] private static partial byte* fusion_last_failure();
    [LibraryImport("fusion")] private static partial void fusion_hook_stats(uint* installed, uint* refused);
    [LibraryImport("fusion")] public static partial void fusion_set_callbacks(delegate* unmanaged[Cdecl]<int, byte*, void> log, delegate* unmanaged[Cdecl]<byte, void> stage, delegate* unmanaged[Cdecl]<byte*, void> message);
    [LibraryImport("fusion")] public static partial nint hook(nint target, nint detour, [MarshalAs(UnmanagedType.I1)] bool returnBuffer);
    [LibraryImport("fusion")] public static partial void unhook(nint target);

    /// <summary>Why the last hook was refused: address, section and reason. Empty = none was.</summary>
    public static string LastFailure => Marshal.PtrToStringUTF8((nint)fusion_last_failure()) ?? "";
    public static (uint Installed, uint Refused) Hooks { get { uint a, b; fusion_hook_stats(&a, &b); return (a, b); } }

    static string LibraryPath => Path.Combine(AppPaths.BundlePath, "Frameworks", "fusion.framework", "fusion");
    public static bool IsPresent => File.Exists(LibraryPath);

    static bool _registered;
    /// <summary>The BepInEx DLLs ask for "fusion" and "libil2cpp.so"; on iOS both are frameworks inside the app.</summary>
    public static void RegisterResolvers()
    {
        if (_registered) return; _registered = true;
        AssemblyLoadContext.Default.ResolvingUnmanagedDll += (_, name) => Resolve(name);
        NativeLibrary.SetDllImportResolver(typeof(Fusion).Assembly, (name, _, _) => Resolve(name));
    }
    static nint Resolve(string name) => name switch
    {
        "fusion" or "libfusion" or "libfusion.so" => NativeLibrary.TryLoad(LibraryPath, out var h) ? h : 0,
        "GameAssembly" or "libil2cpp" or "libil2cpp.so" => fusioncore_unity_library(),
        _ => 0,
    };
}

using System.Reflection;
using System.Runtime.InteropServices;

namespace FusionCore.Ios;

/// <summary>Called by the BepInEx DLLs after the Adapter. Everything here talks to the iOS libfusion (src/Fusion).</summary>
public static partial class Bridge
{
    static readonly List<string> _ignored = [];

    /// <summary>Hooks on .NET's own methods that a mod asked for and iOS does not allow (written to the log).</summary>
    public static IReadOnlyList<string> SkippedPatches { get { lock (_ignored) return [.. _ignored]; } }

    [LibraryImport("fusion")] private static partial nint fusion_code_view(nint address, int length);
    [LibraryImport("fusion", StringMarshalling = StringMarshalling.Utf8)] private static partial void write_log_level(int level, string text);

    /// <summary>Game code as it was before the preparation (tools/instrument.py), for the Il2CppInterop searches.</summary>
    public static nint OriginalCode(nint address, int length) => fusion_code_view(address, length);

    public static nint Exported(string name) => NativeLibrary.GetExport(NativeLibrary.Load("fusion", typeof(Bridge).Assembly, null), name);

    public static MethodBase ManagedPatch(MethodBase original)
    {
        var name = $"{original.DeclaringType?.FullName}.{original.Name}";
        lock (_ignored) { if (_ignored.Contains(name)) return original; _ignored.Add(name); }
        try { write_log_level(5, $"[iOS] Patch skipped: {name} is .NET code, and iOS only allows patches on game methods."); }
        catch (Exception e) when (e is DllNotFoundException or EntryPointNotFoundException) { }
        return original;
    }
}

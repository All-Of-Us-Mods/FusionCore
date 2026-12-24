using System.IO.Compression;
using System.Security.Cryptography;


namespace FusionCore.Core;

public sealed class LaunchException(string message) : Exception(message);

public sealed class GameRuntime(string gameDir)
{
    private const string CoreStamp = ".fusioncore-core";
    public string Directory { get; } = gameDir;
    public string BepInEx => Path.Combine(Directory, "BepInEx");
    public string Plugins => Path.Combine(BepInEx, "plugins");
    public string Patchers => Path.Combine(BepInEx, "patchers");
    public string Config => Path.Combine(BepInEx, "config");
    public string Core => Path.Combine(BepInEx, "core");
    public string LogFile => Path.Combine(BepInEx, "LogOutput.log");

    /// <summary>Installs or replaces BepInEx/core when the app's package changes. Plugins and config stay as they are.</summary>
    public bool InstallCore(string zipPath)
    {
        string hash; using (var s = File.OpenRead(zipPath)) hash = Convert.ToHexString(SHA256.HashData(s));
        var stamp = Path.Combine(BepInEx, CoreStamp);
        if (File.Exists(stamp) && File.ReadAllText(stamp) == hash && File.Exists(Path.Combine(Core, "BepInEx.Unity.IL2CPP.dll"))) return false;
        if (File.Exists(stamp)) File.Delete(stamp); // only valid again at the end
        FileUtil.DeleteDirectory(Core);
        using var zip = ZipFile.OpenRead(zipPath);
        foreach (var entry in zip.Entries)
        {
            var name = entry.FullName.Replace('\\', '/');
            if (name.StartsWith("BepInEx/", StringComparison.Ordinal)) name = name["BepInEx/".Length..];
            if (name.EndsWith('/') || name.Length == 0) continue;
            var target = Path.GetFullPath(Path.Combine(BepInEx, name));
            if (!FileUtil.IsInside(target, BepInEx)) throw new InvalidDataException("Invalid path in the BepInEx package.");
            if (!name.StartsWith("core/", StringComparison.Ordinal) && File.Exists(target)) continue; // the user's config
            System.IO.Directory.CreateDirectory(Path.GetDirectoryName(target)!); entry.ExtractToFile(target, true);
        }
        foreach (var dir in new[] { Plugins, Patchers, Config }) System.IO.Directory.CreateDirectory(dir);
        File.WriteAllText(stamp, hash);
        return true;
    }

    /// <summary>
    /// The interop comes ready in the app (it cannot be generated on an iPhone: there is not enough memory and the game binary is already
    /// prepared), and the app path changes with every install, so BepInEx.cfg is always checked.
    /// </summary>
    public void Configure(GameInstall game, bool unityLog = true)
    {
        var cfg = Path.Combine(Config, "BepInEx.cfg");
        foreach (var (key, value) in new[] { ("UpdateInteropAssemblies", "false"), ("IL2CPPInteropAssembliesPath", Path.GetDirectoryName(game.InteropDir)!), ("ScanMethodRefs", "false"), ("DumpDummyAssemblies", "false") })
            LoaderFiles.SetValue(cfg, "IL2CPP", key, value, onlyIfPresent: false);
        LoaderFiles.SetValue(cfg, "Logging.Console", "Enabled", "false", onlyIfPresent: false);
        LoaderFiles.SetValue(cfg, "Logging", "UnityLogListening", "false", onlyIfPresent: false);
    }

    /// <summary>The same variables the Android libfusion sets before BepInEx.</summary>
    public IReadOnlyDictionary<string, string> Environment(GameInstall game, string appData, string temp) => new Dictionary<string, string>
    {
        ["BEPINEX_GAME_ASSEMBLY_PATH"] = game.Binary,
        ["FUSION_GAME_BINARY"] = game.Binary,
        ["FUSION_BEPINEX_PATH"] = BepInEx,
        ["FUSION_GAME_DATA_DIR"] = Path.Combine(game.BundleDir, "Data"),
        ["FUSION_APP_DATA_DIR"] = appData,
        ["FUSION_UNITY_VERSION"] = game.UnityVersion,
        ["STAR_DATA_PATH"] = Directory,
        ["HOME"] = appData,
        ["TMPDIR"] = temp,
    };
}

using System.Text.Json;

namespace FusionCore.Core;

/// <summary>
/// The game bundled in the app. iOS does not let an app read another one, so tools/build_ipa.py merges the user's own game
/// into the app before signing and leaves fusioncore-game.json describing what it added.
/// </summary>
public sealed record GameInstall(string Framework, string BundleDir, string GameVersion, string UnityVersion, string InteropDir, string MetadataFile, string Name = "Game")
{
    /// <summary>The binary has the framework's name, without the extension.</summary>
    public string Binary => Path.Combine(Framework, Path.GetFileNameWithoutExtension(Framework));
    public const string ManifestName = "fusioncore-game.json";

    public static (GameInstall? Game, string Problem) Find(string bundleDir)
    {
        var manifest = Path.Combine(bundleDir, ManifestName);
        if (!File.Exists(manifest)) return (null, "No game in this app yet. Build the .ipa with your game on a PC (build_ipa) and install it again.");
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(manifest)); var r = doc.RootElement;
            if (r.GetProperty("format").GetInt32() != 1) return (null, "This app was built by a different version of build_ipa.");
            var game = new GameInstall(Path.Combine(bundleDir, "Frameworks", "UnityFramework.framework"), bundleDir, r.GetProperty("game_version").GetString()!,
                r.GetProperty("unity_version").GetString()!, Path.Combine(bundleDir, "interop"), Path.Combine(bundleDir, "Data", "Managed", "Metadata", "global-metadata.dat"),
                r.TryGetProperty("game_name", out var name) && name.GetString() is { Length: > 0 } n ? n : "Game");
            if (!Directory.Exists(game.Framework) || !File.Exists(game.MetadataFile)) return (null, "The game files inside the app are incomplete. Build the .ipa again.");
            if (!Directory.Exists(game.InteropDir) || !Directory.EnumerateFiles(game.InteropDir, "*.dll").Any()) return (null, "The .ipa was built without the interop files. Build it again on the PC.");
            return (game, "");
        }
        catch (Exception e) when (e is JsonException or KeyNotFoundException or InvalidOperationException or FormatException or IOException) { return (null, "The " + ManifestName + " file in the app is damaged. Build the .ipa again."); }
    }
}

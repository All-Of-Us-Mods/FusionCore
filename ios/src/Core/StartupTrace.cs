using System.Globalization;
using System.Text.Json;

namespace FusionCore.Core;

/// <summary>
/// The steps of a game launch, written to disk one by one. If the app closes midway (a native crash leaves no time to report it),
/// the next launch reads the last finished step from here.
/// </summary>
public sealed class StartupTrace(string file)
{
    const string EndTag = "END", FailedTag = "FAILED", StartTag = "START", StepTag = "STEP";
    readonly object _gate = new(); bool _open; string? _last;

    /// <summary>The last step recorded in this launch.</summary>
    public string? Last { get { lock (_gate) return _last; } }

    public void Begin(string mode) { lock (_gate) { _open = true; _last = null; Append(StartTag, mode, restart: true); } }
    public void Step(string text) { lock (_gate) if (_open && text != _last) { _last = text; Append(StepTag, text); } }
    public void Failed(string reason) { lock (_gate) if (_open) { _open = false; Append(FailedTag, reason); } }
    public void Finished() { lock (_gate) if (_open) { _open = false; Append(EndTag, ""); } }

    void Append(string kind, string text, bool restart = false)
    {
        var line = $"{DateTime.Now.ToString("HH:mm:ss.fff", CultureInfo.InvariantCulture)}|{kind}|{text.ReplaceLineEndings(" ")}\n";
        // Diagnostics must never stop the game from opening.
        try { if (restart) File.WriteAllText(file, line); else File.AppendAllText(file, line); } catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
    }

    /// <summary>Interrupted = it neither reached the menu nor reported a failure: the app closed midway.</summary>
    public sealed record Summary(string Mode, string LastStep, string? Failed, bool Interrupted, IReadOnlyList<string> Lines);

    /// <summary>null = the game was never opened (or the file cannot be read).</summary>
    public static Summary? Read(string file)
    {
        string[] lines; try { lines = File.Exists(file) ? File.ReadAllLines(file) : []; } catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return null; }
        var parts = lines.Select(l => l.Split('|', 3)).Where(p => p.Length == 3).ToList();
        if (parts.Count == 0 || parts[0][1] != StartTag) return null;
        var failure = parts.LastOrDefault(p => p[1] == FailedTag)?[2];
        return new(parts[0][2], parts.LastOrDefault(p => p[1] == StepTag)?[2] ?? "no step finished", failure, failure is null && parts[^1][1] != EndTag, lines);
    }
}

/// <summary>What tools/build_ipa.py recorded about the game preparation: how many functions, and where each BepInEx target is.</summary>
public sealed record GamePreparation(string Text, IReadOnlyList<string> Problems)
{
    public static GamePreparation Read(string bundleDir)
    {
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(Path.Combine(bundleDir, GameInstall.ManifestName)));
            if (!doc.RootElement.TryGetProperty("preparation", out var p)) return new("the app was built by an older build_ipa, without the list of BepInEx targets", ["no target list"]);
            var targets = p.GetProperty("targets").EnumerateObject().Select(a => (a.Name, Rva: a.Value.GetProperty("rva").GetString(), Section: a.Value.GetProperty("section").GetString(), Problem: a.Value.GetProperty("problem").GetString())).ToList();
            var text = $"{p.GetProperty("functions").GetInt32()} functions, {p.GetProperty("extras").GetInt32()} from the runtime; " + string.Join(", ", targets.Select(a => $"{a.Name}={a.Rva ?? "?"} {a.Section}{(a.Problem is null ? "" : " NO HOOK")}"));
            return new(text, [.. targets.Where(a => a.Problem is not null).Select(a => $"{a.Name}: {a.Problem}")]);
        }
        catch (Exception e) when (e is IOException or JsonException or KeyNotFoundException or InvalidOperationException or FormatException) { return new("could not read how the game was prepared: " + e.Message, ["unreadable preparation"]); }
    }
}

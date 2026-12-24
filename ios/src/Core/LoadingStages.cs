namespace FusionCore.Core;

public readonly record struct Stage(string Text, string? Detail, double From, double To);

/// <summary>Turns BepInEx messages into loading screen stages, with the ring progress (GameLoadingView on Android).</summary>
public sealed class LoadingStages
{
    int _mods; double _reached;

    public static readonly Stage Initial = new("Preparing the game", null, 0, 0.12), Engine = new("Starting the game engine", null, 0.12, 0.50), Ready = new("All ready", null, 1, 1);

    public Stage FromBepInEx(string m)
    {
        var e = m switch
        {
            _ when m.StartsWith("Running Preloader", StringComparison.Ordinal) => new Stage("Preparing mods", null, 0.50, 0.70),
            _ when m.StartsWith("Initialized Chainloader", StringComparison.Ordinal) => new Stage("Opening the game", null, 0.72, 0.80),
            _ when m.StartsWith("Running Chainloader", StringComparison.Ordinal) => new Stage("Loading mods", null, 0.78, 0.86),
            _ when m.StartsWith("Loading ", StringComparison.Ordinal) => new Stage("Loading mods", m[8..], 0.98 - 0.14 * Math.Pow(0.7, _mods++), 0.985),
            _ => new Stage(m, null, 0, 0),
        };
        return Advance(e);
    }

    /// <summary>The ring never goes back.</summary>
    public Stage Advance(Stage e) { _reached = Math.Max(_reached, e.From); return e with { From = _reached, To = Math.Max(e.To, _reached) }; }
}

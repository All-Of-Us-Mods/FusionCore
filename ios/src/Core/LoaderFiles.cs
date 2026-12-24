using System.Text;
namespace FusionCore.Core;
internal static class LoaderFiles
{
    internal static bool SetValue(string cfg, string section, string key, string value, bool onlyIfPresent)
    {
        var exists = File.Exists(cfg);
        if (!exists && onlyIfPresent) return false;
        var text = exists ? File.ReadAllText(cfg) : "";
        var eol = text.Contains("\r\n") ? "\r\n" : (exists ? "\n" : "\r\n");
        var lines = text.Length == 0 ? new List<string>() : text.Split('\n').Select(l => l.TrimEnd('\r')).ToList();
        if (lines.Count > 0 && lines[^1].Length == 0) lines.RemoveAt(lines.Count - 1);
        var wanted = $"{key} = {value}";
        string? current = null;
        var sectionEnd = -1;
        for (var i = 0; i < lines.Count; i++)
        {
            var line = lines[i].Trim();
            if (line.StartsWith('[') && line.EndsWith(']'))
            {
                if (string.Equals(section, current, StringComparison.OrdinalIgnoreCase)) break;
                current = line[1..^1].Trim();
                if (string.Equals(section, current, StringComparison.OrdinalIgnoreCase)) sectionEnd = i + 1;
                continue;
            }
            if (!string.Equals(section, current, StringComparison.OrdinalIgnoreCase)) continue;
            sectionEnd = i + 1;
            if (line.StartsWith('#')) continue;
            var eq = line.IndexOf('=');
            if (eq > 0 && line[..eq].Trim() == key)
            {
                var old = line[(eq + 1)..].Trim();
                if (old == value || (onlyIfPresent && old.Length == 0)) return false;
                lines[i] = wanted;
                Write(cfg, lines, eol);
                return true;
            }
        }
        if (onlyIfPresent) return false;
        if (sectionEnd < 0)
        {
            if (lines.Count > 0 && lines[^1].Trim().Length > 0) lines.Add("");
            lines.Add($"[{section}]");
            lines.Add(wanted);
        }
        else lines.Insert(sectionEnd, wanted);
        Write(cfg, lines, eol);
        return true;
    }

    private static void Write(string cfg, List<string> lines, string eol)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(cfg)!);
        var sb = new StringBuilder();
        foreach (var l in lines) sb.Append(l).Append(eol);
        File.WriteAllText(cfg + ".tmp", sb.ToString(), new UTF8Encoding(false));
        File.Move(cfg + ".tmp", cfg, overwrite: true);
    }
}

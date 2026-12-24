using CoreGraphics;
using FusionCore.Core;
using Foundation;
using System.Reflection;
using System.Text;
using UniformTypeIdentifiers;

namespace FusionCore.App;

static class AppPaths
{
    public static string BundlePath => NSBundle.MainBundle.BundlePath;
    public static string Engine(string name) => Path.Combine(BundlePath, "engine", name);
    public static readonly string Support = Path.Combine(
        NSFileManager.DefaultManager.GetUrls(NSSearchPathDirectory.ApplicationSupportDirectory, NSSearchPathDomain.User)[0].Path!, "FusionCore");
    public static readonly string Docs = NSFileManager.DefaultManager.GetUrls(NSSearchPathDirectory.DocumentDirectory, NSSearchPathDomain.User)[0].Path!;
}

static class AppLog
{
    static readonly object Gate = new();
    public static readonly string LogPath = Path.Combine(AppPaths.Docs, "FusionCore.log");
    public static void Write(string text)
    {
        lock (Gate)
        {
            try
            {
                if (File.Exists(LogPath) && new FileInfo(LogPath).Length > 1048576)
                    File.Move(LogPath, LogPath + ".1", true);
                File.AppendAllText(LogPath, $"{DateTime.Now:O} {text}\n");
            }
            catch (Exception e) { Console.WriteLine(e.Message); }
        }
    }
}

sealed partial class MainScreen : UIViewController
{
    readonly UIScrollView panel = new();
    readonly List<(UIView v, int height)> rows = new();
    readonly string mods = Path.Combine(AppPaths.Support, "Mods");
    readonly string tracePath = Path.Combine(AppPaths.Docs, "Startup.log");
    readonly GameRuntime engine = new(Path.Combine(AppPaths.Support, "Game"));
    readonly UITextView output = new() { Editable = false, TextColor = UIColor.White,
        BackgroundColor = UIColor.SecondarySystemBackground, Font = UIFont.SystemFontOfSize(14) };
    bool busy;
    public override void ViewDidLoad()
    {
        base.ViewDidLoad();
        View!.BackgroundColor = UIColor.Black;
        panel.ContentInsetAdjustmentBehavior = UIScrollViewContentInsetAdjustmentBehavior.Never;
        View.AddSubview(panel);
        Directory.CreateDirectory(mods);
        IosGame.Finished += ShowResult;
        Redraw();
        Logs(false);
    }

    void ShowResult(string? error)
    {
        AppLog.Write(error ?? "Startup finished");
        if (error != null) BeginInvokeOnMainThread(() => output.Text = error);
    }

    void AddRow(UIView v, int height)
    {
        rows.Add((v, height));
        panel.AddSubview(v);
    }

    void AddText(string s, int size, int height) => AddRow(new UILabel {
        Text = s, Lines = 0, TextColor = UIColor.White, Font = UIFont.SystemFontOfSize(size)!
    }, height);

    void AddButton(string name, Action action, bool primary = false)
    {
        var b = new UIButton(UIButtonType.System);
        b.SetTitle(name, UIControlState.Normal);
        b.BackgroundColor = primary ? UIColor.SystemTeal : UIColor.SecondarySystemBackground;
        b.SetTitleColor(primary ? UIColor.Black : UIColor.White, UIControlState.Normal);
        b.Layer.CornerRadius = 12;
        b.TouchUpInside += (_, _) => {
            if (busy) return;
            try { action(); } catch (Exception e) { ShowFailure(e); }
        };
        AddRow(b, 48);
    }

    void ShowFailure(Exception e) { AppLog.Write(e.ToString()); output.Text = e.Message; }
    public void Resumed() { if (!busy && !IosGame.IsOpen && IsViewLoaded) Redraw(); }

    void Redraw()
    {
        foreach (var (v, _) in rows) v.RemoveFromSuperview();
        rows.Clear();
        AddText("FusionCore   /   iOS", 28, 42);
        var (game, notice) = GameInstall.Find(AppPaths.BundlePath);
        AddText(game == null ? notice : $"{game.Name} {game.GameVersion}  ·  Unity {game.UnityVersion}", 15, 66);
        if (game != null)
        {
            AddButton("Play with mods", () => Open(game, true), true);
            AddButton("Play without mods", () => Open(game, false));
        }
        AddButton("Test engine without a game", RunTest, game == null);
        AddText("Local mods", 21, 32);
        AddText("Only import DLLs you trust. Tap a mod to turn it on or off.", 14, 52);
        AddButton("Import DLLs", PickDlls);
        foreach (var f in Directory.GetFiles(mods).OrderBy(x => x))
        {
            bool enabled = f.EndsWith(".dll", StringComparison.OrdinalIgnoreCase);
            if (!enabled && !f.EndsWith(".dll.off", StringComparison.OrdinalIgnoreCase)) continue;
            string name = enabled ? f : f[..^4];
            AddButton((enabled ? "On   ·   " : "Off   ·   ") + Path.GetFileName(name), () => {
                File.Move(f, enabled ? f + ".off" : name);
                Redraw();
            });
            if (!enabled) AddButton("Remove " + Path.GetFileName(name), () => {
                var alert = UIAlertController.Create("Remove the local copy?", Path.GetFileName(name), UIAlertControllerStyle.Alert);
                alert.AddAction(UIAlertAction.Create("Cancel", UIAlertActionStyle.Cancel, null));
                alert.AddAction(UIAlertAction.Create("Remove", UIAlertActionStyle.Destructive, _ => {
                    try { File.Delete(f); Redraw(); } catch (Exception e) { ShowFailure(e); }
                }));
                PresentViewController(alert, true, null);
            });
        }
        AddButton("View latest logs", () => Logs(true));
        AddRow(output, 260);
        View!.SetNeedsLayout();
    }

    public override void ViewDidLayoutSubviews()
    {
        base.ViewDidLayoutSubviews();
        panel.Frame = View!.SafeAreaLayoutGuide.LayoutFrame;
        nfloat width = panel.Bounds.Width;
        if (width <= 36) return;
        nfloat y = 10;
        foreach (var (v, height) in rows)
        {
            v.Frame = new CGRect(18, y, width - 36, height);
            y += height + 10;
        }
        panel.ContentSize = new CGSize(width, y + 12);
    }

    void PickDlls()
    {
        var picker = new UIDocumentPickerViewController([UTTypes.Data], true)
            { AllowsMultipleSelection = true, ShouldShowFileExtensions = true };
        picker.DidPickDocumentAtUrls += (_, a) => {
            var summary = new StringBuilder();
            foreach (var url in a.Urls)
            {
                try
                {
                    var source = url.Path ?? throw new IOException("File not accessible");
                    if (!source.EndsWith(".dll", StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("Choose a .dll file");
                    AssemblyName.GetAssemblyName(source);
                    var destination = Path.Combine(mods, Path.GetFileNameWithoutExtension(source) + ".dll");
                    // A new version replaces the old one and stays on or off, as it was.
                    bool enabled = File.Exists(destination), replacing = enabled || File.Exists(destination + ".off");
                    var final = enabled ? destination : destination + ".off";
                    File.Copy(source, final + ".new", true);
                    File.Move(final + ".new", final, true);
                    summary.AppendLine((replacing ? "Updated, " : "Imported, ") + (enabled ? "on · " : "off · ") + Path.GetFileName(destination));
                }
                catch (Exception e) { summary.AppendLine(url.LastPathComponent + " · " + e.Message); }
            }
            output.Text = summary.ToString();
            Redraw();
            ShowOutput();
        };
        PresentViewController(picker, true, null);
    }

    async void Open(GameInstall game, bool withMods)
    {
        busy = true;
        try
        {
            if (IosGame.IsOpen) throw new InvalidOperationException("Close and reopen the app.");
            if (withMods)
            {
                await Task.Run(() => {
                    engine.InstallCore(AppPaths.Engine("BepInEx-ios.zip"));
                    engine.Configure(game, unityLog: false);
                    if (Directory.Exists(engine.Plugins)) Directory.Delete(engine.Plugins, true);
                    Directory.CreateDirectory(engine.Plugins);
                    foreach (var f in Directory.GetFiles(mods, "*.dll"))
                        File.Copy(f, Path.Combine(engine.Plugins, Path.GetFileName(f)));
                    File.Delete(engine.LogFile);
                });
            }
            IosGame.Trace = new StartupTrace(tracePath);
            IosGame.Open(game, withMods ? engine : null, null);
        }
        catch (Exception e) { ShowFailure(e); ShowOutput(); }
        finally { busy = false; }
    }

    async void RunTest()
    {
        busy = true;
        try
        {
            if (IosGame.IsOpen) throw new InvalidOperationException("Close and reopen the app.");
            output.Text = "Testing…";
            ShowOutput();
            var result = await RunSelfTest();
            output.Text = result + "\nClose and reopen the app before playing.";
            File.WriteAllText(Path.Combine(AppPaths.Docs, "Test.txt"), result);
        }
        catch (Exception e) { ShowFailure(e); }
        finally { busy = false; ShowOutput(); }
    }

    static string Tail(string name, int limit)
    {
        if (!File.Exists(name)) return "";
        using var f = new FileStream(name, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
        f.Position = Math.Max(0L, f.Length - limit);
        using var reader = new StreamReader(f);
        return reader.ReadToEnd();
    }
    void ShowOutput() { View!.LayoutIfNeeded(); panel.ScrollRectToVisible(output.Frame, true); }
    void Logs(bool show)
    {
        try
        {
            output.Text = "Last launch\n" + Tail(tracePath, 2000) + "\nFusionCore\n" +
                Tail(AppLog.LogPath, 3000) + "\nLast session with mods\n" + Tail(engine.LogFile, 6000);
            if (show) ShowOutput();
        }
        catch (Exception e) { ShowFailure(e); }
    }
}

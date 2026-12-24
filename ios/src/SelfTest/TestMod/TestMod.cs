using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using BepInEx;
using BepInEx.Unity.IL2CPP;
using HarmonyLib;
using TestGame;

namespace TestMod;

[BepInPlugin("com.unityrecomp.test-mod", "Test mod", "1.0.0")]
public class Mod : BasePlugin
{
    readonly List<string> _results = new();

    void Check(string name, Func<string> test, string expected)
    {
        string actual; try { actual = test(); } catch (Exception e) { actual = $"{e.GetType().Name}: {e.Message}"; Log.LogError(e); }
        _results.Add($"{(actual == expected ? "OK" : "FAIL")}|{name}|{actual}|{expected}");
    }

    public override void Load()
    {
        var m = new Harmony("com.unityrecomp.test-mod"); static string V(Vector v) => $"{v.x};{v.y};{v.z}";
        Check("BepInEx config", () => Config.Bind("Test", "Value", 7, "").Value.ToString(), "7");
        Check("game method before the patch", () => Character.Add(2, 3) + " " + Character.AddInside(2, 3), "5 5");
        m.CreateClassProcessor(typeof(PatchAdd)).Patch();
        Check("prefix changes the argument, postfix the result", () => Character.Add(2, 3).ToString(), "30");
        Check("the game itself calls the patched method", () => Character.AddInside(2, 3).ToString(), "30");
        m.CreateClassProcessor(typeof(PatchMove)).Patch();
        Check("struct of floats (Vector3)", () => V(Character.Move(new Vector(1, 2, 3), 2)), "2;4;106");
        m.CreateClassProcessor(typeof(PatchJoin)).Patch();
        Check("large returned struct", () => { var g = Character.Join(6, 7); return $"{g.a} {g.b} {g.c} {g.d}"; }, "6 7 13 1042");
        new Harmony("com.unityrecomp.second").Patch(AccessTools.Method(typeof(Character), "Add"), postfix: new HarmonyMethod(typeof(Mod), nameof(Second)));
        Check("two mods on the same method", () => Character.AddInside(2, 3).ToString(), "31");
        new Harmony("com.unityrecomp.skip").Patch(AccessTools.Method(typeof(Character), "Move"), prefix: new HarmonyMethod(typeof(Mod), nameof(Skip)));
        Check("prefix that skips the original", () => V(Character.Move(new Vector(1, 1, 1), 1)), "9;9;109");
        m.Patch(AccessTools.Method(typeof(Mod), nameof(FromMod)), postfix: new HarmonyMethod(typeof(Mod), nameof(NeverRuns)));
        Check("patch on .NET code is skipped safely", () => FromMod(), "original");
        Check("mod uses .NET regex and json", () => System.Text.RegularExpressions.Regex.Match(System.Text.Json.JsonSerializer.Serialize(new { a = 42 }), "\\d+").Value, "42");

        var t = Stopwatch.StartNew(); long sum = 0; for (var i = 0; i < 2_000_000; i++) sum += i ^ (sum >> 3); _results.Add($"MEASURE|C# loop|{t.Elapsed.TotalMilliseconds * 1e6 / 2_000_000:0.0} ns per iteration|{sum & 1}");
        t.Restart(); for (var i = 0; i < 20_000; i++) Character.AddInside(i, 1); _results.Add($"MEASURE|game method with 3 patches|{t.Elapsed.TotalMilliseconds * 1e3 / 20_000:0.00} us per call|");
        File.WriteAllLines(Path.Combine(Paths.BepInExRootPath, "selftest-results.txt"), _results); Log.LogInfo("Test mod finished");
    }

    static void Second(ref int __result) => __result += 1;
    static bool Skip(ref Vector __result) { __result = new Vector(9, 9, 9); return false; }
    static string FromMod() => "original";
    static void NeverRuns(ref string __result) => __result = "changed";
}

[HarmonyPatch(typeof(Character), nameof(Character.Add))]
static class PatchAdd { static void Prefix(ref int a) => a += 10; static void Postfix(ref int __result) => __result *= 2; }
[HarmonyPatch(typeof(Character), nameof(Character.Move))]
static class PatchMove { static void Postfix(ref Vector __result) => __result.z += 100; }
[HarmonyPatch(typeof(Character), nameof(Character.Join))]
static class PatchJoin { static void Postfix(ref Large __result) => __result.d += 1000; }

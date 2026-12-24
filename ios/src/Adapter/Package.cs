using System.IO.Compression;
using Mono.Cecil;
using Mono.Cecil.Cil;
using Mono.Cecil.Rocks;

namespace FusionCore.Adapter;

/// <summary>Reads the Android package and writes another one with adjusted DLLs. The original is never changed.</summary>
public static class Package
{
    public static List<string> Adapt(string input, string output, string bridge)
    {
        var files = new SortedDictionary<string, byte[]>(StringComparer.Ordinal);
        using (var zip = ZipFile.OpenRead(input))
            foreach (var entry in zip.Entries.Where(e => !e.FullName.EndsWith('/')))
            {
                using var s = entry.Open(); using var m = new MemoryStream(); s.CopyTo(m); files[entry.FullName.Replace('\\', '/')] = m.ToArray();
            }
        var core = files.Keys.FirstOrDefault(k => k.EndsWith("/0Harmony.dll", StringComparison.Ordinal) || k == "0Harmony.dll") ?? throw new InvalidDataException("0Harmony.dll not found in the package.");
        core = core[..^"0Harmony.dll".Length];
        files[core + Path.GetFileName(bridge)] = File.ReadAllBytes(bridge);
        var log = AdaptDlls(name => files.GetValueOrDefault(core + name), (name, data) => files[core + name] = data, bridge);
        var temporary = output + ".part";
        using (var zip = new ZipArchive(File.Create(temporary), ZipArchiveMode.Create))
            foreach (var (name, data) in files)
            {
                var entry = zip.CreateEntry(name, CompressionLevel.SmallestSize); entry.LastWriteTime = new DateTimeOffset(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);
                using var s = entry.Open(); s.Write(data);
            }
        File.Move(temporary, output, true);
        return log;
    }

    public static List<string> AdaptDlls(Func<string, byte[]?> read, Action<string, byte[]> write, string bridge)
    {
        var log = new List<string>();
        using var bridgeModule = ModuleDefinition.ReadModule(bridge);
        var p = bridgeModule.GetType("FusionCore.Ios.Bridge");
        MethodReference Bridge(ModuleDefinition m, string name) => m.ImportReference(p.Methods.Single(x => x.Name == name));

        void Edit(string dll, string what, Action<ModuleDefinition> change)
        {
            var data = read(dll) ?? throw new InvalidDataException($"{dll} is missing from the package.");
            using var module = ModuleDefinition.ReadModule(new MemoryStream(data), new ReaderParameters { AssemblyResolver = new Resolver(read) });
            change(module);
            using var output = new MemoryStream(); module.Write(output); write(dll, output.ToArray()); log.Add($"{dll}: {what}");
        }

        Edit("Il2CppInterop.HarmonySupport.dll", "hook only on the game side; return bridge from the iOS fusion", m =>
        {
            // `new Hook(Original, method)` would rewrite .NET code. The hook on the game side already catches every call.
            var il = Method(m, "Il2CppInterop.HarmonySupport.Il2CppDetourMethodPatcher", "DetourTo").Body.Instructions;
            var create = One(il, i => i.OpCode == OpCodes.Newobj && i.Operand is MethodReference { DeclaringType.Name: "Hook" }, "new Hook");
            var first = create; while (!(first.OpCode == OpCodes.Ldarg_0)) first = first.Previous ?? throw Unexpected("DetourTo");
            var last = create; while (!(last.Operand is MethodReference { Name: "Add" })) last = last.Next ?? throw Unexpected("DetourTo");
            Blank(first, last);

            var init = Method(m, "Il2CppInterop.HarmonySupport.BridgeInterop", "Initialize"); var type = init.DeclaringType;
            var w = Fresh(init);
            foreach (var (field, name) in new[] { ("s_getReturnBuffer", "GetReturnBuffer"), ("s_setReturnBuffer", "SetReturnBuffer") })
            {
                w.Emit(OpCodes.Ldstr, name); w.Emit(OpCodes.Call, Bridge(m, "Exported")); w.Emit(OpCodes.Stsfld, type.Fields.Single(f => f.Name == field));
            }
            w.Emit(OpCodes.Ret);
        });

        Edit("Il2CppInterop.Common.dll", "searches read the original code", m =>
        {
            var decode = Method(m, "Il2CppInterop.Common.XrefScans.XrefScanner", "DecoderForAddress");
            var pointer = decode.Body.Instructions.First(i => i.OpCode == OpCodes.Call && i.Operand is MethodReference { Name: "op_Explicit", ReturnType.FullName: "System.Void*" });
            var w = decode.Body.GetILProcessor();
            w.InsertAfter(pointer, w.Create(OpCodes.Call, Bridge(m, "OriginalCode"))); w.InsertAfter(pointer, w.Create(OpCodes.Ldarg_1));
        });

        Edit("Il2CppInterop.Runtime.dll", "no process module list (it does not exist on iOS)", m =>
        {
            var il = m.GetType("Il2CppInterop.Runtime.Injection.InjectorHelpers").Methods.Single(x => x.Name == ".cctor").Body.Instructions;
            var last = One(il, i => i.OpCode == OpCodes.Stsfld && i.Operand is FieldReference { Name: "Il2CppModule" }, "Il2CppModule");
            var first = One(il, i => i.Operand is MethodReference { Name: "GetCurrentProcess" }, "GetCurrentProcess");
            Blank(first, last.Previous); last.Previous.OpCode = OpCodes.Ldnull;
        });
        Edit("Il2CppInterop.Runtime.dll", "calls into the game without parameter marshalling (the iOS interpreter does not marshal calli)", m =>
        {
            var methods = m.GetTypes().SelectMany(t => t.Methods).Where(x => x.HasBody && x.Body.Instructions.Any(ByRefCall)).ToList();
            if (methods.Count == 0) throw Unexpected("calli with ref"); foreach (var x in methods) PinByRefs(x);
        });

        Edit("0Harmony.dll", "patches on .NET code warn instead of failing", m =>
        {
            var w = Fresh(Method(m, "HarmonyLib.AccessTools", "Identifiable")); w.Emit(OpCodes.Ldarg_0); w.Emit(OpCodes.Ret);
            w = Fresh(Method(m, "HarmonyLib.Public.Patching.NativeDetourMethodPatcher", "TryResolve")); w.Emit(OpCodes.Ret);
            var original = Method(m, "HarmonyLib.Public.Patching.MethodPatcher", "get_Original");
            w = Fresh(Method(m, "HarmonyLib.Public.Patching.ManagedMethodPatcher", "DetourTo"));
            w.Emit(OpCodes.Ldarg_0); w.Emit(OpCodes.Call, original); w.Emit(OpCodes.Call, Bridge(m, "ManagedPatch")); w.Emit(OpCodes.Ret);
        });

        Edit("BepInEx.Preloader.Core.dll", "Console.SetOut without a patch; paths as on Android", m =>
        {
            var il = Method(m, "BepInEx.Preloader.RuntimeFixes.ConsoleSetOutFix", "Apply").Body.Instructions;
            var call = One(il, i => i.Operand is MethodReference { Name: "CreateAndPatchAll" }, "CreateAndPatchAll");
            var first = call; while (first.OpCode != OpCodes.Ldtoken) first = first.Previous ?? throw Unexpected("ConsoleSetOutFix");
            if (call.Next.OpCode != OpCodes.Pop) throw Unexpected("ConsoleSetOutFix");
            Blank(first, call.Next);
            AsAndroid(m);
        });
        Edit("BepInEx.Core.dll", "paths as on Android", AsAndroid);
        Edit("BepInEx.Unity.IL2CPP.dll", "paths as on Android; never generates interop on the device", m =>
        {
            AsAndroid(m); var w = Fresh(Method(m, "BepInEx.Unity.IL2CPP.Il2CppInteropManager", "CheckIfGenerationRequired")); w.Emit(OpCodes.Ldc_I4_0); w.Emit(OpCodes.Ret);
        });
        return log;
    }

    /// <summary>BepInEx only knows iOS as "not supported". The right paths and names here are the Android ones.</summary>
    static void AsAndroid(ModuleDefinition m)
    {
        const int android = 41; var changed = 0; // MonoMod.Utils.OSKind.Android
        foreach (var i in m.GetTypes().SelectMany(t => t.Methods).Where(x => x.HasBody).SelectMany(x => x.Body.Instructions))
            if (i.OpCode == OpCodes.Call && i.Operand is MethodReference { Name: "get_OS", DeclaringType.FullName: "MonoMod.Utils.PlatformDetection" })
            { i.OpCode = OpCodes.Ldc_I4; i.Operand = android; changed++; }
        if (changed == 0) throw Unexpected("PlatformDetection.OS in " + m.Name);
    }

    static bool ByRefCall(Instruction i) => i.OpCode == OpCodes.Calli && i.Operand is CallSite { CallingConvention: not MethodCallingConvention.Default } c && c.Parameters.Any(p => p.ParameterType.IsByReference);

    /// <summary>A native `calli` with `ref T` becomes `T*`: each ref is pinned in a local during the call, and the address passed is the same.</summary>
    static void PinByRefs(MethodDefinition method)
    {
        var body = method.Body; var w = body.GetILProcessor(); var il = body.Instructions; body.SimplifyMacros();
        var calls = il.Where(ByRefCall).ToList(); if (calls.Count != 1) throw Unexpected($"{method.Name}: more than one call");
        var site = (CallSite)calls[0].Operand; var pinned = new Dictionary<ParameterDefinition, VariableDefinition>();
        foreach (var i in il.Where(x => x.OpCode == OpCodes.Ldarg && ((ParameterDefinition)x.Operand).ParameterType.IsByReference).ToList())
        {
            // Only works for functions that just pass the ref along; any other use stops the adaptation.
            var next = i.Next; while (next.OpCode == OpCodes.Ldarg || next.OpCode == OpCodes.Ldloc) next = next.Next; if (next != calls[0]) throw Unexpected($"{method.Name}: ref used outside the call");
            var p = (ParameterDefinition)i.Operand;
            if (!pinned.TryGetValue(p, out var v)) body.Variables.Add(pinned[p] = v = new VariableDefinition(new PinnedType(p.ParameterType)));
            i.OpCode = OpCodes.Ldloc; i.Operand = v; w.InsertAfter(i, w.Create(OpCodes.Conv_U));
        }
        if (pinned.Count != site.Parameters.Count(p => p.ParameterType.IsByReference)) throw Unexpected($"{method.Name}: ref from another source");
        foreach (var p in site.Parameters) if (p.ParameterType is ByReferenceType r) p.ParameterType = new PointerType(r.ElementType);
        foreach (var v in body.Variables) if (v.VariableType is FunctionPointerType) v.VariableType = method.Module.TypeSystem.IntPtr;
        var start = il[0]; foreach (var (p, v) in pinned) { w.InsertBefore(start, w.Create(OpCodes.Ldarg, p)); w.InsertBefore(start, w.Create(OpCodes.Stloc, v)); }
        body.OptimizeMacros();
    }

    static MethodDefinition Method(ModuleDefinition m, string type, string name) =>
        (m.GetType(type) ?? throw Unexpected(type)).Methods.SingleOrDefault(x => x.Name == name) ?? throw Unexpected($"{type}.{name}");

    static Instruction One(IEnumerable<Instruction> il, Func<Instruction, bool> match, string what)
    {
        var found = il.Where(match).ToList(); return found.Count == 1 ? found[0] : throw Unexpected(what);
    }

    static ILProcessor Fresh(MethodDefinition m)
    {
        m.Body = new MethodBody(m); return m.Body.GetILProcessor();
    }

    static void Blank(Instruction first, Instruction last)
    {
        for (var i = first; ; i = i.Next) { var end = i == last; i.OpCode = OpCodes.Nop; i.Operand = null; if (end) return; }
    }

    static InvalidDataException Unexpected(string what) => new($"This BepInEx version is not the expected one ({what}). The adapter needs to be reviewed.");

    sealed class Resolver(Func<string, byte[]?> read) : IAssemblyResolver
    {
        readonly DefaultAssemblyResolver _system = Runtime();
        readonly Dictionary<string, AssemblyDefinition> _known = [];
        static DefaultAssemblyResolver Runtime() { var r = new DefaultAssemblyResolver(); r.AddSearchDirectory(Path.GetDirectoryName(typeof(object).Assembly.Location)!); return r; }
        public AssemblyDefinition Resolve(AssemblyNameReference name) => Resolve(name, new ReaderParameters { AssemblyResolver = this });
        public AssemblyDefinition Resolve(AssemblyNameReference name, ReaderParameters parameters)
        {
            if (_known.TryGetValue(name.Name, out var a)) return a;
            return _known[name.Name] = read(name.Name + ".dll") is { } data ? AssemblyDefinition.ReadAssembly(new MemoryStream(data), parameters) : _system.Resolve(name, parameters);
        }
        public void Dispose() { foreach (var a in _known.Values) a.Dispose(); _system.Dispose(); }
    }
}

using System.Diagnostics;
using System.IO.Compression;
using AsmResolver.DotNet;
using AssetRipper.Primitives;
using Cpp2IL.Core;
using Cpp2IL.Core.Api;
using Cpp2IL.Core.InstructionSets;
using Cpp2IL.Core.OutputFormats;
using Cpp2IL.Core.ProcessingLayers;
using Il2CppInterop.Common;
using Il2CppInterop.Generator;
using Il2CppInterop.Generator.Runners;
using LibCpp2IL;
using Microsoft.Extensions.Logging;

// Generates the interop DLLs on the PC, with the same steps as BepInEx (Il2CppInteropManager): on an iPhone this would exceed the memory limit.
//   InteropGenerator <original game binary> <global-metadata.dat> <Unity version> <folder with the UnityEngine.*.dll files, or the .zip> <output>
if (args.Length != 5) { Console.Error.WriteLine("usage: InteropGenerator <binary> <global-metadata.dat> <Unity version> <unity-libs (folder or .zip)> <output>"); return 2; }
var (binary, metadata, version, libs, output) = (args[0], args[1], UnityVersion.Parse(args[2]), args[3], args[4]);
var temporary = "";
try
{
    if (File.Exists(libs)) { temporary = Directory.CreateTempSubdirectory("unity-libs").FullName; ZipFile.ExtractToDirectory(libs, temporary); libs = temporary; }
    if (!File.Exists(Path.Combine(libs, "UnityEngine.CoreModule.dll"))) throw new FileNotFoundException("The Unity libraries do not contain UnityEngine.CoreModule.dll: " + libs);
    if (Directory.Exists(output) && Directory.EnumerateFileSystemEntries(output).Any()) throw new IOException("The output folder must be empty: " + output);
    Directory.CreateDirectory(output);

    var clock = Stopwatch.StartNew();
    Cpp2IL.Core.Logging.Logger.WarningLog += (m, s) => Console.WriteLine($"[Cpp2IL] {s}: {m.Trim()}");
    Cpp2IL.Core.Logging.Logger.ErrorLog += (m, s) => Console.Error.WriteLine($"[Cpp2IL] ERROR {s}: {m.Trim()}");
    if (Environment.GetEnvironmentVariable("FUSIONCORE_VERBOSE") == "1") Cpp2IL.Core.Logging.Logger.VerboseLog += (m, s) => Console.Write($"[{s}] {m}");
    InstructionSetRegistry.RegisterInstructionSet<NewArmV8InstructionSet>(DefaultInstructionSets.ARM_V8);
    LibCpp2IlBinaryRegistry.RegisterBuiltInBinarySupport();
    Cpp2IlApi.RuntimeOptions ??= new Cpp2IlRuntimeArgs();
    Cpp2IlApi.InitializeLibCpp2Il(binary, metadata, version);
    List<Cpp2IlProcessingLayer> layers = [new AttributeInjectorProcessingLayer()];
    foreach (var c in layers) c.PreProcess(Cpp2IlApi.CurrentAppContext!, layers);
    foreach (var c in layers) c.Process(Cpp2IlApi.CurrentAppContext!);
    List<AssemblyDefinition> sources = new AsmResolverDllOutputFormatDefault().BuildAssemblies(Cpp2IlApi.CurrentAppContext!);
    LibCpp2IlMain.Reset(); Cpp2IlApi.CurrentAppContext = null;
    Console.WriteLine($"Cpp2IL: {sources.Count} assemblies in {clock.Elapsed.TotalSeconds:0.0} s");

    clock.Restart();
    Il2CppInteropGenerator.Create(new GeneratorOptions { Source = sources, OutputDir = output, UnityBaseLibsDir = libs, NoXrefCache = true, Parallel = true })
        .AddLogger(new Console_()).AddInteropAssemblyGenerator().Run();
    Console.WriteLine($"Interop: {Directory.GetFiles(output, "*.dll").Length} DLLs in {clock.Elapsed.TotalSeconds:0.0} s, peak memory {Process.GetCurrentProcess().PeakWorkingSet64 >> 20} MB");
    return File.Exists(Path.Combine(output, "Il2Cppmscorlib.dll")) && File.Exists(Path.Combine(output, "Assembly-CSharp.dll")) ? 0 : 1;
}
catch (Exception e) { Console.Error.WriteLine("ERROR: " + e); return 1; }
finally { if (temporary != "") Directory.Delete(temporary, true); }

sealed class Console_ : ILogger
{
    public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
    public bool IsEnabled(LogLevel level) => level >= LogLevel.Warning;
    public void Log<TState>(LogLevel level, EventId id, TState state, Exception? error, Func<TState, Exception?, string> text) { if (IsEnabled(level)) Console.WriteLine($"[Interop] {text(state, error)}"); }
}

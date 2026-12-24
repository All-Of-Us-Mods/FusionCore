using System.IO.Compression;
using FusionCore.Adapter;

if (args.Length != 2) { Console.Error.WriteLine("Usage: adapt-bepinex BepInEx-arm64.zip BepInEx-ios.zip"); return 2; }
try
{
    var changes = Package.Adapt(args[0], args[1], typeof(FusionCore.Ios.Bridge).Assembly.Location);
    foreach (var change in changes) Console.WriteLine(change);
    Console.WriteLine($"{Path.GetFileName(args[1])}: {new FileInfo(args[1]).Length / 1048576.0:F1} MB");
    return 0;
}
catch (Exception e) when (e is InvalidDataException or IOException) { Console.Error.WriteLine("ERROR: " + e.Message); return 1; }

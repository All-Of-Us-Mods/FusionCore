using System;
using System.Runtime.InteropServices;
using Il2CppInterop.Runtime;

namespace TestGame;

[StructLayout(LayoutKind.Sequential)] public struct Vector { public float x, y, z; public Vector(float x, float y, float z) { this.x = x; this.y = y; this.z = z; } }
[StructLayout(LayoutKind.Sequential)] public struct Large { public long a, b, c, d; }

/// <summary>Each method has the same shape as the generated ones: NativeMethodInfoPtr_ field, arguments on the stack and il2cpp_runtime_invoke.</summary>
public unsafe class Character : Il2CppSystem.Object
{
    public Character(IntPtr p) : base(p) { }
    static Character() => Il2CppClassPointerStore<Character>.NativeClassPtr = engine_class();
    [DllImport("GameAssembly")] static extern IntPtr engine_class();
    [DllImport("GameAssembly", CharSet = CharSet.Ansi)] static extern IntPtr engine_method(string name);
    [DllImport("GameAssembly", EntryPoint = "engine_add_inside")] public static extern int AddInside(int a, int b);
    [DllImport("GameAssembly", EntryPoint = "engine_add")] public static extern int AddDirect(int a, int b, IntPtr method);

    static readonly IntPtr NativeMethodInfoPtr_Add_Public_Static_Int32_Int32_Int32_0 = engine_method("Add");
    static readonly IntPtr NativeMethodInfoPtr_Move_Public_Static_Vector_Vector_Single_0 = engine_method("Move");
    static readonly IntPtr NativeMethodInfoPtr_Join_Public_Static_Large_Int64_Int64_0 = engine_method("Join");

    public static int Add(int a, int b)
    {
        void** args = stackalloc void*[2]; args[0] = &a; args[1] = &b; IntPtr exc = IntPtr.Zero;
        var r = IL2CPP.il2cpp_runtime_invoke(NativeMethodInfoPtr_Add_Public_Static_Int32_Int32_Int32_0, IntPtr.Zero, args, ref exc);
        Il2CppException.RaiseExceptionIfNecessary(exc); return *(int*)IL2CPP.il2cpp_object_unbox(r);
    }

    public static Vector Move(Vector v, float k)
    {
        void** args = stackalloc void*[2]; args[0] = &v; args[1] = &k; IntPtr exc = IntPtr.Zero;
        var r = IL2CPP.il2cpp_runtime_invoke(NativeMethodInfoPtr_Move_Public_Static_Vector_Vector_Single_0, IntPtr.Zero, args, ref exc);
        Il2CppException.RaiseExceptionIfNecessary(exc); return *(Vector*)IL2CPP.il2cpp_object_unbox(r);
    }

    public static Large Join(long a, long b)
    {
        void** args = stackalloc void*[2]; args[0] = &a; args[1] = &b; IntPtr exc = IntPtr.Zero;
        var r = IL2CPP.il2cpp_runtime_invoke(NativeMethodInfoPtr_Join_Public_Static_Large_Int64_Int64_0, IntPtr.Zero, args, ref exc);
        Il2CppException.RaiseExceptionIfNecessary(exc); return *(Large*)IL2CPP.il2cpp_object_unbox(r);
    }
}

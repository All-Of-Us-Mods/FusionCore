#pragma warning disable CS0660, CS0661
using System;
using Il2CppInterop.Runtime.InteropTypes;
namespace Il2CppSystem
{
    public class Object : Il2CppObjectBase { public Object(IntPtr p) : base(p) { } }
    public class ValueType : Object { public ValueType(IntPtr p) : base(p) { } }
    public class Enum : ValueType { public Enum(IntPtr p) : base(p) { } }
    public class String : Object { public String(IntPtr p) : base(p) { } }
    public class Exception : Object { public Exception(IntPtr p) : base(p) { } }
    public class Delegate : Object { public Delegate(IntPtr p) : base(p) { } }
    public class MulticastDelegate : Delegate { public MulticastDelegate(IntPtr p) : base(p) { } }
    public struct Void { }
    public struct RuntimeTypeHandle { public IntPtr value; }
    public class Type : Reflection.MemberInfo
    {
        public Type(IntPtr p) : base(p) { }
        public static Type internal_from_handle(IntPtr handle) => new(handle);
        public static bool operator ==(Type a, Type b) => a?.Pointer == b?.Pointer;
        public static bool operator !=(Type a, Type b) => !(a == b);
    }
    public class RuntimeType : Type { public RuntimeType(IntPtr p) : base(p) { } }
}
namespace Il2CppSystem.Reflection
{
    public enum BindingFlags { Default }
    public class MemberInfo : Object { public MemberInfo(IntPtr p) : base(p) { } }
    public class MethodBase : MemberInfo { public MethodBase(IntPtr p) : base(p) { } }
    public class MethodInfo : MethodBase { public MethodInfo(IntPtr p) : base(p) { } }
    public class ConstructorInfo : MethodBase { public ConstructorInfo(IntPtr p) : base(p) { } }
    public class ParameterInfo : Object { public ParameterInfo(IntPtr p) : base(p) { } }
    public class Assembly : Object { public Assembly(IntPtr p) : base(p) { } }
    public class AssemblyName : Object { public AssemblyName(IntPtr p) : base(p) { } }
}

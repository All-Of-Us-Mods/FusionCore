// A fake UnityFramework, only for tests: the same layout as the iPhone binary (il2cpp runtime in __text, game methods in the
// il2cpp section) and the same call chains Il2CppInterop follows. It contains no code from Unity or from any game.
#include <stdint.h>
#define API __attribute__((visibility("default"), used, noinline))
#define INSIDE __attribute__((visibility("hidden"), used, noinline))
#define METHOD __attribute__((visibility("default"), section("__TEXT,il2cpp,regular,pure_instructions"), used, noinline))
#define BARRIER __asm__ volatile("" ::: "memory")

volatile int64_t steps;

// ---- "game" methods
METHOD int64_t method_add(int64_t a, int64_t b) { steps++; return a + b; }
METHOD int64_t method_double(int64_t a) { steps++; return method_add(a, a); }

// ---- inside the runtime
INSIDE int64_t Runtime_Init(int64_t a) { steps++; return a ? 1 : 0; }
INSIDE int64_t Runtime_Invoke(int64_t a) { steps++; return method_double(a); }
INSIDE int64_t Class_FromIl2CppType(int64_t a) { steps++; return a + 11; }
INSIDE int64_t Class_FromName(int64_t a) { steps++; return a + 22; }
INSIDE int64_t Class_GetFieldDefaultValue(int64_t a) { steps++; return a + 33; }
INSIDE int64_t Field_StaticGetValueInternal(int64_t a) { int64_t r = Class_GetFieldDefaultValue(a); BARRIER; return r + 1; }
INSIDE int64_t Thread_Current(int64_t a) { steps++; return a; }
INSIDE int64_t Field_StaticGetValue(int64_t a) { int64_t r = Thread_Current(a); BARRIER; r = Field_StaticGetValueInternal(r); BARRIER; return r + 1; }
INSIDE int64_t Metadata_Lock(int64_t a) { steps++; return a; }
INSIDE int64_t GenericMethod_GetMethod(int64_t a) { steps++; return a + 44; }
INSIDE int64_t Metadata_Unlock(int64_t a) { steps++; return a; }
INSIDE int64_t GenericMethod_Shim(int64_t a) { int64_t r = Metadata_Lock(a); BARRIER; r = GenericMethod_GetMethod(r); BARRIER; r = Metadata_Unlock(r); BARRIER; return r + 1; }
INSIDE int64_t Object_GetVirtualMethod(int64_t a) { int64_t r = Thread_Current(a); BARRIER; r = GenericMethod_Shim(r); BARRIER; return r + 1; }
INSIDE int64_t other_runtime_function(int64_t a) { steps++; return a ^ 0x55; }

// ---- what the library exports
API int il2cpp_init(const char *domain) { int64_t r = Runtime_Init((int64_t)domain); BARRIER; return (int)r; }
API int64_t il2cpp_runtime_invoke(int64_t a) { return Runtime_Invoke(a); }
API int64_t il2cpp_class_from_il2cpp_type(int64_t a) { return Class_FromIl2CppType(a); }
API int64_t il2cpp_class_from_name(int64_t a) { return Class_FromName(a); }
API int64_t il2cpp_field_static_get_value(int64_t a) { return Field_StaticGetValue(a); }
API int64_t il2cpp_object_get_virtual_method(int64_t a) { return Object_GetVirtualMethod(a); }
API int64_t il2cpp_other(int64_t a) { return other_runtime_function(a); }

// Handwritten code, like some that exists in a real __text: it takes its argument in x16. The trampoline uses x16, so a preparation
// that touches all of __text changes the result of this function.
__asm__(".section __TEXT,__text,regular,pure_instructions\n.p2align 2\n.private_extern _handwritten\n_handwritten:\n  add x0, x16, #1\n  ret\n"
        ".globl _call_handwritten\n.p2align 2\n_call_handwritten:\n  mov x16, x0\n  b _handwritten\n");

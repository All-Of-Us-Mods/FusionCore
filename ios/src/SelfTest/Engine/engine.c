// Test engine: this is NOT a game. Only the few il2cpp_* functions BepInEx uses to start, plus three methods that receive
// patches. It proves, without a game, that the whole path (table hook, BepInEx, Harmony, mod) works.
#include <stdint.h>
#include <stddef.h>

typedef struct { float x, y, z; } vector;
typedef struct { int64_t a, b, c, d; } large;
// Start of Il2CppMethodInfo in Unity 2022.3. Il2CppInterop copies the whole struct, hence the extra space at the end.
typedef struct { void *pointer, *virtual_pointer, *invoker; const char *name; void *klass; uint64_t rest[24]; } method;
typedef struct { void *klass, *monitor; union { int32_t i; vector v; large g; } value; } object;

#if defined(_WIN32)
#define API __declspec(dllexport)
// On Windows the "preparation" is built in: the function is a jmp [slot], and the hook replaces the slot (fusion_windows.c).
#define FUNCTION(type, name, ...) static type name##_impl(__VA_ARGS__); void *slot_##name = (void *)name##_impl; \
    __attribute__((naked)) API type name(__VA_ARGS__) { __asm__("jmpq *slot_" #name "(%rip)"); } static type name##_impl(__VA_ARGS__)
#else
#define API __attribute__((visibility("default"), used, noinline))
#define FUNCTION(type, name, ...) API type name(__VA_ARGS__)
#endif
// On the iPhone the engine has the same two parts as a game: methods in the il2cpp section and the runtime in __text. So the test goes through the same preparation.
#if defined(__APPLE__)
#define METHOD __attribute__((section("__TEXT,il2cpp,regular,pure_instructions")))
#else
#define METHOD
#endif

METHOD FUNCTION(int32_t, engine_add, int32_t a, int32_t b, const method *m) { (void)m; return a + b; }
METHOD FUNCTION(vector, engine_move, vector v, float k, const method *m) { (void)m; return (vector){v.x * k, v.y * k, v.z * k}; }
METHOD FUNCTION(large, engine_join, int64_t a, int64_t b, const method *m) { (void)m; return (large){a, b, a + b, a * b}; }

static method methods[] = {{.pointer = engine_add, .name = "Add"}, {.pointer = engine_move, .name = "Move"}, {.pointer = engine_join, .name = "Join"}, {.name = "Internal_ActiveSceneChanged"}};

static int equal(const char *a, const char *b) { while (*a && *a == *b) a++, b++; return *a == *b; }

FUNCTION(void *, engine_invoke, const method *m, void *self, void **args, void **exc)
{
    static object boxes[64]; static unsigned next;
    (void)self; if (exc) *exc = NULL;
    object *r = &boxes[next++ % 64];
    if (equal(m->name, "Add")) r->value.i = ((int32_t (*)(int32_t, int32_t, const method *))m->pointer)(*(int32_t *)args[0], *(int32_t *)args[1], m);
    else if (equal(m->name, "Move")) r->value.v = ((vector (*)(vector, float, const method *))m->pointer)(*(vector *)args[0], *(float *)args[1], m);
    else if (equal(m->name, "Join")) r->value.g = ((large (*)(int64_t, int64_t, const method *))m->pointer)(*(int64_t *)args[0], *(int64_t *)args[1], m);
    return r;
}

// The names BepInEx and Il2CppInterop look for in the game library.
#if defined(_WIN32)
__attribute__((naked)) API void *il2cpp_runtime_invoke(const method *m, void *self, void **args, void **exc) { __asm__("jmp engine_invoke"); }
#else
API void *il2cpp_runtime_invoke(const method *m, void *self, void **args, void **exc) { return engine_invoke(m, self, args, exc); }
#endif
API int il2cpp_init(const char *domain) { (void)domain; return 1; }
API const char *il2cpp_method_get_name(const method *m) { return m->name; }
API void *il2cpp_object_unbox(object *o) { return &o->value; }
API void *il2cpp_domain_get(void) { static int domain; return &domain; }
API const void *const *il2cpp_domain_get_assemblies(void *domain, uint32_t *count) { static const void *nothing; (void)domain; *count = 0; return &nothing; }

API void il2cpp_register_log_callback(void *f) { (void)f; }
static uint64_t class_data[64]; // Il2CppClass: only the address matters
API const void *il2cpp_class_get_type(const void *c) { return c; }
API void *il2cpp_object_new(const void *c) { static object fresh[256]; static unsigned n; object *o = &fresh[n++ % 256]; o->klass = (void *)c; return o; }
API void *il2cpp_gchandle_new(void *o, int pinned) { (void)pinned; return o; }
API void *il2cpp_gchandle_get_target(void *h) { return h; }
API void il2cpp_gchandle_free(void *h) { (void)h; }
API void *il2cpp_object_get_class(const object *o) { return o->klass; }
API void *engine_class(void) { return class_data; }

// Used by the test.
API method *engine_method(const char *name) { for (int i = 0; i < 4; i++) if (equal(methods[i].name, name)) return &methods[i]; return NULL; }
API int32_t engine_add_inside(int32_t a, int32_t b) { return engine_add(a, b, &methods[0]); } // a call made by the "game" itself, without going through C#
API void engine_change_scene(void) { il2cpp_runtime_invoke(&methods[3], NULL, NULL, NULL); }

#if defined(_WIN32)
int _fltused = 0;
void *memset(void *d, int v, size_t n) { uint8_t *p = d; while (n--) *p++ = (uint8_t)v; return d; }
void *memcpy(void *d, const void *s, size_t n) { uint8_t *p = d; const uint8_t *q = s; while (n--) *p++ = *q++; return d; }
#endif

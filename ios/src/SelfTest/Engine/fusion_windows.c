// The fusion interface on Windows, only for testing the BepInEx DLLs without an iPhone: the hook replaces the slot of jmp [slot].
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#define API __declspec(dllexport)
static void (*log_fn)(int, const char *); static void (*stage_fn)(uint8_t); static void (*message_fn)(const char *);
API void fusion_set_callbacks(void *a, void *b, void *c) { log_fn = a; stage_fn = b; message_fn = c; }
API const char *get_il2cpp_api(const char *name) { (void)name; return NULL; }
API void init_bridge_helper(const char *p) { (void)p; }
static struct { void *target, *original; } done[256]; static int count;
API void *hook(uint8_t *target, void *detour, bool special)
{
    (void)special; if (target[0] != 0xFF || target[1] != 0x25) { if (log_fn) log_fn(6, "hook: the target was not prepared"); return NULL; }
    void **slot = (void **)(target + 6 + *(int32_t *)(target + 2)), *original = *slot;
    if (count == 256) return NULL;
    done[count].target = target; done[count++].original = original; *slot = detour; return original;
}
API void unhook(uint8_t *target)
{
    for (int i = count - 1; i >= 0; i--) if (done[i].target == target) { *(void **)(target + 6 + *(int32_t *)(target + 2)) = done[i].original; done[i] = done[--count]; return; }
}
API void create_alert(const char *a, const char *b) { (void)a; (void)b; }
API void set_loader_stage(uint8_t e) { if (stage_fn) stage_fn(e); }
API void set_loader_message(const char *t) { if (message_fn) message_fn(t); }
API void write_log(const char *t) { if (log_fn) log_fn(4, t); }
API void write_log_level(int n, const char *t) { if (log_fn) log_fn(n, t); }
API int8_t get_low_memory_mode(void) { return 1; }
API void *GetReturnBuffer(void) { return NULL; }
API void SetReturnBuffer(void *v) { (void)v; }
// The mobile BepInEx only reads ARM64: here the code view is the "b engine_invoke" that exists on the iPhone.
extern void il2cpp_runtime_invoke(void), engine_invoke(void);
API const void *fusion_code_view(const uint8_t *a, int n)
{
    static uint32_t code[256]; if (a != (const uint8_t *)il2cpp_runtime_invoke || n > (int)sizeof(code)) return a;
    code[0] = 0x14000000u | ((uint32_t)(((const uint8_t *)engine_invoke - a) >> 2) & 0x03FFFFFF); code[1] = 0xD65F03C0u; return code;
}

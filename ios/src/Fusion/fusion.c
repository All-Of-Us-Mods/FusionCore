// Table-based hooks: tools/instrument.py already placed a jump at the start of each UnityFramework function.
// Setting a hook means writing a pointer in data memory; no code page changes after signing.
#include "fusion.h"
#include <stddef.h>
#ifdef FUSION_TEST   // built without an OS, to run in the emulator (tests/test_fusion.py)
extern void *malloc(size_t);
extern void *memcpy(void *, const void *, size_t);
extern int strcmp(const char *, const char *);
#define SYMBOL(address) NULL
#define LOCK()
#define UNLOCK()
#define PER_THREAD static
#else
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <dlfcn.h>
static const char *SYMBOL(const void *address) { Dl_info info; return dladdr(address, &info) && info.dli_saddr == address ? info.dli_sname : NULL; }
static pthread_mutex_t mutex = PTHREAD_MUTEX_INITIALIZER;
#define LOCK() pthread_mutex_lock(&mutex)
#define UNLOCK() pthread_mutex_unlock(&mutex)
#define PER_THREAD static _Thread_local
#endif

enum { LOG_INFO = 4, LOG_NOTE = 5, LOG_ERROR = 6 }; // Android levels, sent by BepInEx

typedef struct {
    char magic[8];
    uint32_t count, trampolines, stride, skipped;
    uint64_t slots;
    uint32_t originals;
} table_t;

static const uint8_t *image;    // address of the loaded Mach-O
static uint64_t image_base;     // vmaddr of __TEXT
static const table_t *table;
static fusion_log_fn log_callback;
static fusion_stage_fn stage_callback;
static fusion_message_fn message_callback;
static const char *const *api_map;
static int api_count;
static bool low_memory = true;

static void say(int level, const char *text) { if (log_callback) log_callback(level, text); }
static const uint32_t *functions(void) { return (const uint32_t *)((const uint8_t *)table + 64); }
static const uint32_t *originals(void) { return (const uint32_t *)((const uint8_t *)table + table->originals); }
static void *_Atomic *slot(uint32_t i) { return (void *_Atomic *)((uintptr_t)table + table->slots) + i; }
static const uint32_t *trampoline(uint32_t i) { return (const uint32_t *)((const uint8_t *)table + table->trampolines + (uint64_t)table->stride * i); }

// first function with address >= rva
static uint32_t lower(uint64_t rva)
{
    uint32_t lo = 0, hi = table->count;
    const uint32_t *f = functions();
    while (lo < hi) { uint32_t mid = lo + (hi - lo) / 2; if (f[mid] < rva) lo = mid + 1; else hi = mid; }
    return lo;
}

static int64_t find(const void *address)
{
    if (!table || (const uint8_t *)address < image) return -1;
    uint64_t rva = (uint64_t)((const uint8_t *)address - image);
    uint32_t i = lower(rva);
    return i < table->count && functions()[i] == rva ? (int64_t)i : -1;
}

int fusion_attach(const void *mach_header)
{
    const uint8_t *h = mach_header, *command = h + 32;
    uint32_t commands = *(const uint32_t *)(h + 16);
    uint64_t text = 0, found = 0;
    for (uint32_t i = 0; i < commands; i++, command += *(const uint32_t *)(command + 4)) {
        if (*(const uint32_t *)command != 0x19) continue; // LC_SEGMENT_64
        const char *name = (const char *)command + 8;
        uint64_t address = *(const uint64_t *)(command + 24);
        if (!strcmp(name, "__TEXT")) text = address;
        if (!strcmp(name, "__FCORETX")) found = address;
    }
    if (!found) return 1;
    const table_t *t = (const table_t *)(h + (found - text));
    for (int i = 0; i < 8; i++) if (t->magic[i] != "FCOREHK2"[i]) return 2;
    image = h; image_base = text; table = t;
    return 0;
}

uint32_t fusion_hookable_count(void) { return table ? table->count - table->skipped : 0; }

void fusion_set_callbacks(fusion_log_fn log, fusion_stage_fn stage, fusion_message_fn message)
{
    log_callback = log; stage_callback = stage; message_callback = message;
}

// ---- large structs returned through x8 -------------------------------------------------------------------------------
// Il2CppInterop asks for the return address (GetReturnBuffer) only at the end of the hook. On Android, a hook inside another
// replaces that value; here each call has its own, and the return path (bridge.S) pops it.
#define BRIDGES 2048
#define HIDDEN __attribute__((visibility("hidden"), used))
HIDDEN void *fusion_bridge_detours[BRIDGES];
__attribute__((visibility("hidden"))) extern const uint8_t fusion_bridge_thunks[]; // 8 bytes each (bridge.S)
static uint32_t bridge_count;

typedef struct { void *buffer; void *back; uintptr_t sp; } frame_t;
#define DEPTH 256
typedef struct { uint32_t depth; frame_t frames[DEPTH]; } frames_t;
PER_THREAD frames_t frames;

HIDDEN void fusion_bridge_enter(void *buffer, void *back, uintptr_t sp)
{
    while (frames.depth && frames.frames[frames.depth - 1].sp <= sp) frames.depth--; // left over from an exception
    if (frames.depth == DEPTH) __builtin_trap();
    frames.frames[frames.depth++] = (frame_t){buffer, back, sp};
}
HIDDEN void *fusion_bridge_leave(void) { return frames.frames[--frames.depth].back; }
void *GetReturnBuffer(void) { return frames.depth ? frames.frames[frames.depth - 1].buffer : NULL; }
void SetReturnBuffer(void *value) { if (frames.depth) frames.frames[frames.depth - 1].buffer = value; }
void init_bridge_helper(const char *library_path) { (void)library_path; }

static void *bridge_for(void *detour)
{
    for (uint32_t i = 0; i < bridge_count; i++) if (fusion_bridge_detours[i] == detour) return (void *)(fusion_bridge_thunks + 8 * i);
    if (bridge_count == BRIDGES) return NULL;
    fusion_bridge_detours[bridge_count] = detour;
    return (void *)(fusion_bridge_thunks + 8 * bridge_count++);
}

// ---- diagnostics -------------------------------------------------------------------------------------------------------
typedef struct { char *at, *end; } text_t;
static void put(text_t *t, const char *s) { while (s && *s && t->at < t->end) *t->at++ = *s++; *t->at = 0; }
static void put_number(text_t *t, uint64_t v, uint32_t base)
{
    char digits[24]; int n = 0;
    do digits[n++] = "0123456789abcdef"[v % base]; while (v /= base);
    if (base == 16) put(t, "0x");
    while (n--) put(t, (char[]){digits[n], 0});
}

static const char *const reasons[] = {
    "can be hooked", "null address", "the game binary was not prepared (fusion_attach)", "the address is outside the game binary",
    "there is no hook point at this address", "the first instruction of this function cannot be moved", "this function already has a hook", "no return bridges left"};

int fusion_hook_check(const void *target)
{
    if (!target) return FUSION_HOOK_NULL;
    if (!table) return FUSION_HOOK_NO_TABLE;
    if ((const uint8_t *)target < image || (const uint8_t *)target >= (const uint8_t *)table) return FUSION_HOOK_OUTSIDE;
    int64_t i = find(target);
    if (i < 0) return FUSION_HOOK_NOT_PREPARED;
    if (!trampoline((uint32_t)i)[0]) return FUSION_HOOK_NOT_MOVABLE;
    return *slot((uint32_t)i) ? FUSION_HOOK_DUPLICATE : FUSION_HOOK_OK;
}

// The Mach-O section that contains the address (struct section_64 inside LC_SEGMENT_64).
static const uint8_t *section_of(uint64_t rva)
{
    const uint8_t *command = image + 32;
    for (uint32_t i = 0, n = *(const uint32_t *)(image + 16); i < n; i++, command += *(const uint32_t *)(command + 4)) {
        if (*(const uint32_t *)command != 0x19) continue;
        const uint8_t *s = command + 72;
        for (uint32_t k = *(const uint32_t *)(command + 64); k; k--, s += 80) {
            uint64_t start = *(const uint64_t *)(s + 32) - image_base;
            if (rva >= start && rva < start + *(const uint64_t *)(s + 40)) return s;
        }
    }
    return NULL;
}

static void describe(const void *target, int reason, char *out, int size)
{
    if (size <= 0) return;
    text_t t = {out, out + size - 1};
    put(&t, reasons[reason]); put(&t, " [reason "); put_number(&t, (uint64_t)reason, 10); put(&t, "]");
    if (!target || !image) return;
    const char *name = SYMBOL(target);
    if (name) { put(&t, "; "); put(&t, name); }
    if ((const uint8_t *)target < image) { put(&t, "; address "); put_number(&t, (uintptr_t)target, 16); return; }
    uint64_t rva = (uint64_t)((const uint8_t *)target - image);
    put(&t, "; rva "); put_number(&t, rva, 16);
    const uint8_t *s = section_of(rva);
    if (!s || !table) return;
    char section[17]; memcpy(section, s, 16); section[16] = 0;
    uint64_t start = *(const uint64_t *)(s + 32) - image_base, end = start + *(const uint64_t *)(s + 40);
    put(&t, "; section "); put(&t, section); put(&t, ", with "); put_number(&t, lower(end) - lower(start), 10); put(&t, " prepared functions");
}
void fusion_describe(const void *target, char *out, int size) { describe(target, fusion_hook_check(target), out, size); }

static uint32_t installed_hooks, failed_hooks;
static char last_failure[512];
void fusion_hook_stats(uint32_t *installed, uint32_t *failed) { *installed = installed_hooks; *failed = failed_hooks; }
const char *fusion_last_failure(void) { return last_failure; }

static void fail(const char *what, const void *target, int reason)
{
    char text[sizeof last_failure];
    text_t t = {text, text + sizeof text - 1};
    put(&t, what); put(&t, ": "); describe(target, reason, t.at, (int)(t.end - t.at) + 1);
    LOCK(); failed_hooks++; memcpy(last_failure, text, sizeof text); UNLOCK();
    say(LOG_ERROR, text); // outside the lock: the receiver may call fusion
}

// ---- hooks -------------------------------------------------------------------------------------------------------------
void *hook(void *target, void *detour, bool special_return_buffer)
{
    void *original = NULL;
    LOCK();
    int reason = detour ? fusion_hook_check(target) : FUSION_HOOK_NULL;
    if (!reason && special_return_buffer && !(detour = bridge_for(detour))) reason = FUSION_HOOK_NO_BRIDGES;
    if (!reason) {
        uint32_t i = (uint32_t)find(target);
        original = (void *)(trampoline(i) + 4);
        __c11_atomic_store(slot(i), detour, __ATOMIC_RELEASE);
        installed_hooks++;
    }
    UNLOCK();
    if (reason) fail("hook", target, reason);
    return original;
}

void unhook(void *target)
{
    int64_t i = find(target);
    if (i >= 0) __c11_atomic_store(slot((uint32_t)i), NULL, __ATOMIC_RELEASE);
}

// ---- reading the code -------------------------------------------------------------------------------------------------
// Il2CppInterop finds internal functions by following the jumps in the code. It needs to see the 1st instruction from before the preparation.
typedef struct view { struct view *next; const void *address; int length; uint32_t code[]; } view_t;
static view_t *views[256];

const void *fusion_code_view(const void *address, int length)
{
    if (!table || (const uint8_t *)address < image || (const uint8_t *)address >= (const uint8_t *)table || length <= 0) return address;
    uint32_t bucket = (uint32_t)((uintptr_t)address >> 2) & 255;
    LOCK();
    view_t *v = views[bucket];
    while (v && (v->address != address || v->length != length)) v = v->next;
    if (!v && (v = malloc(sizeof(view_t) + (size_t)length))) {
        v->address = address; v->length = length;
        memcpy(v->code, address, (size_t)length);
        uint64_t rva = (uint64_t)((const uint8_t *)address - image);
        for (uint32_t i = lower(rva); i < table->count && functions()[i] + 4ull <= rva + (uint64_t)length; i++)
            memcpy((uint8_t *)v->code + (functions()[i] - rva), &originals()[i], 4);
        v->next = views[bucket]; views[bucket] = v;
    }
    UNLOCK();
    return v ? v->code : address;
}

// The same search as Il2CppInterop (XrefScannerLowLevel.JumpTargets, 250 instructions): b, bl, br and blr, up to the ret.
const void *fusion_first_jump(const void *function)
{
    if (!table || (const uint8_t *)function < image || (const uint8_t *)function >= (const uint8_t *)table) return NULL;
    const uint32_t *code = fusion_code_view(function, 1000);
    for (int i = 0; i < 250; i++) {
        uint32_t w = code[i];
        if ((w & 0xFFFFFC1F) == 0xD65F0000) return NULL;
        if ((w & 0x7C000000) == 0x14000000) return (const uint8_t *)function + 4 * i + (int64_t)((int32_t)(w << 6) >> 6) * 4;
        if ((w & 0xFFDFFC1F) == 0xD61F0000) return (const uint32_t *)function + i;
    }
    return NULL;
}

// Before starting Unity: without these two hooks no mod loads, and at this point the game can still be opened without mods.
int fusion_check_runtime(const void *il2cpp_init, const void *il2cpp_runtime_invoke)
{
    const void *invoke = fusion_first_jump(il2cpp_runtime_invoke);
    const struct { const char *name; const void *target; int code; } needed[] = {{"il2cpp_init", il2cpp_init, 22}, {"Runtime::Invoke", invoke, 25}};
    int result = 0;
    for (int i = 0; i < 2; i++) {
        int reason = fusion_hook_check(needed[i].target);
        if (reason) { fail(needed[i].name, needed[i].target, reason); if (!result) result = needed[i].code; continue; }
        char text[512]; text_t t = {text, text + sizeof text - 1};
        put(&t, needed[i].name); put(&t, ": "); describe(needed[i].target, reason, t.at, (int)(t.end - t.at) + 1);
        say(LOG_NOTE, text);
    }
    return result;
}

// ---- il2cpp startup --------------------------------------------------------------------------------------------------
static fusion_after_init_fn after_init;
static int (*original_init)(const char *);
static void *init_target;
static int init_detour(const char *domain)
{
    say(LOG_NOTE, "il2cpp_init: called by the game");
    int result = original_init(domain);
    unhook(init_target);
    char text[64]; text_t t = {text, text + sizeof text - 1};
    put(&t, "il2cpp_init: returned "); put_number(&t, (uint32_t)result, 10); say(LOG_NOTE, text);
    if (after_init) after_init();
    return result;
}
bool fusion_run_after_il2cpp_init(void *il2cpp_init, fusion_after_init_fn after)
{
    after_init = after; init_target = il2cpp_init;
    return (original_init = (int (*)(const char *))hook(il2cpp_init, (void *)init_detour, false)) != NULL;
}

// ---- the rest of the Android interface -----------------------------------------------------------------------------------
void fusion_set_api_map(const char *const *pairs, int count) { api_map = pairs; api_count = count; }
const char *get_il2cpp_api(const char *name)
{
    for (int i = 0; name && i < api_count; i++) if (!strcmp(api_map[2 * i], name)) return api_map[2 * i + 1];
    return NULL; // BepInEx uses the name itself
}
void create_alert(const char *title, const char *message) { say(LOG_INFO, title); say(LOG_INFO, message); }
void set_loader_stage(uint8_t stage) { if (stage_callback) stage_callback(stage); }
void set_loader_message(const char *text) { if (text && message_callback) message_callback(text); }
void write_log(const char *text) { if (text) say(LOG_INFO, text); }
void write_log_level(int level, const char *text) { if (text) say(level, text); }
void fusion_set_low_memory(bool on) { low_memory = on; }
int8_t get_low_memory_mode(void) { return low_memory; }

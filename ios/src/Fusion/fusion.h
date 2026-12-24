// Fusion for iOS: the same names the Android libfusion exports to BepInEx, without writing code in memory.
#pragma once
#include <stdint.h>
#include <stdbool.h>
#define FUSION_API __attribute__((visibility("default"), used))

typedef void (*fusion_log_fn)(int level, const char *text);
typedef void (*fusion_stage_fn)(uint8_t stage);
typedef void (*fusion_message_fn)(const char *text);
typedef void (*fusion_after_init_fn)(void);

// --- used by the app ---
FUSION_API int fusion_attach(const void *mach_header);      // 0 = ok, 1 = binary not prepared, 2 = table from another version
FUSION_API uint32_t fusion_hookable_count(void);
FUSION_API void fusion_set_callbacks(fusion_log_fn, fusion_stage_fn, fusion_message_fn);
FUSION_API bool fusion_run_after_il2cpp_init(void *il2cpp_init, fusion_after_init_fn after);
FUSION_API void fusion_set_api_map(const char *const *pairs, int count); // known name, name in the game, ...
FUSION_API void fusion_set_low_memory(bool on);

// --- diagnostics: why a hook cannot be set (the numbers appear in the app's messages) ---
enum { FUSION_HOOK_OK, FUSION_HOOK_NULL, FUSION_HOOK_NO_TABLE, FUSION_HOOK_OUTSIDE, FUSION_HOOK_NOT_PREPARED, FUSION_HOOK_NOT_MOVABLE, FUSION_HOOK_DUPLICATE, FUSION_HOOK_NO_BRIDGES };
FUSION_API int fusion_hook_check(const void *target);                              // what hook() would do, without setting anything
FUSION_API void fusion_describe(const void *target, char *out, int size);          // address, section, prepared functions in it and the reason
FUSION_API const void *fusion_first_jump(const void *function);                    // the 1st jump, searched the way Il2CppInterop does
FUSION_API void fusion_hook_stats(uint32_t *installed, uint32_t *failed);
FUSION_API const char *fusion_last_failure(void);                                  // "" when no hook failed
FUSION_API int fusion_check_runtime(const void *il2cpp_init, const void *il2cpp_runtime_invoke); // 0 = mods can start; 22 and 25 = what is missing

// --- used by BepInEx / Il2CppInterop (same as Android) ---
FUSION_API const char *get_il2cpp_api(const char *name);
FUSION_API void init_bridge_helper(const char *library_path);
FUSION_API void *hook(void *target, void *detour, bool special_return_buffer);
FUSION_API void unhook(void *target);
FUSION_API void create_alert(const char *title, const char *message);
FUSION_API void set_loader_stage(uint8_t stage);
FUSION_API void set_loader_message(const char *text);
FUSION_API void write_log(const char *text);
FUSION_API void write_log_level(int level, const char *text);
FUSION_API int8_t get_low_memory_mode(void);
FUSION_API void *GetReturnBuffer(void);
FUSION_API void SetReturnBuffer(void *value);
FUSION_API const void *fusion_code_view(const void *address, int length); // code as it was before the preparation

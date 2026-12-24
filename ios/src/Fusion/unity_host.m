// Opens the game inside the app through Unity's official route ("Unity as a Library"): UnityFramework.framework + Data.
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <mach-o/dyld.h>
#import <mach-o/loader.h>
#import <dlfcn.h>
#import <objc/runtime.h>
#import <objc/message.h>
#import "fusion.h"

// What the app uses from UnityFramework.h (the public header Unity generates in every iOS project).
@protocol FusionCoreUnityFramework
+ (id<FusionCoreUnityFramework>)getInstance;
- (void)setExecuteHeader:(const struct mach_header_64 *)header;
- (void)runEmbeddedWithArgc:(int)argc argv:(char *_Nullable *_Nullable)argv appLaunchOpts:(NSDictionary *_Nullable)options;
- (id)appController; // UnityAppController
@end

static id<FusionCoreUnityFramework> unity;
// In embedded mode iOS keeps the app's own delegate. Some components
// read openedWithURL from it before the Unity window exists.
static id fusioncore_url_controller(id receiver, SEL selector)
{
    id controller = [unity appController];
    if (!controller || controller == receiver || [controller isKindOfClass:object_getClass(receiver)]) return nil;
    return [controller respondsToSelector:selector] ? controller : nil;
}

static id fusioncore_url_object(id receiver, SEL selector)
{
    id target = fusioncore_url_controller(receiver, selector);
    if (!target) return nil;
    Method method = class_getInstanceMethod(object_getClass(target), selector);
    char ret[16] = {0};
    if (!method || method_getNumberOfArguments(method) != 2) return nil;
    method_getReturnType(method, ret, sizeof ret);
    if (ret[0] != '@') return nil;
    return ((id (*)(id, SEL))objc_msgSend)(target, selector);
}

static BOOL fusioncore_url_bool(id receiver, SEL selector)
{
    id target = fusioncore_url_controller(receiver, selector);
    return target ? ((BOOL (*)(id, SEL))objc_msgSend)(target, selector) : NO;
}

static void fusioncore_url_set(id receiver, SEL selector, id value)
{
    id target = fusioncore_url_controller(receiver, selector);
    if (target) ((void (*)(id, SEL, id))objc_msgSend)(target, selector, value);
}

static void fusioncore_install_url_bridge(void)
{
    id delegate = UIApplication.sharedApplication.delegate;
    Class host = object_getClass(delegate);
    if (!host) { write_log_level(6, "URL bridge: UIApplication has no delegate"); return; }
    id current = [unity appController];
    Class source = (current && current != delegate) ? object_getClass(current) : NSClassFromString(@"UnityAppController");
    SEL getter = sel_registerName("openedWithURL");
    Method m = source ? class_getInstanceMethod(source, getter) : NULL;
    if (!class_getInstanceMethod(host, getter)) {
        // A normal launch uses appLaunchOpts:nil. Without metadata from the controller,
        // return nil and never call a method with an unknown signature.
        IMP implementation = (IMP)fusioncore_url_object;
        const char *types = "@@:";
        if (m) {
            char ret[16] = {0};
            method_getReturnType(m, ret, sizeof ret);
            if (method_getNumberOfArguments(m) != 2 || (ret[0] != '@' && ret[0] != 'B')) {
                write_log_level(6, "URL bridge: unexpected openedWithURL signature");
                return;
            }
            if (ret[0] == 'B') implementation = (IMP)fusioncore_url_bool;
            types = method_getTypeEncoding(m);
        }
        if (!class_addMethod(host, getter, implementation, types)) {
            write_log_level(6, "URL bridge: could not register openedWithURL");
            return;
        }
        write_log_level(5, m ? "URL bridge: openedWithURL registered" : "URL bridge: openedWithURL without an initial URL");
    }
    SEL setter = sel_registerName("setOpenedWithURL:");
    Method s = source ? class_getInstanceMethod(source, setter) : NULL;
    if (!s || method_getNumberOfArguments(s) != 3 || class_getInstanceMethod(host, setter)) return;
    char ret[16] = {0}, arg[16] = {0};
    method_getReturnType(s, ret, sizeof ret);
    method_getArgumentType(s, 2, arg, sizeof arg);
    if (ret[0] == 'v' && arg[0] == '@')
        class_addMethod(host, setter, (IMP)fusioncore_url_set, method_getTypeEncoding(s));
}

static void *library;
static const struct mach_header_64 *image;

static const struct mach_header_64 *find_image(BOOL main_program, const char *path)
{
    for (uint32_t i = 0; i < _dyld_image_count(); i++) {
        const struct mach_header *h = _dyld_get_image_header(i);
        if (!h) continue;
        if (main_program ? h->filetype == MH_EXECUTE : (path && !strcmp(_dyld_get_image_name(i), path))) return (const struct mach_header_64 *)h;
    }
    return NULL;
}

// 0 = ok; the other numbers become a message in the app (IosGame.cs). Does not start Unity yet.
FUSION_API int fusioncore_unity_load(const char *framework_path)
{
    if (library) return image ? fusion_attach(image) : 12; // again, after a code from 20 to 25
    NSBundle *bundle = [NSBundle bundleWithPath:@(framework_path)];
    if (!bundle) return 10;
    NSError *error = nil;
    if (![bundle loadAndReturnError:&error]) { write_log_level(6, error.description.UTF8String); return 11; }
    char *binary = realpath(bundle.executablePath.fileSystemRepresentation, NULL);
    library = dlopen(binary ?: bundle.executablePath.fileSystemRepresentation, RTLD_NOW | RTLD_GLOBAL);
    void *symbol = library ? dlsym(library, "il2cpp_init") : NULL;
    Dl_info info;
    if (symbol && dladdr(symbol, &info)) image = info.dli_fbase;
    else image = find_image(NO, binary);
    free(binary);
    if (!library || !image) return 12;
    return fusion_attach(image); // 1 = not prepared, 2 = prepared by another version
}

FUSION_API void *fusioncore_unity_library(void) { return library; }
FUSION_API const void *fusioncore_unity_image(void) { return image; }

FUSION_API int fusioncore_unity_run(const char *framework_path, fusion_after_init_fn after_init)
{
    if (!library) return 20;
    const char *mapped = get_il2cpp_api("il2cpp_init");
    void *init = dlsym(library, mapped ?: "il2cpp_init");
    if (!init) return 21;
    if (after_init) {
        const char *invoke = get_il2cpp_api("il2cpp_runtime_invoke");
        int missing = fusion_check_runtime(init, dlsym(library, invoke ?: "il2cpp_runtime_invoke")); // 22 = il2cpp_init, 25 = Runtime::Invoke
        if (missing) return missing;
        if (!fusion_run_after_il2cpp_init(init, after_init)) return 22;
    }
    Class type = [NSBundle bundleWithPath:@(framework_path)].principalClass;
    if (![type respondsToSelector:@selector(getInstance)]) { if (after_init) unhook(init); return 23; }
    unity = [type getInstance];
    if (!unity) { if (after_init) unhook(init); return 24; }
    write_log_level(5, "Unity: principal class ready");
    fusioncore_install_url_bridge();
    if (![unity appController]) [unity setExecuteHeader:find_image(YES, NULL)];
    static char name[] = "FusionCore"; static char *argv[] = {name, NULL};
    write_log_level(5, "Unity: runEmbedded");
    [unity runEmbeddedWithArgc:1 argv:argv appLaunchOpts:nil];
    write_log_level(5, "Unity: runEmbedded returned");
    // The app uses UIScene (required by newer SDKs) and Unity creates its window without a scene: without this it never shows up.
    id controller = [unity appController];
    UIWindow *window = [controller respondsToSelector:@selector(window)] ? [controller performSelector:@selector(window)] : nil;
    if (window && !window.windowScene) {
        for (UIScene *scene in UIApplication.sharedApplication.connectedScenes)
            if ([scene isKindOfClass:UIWindowScene.class]) { window.windowScene = (UIWindowScene *)scene; [window makeKeyAndVisible]; break; }
    }
    return 0;
}

// With UIScene, iOS no longer notifies the UIApplicationDelegate, and Unity needs those events to pause and resume.
FUSION_API void fusioncore_unity_lifecycle(int event)
{
    id<UIApplicationDelegate> app = unity ? (id<UIApplicationDelegate>)[unity appController] : nil;
    UIApplication *application = UIApplication.sharedApplication;
    SEL selectors[] = {@selector(applicationWillResignActive:), @selector(applicationDidEnterBackground:), @selector(applicationWillEnterForeground:),
                       @selector(applicationDidBecomeActive:), @selector(applicationWillTerminate:)};
    if (event < 0 || event > 4 || ![app respondsToSelector:selectors[event]]) return;
    switch (event) {
        case 0: [app applicationWillResignActive:application]; break;
        case 1: [app applicationDidEnterBackground:application]; break;
        case 2: [app applicationWillEnterForeground:application]; break;
        case 3: [app applicationDidBecomeActive:application]; break;
        case 4: [app applicationWillTerminate:application]; break;
    }
}

FUSION_API void *fusioncore_unity_view_controller(void)
{
    id app = unity ? [unity appController] : nil;
    return app && [app respondsToSelector:@selector(rootViewController)] ? (__bridge void *)[app performSelector:@selector(rootViewController)] : NULL;
}

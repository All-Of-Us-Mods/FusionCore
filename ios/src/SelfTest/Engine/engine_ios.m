// The iOS shell of the test engine: the same entry point as UnityFramework ("Unity as a Library"), without any Unity code.
#import <Foundation/Foundation.h>
#import <mach-o/loader.h>

extern int il2cpp_init(const char *);
extern void engine_change_scene(void);

@interface TestEngine : NSObject
+ (instancetype)getInstance;
- (void)setExecuteHeader:(const struct mach_header_64 *)header;
- (void)runEmbeddedWithArgc:(int)argc argv:(char **)argv appLaunchOpts:(NSDictionary *)options;
- (id)appController;
@end

@implementation TestEngine
+ (instancetype)getInstance { static TestEngine *shared; static dispatch_once_t once; dispatch_once(&once, ^{ shared = [self new]; }); return shared; }
- (void)setExecuteHeader:(const struct mach_header_64 *)header { (void)header; }
- (void)runEmbeddedWithArgc:(int)argc argv:(char **)argv appLaunchOpts:(NSDictionary *)options
{
    (void)argc; (void)argv; (void)options;
    il2cpp_init("test");
    engine_change_scene();
}
- (id)appController { return nil; }
@end

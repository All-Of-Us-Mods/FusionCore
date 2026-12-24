using FusionCore.Core;
using Foundation;

namespace FusionCore.App;

[Register("AppDelegate")]
public sealed class AppDelegate : UIApplicationDelegate
{
    // Some components read UIApplication.delegate.window even when UIScene is used.
    private UIWindow? _window;
    public override UIWindow? Window
    {
        get => SceneDelegate.CurrentWindow(_window);
        set => _window = value;
    }

    internal bool UsesWindow(UIWindow? window) => _window == window;

    public override bool FinishedLaunching(UIApplication application, NSDictionary? launchOptions) => true;
    public override void WillTerminate(UIApplication application) => SceneDelegate.Unity(4);
}

/// <summary>The app window, the loading window on top of it, and the lifecycle events passed on to Unity.</summary>
[Register("SceneDelegate")]
public sealed class SceneDelegate : UIResponder, IUIWindowSceneDelegate
{
    [Export("window")] public UIWindow? Window { get; set; }
    static UIWindow? _overlay;

    internal static UIWindow? CurrentWindow(UIWindow? main)
    {
        // While loading, the progress window may be in the foreground.
        var active = main?.WindowScene?.KeyWindow;
        return active is null || active == _overlay ? main : active;
    }

    [Export("sceneDidDisconnect:")]
    public void DidDisconnect(UIScene scene)
    {
        if (UIApplication.SharedApplication.Delegate is AppDelegate app && app.UsesWindow(Window))
            app.Window = null;
    }

    [Export("scene:willConnectToSession:options:")]
    public void WillConnect(UIScene scene, UISceneSession session, UISceneConnectionOptions options)
    {
        if (scene is not UIWindowScene windowScene) return;
        Window = new UIWindow(windowScene) { TintColor = UIColor.SystemTeal, BackgroundColor = UIColor.Black, OverrideUserInterfaceStyle = UIUserInterfaceStyle.Dark };
        if (UIApplication.SharedApplication.Delegate is AppDelegate app) app.Window = Window;
        var screen = new MainScreen(); Window.RootViewController = screen; Window.MakeKeyAndVisible();
    }

    [Export("sceneWillResignActive:")] public void WillResignActive(UIScene scene) => Unity(0);
    [Export("sceneDidEnterBackground:")] public void DidEnterBackground(UIScene scene) => Unity(1);
    [Export("sceneWillEnterForeground:")] public void WillEnterForeground(UIScene scene) { Unity(2); (Window?.RootViewController as MainScreen)?.Resumed(); }
    [Export("sceneDidBecomeActive:")] public void DidBecomeActive(UIScene scene) => Unity(3);
    internal static void Unity(int lifecycleEvent) { if (IosGame.IsOpen) Fusion.fusioncore_unity_lifecycle(lifecycleEvent); }

    internal static void Cover(UIWindowScene scene, UIViewController screen)
    {
        _overlay = new UIWindow(scene) { RootViewController = screen, WindowLevel = UIWindowLevel.Alert + 1, BackgroundColor = UIColor.Clear, OverrideUserInterfaceStyle = UIUserInterfaceStyle.Dark, TintColor = UIColor.SystemTeal };
        _overlay.MakeKeyAndVisible();
    }
    internal static void Uncover() { if (_overlay is null) return; _overlay.Hidden = true; _overlay = null; }
}

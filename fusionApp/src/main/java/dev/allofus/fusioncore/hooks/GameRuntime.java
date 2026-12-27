package dev.allofus.fusioncore.hooks;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Context;
import android.content.ContextWrapper;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.graphics.Insets;
import android.os.Bundle;
import android.os.IBinder;
import android.os.PersistableBundle;
import android.os.UserHandle;
import android.util.Log;
import android.view.ContextThemeWrapper;
import android.view.LayoutInflater;
import android.view.WindowInsets;
import android.view.ViewGroup;

import java.io.File;
import java.util.ArrayList;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.Collections;
import java.util.Map;
import java.util.WeakHashMap;
import java.lang.ref.WeakReference;

import dalvik.system.PathClassLoader;
import dev.allofus.fusioncore.tools.NativeLibraryManager;
import dev.allofus.fusioncore.R;
import dev.allofus.fusioncore.tools.CustomContextWrapper;

public final class GameRuntime {
    private static android.app.Application gameApplication;
    private static volatile Context gameContext;
    private static volatile GameInstrumentation gameInstrumentation;

    private GameRuntime() {}

    public static android.app.Application getGameApplication() { return gameApplication; }
    public static Context getGameContext() { return gameContext; }

    public static void initializeApplication(Context gameContext, Context fusionContext)
            throws ReflectiveOperationException {
        String className = gameContext.getApplicationInfo().className;
        if (gameApplication != null || className == null) return;
        android.app.Application application = (android.app.Application) gameContext.getClassLoader()
                .loadClass(className).getDeclaredConstructor().newInstance();
        Method attach = android.app.Application.class.getDeclaredMethod("attach", Context.class);
        attach.setAccessible(true);
        attach.invoke(application, new CustomContextWrapper(gameContext, fusionContext, application));
        gameApplication = application;
        application.onCreate();
        Log.i("GameRuntime", "Initialized application " + className);
    }

    public static Context prepareGameContext(Context gameContext, ClassLoader fusionLoader)
            throws ReflectiveOperationException {
        android.content.pm.ApplicationInfo info = gameContext.getApplicationInfo();
        ArrayList<String> apks = new ArrayList<>();
        apks.add(info.sourceDir);
        if (info.splitSourceDirs != null) Collections.addAll(apks, info.splitSourceDirs);
        ClassLoader gameLoader = new GameClassLoader(String.join(File.pathSeparator, apks),
                info.nativeLibraryDir, fusionLoader);
        return new ContextWrapper(gameContext) {
            @Override public ClassLoader getClassLoader() { return gameLoader; }
        };
    }

    public static void dispatchToGame(Intent intent) {
        GameInstrumentation instrumentation = gameInstrumentation;
        if (instrumentation == null) return;
        instrumentation.dispatchToGame(intent);
    }

    private static final class GameClassLoader extends PathClassLoader {
        GameClassLoader(String dexPath, String libraryPath, ClassLoader parent) {
            super(dexPath, libraryPath, parent);
        }

        @Override protected Class<?> loadClass(String name, boolean resolve) throws ClassNotFoundException {
            synchronized (this) {
                Class<?> loaded = findLoadedClass(name);
                if (loaded == null) {
                    boolean platform = name.startsWith("java.") || name.startsWith("javax.") ||
                            name.startsWith("android.") || name.startsWith("dalvik.") ||
                            name.startsWith("sun.") || name.startsWith("org.w3c.") ||
                            name.startsWith("org.xml.") || name.startsWith("dev.allofus.fusioncore.");
                    if (!platform) {
                        try { loaded = findClass(name); }
                        catch (ClassNotFoundException ignored) { }
                    }
                    if (loaded == null) loaded = super.loadClass(name, false);
                }
                if (resolve) resolveClass(loaded);
                return loaded;
            }
        }

        @Override public String findLibrary(String name) {
            String override = NativeLibraryManager.findLibrary(name);
            return override != null ? override : super.findLibrary(name);
        }
    }

    public static void install(Context context) throws ReflectiveOperationException {
        gameContext = context;
        Class<?> threadClass = Class.forName("android.app.ActivityThread");
        Method currentThread = threadClass.getDeclaredMethod("currentActivityThread");
        currentThread.setAccessible(true);
        Object thread = currentThread.invoke(null);
        Field instrumentation = threadClass.getDeclaredField("mInstrumentation");
        instrumentation.setAccessible(true);
        Instrumentation original = (Instrumentation) instrumentation.get(thread);
        GameInstrumentation wrapper;
        if (original instanceof GameInstrumentation) {
            wrapper = (GameInstrumentation)original;
        } else {
            wrapper = new GameInstrumentation(original, context);
        }
        instrumentation.set(thread, wrapper);
        gameInstrumentation = wrapper;
        Log.i("GameRuntime", "Installed activity loading");
    }

    private static final class GameInstrumentation extends Instrumentation {
        private final Instrumentation original;
        private final Context gameContext;
        private final Map<Activity, Intent> pendingIntents = Collections.synchronizedMap(new WeakHashMap<>());
        private final java.util.Set<Activity> gameActivities = Collections.newSetFromMap(new WeakHashMap<>());
        private volatile WeakReference<Activity> lastGameActivity = new WeakReference<>(null);

        GameInstrumentation(Instrumentation original, Context gameContext) {
            this.original = original;
            this.gameContext = gameContext;
        }

        public void dispatchToGame(Intent intent) {
            var activity = lastGameActivity.get();
            if (activity == null || activity.isFinishing() || activity.isDestroyed()) return;
            try {
                activity.startActivity(intent);
            } catch (Exception e) {
                Log.e("GameInstrumentation", "Failed to dispatchToGame", e);
            }
        }

        @Override public Activity newActivity(ClassLoader loader, String name, Intent intent)
                throws InstantiationException, IllegalAccessException, ClassNotFoundException {
            intent.setExtrasClassLoader(gameContext.getClassLoader());
            if (!InstrumentationHooks.isDynamicIntent(intent)) return original.newActivity(loader, name, intent);
            Intent target = InstrumentationHooks.resolveOriginalIntent(intent);
            if (target == null || target.getComponent() == null) {
                throw new InstantiationException("Missing dynamic activity intent");
            }
            target = new Intent(target);
            target.setExtrasClassLoader(gameContext.getClassLoader());
            if (intent.hasExtra(InstrumentationHooks.EXTRA_FUSION_CONFIG)) {
                target.putExtra(InstrumentationHooks.EXTRA_FUSION_CONFIG,
                        intent.<android.os.Parcelable>getParcelableExtra(InstrumentationHooks.EXTRA_FUSION_CONFIG));
            }
            if (intent.hasExtra(InstrumentationHooks.EXTRA_TARGET_ORIENTATION)) {
                target.putExtra(InstrumentationHooks.EXTRA_TARGET_ORIENTATION,
                        intent.getIntExtra(InstrumentationHooks.EXTRA_TARGET_ORIENTATION,
                                ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED));
            }
            Activity activity = original.newActivity(gameContext.getClassLoader(),
                    target.getComponent().getClassName(), target);
            pendingIntents.put(activity, target);
            gameActivities.add(activity);
            return activity;
        }

        private void prepare(Activity activity) {
            Intent target = pendingIntents.remove(activity);
            if (target == null) return;
            try {
                activity.setIntent(target);
                Context fusionBase = activity.getBaseContext();
                Field base = ContextWrapper.class.getDeclaredField("mBase");
                base.setAccessible(true);
                base.set(activity, new CustomContextWrapper(gameContext, fusionBase));
                if (gameApplication != null) {
                    Field application = Activity.class.getDeclaredField("mApplication");
                    application.setAccessible(true);
                    application.set(activity, gameApplication);
                }
                Field resources = ContextThemeWrapper.class.getDeclaredField("mResources");
                resources.setAccessible(true);
                resources.set(activity, null);
                ActivityInfo info = gameContext.getPackageManager().getActivityInfo(
                        new android.content.ComponentName(gameContext.getPackageName(), activity.getClass().getName()), 0);
                android.content.res.Resources.Theme theme = activity.getResources().newTheme();
                theme.applyStyle(info.getThemeResource() != 0 ? info.getThemeResource()
                        : android.R.style.Theme_Black_NoTitleBar, true);
                if (android.os.Build.VERSION.SDK_INT >= 29) {
                    activity.setTheme(theme);
                } else {
                    Field oldTheme = ContextThemeWrapper.class.getDeclaredField("mTheme");
                    oldTheme.setAccessible(true);
                    oldTheme.set(activity, theme);
                }
                InstrumentationHooks.applyTargetOrientation(activity);
                if (target.hasExtra(InstrumentationHooks.EXTRA_FUSION_CONFIG)) {
                    ViewGroup decor = (ViewGroup) activity.getWindow().getDecorView();
                    if (android.os.Build.VERSION.SDK_INT >= 30) {
                        ViewGroup content = decor.findViewById(android.R.id.content);
                        int paddingTop = content.getPaddingTop();
                        int captionBar = WindowInsets.Type.captionBar();
                        decor.setOnApplyWindowInsetsListener((view, insets) -> {
                            int caption = insets.getInsets(captionBar).top;
                            content.setPadding(content.getPaddingLeft(), paddingTop + caption,
                                    content.getPaddingRight(), content.getPaddingBottom());
                            if (caption == 0) return view.onApplyWindowInsets(insets);
                            return view.onApplyWindowInsets(new WindowInsets.Builder(insets)
                                    .setInsets(captionBar, Insets.NONE)
                                    .setInsetsIgnoringVisibility(captionBar, Insets.NONE)
                                    .build());
                        });
                    }
                    Context loadingTheme = new ContextThemeWrapper(fusionBase, androidx.appcompat.R.style.Theme_AppCompat);
                    decor.addView(LayoutInflater.from(loadingTheme).inflate(R.layout.loading_view, decor, false));
                }
            } catch (Exception e) {
                throw new IllegalStateException("Cannot prepare activity", e);
            }
        }

        @Override public void callActivityOnCreate(Activity activity, Bundle state) {
            prepare(activity);
            original.callActivityOnCreate(activity, state);
        }
        @Override public void callActivityOnCreate(Activity activity, Bundle state, PersistableBundle persistentState) {
            prepare(activity);
            original.callActivityOnCreate(activity, state, persistentState);
        }
        @Override
        public void callActivityOnResume(Activity activity) {
            if (!gameActivities.contains(activity)) return;
            InstrumentationHooks.applyTargetOrientation(activity);
            original.callActivityOnResume(activity);
            lastGameActivity = new WeakReference<>(activity);
        }
        
        @Override public void callActivityOnNewIntent(Activity activity, Intent intent) {
            Intent target = InstrumentationHooks.resolveOriginalIntent(intent);
            original.callActivityOnNewIntent(activity, target != null ? target : intent);
        }
        @Override
        public void callActivityOnDestroy(Activity activity) {
            pendingIntents.remove(activity);
            gameActivities.remove(activity);
            Activity last = lastGameActivity.get();
            if (last == activity) {
                lastGameActivity = new WeakReference<>(null);
            }
            original.callActivityOnDestroy(activity);
        }
        
        @Override public boolean onException(Object object, Throwable error) {
            return original.onException(object, error);
        }

        private Intent wrap(Intent intent) {
            if (intent == null || intent.getComponent() == null || InstrumentationHooks.isDynamicIntent(intent)) return intent;
            String packageName = intent.getComponent().getPackageName();
            String className = intent.getComponent().getClassName();
            String gamePackage = gameContext.getPackageName();
            if (packageName.equals(gamePackage) && className.contains(dev.allofus.fusioncore.BuildConfig.APPLICATION_ID)) {
                Intent redirected = new Intent(intent);
                redirected.setComponent(new android.content.ComponentName(dev.allofus.fusioncore.BuildConfig.APPLICATION_ID, className));
                return redirected;
            }
            if (!packageName.equals(gameContext.getPackageName()) &&
                    !packageName.equals(dev.allofus.fusioncore.BuildConfig.APPLICATION_ID)) return intent;
            if (className.startsWith("dev.allofus.fusioncore.")) return intent;
            Intent wrapped = InstrumentationHooks.getInjectedIntent(intent);
            wrapped.setComponent(new android.content.ComponentName(
                    dev.allofus.fusioncore.BuildConfig.APPLICATION_ID,
                    dev.allofus.fusioncore.SecondaryStubActivity.class.getName()));
            return wrapped;
        }

        private ActivityResult start(Class<?> targetType, Context who, IBinder contextThread,
                                     IBinder token, Object target, Intent intent, int requestCode,
                                     Bundle options, UserHandle user) {
            try {
                Class<?>[] types = user == null
                        ? new Class<?>[] {Context.class, IBinder.class, IBinder.class, targetType, Intent.class, int.class, Bundle.class}
                        : new Class<?>[] {Context.class, IBinder.class, IBinder.class, targetType, Intent.class, int.class, Bundle.class, UserHandle.class};
                Method method = Instrumentation.class.getDeclaredMethod("execStartActivity", types);
                method.setAccessible(true);
                Object[] args = user == null
                        ? new Object[] {who, contextThread, token, target, wrap(intent), requestCode, options}
                        : new Object[] {who, contextThread, token, target, wrap(intent), requestCode, options, user};
                return (ActivityResult) method.invoke(original, args);
            } catch (InvocationTargetException e) {
                Throwable cause = e.getCause();
                if (cause instanceof RuntimeException) throw (RuntimeException) cause;
                if (cause instanceof Error) throw (Error) cause;
                throw new IllegalStateException("Cannot launch activity", cause);
            } catch (ReflectiveOperationException e) {
                throw new IllegalStateException("Cannot dispatch activity", e);
            }
        }

        public ActivityResult execStartActivity(Context who, IBinder thread, IBinder token,
                                                Activity target, Intent intent, int code, Bundle options) {
            return start(Activity.class, who, thread, token, target, intent, code, options, null);
        }
        public ActivityResult execStartActivity(Context who, IBinder thread, IBinder token,
                                                String target, Intent intent, int code, Bundle options) {
            return start(String.class, who, thread, token, target, intent, code, options, null);
        }
        public ActivityResult execStartActivity(Context who, IBinder thread, IBinder token,
                                                Activity target, Intent intent, int code, Bundle options, UserHandle user) {
            return start(Activity.class, who, thread, token, target, intent, code, options, user);
        }
    }
}
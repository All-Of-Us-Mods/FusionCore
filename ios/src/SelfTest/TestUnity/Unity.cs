namespace UnityEngine;
public enum LogType { Error, Assert, Warning, Log, Exception }
public static class Application { public static void CallLogCallback(string logString, string stackTrace, LogType type, bool invokedOnMainThread) { } }

/* Glowbeat.exe: runs Glowbeat on the Python bundled next to it, inside this process, with no console. */
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

typedef int (*PyMainFn)(int, wchar_t **);

static void fail(const wchar_t *what) {
    wchar_t msg[1024];
    swprintf(msg, 1024, L"Glowbeat could not start.\n\n%ls\n\nReinstalling Glowbeat usually fixes this.", what);
    MessageBoxW(NULL, msg, L"Glowbeat", MB_ICONERROR | MB_OK);
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR cmd, int show) {
    static wchar_t exe[MAX_PATH], dir[MAX_PATH], rt[MAX_PATH], dll[MAX_PATH], script[MAX_PATH];
    (void)inst; (void)prev; (void)cmd; (void)show;
    if (!GetModuleFileNameW(NULL, exe, MAX_PATH)) { fail(L"Could not find its own folder."); return 1; }
    wcscpy(dir, exe);
    wchar_t *slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;
    swprintf(rt, MAX_PATH, L"%ls\\runtime", dir);
    swprintf(dll, MAX_PATH, L"%ls\\python312.dll", rt);
    swprintf(script, MAX_PATH, L"%ls\\app\\run_glowbeat.pyw", dir);
    if (GetFileAttributesW(script) == INVALID_FILE_ATTRIBUTES) { fail(L"The app files are missing."); return 1; }

    /* only the bundled Python, never settings from another Python on this PC */
    SetEnvironmentVariableW(L"PYTHONHOME", rt);
    SetEnvironmentVariableW(L"PYTHONPATH", NULL);
    SetEnvironmentVariableW(L"PYTHONSTARTUP", NULL);
    SetEnvironmentVariableW(L"PYTHONNOUSERSITE", L"1");
    SetEnvironmentVariableW(L"PYTHONUTF8", L"1");
    SetEnvironmentVariableW(L"QT_PLUGIN_PATH", NULL);
    SetEnvironmentVariableW(L"QT_QPA_PLATFORM_PLUGIN_PATH", NULL);
    SetDllDirectoryW(rt);

    HMODULE py = LoadLibraryExW(dll, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!py) { fail(L"Its Python runtime is missing or damaged."); return 1; }
    /* Qt's Python bindings use the stable ABI library; load it now so they always find it */
    static wchar_t abi3[MAX_PATH];
    swprintf(abi3, MAX_PATH, L"%ls\\python3.dll", rt);
    LoadLibraryExW(abi3, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    PyMainFn py_main = (PyMainFn)(void *)GetProcAddress(py, "Py_Main");
    if (!py_main) { fail(L"Its Python runtime is damaged."); return 1; }

    int argc = 0;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    wchar_t **pargv = (wchar_t **)calloc((size_t)argc + 4, sizeof(wchar_t *));
    int n = 0;
    pargv[n++] = exe;
    pargv[n++] = L"-s";        /* no per user site packages */
    pargv[n++] = script;
    for (int i = 1; i < argc; i++) pargv[n++] = argv[i];
    return py_main(n, pargv);
}

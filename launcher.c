/* FS8C_MPA.exe: runs runtime\app\mpa_tc_gui.py with the Python in runtime\, so no installed Python is needed. Built by build_exe.py, which defines PYTHON_DLL.
 * python3xx.dll is loaded at run time: a normal link would force the DLL to sit beside the exe instead of inside runtime\. */
#include <wchar.h>
#include <windows.h>

#define PATH_CHARS 32768 /* longest path Windows accepts */

typedef int (*py_main_t)(int argc, wchar_t **argv);

static wchar_t exe[PATH_CHARS], dll[PATH_CHARS], script[PATH_CHARS];

static int fail(const wchar_t *text)
{
    MessageBoxW(NULL, text, L"FS8C MPA 指令工具", MB_ICONERROR);
    return 1;
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, wchar_t *args, int show)
{
    (void)instance, (void)previous, (void)args, (void)show;
    DWORD length = GetModuleFileNameW(NULL, exe, PATH_CHARS);
    wchar_t *slash = wcsrchr(exe, L'\\');
    if (length == 0 || length >= PATH_CHARS || slash == NULL)
        return fail(L"讀不到程式所在的資料夾。");
    int folder = (int)(slash - exe);
    if (_snwprintf(dll, PATH_CHARS - 1, L"%.*ls\\runtime\\" PYTHON_DLL, folder, exe) < 0 || _snwprintf(script, PATH_CHARS - 1, L"%.*ls\\runtime\\app\\mpa_tc_gui.py", folder, exe) < 0)
        return fail(L"資料夾路徑太長，請換到較短的路徑。");

    if (GetFileAttributesW(dll) == INVALID_FILE_ATTRIBUTES || GetFileAttributesW(script) == INVALID_FILE_ATTRIBUTES)
        return fail(L"找不到 runtime 資料夾，或裡面的檔案不完整。\n\nFS8C_MPA.exe 要和 runtime 放在一起，請複製整個 FS8C_MPA 資料夾。");
    HMODULE python = LoadLibraryExW(dll, NULL, LOAD_WITH_ALTERED_SEARCH_PATH); /* finds vcruntime140.dll beside it */
    py_main_t py_main = python ? (py_main_t)(void *)GetProcAddress(python, "Py_Main") : NULL;
    if (py_main == NULL)
        return fail(L"無法載入 runtime 裡的 Python。這個程式需要 64 位元的 Windows 10 或更新版本。");

    wchar_t *argv[] = {exe, script, NULL};
    if (py_main(2, argv) != 0) /* no console: a Python traceback would be lost without a word */
        return fail(L"程式發生錯誤，已經關閉。");
    return 0;
}

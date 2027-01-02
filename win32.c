// Windows SDK interop for Blood. All model policy and HTTP work lives in server.blood.
#define WIN32_LEAN_AND_MEAN
#define UNICODE
#define COBJMACROS
#include <winsock2.h>
#include <windows.h>
#include <winternl.h>
#include <shellapi.h>
#include <shobjidl.h>
#include <iphlpapi.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <wchar.h>
#include <windowsx.h>
#include "contract.h"

enum { ICON_MSG = WM_APP + 1, DONE_MSG, ACTION_MSG };
static NOTIFYICONDATAW icon;
static HICON icons[LOADED+1];
static UINT taskbar;
static BOOL installed;

#define THEMES L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize"
static DWORD setting(const wchar_t *path, const wchar_t *name) {
    DWORD v = 0, size = sizeof v;
    return RegGetValueW(HKEY_CURRENT_USER, path, name, RRF_RT_REG_DWORD, NULL, &v, &size) ? 0 : v;
}

static float segment(float x, float y, float ax, float ay, float bx, float by) {
    float dx = bx-ax, dy = by-ay, t = ((x-ax)*dx + (y-ay)*dy) / (dx*dx + dy*dy);
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    return hypotf(x-ax-t*dx, y-ay-t*dy);
}

// Three stacked layers on a 16-unit grid. The top layer carries the status color and the
// other two follow the taskbar. Drawn at the exact icon size with 8x8 supersampling.
static HICON layers(COLORREF top, COLORREF rest) {
    int size = GetSystemMetrics(SM_CXSMICON);
    BITMAPINFO bi = { .bmiHeader = { .biSize = sizeof(BITMAPINFOHEADER), .biWidth = size,
        .biHeight = -size, .biPlanes = 1, .biBitCount = 32, .biCompression = BI_RGB } };
    DWORD *pixels;
    HBITMAP image = CreateDIBSection(NULL, &bi, DIB_RGB_COLORS, (void **)&pixels, NULL, 0);
    if (!image) return NULL;
    for (int i = 0; i < size*size; ++i) {
        unsigned r = 0, g = 0, b = 0, hits = 0;
        for (int s = 0; s < 64; ++s) {
            float x = (i%size + (s%8 + .5f)/8)*16/size, y = (i/size + (s/8 + .5f)/8)*16/size;
            float side = x < 8 ? 1.5f : 14.5f;
            COLORREF color;
            if (fabsf(x-8)/7.5f + fabsf(y-4.5f)/3.5f <= 1) color = top;
            else if (segment(x, y, side, 8.1f, 8, 11) <= .95f || segment(x, y, side, 11.6f, 8, 14.5f) <= .95f) color = rest;
            else continue;
            r += GetRValue(color); g += GetGValue(color); b += GetBValue(color); ++hits;
        }
        pixels[i] = (hits*255/64) << 24 | (r/64) << 16 | (g/64) << 8 | b/64; // premultiplied
    }
    HBITMAP mask = CreateBitmap(size, size, 1, 1, NULL);
    ICONINFO info = { TRUE, 0, 0, mask, image };
    HICON result = CreateIconIndirect(&info);
    DeleteObject(mask);
    DeleteObject(image);
    return result;
}

static void draw_icons(void) {
    BOOL light = setting(THEMES, L"SystemUsesLightTheme") != 0;
    COLORREF rest = light ? RGB(36,40,44) : RGB(233,236,238), gray = light ? RGB(110,120,130) : RGB(150,160,170);
    for (int i = 0; i <= LOADED; ++i) if (icons[i]) DestroyIcon(icons[i]);
    icons[OFF] = layers(gray, gray);
    icons[IDLE] = layers(light ? RGB(200,72,24) : RGB(255,122,61), rest);
    icons[LOADED] = layers(light ? RGB(88,111,20) : RGB(163,184,75), rest);
}

static void publish(void) {
    if (installed && Shell_NotifyIconW(NIM_MODIFY, &icon)) return;
    installed = Shell_NotifyIconW(NIM_ADD, &icon);
    if (installed) {
        icon.uVersion = NOTIFYICON_VERSION_4;
        Shell_NotifyIconW(NIM_SETVERSION, &icon);
    }
}

#include "panel.h"

static LRESULT CALLBACK window_proc(HWND window, UINT msg, WPARAM w, LPARAM l) {
    // Explorer can send callbacks directly to this procedure while GetMessage
    // waits. Post a separate event for Blood, outside the shell callback.
    if (msg == ICON_MSG) {
        static ULONGLONG lastClick;
        switch (LOWORD(l)) { // v4 packs the icon ID in the high word
        case WM_RBUTTONUP:
        case WM_CONTEXTMENU:
            PostMessageW(window, ACTION_MSG, SHOW_MENU, 0);
            break;
        case WM_LBUTTONUP:
        case WM_LBUTTONDBLCLK:
        case NIN_SELECT:
        case NIN_KEYSELECT: {
            ULONGLONG now = GetTickCount64();
            if (!lastClick || now - lastClick > GetDoubleClickTime()) {
                lastClick = now;
                PostMessageW(window, ACTION_MSG, OPEN_WEB, 0);
            }
            break;
        }
        }
        return 0;
    }
    if (taskbar && msg == taskbar) {
        installed = FALSE;
        publish();
        return 0;
    }
    if (msg == WM_SETTINGCHANGE && l && !wcscmp((const wchar_t *)l, L"ImmersiveColorSet")) {
        draw_icons();
        icon.hIcon = icons[panel.color];
        if (installed) publish();
        return 0;
    }
    if (msg == WM_DESTROY) PostQuitMessage(0);
    return DefWindowProcW(window, msg, w, l);
}

int tray_init(void) {
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    HANDLE mutex = CreateMutexW(NULL, FALSE, L"Local\\BasaltAdaTray");
    if (!mutex || GetLastError() == ERROR_ALREADY_EXISTS) return 0;
    WNDCLASSW wc = { .lpfnWndProc = window_proc, .hInstance = GetModuleHandleW(NULL),
                     .lpszClassName = L"BasaltAdaTray" };
    if (!RegisterClassW(&wc)) return 0;
    icon.cbSize = sizeof(icon);
    icon.hWnd = CreateWindowExW(WS_EX_TOOLWINDOW, wc.lpszClassName, L"Basalt-Ada", WS_OVERLAPPED,
                                0, 0, 0, 0, NULL, NULL, wc.hInstance, NULL);
    if (!icon.hWnd || !SetTimer(icon.hWnd, 1, 3000, NULL)) return 0;
    taskbar = RegisterWindowMessageW(L"TaskbarCreated");
    draw_icons();
    icon.uID = 1;
    icon.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP;
    icon.uCallbackMessage = ICON_MSG;
    return 1;
}

void tray_show(unsigned state, const wchar_t *tip) {
    icon.hIcon = icons[state];
    wcsncpy_s(icon.szTip, ARRAYSIZE(icon.szTip), tip, _TRUNCATE);
    SetWindowTextW(icon.hWnd, icon.szTip);
    publish();
}

void tray_error(const wchar_t *message) {
    MessageBoxW(icon.hWnd, message, L"Basalt-Ada", MB_OK | MB_ICONWARNING);
}

void tray_cleanup(void) {
    if (panel.window) DestroyWindow(panel.window);
    Shell_NotifyIconW(NIM_DELETE, &icon);
    for (int i = 0; i <= LOADED; ++i) DestroyIcon(icons[i]);
    DestroyWindow(icon.hWnd);
}

unsigned tray_next(void) {
    MSG m;
    while (GetMessageW(&m, NULL, 0, 0) > 0) {
        if (m.message == WM_TIMER && m.hwnd == icon.hWnd) {
            if (!installed) publish();
            return TICK;
        }
        if (m.message == DONE_MSG) return DONE;
        if (m.message == ACTION_MSG && m.hwnd == icon.hWnd) return (unsigned)m.wParam;
        if (panel.window && IsWindowVisible(panel.window) && panel_input(&m)) continue;
        DispatchMessageW(&m);
    }
    return QUIT;
}

// Each slot has one producer. A modal Windows menu can consume DONE_MSG, so the
// Blood loop also collects completed slots on the next timer tick.
extern unsigned tray_work(unsigned, const BYTE *, size_t, BYTE *, size_t);
typedef struct {
    volatile LONG done;
    unsigned kind, result;
    size_t length;
    BYTE *input;
    BYTE output[65536];
} Job;
static Job jobs[3]; // poll, server command, Web UI check

static DWORD WINAPI worker(void *context) {
    Job *j = context;
    j->result = tray_work(j->kind, j->input, j->length, j->output, sizeof j->output);
    free(j->input);
    InterlockedExchange(&j->done, 1);
    PostMessageW(icon.hWnd, DONE_MSG, 0, 0);
    return 0;
}

int tray_submit(unsigned slot, unsigned kind, const BYTE *bytes, size_t n) {
    Job *j = &jobs[slot];
    if (j->kind) return 1;
    j->input = malloc(n + 1);
    if (!j->input) return 0;
    if (n) memcpy(j->input, bytes, n);
    j->length = n;
    j->kind = kind;
    memset(j->output, 0, sizeof j->output);
    if (QueueUserWorkItem(worker, j, WT_EXECUTELONGFUNCTION)) return 1;
    j->kind = 0;
    free(j->input);
    return 0;
}

unsigned tray_take(unsigned slot, unsigned *result, BYTE *out, size_t capacity) {
    Job *j = &jobs[slot];
    if (!InterlockedExchange(&j->done, 0)) return 0;
    unsigned kind = j->kind;
    j->kind = 0;
    *result = j->result;
    if (capacity) memcpy(out, j->output, min(capacity, sizeof j->output));
    return kind;
}

int tray_launch(const wchar_t *root, const wchar_t *cmd) {
    wchar_t path[MAX_PATH];
    DWORD n = ExpandEnvironmentStringsW(L"%USERPROFILE%\\.cache\\basalt", path, MAX_PATH);
    if (!n || n > MAX_PATH) return 0;
    CreateDirectoryW(path, NULL);
    if (wcscat_s(path, MAX_PATH, L"\\tray-server.log")) return 0;
    SECURITY_ATTRIBUTES sa = { sizeof(sa), NULL, TRUE };
    HANDLE log = CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE,
                             &sa, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (log == INVALID_HANDLE_VALUE) return 0;
    HANDLE in = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                            &sa, OPEN_EXISTING, 0, NULL);
    STARTUPINFOW si = { .cb = sizeof(si), .dwFlags = STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW,
                        .wShowWindow = SW_HIDE, .hStdInput = in, .hStdOutput = log, .hStdError = log };
    PROCESS_INFORMATION pi;
    wchar_t *line = _wcsdup(cmd);
    BOOL ok = line && CreateProcessW(NULL, line, NULL, NULL, TRUE, CREATE_NO_WINDOW,
                                     NULL, root, &si, &pi);
    free(line);
    CloseHandle(log);
    CloseHandle(in);
    if (ok) {
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
    }
    return ok;
}

static DWORD port_owner(USHORT port) {
    DWORD size = 0, pid = 0;
    GetExtendedTcpTable(NULL, &size, FALSE, AF_INET, TCP_TABLE_OWNER_PID_LISTENER, 0);
    MIB_TCPTABLE_OWNER_PID *t = malloc(size);
    if (t && !GetExtendedTcpTable(t, &size, FALSE, AF_INET, TCP_TABLE_OWNER_PID_LISTENER, 0)) {
        for (DWORD i = 0; i < t->dwNumEntries; ++i) {
            MIB_TCPROW_OWNER_PID row = t->table[i];
            if (_byteswap_ushort((USHORT)row.dwLocalPort) != port ||
                (row.dwLocalAddr != 0 && row.dwLocalAddr != 0x0100007f)) continue;
            if (pid && pid != row.dwOwningPid) { pid = 0; break; }
            pid = row.dwOwningPid;
        }
    }
    free(t);
    return pid;
}

// Basalt's actual server is python -m serve.server. Pin the handle and require
// the installation-specific engine and config arguments, even for external starts.
HANDLE tray_listener(USHORT port, const wchar_t *engine, const wchar_t *config) {
    DWORD pid = port_owner(port);
    if (!pid) return NULL;
    HANDLE h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE | SYNCHRONIZE, FALSE, pid);
    if (!h) return NULL;
    typedef NTSTATUS (NTAPI *Query)(HANDLE, PROCESSINFOCLASS, PVOID, ULONG, PULONG);
    Query query = (Query)GetProcAddress(GetModuleHandleW(L"ntdll.dll"), "NtQueryInformationProcess");
    // ProcessCommandLineInformation, available since Windows 8.1
    BYTE buf[66000];
    ULONG size;
    BOOL module = FALSE, exe = FALSE, cfg = FALSE;
    if (query && query(h, (PROCESSINFOCLASS)60, buf, sizeof buf, &size) >= 0) {
        int argc;
        wchar_t **argv = CommandLineToArgvW(((UNICODE_STRING *)buf)->Buffer, &argc);
        if (argv) {
            for (int i = 1; i + 1 < argc; ++i) {
                if (!wcscmp(argv[i], L"-m") && !wcscmp(argv[i+1], L"serve.server")) module = TRUE;
                if (!wcscmp(argv[i], L"--engine-bin") && !_wcsicmp(argv[i+1], engine)) exe = TRUE;
                if (!wcscmp(argv[i], L"--config") && !_wcsicmp(argv[i+1], config)) cfg = TRUE;
            }
            LocalFree(argv);
        }
    }
    if (module && exe && cfg && port_owner(port) == pid) return h;
    CloseHandle(h);
    return NULL;
}

int tray_stop(HANDLE h, USHORT port) {
    return GetProcessId(h) == port_owner(port) && TerminateProcess(h, 0) &&
           WaitForSingleObject(h, 5000) == WAIT_OBJECT_0;
}

#define RUN_KEY L"Software\\Microsoft\\Windows\\CurrentVersion\\Run"
#define RUN_VALUE L"BasaltAdaTray"

static unsigned to_utf8(const wchar_t *src, BYTE *out, size_t cap) {
    if (!src || !*src || !cap) return 0;
    int n = WideCharToMultiByte(CP_UTF8, 0, src, -1, (char *)out, (int)cap, NULL, NULL);
    return n > 1 ? (unsigned)(n - 1) : 0;
}

unsigned tray_saved_root(BYTE *out, size_t cap) {
    wchar_t path[MAX_PATH] = {0};
    DWORD bytes = sizeof path;
    if (RegGetValueW(HKEY_CURRENT_USER, PREFS, L"Root", RRF_RT_REG_SZ, NULL, path, &bytes)) return 0;
    return to_utf8(path, out, cap);
}

int tray_save_root(const wchar_t *root) {
    if (!root || !*root) return 0;
    DWORD bytes = (DWORD)((wcslen(root) + 1) * sizeof(wchar_t));
    return RegSetKeyValueW(HKEY_CURRENT_USER, PREFS, L"Root", REG_SZ, root, bytes) == ERROR_SUCCESS;
}

unsigned tray_exe_dir(BYTE *out, size_t cap) {
    wchar_t path[MAX_PATH] = {0};
    DWORD n = GetModuleFileNameW(NULL, path, ARRAYSIZE(path));
    if (!n || n >= ARRAYSIZE(path)) return 0;
    wchar_t *slash = wcsrchr(path, L'\\');
    if (!slash) return 0;
    *slash = 0;
    return to_utf8(path, out, cap);
}

unsigned tray_pick_folder(const wchar_t *initial, BYTE *out, size_t cap) {
    HRESULT init = CoInitializeEx(NULL, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
    if (FAILED(init) && init != RPC_E_CHANGED_MODE) return 0;
    unsigned written = 0;
    IFileOpenDialog *dlg = NULL;
    if (SUCCEEDED(CoCreateInstance(&CLSID_FileOpenDialog, NULL, CLSCTX_INPROC_SERVER, &IID_IFileOpenDialog, (void **)&dlg))) {
        DWORD opts = 0;
        if (SUCCEEDED(IFileOpenDialog_GetOptions(dlg, &opts)))
            IFileOpenDialog_SetOptions(dlg, opts | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST);
        IFileOpenDialog_SetTitle(dlg, L"Select Basalt installation folder");
        if (initial && *initial) {
            IShellItem *start = NULL;
            if (SUCCEEDED(SHCreateItemFromParsingName(initial, NULL, &IID_IShellItem, (void **)&start))) {
                IFileOpenDialog_SetFolder(dlg, start);
                IShellItem_Release(start);
            }
        }
        if (SUCCEEDED(IFileOpenDialog_Show(dlg, NULL))) {
            IShellItem *item = NULL;
            if (SUCCEEDED(IFileOpenDialog_GetResult(dlg, &item))) {
                PWSTR path = NULL;
                if (SUCCEEDED(IShellItem_GetDisplayName(item, SIGDN_FILESYSPATH, &path))) {
                    written = to_utf8(path, out, cap);
                    CoTaskMemFree(path);
                }
                IShellItem_Release(item);
            }
        }
        IFileOpenDialog_Release(dlg);
    }
    if (SUCCEEDED(init)) CoUninitialize();
    return written;
}

int tray_autostart_get(void) {
    wchar_t value[MAX_PATH + 8] = {0};
    DWORD bytes = sizeof value;
    return RegGetValueW(HKEY_CURRENT_USER, RUN_KEY, RUN_VALUE, RRF_RT_REG_SZ, NULL, value, &bytes) == ERROR_SUCCESS && value[0] != 0;
}

int tray_autostart_set(int enable) {
    if (!enable) {
        LSTATUS rc = RegDeleteKeyValueW(HKEY_CURRENT_USER, RUN_KEY, RUN_VALUE);
        return rc == ERROR_SUCCESS || rc == ERROR_FILE_NOT_FOUND;
    }
    wchar_t exe[MAX_PATH] = {0}, quoted[MAX_PATH + 4] = {0};
    DWORD n = GetModuleFileNameW(NULL, exe, ARRAYSIZE(exe));
    if (!n || n >= ARRAYSIZE(exe)) return 0;
    swprintf_s(quoted, ARRAYSIZE(quoted), L"\"%ls\"", exe);
    DWORD bytes = (DWORD)((wcslen(quoted) + 1) * sizeof(wchar_t));
    return RegSetKeyValueW(HKEY_CURRENT_USER, RUN_KEY, RUN_VALUE, REG_SZ, quoted, bytes) == ERROR_SUCCESS;
}

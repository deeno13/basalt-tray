// Windows SDK interop for Blood. All model policy and HTTP work lives in server.blood.
#define WIN32_LEAN_AND_MEAN
#define UNICODE
#include <winsock2.h>
#include <windows.h>
#include <winternl.h>
#include <shellapi.h>
#include <iphlpapi.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <wchar.h>

enum { ICON_MSG = WM_APP + 1, DONE_MSG, ACTION_MSG };
enum { SHOW_MENU = 3, OPEN_WEB = 4 };
static NOTIFYICONDATAW icon;
static HICON icons[3];
static UINT taskbar;
static BOOL installed;

// Fluent-style monoline status light: three round-capped basalt columns,
// antialiased with 3x3 supersampling, premultiplied BGRA.
static float seg_dist(float px, float py, float x, float y0, float y1) {
    float dy = py < y0 ? y0 - py : (py > y1 ? py - y1 : 0.0f);
    float dx = px - x;
    return sqrtf(dx * dx + dy * dy);
}

static HICON light(DWORD color) {
    BITMAPINFO bi = { .bmiHeader = { .biSize = sizeof(BITMAPINFOHEADER), .biWidth = 32,
        .biHeight = -32, .biPlanes = 1, .biBitCount = 32, .biCompression = BI_RGB } };
    DWORD *pixels;
    HBITMAP image = CreateDIBSection(NULL, &bi, DIB_RGB_COLORS, (void **)&pixels, NULL, 0);
    if (!image) return NULL;
    const float hw = 1.5f; // half stroke width: 1.5px monoline at 16px
    const float cols[3][3] = { { 9.0f, 12.0f, 24.0f }, { 16.0f, 6.0f, 24.0f }, { 23.0f, 15.0f, 24.0f } };
    float r = ((color >> 16) & 0xff) / 255.0f, g = ((color >> 8) & 0xff) / 255.0f,
          b = (color & 0xff) / 255.0f;
    for (int i = 0; i < 1024; ++i) {
        float px = i % 32, py = i / 32, cov = 0.0f;
        for (int sy = -1; sy <= 1; ++sy)
            for (int sx = -1; sx <= 1; ++sx) {
                float x = px + 0.5f + sx / 3.0f, y = py + 0.5f + sy / 3.0f;
                for (int c = 0; c < 3; ++c)
                    if (seg_dist(x, y, cols[c][0], cols[c][1], cols[c][2]) <= hw) { cov += 1.0f / 9.0f; break; }
            }
        DWORD a = (DWORD)(cov * 255.0f + 0.5f);
        pixels[i] = (a << 24) | ((DWORD)(r * a) << 16) | ((DWORD)(g * a) << 8) | (DWORD)(b * a);
    }
    BYTE mask[128] = {0};
    ICONINFO info = { TRUE, 0, 0, CreateBitmap(32, 32, 1, 1, mask), image };
    HICON result = CreateIconIndirect(&info);
    DeleteObject(info.hbmMask);
    DeleteObject(image);
    return result;
}

static void publish(void) {
    if (installed && Shell_NotifyIconW(NIM_MODIFY, &icon)) return;
    installed = Shell_NotifyIconW(NIM_ADD, &icon);
    if (installed) {
        icon.uVersion = NOTIFYICON_VERSION_4;
        Shell_NotifyIconW(NIM_SETVERSION, &icon);
    }
}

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
    if (msg == WM_DESTROY) PostQuitMessage(0);
    return DefWindowProcW(window, msg, w, l);
}

int tray_init(void) {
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
    icons[0] = light(0xffa3adb9);
    icons[1] = light(0xffffb727);
    icons[2] = light(0xff39da83);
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
    Shell_NotifyIconW(NIM_DELETE, &icon);
    for (int i = 0; i < 3; ++i) DestroyIcon(icons[i]);
    DestroyWindow(icon.hWnd);
}

unsigned tray_next(void) {
    MSG m;
    while (GetMessageW(&m, NULL, 0, 0) > 0) {
        if (m.message == WM_TIMER) {
            if (!installed) publish();
            return 1;
        }
        if (m.message == DONE_MSG) return 2;
        if (m.message == ACTION_MSG && m.hwnd == icon.hWnd) return (unsigned)m.wParam;
        DispatchMessageW(&m);
    }
    return 0;
}

#if 0 // Custom Fluent flyout disabled: unstable dismissal; using system popup.
// ---- Fluent flyout -------------------------------------------------------
// A custom-drawn, rounded, theme-aware flyout that renders the HMENU Blood
// builds, so the menu logic stays in Blood and only the surface is Fluent.
#define FLY_MAX 32
#define FLY_ITEM 32
typedef struct {
    wchar_t text[96];
    unsigned id;
    unsigned flags; // MF_GRAYED | MF_CHECKED | MF_SEPARATOR | MF_POPUP
    HMENU sub;
} FlyItem;
typedef struct {
    FlyItem it[FLY_MAX];
    int n, hover, light, width, height;
    HFONT font;
    unsigned result;
    int depth;
    BOOL done, closed, active;
} Fly;

static int g_fly_depth;
unsigned tray_popup(HMENU menu);

static int fly_theme_light(void) {
    HMODULE adv = GetModuleHandleW(L"advapi32.dll");
    if (!adv) return 1;
    typedef LONG(WINAPI *RO)(HKEY, LPCWSTR, ULONG, REGSAM, PHKEY);
    typedef LONG(WINAPI *RQ)(HKEY, LPCWSTR, LPDWORD, LPDWORD, LPBYTE, LPDWORD);
    typedef LONG(WINAPI *RC)(HKEY);
    RO ro = (RO)GetProcAddress(adv, "RegOpenKeyExW");
    RQ rq = (RQ)GetProcAddress(adv, "RegQueryValueExW");
    RC rc = (RC)GetProcAddress(adv, "RegCloseKey");
    if (!ro || !rq || !rc) return 1;
    HKEY k;
    if (ro(HKEY_CURRENT_USER, L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
           0, KEY_READ, &k)) return 1;
    DWORD v = 1, sz = sizeof v;
    rq(k, L"AppsUseLightTheme", 0, 0, (BYTE *)&v, &sz);
    rc(k);
    return v ? 1 : 0;
}

static void fly_colors(Fly *f, COLORREF *bg, COLORREF *fg, COLORREF *hov, COLORREF *sep, COLORREF *dis) {
    if (f->light) {
        *bg = RGB(243, 243, 243); *fg = RGB(26, 26, 26); *hov = RGB(232, 232, 232);
        *sep = RGB(224, 224, 224); *dis = RGB(158, 158, 158);
    } else {
        *bg = RGB(43, 43, 43); *fg = RGB(240, 240, 240); *hov = RGB(62, 62, 62);
        *sep = RGB(60, 60, 60); *dis = RGB(122, 122, 122);
    }
}

static void fly_paint(HWND hwnd) {
    Fly *f = (Fly *)GetWindowLongPtrW(hwnd, GWLP_USERDATA);
    PAINTSTRUCT ps;
    HDC dc = BeginPaint(hwnd, &ps);
    COLORREF bg, fg, hov, sep, dis;
    fly_colors(f, &bg, &fg, &hov, &sep, &dis);
    HBRUSH b = CreateSolidBrush(bg);
    RECT r = { 0, 0, f->width, f->height };
    FillRect(dc, &r, b);
    DeleteObject(b);
    SelectObject(dc, f->font);
    SetBkMode(dc, TRANSPARENT);
    for (int i = 0; i < f->n; ++i) {
        int y = i * FLY_ITEM;
        if (f->it[i].flags & MF_SEPARATOR) {
            COLORREF c = sep;
            HBRUSH sb = CreateSolidBrush(c);
            RECT s = { 12, y + FLY_ITEM / 2, f->width - 12, y + FLY_ITEM / 2 + 1 };
            FillRect(dc, &s, sb);
            DeleteObject(sb);
            continue;
        }
        if (i == f->hover) {
            HBRUSH hb = CreateSolidBrush(hov);
            HRGN hrg = CreateRoundRectRgn(4, y + 2, f->width - 4, y + FLY_ITEM - 2, 8, 8);
            FillRgn(dc, hrg, hb);
            DeleteObject(hb);
            DeleteObject(hrg);
        }
        COLORREF tc = (f->it[i].flags & MF_GRAYED) ? dis : fg;
        SetTextColor(dc, tc);
        if (f->it[i].flags & MF_CHECKED) {
            // simple check mark
            HPEN pen = CreatePen(PS_SOLID, 2, tc);
            HPEN old = (HPEN)SelectObject(dc, pen);
            MoveToEx(dc, 10, y + FLY_ITEM / 2, NULL);
            LineTo(dc, 13, y + FLY_ITEM / 2 + 4);
            LineTo(dc, 19, y + FLY_ITEM / 2 - 5);
            SelectObject(dc, old);
            DeleteObject(pen);
        }
        RECT tr = { 24, y, f->width - 20, y + FLY_ITEM };
        DrawTextW(dc, f->it[i].text, -1, &tr, DT_VCENTER | DT_SINGLELINE | DT_LEFT);
        if (f->it[i].flags & MF_POPUP) {
            HPEN pen = CreatePen(PS_SOLID, 2, tc);
            HPEN old = (HPEN)SelectObject(dc, pen);
            int cx = f->width - 14, cy = y + FLY_ITEM / 2;
            MoveToEx(dc, cx, cy - 4, NULL);
            LineTo(dc, cx + 4, cy);
            LineTo(dc, cx, cy + 4);
            SelectObject(dc, old);
            DeleteObject(pen);
        }
    }
    EndPaint(hwnd, &ps);
}

static void fly_activate(Fly *f, int i) {
    if (i < 0 || i >= f->n) return;
    FlyItem *it = &f->it[i];
    if (it->flags & (MF_SEPARATOR | MF_GRAYED)) return;
    if (it->flags & MF_POPUP) {
        unsigned sub = tray_popup(it->sub);
        if (sub) { f->result = sub; f->done = TRUE; }
        return;
    }
    f->result = it->id;
    f->done = TRUE;
}

static LRESULT CALLBACK fly_proc(HWND hwnd, UINT msg, WPARAM w, LPARAM l) {
    Fly *f = (Fly *)GetWindowLongPtrW(hwnd, GWLP_USERDATA);
    switch (msg) {
    case WM_PAINT: fly_paint(hwnd); return 0;
    case WM_MOUSEMOVE: {
        int i = (int)(l & 0xffff) / FLY_ITEM;
        if (i >= 0 && i < f->n && i != f->hover) { f->hover = i; InvalidateRect(hwnd, NULL, FALSE); }
        return 0;
    }
    case WM_LBUTTONUP: {
        int i = (int)(l & 0xffff) / FLY_ITEM;
        fly_activate(f, i);
        if (f->done) DestroyWindow(hwnd);
        return 0;
    }
    case WM_KEYDOWN:
        if (w == VK_DOWN) { f->hover = (f->hover + 1) % f->n; InvalidateRect(hwnd, NULL, FALSE); }
        else if (w == VK_UP) { f->hover = (f->hover - 1 + f->n) % f->n; InvalidateRect(hwnd, NULL, FALSE); }
        else if (w == VK_RETURN) { fly_activate(f, f->hover); if (f->done) DestroyWindow(hwnd); }
        else if (w == VK_ESCAPE) DestroyWindow(hwnd);
        return 0;
    case WM_TIMER: {
        // Dismiss on a press outside the flyout; activation is unreliable.
        POINT c;
        GetCursorPos(&c);
        RECT r;
        GetWindowRect(hwnd, &r);
        BOOL inside = c.x >= r.left && c.x < r.right && c.y >= r.top && c.y < r.bottom;
        if (!inside && f->depth == g_fly_depth &&
            ((GetAsyncKeyState(VK_LBUTTON) & 0x8000) || (GetAsyncKeyState(VK_RBUTTON) & 0x8000)))
            DestroyWindow(hwnd);
        return 0;
    }
    case WM_DESTROY: f->closed = TRUE; return 0;
    }
    return DefWindowProcW(hwnd, msg, w, l);
}
#endif

unsigned tray_popup(HMENU menu) {
    POINT p;
    GetCursorPos(&p);
    SetForegroundWindow(icon.hWnd);
    UINT cmd = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON |
                              TPM_LEFTALIGN | TPM_BOTTOMALIGN, p.x, p.y, 0, icon.hWnd, NULL);
    PostMessageW(icon.hWnd, WM_NULL, 0, 0);
    return cmd;
}

#if 0
unsigned tray_popup_flyout(HMENU menu) {
    Fly f = { 0 };
    f.light = fly_theme_light();
    f.font = CreateFontW(-15, 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                         OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY,
                         VARIABLE_PITCH, L"Segoe UI Variable Text");
    int cnt = GetMenuItemCount(menu);
    for (int i = 0; i < cnt && f.n < FLY_MAX; ++i) {
        FlyItem *it = &f.it[f.n];
        it->text[0] = 0;
        MENUITEMINFOW mii = { .cbSize = sizeof mii, .fMask = MIIM_FTYPE | MIIM_STATE | MIIM_ID | MIIM_STRING,
                              .dwTypeData = it->text, .cch = 96 };
        GetMenuItemInfoW(menu, i, TRUE, &mii);
        it->id = mii.wID;
        it->flags = mii.fType | mii.fState;
        if (mii.fType & MF_POPUP) it->sub = (HMENU)mii.wID;
        f.n++;
    }
    // size
    HDC dc = GetDC(NULL);
    SelectObject(dc, f.font);
    int w = 0;
    for (int i = 0; i < f.n; ++i) {
        if (f.it[i].flags & MF_SEPARATOR) continue;
        SIZE s;
        GetTextExtentPoint32W(dc, f.it[i].text, (int)wcslen(f.it[i].text), &s);
        if (s.cx + 44 > w) w = s.cx + 44;
    }
    ReleaseDC(NULL, dc);
    f.width = w < 160 ? 160 : w;
    f.height = f.n * FLY_ITEM;
    f.hover = 0;
    f.depth = ++g_fly_depth;

    WNDCLASSW wc = { .lpfnWndProc = fly_proc, .hInstance = GetModuleHandleW(NULL),
                     .lpszClassName = L"BasaltAdaFlyout" };
    RegisterClassW(&wc);
    POINT p;
    GetCursorPos(&p);
    int x = p.x - f.width, y = p.y - f.height; // open above-left of cursor
    if (x < 0) x = 0;
    if (y < 0) y = 0;
    HWND hwnd = CreateWindowExW(WS_EX_TOOLWINDOW, wc.lpszClassName, L"", WS_POPUP,
                                x, y, f.width, f.height, NULL, NULL, wc.hInstance, NULL);
    SetWindowLongPtrW(hwnd, GWLP_USERDATA, (LONG_PTR)&f);
    HRGN rgn = CreateRoundRectRgn(0, 0, f.width + 1, f.height + 1, 10, 10);
    SetWindowRgn(hwnd, rgn, TRUE);
    ShowWindow(hwnd, SW_SHOW);
    SetForegroundWindow(hwnd);
    SetTimer(hwnd, 1, 50, NULL);
    MSG m;
    while (GetMessageW(&m, NULL, 0, 0) > 0) {
        if (m.hwnd == hwnd) { DispatchMessageW(&m); if (f.done || f.closed) break; }
    }
    g_fly_depth--;
    DeleteObject(f.font);
    DestroyWindow(hwnd);
    return f.result;
}
#endif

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
static Job jobs[2];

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

// Native, modeless flyout. Blood supplies one snapshot on the UI thread, in readings() order.
enum { VRAM, VRAM_CAP, RAM, RAM_CAP, DECODE, PREFILL, GPU, CPU, TEMP_C, WATTS, QUEUE,
       DECODE_LAST, PREFILL_LAST, VALUE_COUNT };
enum { SIMPLE, ADVANCED, MODELS, WEB_UI, MORE, BUTTON_COUNT };
enum { WIDTH = 400, COMPACT = 372, EXTRA = 164, HISTORY = 40 };
static const wchar_t *const captions[] = { L"Simple", L"Advanced", L"Load model", L"Web UI", L"More" };
static struct {
    HWND window, button[BUTTON_COUNT];
    double value[VALUE_COUNT], history[2][HISTORY];
    int samples, dpi, hover;
    unsigned color;
    BOOL advanced, busy, menu, light;
    wchar_t status[512];
    POINT anchor;
    RECT work;
} panel;

typedef struct { COLORREF bg, ink, muted, edge, active, hover, ember, steel, warning, onEmber, online; } Palette;
static Palette colors;
#define PREFS L"Software\\BasaltTray"

static DWORD setting(const wchar_t *path, const wchar_t *name) {
    DWORD v = 0, size = sizeof v;
    return RegGetValueW(HKEY_CURRENT_USER, path, name, RRF_RT_REG_DWORD, NULL, &v, &size) ? 0 : v;
}

static void theme(void) {
    panel.light = setting(L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize", L"AppsUseLightTheme") != 0;
    colors = panel.light ? (Palette){
        RGB(250,250,249), RGB(15,20,24), RGB(75,86,96), RGB(215,220,223),
        RGB(234,237,240), RGB(223,228,232), RGB(178,60,20),
        RGB(73,92,111), RGB(147,95,8), RGB(255,255,255), RGB(88,111,20)
    } : (Palette){
        RGB(9,11,13), RGB(233,236,238), RGB(167,176,184), RGB(40,48,56),
        RGB(30,37,43), RGB(47,56,66), RGB(255,122,61),
        RGB(194,202,208), RGB(233,195,65), RGB(23,12,6), RGB(163,184,75)
    };
    HIGHCONTRASTW hc = { .cbSize = sizeof hc };
    if (SystemParametersInfoW(SPI_GETHIGHCONTRAST, sizeof hc, &hc, 0) && (hc.dwFlags & HCF_HIGHCONTRASTON)) {
        COLORREF bg = GetSysColor(COLOR_WINDOW), fg = GetSysColor(COLOR_WINDOWTEXT);
        colors = (Palette){bg,fg,fg,GetSysColor(COLOR_GRAYTEXT),bg,bg,GetSysColor(COLOR_HIGHLIGHT),
                           fg,fg,GetSysColor(COLOR_HIGHLIGHTTEXT),fg};
    }
    // Popup menus follow the app theme only through these uxtheme ordinals (Windows 10 1809+).
    // 1 allows dark mode. Without them the menus stay light.
    HMODULE ux = LoadLibraryExW(L"uxtheme.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    int (WINAPI *app_mode)(int) = ux ? (int (WINAPI *)(int))GetProcAddress(ux, MAKEINTRESOURCEA(135)) : NULL;
    void (WINAPI *flush_menus)(void) = ux ? (void (WINAPI *)(void))GetProcAddress(ux, MAKEINTRESOURCEA(136)) : NULL;
    if (app_mode && flush_menus) {
        app_mode(1);
        flush_menus();
    }
    if (ux) FreeLibrary(ux);
    BOOL dark = !panel.light;
    DWORD round = 2;
    DwmSetWindowAttribute(panel.window, 20, &dark, sizeof dark);
    DwmSetWindowAttribute(panel.window, 33, &round, sizeof round);
}

// Expose the current view and figures to Windows accessibility clients. Owner-drawn
// metrics otherwise have no text representation in the window tree.
static void describe_panel(void) {
    static const wchar_t *const names[] = { L"VRAM GiB", L"of", L"RAM GiB", L"of", L"Decode tok/s",
        L"Prefill tok/s", L"GPU percent", L"CPU percent", L"Temperature C", L"Power W", L"Queued" };
    wchar_t title[1024], field[64];
    swprintf_s(title, ARRAYSIZE(title), L"Basalt Tray, %ls, %ls", captions[panel.advanced ? ADVANCED : SIMPLE], panel.status);
    for (int i = 0; i < (panel.advanced ? DECODE_LAST : GPU); i++) {
        if (panel.value[i] < 0) continue;
        BOOL last = (i == DECODE || i == PREFILL) && panel.value[DECODE_LAST+i-DECODE] > 0;
        swprintf_s(field, ARRAYSIZE(field), L", %ls%ls %.1f", last ? L"Last " : L"", names[i], panel.value[i]);
        wcsncat_s(title, ARRAYSIZE(title), field, _TRUNCATE);
    }
    SetWindowTextW(panel.window, title);
}

static int px(int n) { return MulDiv(n, panel.dpi, 96); }
static int height(void) { return COMPACT + (panel.advanced ? EXTRA : 0); }

// The drawing surface uses twice the design resolution, including on standard-DPI displays.
static void box(HDC dc, int x, int y, int w, int h, int r, COLORREF color) {
    HGDIOBJ pen = SelectObject(dc, GetStockObject(NULL_PEN));
    HGDIOBJ brush = SelectObject(dc, GetStockObject(DC_BRUSH));
    SetDCBrushColor(dc, color);
    RoundRect(dc, x*2, y*2, (x+w)*2+1, (y+h)*2+1, r*4, r*4);
    SelectObject(dc, brush);
    SelectObject(dc, pen);
}

static void label(HDC dc, int x, int y, int w, int h, int size, int weight, COLORREF color,
                  UINT align, const wchar_t *text) {
    HFONT font = CreateFontW(-size*2, 0, 0, 0, weight, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                             OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY,
                             DEFAULT_PITCH, (size >= 22 || size == 15 || size == 12) ? L"Consolas" : L"Segoe UI");
    HGDIOBJ old = SelectObject(dc, font);
    SetTextColor(dc, color);
    SetBkMode(dc, TRANSPARENT);
    RECT r = { x*2, y*2, (x+w)*2, (y+h)*2 };
    DrawTextW(dc, text, -1, &r, align | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS | DT_NOPREFIX);
    SelectObject(dc, old);
    DeleteObject(font);
}

static void stroke(HDC dc, POINT *points, int n, int width, COLORREF color) {
    HPEN pen = CreatePen(PS_SOLID, width, color);
    HGDIOBJ old = SelectObject(dc, pen);
    Polyline(dc, points, n);
    SelectObject(dc, old);
    DeleteObject(pen);
}

static void hexagon(HDC dc, int x, int y, int radius, COLORREF color) {
    int side = (radius*87+50)/100;
    POINT vertices[] = { {x,y-radius}, {x+side,y-radius/2}, {x+side,y+radius/2},
                         {x,y+radius}, {x-side,y+radius/2}, {x-side,y-radius/2} };
    HGDIOBJ pen = SelectObject(dc, GetStockObject(NULL_PEN));
    HGDIOBJ brush = SelectObject(dc, GetStockObject(DC_BRUSH));
    SetDCBrushColor(dc, color);
    Polygon(dc, vertices, 6);
    SelectObject(dc, brush);
    SelectObject(dc, pen);
}

static void memory_meter(HDC dc, int x, int metric, const wchar_t *name, COLORREF accent) {
    double used = panel.value[metric], total = panel.value[metric+1];
    BOOL known = used >= 0 && total > 0;
    double ratio = known ? min(1.0, used/total) : 0;
    wchar_t pct[32] = L"\x2014", amount[64] = L"Unavailable";
    if (known) {
        swprintf_s(pct, ARRAYSIZE(pct), L"%.0f%%", ratio*100);
        swprintf_s(amount, ARRAYSIZE(amount), L"%.1f / %.1f GiB", used, total);
    }
    label(dc, x, 187, 86, 22, 12, 600, colors.muted, DT_LEFT, name);
    label(dc, x+92, 187, 72, 22, 15, 600, colors.ink, DT_RIGHT, pct);
    // Each column fills from the bottom. The numbers below show GiB.
    int filled = (int)lround(56*ratio);
    for (int col = 0; col < 14; ++col) {
        for (int row = 0; row < 4; ++row) {
            hexagon(dc, x*2+11+col*23+(row%2)*11, 502-row*20, 12,
                    col*4+row < filled ? accent : colors.edge);
        }
    }
    label(dc, x, 264, 170, 23, 15, 400, colors.muted, DT_LEFT, amount);
}

static void speed(HDC dc, int x, const wchar_t *name, int metric) {
    wchar_t value[40] = L"\x2014", heading[32];
    BOOL last = panel.value[metric] >= 0 && panel.value[DECODE_LAST+metric-DECODE] > 0;
    swprintf_s(heading, ARRAYSIZE(heading), last ? L"LAST %ls" : L"%ls", name);
    label(dc, x, 98, 160, 19, 12, 600, colors.muted, DT_LEFT, heading);
    if (panel.value[metric] >= 0)
        swprintf_s(value, ARRAYSIZE(value), panel.value[metric] >= 1000 ? L"%.0f" : L"%.1f", panel.value[metric]);
    int size = wcslen(value) > 6 ? 23 : 32;
    int width = min(115,(int)wcslen(value)*size*55/100+6);
    label(dc, x, 118, width, 42, size, 600, colors.ink, DT_LEFT, value);
    label(dc, x+width+2, 131, 52, 22, 12, 400, colors.muted, DT_LEFT, L"tok/s");
}

static void reading(HDC dc, int x, int y, int w, const wchar_t *name, int metric, const wchar_t *format) {
    wchar_t text[48] = L"\x2014";
    if (panel.value[metric] >= 0) swprintf_s(text, ARRAYSIZE(text), format, panel.value[metric]);
    label(dc, x, y, w, 19, 13, 400, colors.muted, DT_LEFT, name);
    label(dc, x, y+20, w, 28, 19, 600, colors.ink, DT_LEFT, text);
}

static void chart(HDC dc) {
    const wchar_t *names[] = { L"GPU", L"CPU" };
    for (int i = 0; i < 3; i++) box(dc, 22, 345+i*22, 356, 1, 0, colors.edge);
    for (int series = 0; series < 2; ++series) {
        COLORREF color = series ? colors.steel : colors.ember;
        wchar_t text[32];
        double value = panel.value[GPU+series];
        if (value < 0) swprintf_s(text, ARRAYSIZE(text), L"%ls  \x2014", names[series]);
        else swprintf_s(text, ARRAYSIZE(text), L"%ls  %.0f%%", names[series], value);
        int x = 22+series*112;
        box(dc, x, 321, 9, 9, 5, color);
        label(dc, x+16, 314, 96, 22, 14, 600, colors.ink, DT_LEFT, text);
        POINT line[HISTORY];
        int count = 0;
        for (int i = 0; i <= panel.samples; ++i) {
            double v = i == panel.samples ? -1 : panel.history[series][i];
            if (v < 0) {
                if (count > 1) stroke(dc, line, count, 4, color);
                if (count) box(dc, line[count-1].x/2-3, line[count-1].y/2-3, 6, 6, 3, color);
                count = 0;
            } else {
                line[count++] = (POINT){ 752 - (panel.samples-1-i)*704/(HISTORY-1),
                                         778 - (int)lround(min(v,100.0)*.88) };
            }
        }
    }
    label(dc, 255, 314, 123, 22, 12, 400, colors.muted, DT_RIGHT, L"Recent load");
    reading(dc, 22, 405, 125, L"GPU temp", TEMP_C, L"%.0f \x00b0" L"C");
    reading(dc, 156, 405, 116, L"GPU power", WATTS, L"%.0f W");
    reading(dc, 292, 405, 88, L"Queued", QUEUE, L"%.0f");
}

static void draw_panel(HDC dc) {
    box(dc, 0, 0, WIDTH, height(), 0, colors.bg);
    // Match the tray icon's three columns.
    box(dc, 22, 27, 5, 16, 3, colors.ember);
    box(dc, 30, 21, 5, 22, 3, colors.ember);
    box(dc, 38, 31, 5, 12, 3, colors.ember);
    label(dc, 53, 14, 145, 35, 20, 700, colors.ink, DT_LEFT, L"Basalt Tray");
    box(dc, 23, 62, 8, 8, 4, panel.busy ? colors.warning :
        panel.color == 2 ? colors.online : panel.color == 1 ? colors.ember : colors.muted);
    label(dc, 39, 53, 340, 25, 14, 400, colors.muted, DT_LEFT, panel.status);
    box(dc, 0, 85, WIDTH, 1, 0, colors.edge);
    speed(dc, 22, L"DECODE", DECODE);
    speed(dc, 214, L"PREFILL", PREFILL);
    box(dc, 22, 173, 356, 1, 0, colors.edge);
    memory_meter(dc, 22, VRAM, L"VRAM", colors.ember);
    memory_meter(dc, 214, RAM, L"RAM", colors.steel);
    box(dc, 22, 299, 356, 1, 0, colors.edge);
    if (panel.advanced) chart(dc);
}

static RECT bounds(int i) {
    int y = height()-56;
    RECT r[] = { {208,18,282,47}, {282,18,377,47}, {20,y,176,y+36},
                 {184,y,288,y+36}, {296,y,380,y+36} };
    return r[i];
}

static void draw_button(HDC dc, int i, UINT state, int w, int h) {
    BOOL selected = i == (panel.advanced ? ADVANCED : SIMPLE);
    BOOL hovered = panel.hover == i || (state & ODS_SELECTED);
    BOOL disabled = state & ODS_DISABLED;
    BOOL primary = i == MODELS && !disabled;
    BOOL tab = i <= ADVANCED;
    COLORREF fg = disabled ? colors.muted : primary ? colors.onEmber :
                  tab && !selected && !hovered ? colors.muted : colors.ink;
    COLORREF bg = primary ? colors.ember : hovered ? colors.hover : tab ? colors.bg : colors.active;
    box(dc, 0, 0, w, h, 0, colors.bg);
    int pad = (state & ODS_FOCUS) && !(state & ODS_NOFOCUSRECT) ? 2 : 0;
    if (pad) box(dc, 0, 0, w, h, 6, colors.steel);
    box(dc, pad, pad, w-2*pad, h-2*pad, 5, bg);
    if (selected) box(dc, 15, h-4, w-30, 2, 1, colors.ember);
    if (primary && hovered) box(dc, 5, h-5, w-10, 2, 1, colors.onEmber);
    int extra = tab ? 0 : 16;
    label(dc, 0, (state & ODS_SELECTED ? 1 : 0) - (tab ? 2 : 0), w-extra, h, 14,
          selected || !tab ? 600 : 400, fg, DT_CENTER, captions[i]);
    if (i == MODELS || i == MORE) {
        int cx = i == MORE ? 128 : 246;
        POINT arrow[] = {{cx-8,h-3},{cx,h+5},{cx+8,h-3}};
        stroke(dc, arrow, 3, 3, fg);
    } else if (i == WEB_UI) {
        POINT arrow[] = {{160,h+8},{176,h-8},{162,h-8},{176,h-8},{176,h+6}};
        stroke(dc, arrow, 5, 3, fg);
    }
}

static void render(HDC target, int button, UINT state, int width, int high) {
    RECT r = button < 0 ? (RECT){0,0,WIDTH,height()} : bounds(button);
    int w = r.right-r.left, h = r.bottom-r.top;
    HDC dc = CreateCompatibleDC(target);
    HBITMAP bmp = CreateCompatibleBitmap(target, w*2, h*2);
    HGDIOBJ old = SelectObject(dc, bmp);
    if (button < 0) draw_panel(dc);
    else draw_button(dc, button, state, w, h);
    SetStretchBltMode(target, HALFTONE);
    SetBrushOrgEx(target, 0, 0, NULL);
    StretchBlt(target, 0, 0, width, high, dc, 0, 0, w*2, h*2, SRCCOPY);
    SelectObject(dc, old);
    DeleteObject(bmp);
    DeleteDC(dc);
}

static void layout(void) {
    describe_panel();
    RECT work = panel.work;
    int w = px(WIDTH), h = px(height());
    int x = max(work.left, min(panel.anchor.x - w/2, work.right-w-px(8)));
    int y = max(work.top, min(panel.anchor.y - h - px(8), work.bottom-h-px(8)));
    SetWindowPos(panel.window, HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE);
    for (int i = 0; i < BUTTON_COUNT; i++) {
        RECT r = bounds(i);
        MoveWindow(panel.button[i], px(r.left), px(r.top), px(r.right)-px(r.left),
                   px(r.bottom)-px(r.top), TRUE);
    }
    RedrawWindow(panel.window, NULL, NULL, RDW_INVALIDATE | RDW_ALLCHILDREN);
}

static BOOL panel_input(MSG *m) {
    if (m->message == WM_MOUSEMOVE || m->message == WM_MOUSELEAVE) {
        int next = -1;
        if (m->message == WM_MOUSEMOVE) {
            for (int i = 0; i < BUTTON_COUNT; ++i) {
                if (panel.button[i] == m->hwnd) next = i;
            }
        }
        if (next != panel.hover) {
            if (panel.hover >= 0) InvalidateRect(panel.button[panel.hover], NULL, FALSE);
            panel.hover = next;
            if (next >= 0) {
                TRACKMOUSEEVENT t = { sizeof(t), TME_LEAVE, m->hwnd, 0 };
                TrackMouseEvent(&t);
                InvalidateRect(m->hwnd, NULL, FALSE);
            }
        }
    }
    if (m->message != WM_KEYDOWN || (m->hwnd != panel.window && !IsChild(panel.window,m->hwnd))) return FALSE;
    SendMessageW(panel.window, WM_CHANGEUISTATE, MAKEWPARAM(UIS_CLEAR, UISF_HIDEFOCUS), 0);
    if (m->wParam == VK_ESCAPE) {
        ShowWindow(panel.window, SW_HIDE);
        return TRUE;
    }
    if (m->wParam == VK_RETURN && m->hwnd != panel.window) {
        SendMessageW(m->hwnd, BM_CLICK, 0, 0);
        return TRUE;
    }
    if (m->wParam == VK_TAB || m->wParam == VK_LEFT || m->wParam == VK_RIGHT) {
        BOOL back = m->wParam == VK_LEFT || (m->wParam == VK_TAB && GetKeyState(VK_SHIFT) < 0);
        SetFocus(GetNextDlgTabItem(panel.window, m->hwnd, back));
        return TRUE;
    }
    return FALSE;
}

static LRESULT CALLBACK panel_proc(HWND hwnd, UINT msg, WPARAM w, LPARAM l) {
    switch (msg) {
    case WM_CLOSE:
        ShowWindow(hwnd, SW_HIDE);
        return 0;
    case WM_ACTIVATE:
        if (LOWORD(w) == WA_INACTIVE && !panel.menu) ShowWindow(hwnd, SW_HIDE);
        return 0;
    case WM_ERASEBKGND: return 1;
    case WM_PAINT: {
        PAINTSTRUCT ps;
        HDC dc = BeginPaint(hwnd, &ps);
        RECT rect;
        GetClientRect(hwnd, &rect);
        render(dc, -1, 0, rect.right, rect.bottom);
        EndPaint(hwnd, &ps);
        return 0;
    }
    case WM_DRAWITEM: {
        DRAWITEMSTRUCT *d = (DRAWITEMSTRUCT *)l;
        if (d->CtlType != ODT_BUTTON || d->CtlID < 1 || d->CtlID > BUTTON_COUNT) break;
        render(d->hDC, (int)d->CtlID-1, d->itemState, d->rcItem.right, d->rcItem.bottom);
        return TRUE;
    }
    case WM_COMMAND: {
        if (HIWORD(w) != BN_CLICKED) break;
        int i = LOWORD(w)-1;
        if (i == SIMPLE || i == ADVANCED) {
            panel.advanced = i == ADVANCED;
            RegSetKeyValueW(HKEY_CURRENT_USER, PREFS, L"Advanced", REG_DWORD, &panel.advanced, sizeof(DWORD));
            layout();
        } else if (i == MODELS || i == MORE || i == WEB_UI) {
            if (i == WEB_UI) ShowWindow(hwnd, SW_HIDE);
            PostMessageW(icon.hWnd, ACTION_MSG, i == MODELS ? SHOW_MODELS : i == MORE ? SHOW_COMMANDS : OPEN_WEB, 0);
        }
        return 0;
    }
    case WM_SETTINGCHANGE:
        theme();
        RedrawWindow(hwnd, NULL, NULL, RDW_INVALIDATE | RDW_ALLCHILDREN);
        return 0;
    }
    return DefWindowProcW(hwnd,msg,w,l);
}

void tray_panel(void) {
    if (!panel.window) {
        WNDCLASSW wc = { .lpfnWndProc = panel_proc, .hInstance = GetModuleHandleW(NULL),
                         .hCursor = LoadCursorW(NULL, IDC_ARROW), .lpszClassName = L"BasaltTrayPanel",
                         .style = CS_DROPSHADOW };
        if (!RegisterClassW(&wc)) return;
        panel.window = CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_TOPMOST, wc.lpszClassName,
            L"Basalt Tray", WS_POPUP | WS_CLIPCHILDREN, 0,0,0,0, NULL,NULL,wc.hInstance,NULL);
        if (!panel.window) return;
        panel.advanced = setting(PREFS,L"Advanced") != 0;
        for (int i = 0; i < BUTTON_COUNT; i++) {
            panel.button[i] = CreateWindowExW(0, L"BUTTON", captions[i],
                WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_OWNERDRAW, 0,0,0,0, panel.window,
                (HMENU)(INT_PTR)(i+1), wc.hInstance, NULL);
        }
    }
    panel.hover = -1;
    GetCursorPos(&panel.anchor);
    MONITORINFO mi = { .cbSize = sizeof mi };
    GetMonitorInfoW(MonitorFromPoint(panel.anchor, MONITOR_DEFAULTTONEAREST), &mi);
    panel.work = mi.rcWork;
    SetWindowPos(panel.window, NULL, panel.anchor.x, panel.anchor.y, 1, 1,
                 SWP_NOACTIVATE | SWP_NOZORDER);
    panel.dpi = (int)GetDpiForWindow(panel.window);
    panel.dpi = min(panel.dpi, MulDiv(96, mi.rcWork.bottom-mi.rcWork.top-16, COMPACT+EXTRA));
    panel.dpi = min(panel.dpi, MulDiv(96, mi.rcWork.right-mi.rcWork.left-16, WIDTH));
    theme();
    EnableWindow(panel.button[MODELS], !panel.busy);
    layout();
    ShowWindow(panel.window, SW_SHOW);
    SetForegroundWindow(panel.window);
    SendMessageW(panel.window, WM_CHANGEUISTATE, MAKEWPARAM(UIS_SET, UISF_HIDEFOCUS), 0);
    SetFocus(panel.button[panel.advanced ? ADVANCED : SIMPLE]);
}

void tray_update(const wchar_t *status, unsigned color, unsigned busy, unsigned sample,
                 const double *values, size_t count) {
    if (count != VALUE_COUNT) return;
    wcsncpy_s(panel.status, ARRAYSIZE(panel.status), status, _TRUNCATE);
    panel.color = color;
    panel.busy = busy != 0;
    memcpy(panel.value, values, sizeof panel.value);
    if (sample) {
        for (int s = 0; s < 2; ++s) {
            double *row = panel.history[s];
            if (panel.samples == HISTORY) memmove(row, row+1, (HISTORY-1)*sizeof(double));
            row[min(panel.samples,HISTORY-1)] = values[GPU+s];
        }
        if (panel.samples < HISTORY) ++panel.samples;
    }
    if (panel.window && IsWindowVisible(panel.window)) {
        describe_panel();
        // Disabling the focused button would drop keyboard focus.
        if (panel.busy && GetFocus() == panel.button[MODELS]) SetFocus(panel.button[panel.advanced ? ADVANCED : SIMPLE]);
        EnableWindow(panel.button[MODELS], !panel.busy);
        InvalidateRect(panel.window, NULL, FALSE);
    }
}

unsigned tray_popup(HMENU menu, unsigned models) {
    RECT r;
    GetWindowRect(panel.button[models ? MODELS : MORE], &r);
    panel.menu = TRUE;
    UINT cmd = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON | TPM_BOTTOMALIGN |
                              (models ? TPM_LEFTALIGN : TPM_RIGHTALIGN),
                              models ? r.left : r.right, r.top-px(4), 0, panel.window, NULL);
    panel.menu = FALSE;
    if (GetForegroundWindow() != panel.window) ShowWindow(panel.window, SW_HIDE);
    PostMessageW(panel.window, WM_NULL, 0, 0);
    return cmd;
}

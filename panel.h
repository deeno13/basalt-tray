// Native, modeless flyout. Blood supplies one snapshot on the UI thread, in readings() order.
enum { VRAM, VRAM_CAP, RAM, RAM_CAP, DECODE, PREFILL, GPU, CPU, TEMP_C, WATTS, QUEUE,
       DECODE_LAST, PREFILL_LAST, WATTS_CAP, KV, KV_CAP, REUSE, REQUESTS, VALUE_COUNT };
enum { SIMPLE, ADVANCED, MODELS, WEB_UI, MORE, ROW, ROWS = 12, CONTROL_COUNT = ROW + ROWS };
enum { ITEM_DISABLED = 1, ITEM_GROUP = 2, ITEM_CHECKED = 8, MAX_ITEMS = 64 };
enum { WIDTH = 400, COMPACT = 388, FULL = 668, ROW_HEIGHT = 38, GAP = 9, HISTORY = 40, SMOOTH = 3 };
enum { UI, STRONG, MONO, GLYPH };
static const int tracked[] = { GPU, CPU, DECODE, PREFILL };
typedef struct { unsigned id, flags; wchar_t text[256]; } Item;
static struct {
    HWND window, button[CONTROL_COUNT];
    double value[VALUE_COUNT], history[4][HISTORY];
    int samples, dpi, zoom, hover;
    unsigned color;
    BOOL advanced, busy, light;
    wchar_t status[512];
    POINT anchor;
    RECT work;
    int open, count, first; // open is MODELS or MORE while that list shows, otherwise 0
    Item items[MAX_ITEMS];
} panel;

typedef struct { COLORREF bg, card, line, raised, hover, edge, ink, muted, ember, steel, warning, online; } Palette;
static Palette colors;
#define PREFS L"Software\\BasaltTray"

static void theme(void) {
    panel.light = setting(THEMES, L"AppsUseLightTheme") != 0;
    colors = panel.light ? (Palette){
        RGB(243,244,244), RGB(255,255,255), RGB(224,228,230), RGB(255,255,255), RGB(233,236,239), RGB(214,219,223),
        RGB(15,20,24), RGB(82,92,101), RGB(178,60,20), RGB(73,92,111), RGB(147,95,8), RGB(88,111,20)
    } : (Palette){
        RGB(11,13,15), RGB(21,25,29), RGB(34,40,46), RGB(31,36,42), RGB(46,54,62), RGB(50,59,67),
        RGB(233,236,238), RGB(167,176,184), RGB(255,122,61), RGB(194,202,208), RGB(233,195,65), RGB(163,184,75)
    };
    HIGHCONTRASTW hc = { .cbSize = sizeof hc };
    if (SystemParametersInfoW(SPI_GETHIGHCONTRAST, sizeof hc, &hc, 0) && (hc.dwFlags & HCF_HIGHCONTRASTON)) {
        COLORREF bg = GetSysColor(COLOR_WINDOW), fg = GetSysColor(COLOR_WINDOWTEXT), gray = GetSysColor(COLOR_GRAYTEXT);
        colors = (Palette){bg,bg,fg,bg,bg,gray,fg,fg,GetSysColor(COLOR_HIGHLIGHT),fg,fg,fg};
    }
    BOOL dark = !panel.light;
    DWORD round = 2;
    DwmSetWindowAttribute(panel.window, 20, &dark, sizeof dark);
    DwmSetWindowAttribute(panel.window, 33, &round, sizeof round);
}

// Expose the current view and figures to Windows accessibility clients. Owner-drawn
// metrics otherwise have no text representation in the window tree.
static void describe_panel(void) {
    static const wchar_t *const names[VALUE_COUNT] = { L"VRAM GiB", L"of", L"RAM GiB", L"of", L"Decode tok/s",
        L"Prefill tok/s", L"GPU percent", L"CPU percent", L"Temperature C", L"Power W", L"Queued", NULL, NULL,
        L"Power limit W", L"Context tokens", L"of", L"Cache reuse percent", L"Requests" };
    wchar_t title[1024], field[64];
    swprintf_s(title, ARRAYSIZE(title), L"Basalt Tray, %ls, %ls", panel.advanced ? L"Advanced" : L"Simple", panel.status);
    for (int i = 0; i < (panel.advanced ? VALUE_COUNT : GPU); i++) {
        if (!names[i] || panel.value[i] < 0) continue;
        BOOL last = (i == DECODE || i == PREFILL) && panel.value[DECODE_LAST+i-DECODE] > 0;
        swprintf_s(field, ARRAYSIZE(field), L", %ls%ls %.1f", last ? L"Last " : L"", names[i], panel.value[i]);
        wcsncat_s(title, ARRAYSIZE(title), field, _TRUNCATE);
    }
    SetWindowTextW(panel.window, title);
    swprintf_s(title, ARRAYSIZE(title), L"Load model, %ls", panel.status);
    SetWindowTextW(panel.button[MODELS], title);
}

static int px(double n) { return (int)lround(n*panel.dpi/96); }
static int at(double n) { return (int)lround(n*panel.dpi*panel.zoom/96); }
static int height(void) { return panel.advanced ? FULL : COMPACT; }
static int footer(void) { return height()-52; }

static COLORREF mix(COLORREF a, COLORREF b, double t) {
    return RGB(GetRValue(a)+(GetRValue(b)-GetRValue(a))*t, GetGValue(a)+(GetGValue(b)-GetGValue(a))*t,
               GetBValue(a)+(GetBValue(b)-GetBValue(a))*t);
}

// Every scene is drawn twice in the same coordinates: shapes at SMOOTH times the window
// resolution, then text at the window resolution, where Windows can hint it.
static BOOL shapes(void) { return panel.zoom != 1; }

static void polygon(HDC dc, const POINT *points, int n, COLORREF color) {
    HGDIOBJ pen = SelectObject(dc, GetStockObject(NULL_PEN));
    HGDIOBJ brush = SelectObject(dc, GetStockObject(DC_BRUSH));
    SetDCBrushColor(dc, color);
    Polygon(dc, points, n);
    SelectObject(dc, brush);
    SelectObject(dc, pen);
}

static void box(HDC dc, double x, double y, double w, double h, double r, COLORREF color) {
    if (!shapes()) return;
    HGDIOBJ pen = SelectObject(dc, GetStockObject(NULL_PEN));
    HGDIOBJ brush = SelectObject(dc, GetStockObject(DC_BRUSH));
    SetDCBrushColor(dc, color);
    RoundRect(dc, at(x), at(y), at(x+w)+1, at(y+h)+1, at(r*2), at(r*2));
    SelectObject(dc, brush);
    SelectObject(dc, pen);
}

static void surface(HDC dc, double x, double y, double w, double h, double r, COLORREF fill, COLORREF border) {
    box(dc, x, y, w, h, r, border);
    box(dc, x+1, y+1, w-2, h-2, r-1, fill);
}

static void stroke(HDC dc, const POINT *points, int n, double width, COLORREF color) {
    LOGBRUSH brush = { BS_SOLID, color, 0 };
    HPEN pen = ExtCreatePen(PS_GEOMETRIC | PS_SOLID | PS_ENDCAP_ROUND | PS_JOIN_ROUND, max(1,at(width)), &brush, 0, NULL);
    HGDIOBJ old = SelectObject(dc, pen);
    Polyline(dc, points, n);
    SelectObject(dc, old);
    DeleteObject(pen);
}

static void hexagon(HDC dc, double x, double y, double radius, COLORREF color) {
    if (!shapes()) return;
    double side = radius*.866;
    POINT vertices[] = { {at(x),at(y-radius)}, {at(x+side),at(y-radius/2)}, {at(x+side),at(y+radius/2)},
                         {at(x),at(y+radius)}, {at(x-side),at(y+radius/2)}, {at(x-side),at(y-radius/2)} };
    polygon(dc, vertices, 6, color);
}

// Returns the width used, so a unit can follow its number.
static double label(HDC dc, double x, double y, double w, double h, int size, int face, COLORREF color,
                    UINT align, const wchar_t *text) {
    static const wchar_t *const faces[] = { L"Segoe UI", L"Segoe UI Semibold", L"Consolas", L"Segoe MDL2 Assets" };
    if (shapes()) return 0;
    HFONT font = CreateFontW(-at(size), 0, 0, 0, face == STRONG ? FW_SEMIBOLD : FW_NORMAL,
                             FALSE, FALSE, FALSE, DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS,
                             face == GLYPH ? ANTIALIASED_QUALITY : CLEARTYPE_NATURAL_QUALITY, DEFAULT_PITCH, faces[face]);
    HGDIOBJ old = SelectObject(dc, font);
    SetTextColor(dc, color);
    SetBkMode(dc, TRANSPARENT);
    RECT r = { at(x), at(y), at(x+w), at(y+h) };
    DrawTextW(dc, text, -1, &r, align | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS | DT_NOPREFIX);
    SIZE used = {0};
    GetTextExtentPoint32W(dc, text, (int)wcslen(text), &used);
    SelectObject(dc, old);
    DeleteObject(font);
    return used.cx*96.0/panel.dpi;
}

// The tray icon's stacked layers. The top one carries the status color.
static void logo(HDC dc, double x, double y, double size, COLORREF top) {
    if (!shapes()) return;
    double u = size/16;
    #define P(a,b) { at(x+(a)*u), at(y+(b)*u) }
    POINT plate[] = { P(.5,4.5), P(8,1), P(15.5,4.5), P(8,8) };
    POINT middle[] = { P(1.5,8.1), P(8,11), P(14.5,8.1) }, base[] = { P(1.5,11.6), P(8,14.5), P(14.5,11.6) };
    #undef P
    polygon(dc, plate, 4, top);
    stroke(dc, middle, 3, 1.9*u, colors.ink);
    stroke(dc, base, 3, 1.9*u, colors.ink);
}

static void trace(HDC dc, int series, double x, double y, double w, double h, double top, COLORREF color, BOOL fill) {
    if (!shapes()) return;
    POINT line[HISTORY+2];
    int count = 0;
    for (int i = 0; i <= panel.samples; ++i) {
        double v = i == panel.samples ? -1 : panel.history[series][i];
        if (v >= 0) {
            line[count++] = (POINT){ at(x+w-(panel.samples-1-i)*w/(HISTORY-1)), at(y+h-min(v,top)/top*h) };
            continue;
        }
        if (count > 1) {
            if (fill) {
                line[count] = (POINT){ line[count-1].x, at(y+h) };
                line[count+1] = (POINT){ line[0].x, at(y+h) };
                HRGN area = CreatePolygonRgn(line, count+2, WINDING);
                SelectClipRgn(dc, area);
                COLORREF a = mix(colors.card, color, .42), b = colors.card;
                TRIVERTEX v2[] = {
                    { at(x), at(y), (COLOR16)(GetRValue(a)<<8), (COLOR16)(GetGValue(a)<<8), (COLOR16)(GetBValue(a)<<8), 0 },
                    { at(x+w), at(y+h), (COLOR16)(GetRValue(b)<<8), (COLOR16)(GetGValue(b)<<8), (COLOR16)(GetBValue(b)<<8), 0 } };
                GRADIENT_RECT rect = { 0, 1 };
                GdiGradientFill(dc, v2, 2, &rect, 1, GRADIENT_FILL_RECT_V);
                SelectClipRgn(dc, NULL);
                DeleteObject(area);
            }
            stroke(dc, line, count, 1.75, color);
        } else if (count) {
            stroke(dc, (POINT[]){ line[0], {line[0].x+1, line[0].y} }, 2, 3, color);
        }
        count = 0;
    }
}

static void speed(HDC dc, double x, const wchar_t *name, int metric, int series, COLORREF color) {
    double v = panel.value[metric];
    wchar_t value[40] = L"\x2014", heading[32];
    BOOL last = v >= 0 && panel.value[DECODE_LAST+metric-DECODE] > 0;
    swprintf_s(heading, ARRAYSIZE(heading), last ? L"Last %ls" : L"%ls", name);
    if (!last) heading[0] = (wchar_t)towupper(heading[0]);
    label(dc, x, 122, 160, 20, 13, UI, colors.muted, DT_LEFT, heading);
    if (v >= 0) swprintf_s(value, ARRAYSIZE(value), v >= 1000 ? L"%.0f" : L"%.1f", v);
    double used = label(dc, x, 143, 160, 46, wcslen(value) > 6 ? 28 : 38, MONO, v < 0 ? colors.muted : colors.ink, DT_LEFT, value);
    label(dc, x+used+6, 157, 50, 26, 13, UI, colors.muted, DT_LEFT, L"tok/s");
    if (panel.advanced) {
        double top = 1;
        for (int i = 0; i < panel.samples; ++i) top = max(top, panel.history[series][i]);
        box(dc, x, 231, 160, 1, 0, colors.edge);
        trace(dc, series, x, 197, 160, 34, top*1.08, color, TRUE);
    }
}

static void memory_meter(HDC dc, double x, double y, int metric, const wchar_t *name, COLORREF accent) {
    enum { COLUMNS = 13, LINES = 4 };
    double used = panel.value[metric], total = panel.value[metric+1];
    BOOL known = used >= 0 && total > 0;
    double ratio = known ? min(1.0, used/total) : 0;
    wchar_t pct[32] = L"\x2014", amount[64] = L"No reading";
    if (known) {
        swprintf_s(pct, ARRAYSIZE(pct), L"%.0f%%", ratio*100);
        swprintf_s(amount, ARRAYSIZE(amount), L"%.1f of %.1f GiB", used, total);
    }
    label(dc, x, y+10, 90, 22, 13, UI, colors.muted, DT_LEFT, name);
    label(dc, x+80, y+10, 80, 22, 15, STRONG, known ? colors.ink : colors.muted, DT_RIGHT, pct);
    int filled = (int)lround(COLUMNS*LINES*ratio);
    // Each column fills from the bottom.
    for (int col = 0; col < COLUMNS; ++col)
        for (int row = 0; row < LINES; ++row)
            hexagon(dc, x+5.3+col*11.9+(row%2)*5.95, y+74-row*10.3, 6,
                    col*LINES+row < filled ? accent : colors.edge);
    label(dc, x, y+84, 160, 22, 13, UI, colors.muted, DT_LEFT, amount);
}

static void load_chart(HDC dc) {
    static const wchar_t *const names[] = { L"GPU", L"CPU" };
    surface(dc, 16, 368, 368, 112, 8, colors.card, colors.line);
    for (int i = 0; i < 3; i++) box(dc, 32, 406+i*30, 336, 1, 0, colors.line);
    for (int s = 0; s < 2; ++s) {
        COLORREF color = s ? colors.steel : colors.ember;
        wchar_t text[32] = L"\x2014";
        if (panel.value[GPU+s] >= 0) swprintf_s(text, ARRAYSIZE(text), L"%.0f%%", panel.value[GPU+s]);
        double x = 32+s*176;
        box(dc, x, 386, 8, 8, 4, color);
        label(dc, x+15, 379, 50, 22, 13, UI, colors.muted, DT_LEFT, names[s]);
        label(dc, x+46, 379, 70, 22, 15, STRONG, colors.ink, DT_LEFT, text);
        trace(dc, s, 32, 406, 336, 60, 100, color, !s);
    }
}

static void amount(wchar_t *out, size_t n, double v) {
    swprintf_s(out, n, v >= 1e6 ? L"%.1fM" : v >= 1e4 ? L"%.0fK" : v >= 1e3 ? L"%.1fK" : L"%.0f",
               v >= 1e6 ? v/1e6 : v >= 1e3 ? v/1e3 : v);
}

static void statistics(HDC dc) {
    static const wchar_t *const names[] = { L"GPU temperature", L"GPU power", L"Queued", L"Context", L"Cache reuse", L"Requests" };
    static const int metrics[] = { TEMP_C, WATTS, QUEUE, KV, REUSE, REQUESTS };
    surface(dc, 16, 488, 368, 116, 8, colors.card, colors.line);
    for (int i = 0; i < 6; ++i) {
        int metric = metrics[i];
        double v = panel.value[metric], x = 32+(i%3)*116, y = 497+i/3*50;
        wchar_t text[64] = L"\x2014", total[24];
        if (v >= 0) switch (metric) {
        case TEMP_C: swprintf_s(text, ARRAYSIZE(text), L"%.0f \x00b0" L"C", v); break;
        case REUSE: swprintf_s(text, ARRAYSIZE(text), L"%.0f%%", v); break;
        case WATTS:
            if (panel.value[WATTS_CAP] > 0) swprintf_s(text, ARRAYSIZE(text), L"%.0f of %.0f W", v, panel.value[WATTS_CAP]);
            else swprintf_s(text, ARRAYSIZE(text), L"%.0f W", v);
            break;
        default:
            amount(text, ARRAYSIZE(text), v);
            if (metric == KV && panel.value[KV_CAP] > 0) {
                amount(total, ARRAYSIZE(total), panel.value[KV_CAP]);
                wcscat_s(text, ARRAYSIZE(text), L" of ");
                wcscat_s(text, ARRAYSIZE(text), total);
            }
        }
        label(dc, x, y, 112, 20, 13, UI, colors.muted, DT_LEFT, names[i]);
        label(dc, x, y+19, 112, 24, 16, STRONG, v < 0 ? colors.muted : colors.ink, DT_LEFT, text);
    }
}

static COLORREF status_color(void) {
    return panel.busy ? colors.warning : panel.color == 2 ? colors.online : panel.color == 1 ? colors.ember : colors.muted;
}

static void draw_panel(HDC dc, int unused, UINT state) {
    (void)unused; (void)state;
    box(dc, 0, 0, WIDTH, height(), 0, colors.bg);
    logo(dc, 18, 18, 22, status_color());
    label(dc, 50, 14, 170, 30, 16, STRONG, colors.ink, DT_LEFT, L"Basalt Tray");
    surface(dc, 228, 13, 156, 32, 7, colors.card, colors.line);
    int memory = panel.advanced ? 248 : 212;
    surface(dc, 16, 112, 368, memory-120, 8, colors.card, colors.line);
    speed(dc, 32, L"decode", DECODE, 2, colors.ember);
    speed(dc, 208, L"prefill", PREFILL, 3, colors.steel);
    surface(dc, 16, memory, 368, 112, 8, colors.card, colors.line);
    memory_meter(dc, 32, memory, VRAM, L"VRAM", colors.ember);
    memory_meter(dc, 208, memory, RAM, L"RAM", colors.steel);
    if (panel.advanced) {
        load_chart(dc);
        statistics(dc);
    }
}

// The model and command lists open inside the panel, so readings stay live behind them.
static int visible_rows(void) {
    return min(panel.count, panel.open == MODELS ? min(ROWS, (footer()-135)/ROW_HEIGHT) : ROWS);
}

static RECT list_bounds(void) {
    int h = 12+visible_rows()*ROW_HEIGHT;
    for (int i = 1; i < panel.count; ++i) if (panel.items[i].flags & ITEM_GROUP) h += GAP;
    if (panel.open == MODELS) return (RECT){ 16, 108, 384, 108+h };
    return (RECT){ 136, footer()-6-h, 384, footer()-6 };
}

static RECT bounds(int i) {
    int y = footer();
    const RECT fixed[] = { {230,15,306,43}, {306,15,382,43}, {16,56,384,104}, {16,y,196,y+36}, {204,y,384,y+36} };
    if (i < ROW) return fixed[i];
    RECT list = list_bounds();
    y = list.top+6+(i-ROW)*ROW_HEIGHT;
    for (int k = panel.first+1; k <= panel.first+i-ROW; ++k) if (panel.items[k].flags & ITEM_GROUP) y += GAP;
    return (RECT){ list.left+6, y, list.right-(panel.count > visible_rows() ? 14 : 6), y+ROW_HEIGHT };
}

static void draw_list(HDC dc, int unused, UINT state) {
    (void)unused; (void)state;
    RECT r = list_bounds();
    int w = r.right-r.left, h = r.bottom-r.top, shown = visible_rows();
    if (shapes()) {
        HDC ink = CreateCompatibleDC(dc);
        HBITMAP dot = CreateBitmap(1, 1, 1, 1, (BYTE[]){0,0});
        HGDIOBJ old = SelectObject(ink, dot);
        for (int i = 7; i > 0; --i) {
            HRGN rgn = CreateRoundRectRgn(at(r.left-i), at(r.top-i+4), at(r.right+i), at(r.bottom+i+4), at(20+2*i), at(20+2*i));
            SelectClipRgn(dc, rgn);
            BLENDFUNCTION blend = { AC_SRC_OVER, 0, panel.light ? 6 : 26, 0 };
            GdiAlphaBlend(dc, at(r.left-i), at(r.top-i+4), at(w+2*i), at(h+2*i), ink, 0, 0, 1, 1, blend);
            DeleteObject(rgn);
        }
        SelectClipRgn(dc, NULL);
        SelectObject(ink, old);
        DeleteObject(dot);
        DeleteDC(ink);
    }
    surface(dc, r.left, r.top, w, h, 9, colors.raised, colors.edge);
    for (int i = 1; i < shown; ++i)
        if (panel.items[panel.first+i].flags & ITEM_GROUP)
            box(dc, r.left+14, bounds(ROW+i).top-GAP/2-1, w-28, 1, 0, colors.edge);
    if (panel.count > shown) {
        double track = h-20, thumb = track*shown/panel.count;
        box(dc, r.right-9, r.top+10+(track-thumb)*panel.first/(panel.count-shown), 3, thumb, 1.5, colors.muted);
    }
}

static const wchar_t *command_glyph(unsigned id) {
    switch (id) { // command numbers from server.blood and main.blood
    case 2: return L"\xE768";
    case 3: return L"\xE71A";
    case 6: return L"\xE7E8";
    case 8: return L"\xE713";
    case 9: return L"\xE838";
    case 10: return L"\xE711";
    }
    return L"";
}

static void draw_button(HDC dc, int i, UINT state) {
    RECT r = bounds(i);
    double w = r.right-r.left, h = r.bottom-r.top;
    BOOL off = state & ODS_DISABLED, tab = i <= ADVANCED, row = i >= ROW;
    BOOL hot = !off && (panel.hover == i || (state & ODS_SELECTED));
    BOOL focus = (state & ODS_FOCUS) && !(state & ODS_NOFOCUSRECT);
    BOOL chosen = i == (panel.advanced ? ADVANCED : SIMPLE) || (panel.open && i == panel.open);
    COLORREF under = tab ? colors.card : row ? colors.raised : colors.bg;
    COLORREF fill = hot || chosen ? colors.hover : row ? colors.raised : colors.card;
    BOOL flat = colors.card == colors.bg; // High contrast has no fill to show hover or selection.
    COLORREF border = focus ? colors.ink : flat && (hot || chosen) ? colors.ember : tab || row ? fill : colors.line;
    COLORREF fg = off ? mix(under, colors.muted, .6) : tab && !chosen && !hot ? colors.muted : colors.ink;
    box(dc, 0, 0, w, h, 0, under);
    surface(dc, tab ? 1 : 0, tab ? 1 : 0, w-(tab ? 2 : 0), h-(tab ? 2 : 0), i == MODELS ? 8 : 6, fill, border);
    if (tab) {
        label(dc, 0, 0, w, h-1, 13, chosen ? STRONG : UI, fg, DT_CENTER, i == SIMPLE ? L"Simple" : L"Advanced");
    } else if (i == MODELS) {
        BOOL prompt = !panel.busy && panel.color != 2;
        box(dc, 16, 20, 8, 8, 4, status_color());
        label(dc, 36, 0, prompt ? 190 : 298, h-1, 14, STRONG, colors.ink, DT_LEFT, panel.status);
        if (prompt) label(dc, 226, 0, 106, h-1, 13, STRONG, colors.ember, DT_RIGHT, L"Load model");
        int tip = panel.open == MODELS ? -3 : 3;
        POINT arrow[] = { {at(341),at(24-tip)}, {at(346.5),at(24+tip)}, {at(352),at(24-tip)} };
        if (shapes() && !panel.busy) stroke(dc, arrow, 3, 1.6, colors.muted);
    } else if (!row) {
        double x = i == WEB_UI ? 53 : 60;
        label(dc, x, 1, 20, h, 15, GLYPH, fg, DT_CENTER, i == WEB_UI ? L"\xE774" : L"\xE712");
        label(dc, x+27, 0, 80, h-1, 14, UI, fg, DT_LEFT, i == WEB_UI ? L"Web UI" : L"More");
    } else {
        const Item *item = &panel.items[panel.first+i-ROW];
        if (item->id == 5) { // Unload has no glyph in the Windows 10 icon font.
            POINT eject[] = { {at(19),at(11)}, {at(25),at(19)}, {at(13),at(19)} };
            if (shapes()) polygon(dc, eject, 3, fg);
            box(dc, 13, 22, 12, 2, 0, fg);
        } else if (item->id >= 100) {
            hexagon(dc, 19, h/2, 6, item->flags & ITEM_CHECKED ? colors.online : hot ? colors.muted : colors.edge);
            POINT check[] = { {at(w-28),at(h/2)}, {at(w-24),at(h/2+4)}, {at(w-16),at(h/2-5)} };
            if (shapes() && item->flags & ITEM_CHECKED) stroke(dc, check, 3, 1.75, colors.online);
        } else {
            label(dc, 9, 1, 20, h, 15, GLYPH, fg, DT_CENTER, command_glyph(item->id));
        }
        label(dc, 38, 0, w-(item->flags & ITEM_CHECKED ? 74 : 48), h-1, 14, UI, fg, DT_LEFT, item->text);
    }
}

static void compose(HDC native, int w, int h, void (*draw)(HDC, int, UINT), int i, UINT state) {
    HDC dc = CreateCompatibleDC(native);
    HBITMAP bmp = CreateCompatibleBitmap(native, w*SMOOTH, h*SMOOTH);
    HGDIOBJ old = SelectObject(dc, bmp);
    SetStretchBltMode(dc, COLORONCOLOR);
    StretchBlt(dc, 0, 0, w*SMOOTH, h*SMOOTH, native, 0, 0, w, h, SRCCOPY);
    panel.zoom = SMOOTH;
    draw(dc, i, state);
    SetStretchBltMode(native, HALFTONE);
    SetBrushOrgEx(native, 0, 0, NULL);
    StretchBlt(native, 0, 0, w, h, dc, 0, 0, w*SMOOTH, h*SMOOTH, SRCCOPY);
    panel.zoom = 1;
    draw(native, i, state);
    SelectObject(dc, old);
    DeleteObject(bmp);
    DeleteDC(dc);
}

// A short ember segment travels along the selector while a command runs.
static void busy_bar(HDC dc) {
    BOOL moving = TRUE;
    SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, &moving, 0);
    int left = px(16), right = px(352), length = px(90), top = px(42), bottom = px(44);
    int x = left-length+(int)((right-left+length)*(moving ? (GetTickCount64()%1500)/1500.0 : .5));
    int a = max(left, x), b = min(right, x+length);
    RECT parts[] = { {left,top,a,bottom}, {a,top,b,bottom}, {b,top,right,bottom} };
    SetDCBrushColor(dc, colors.edge);
    FillRect(dc, &parts[0], GetStockObject(DC_BRUSH));
    FillRect(dc, &parts[2], GetStockObject(DC_BRUSH));
    SetDCBrushColor(dc, colors.ember);
    FillRect(dc, &parts[1], GetStockObject(DC_BRUSH));
}

static void render(HDC target, int button, UINT state, int w, int h) {
    HDC dc = CreateCompatibleDC(target);
    HBITMAP bmp = CreateCompatibleBitmap(target, w, h);
    HGDIOBJ old = SelectObject(dc, bmp);
    compose(dc, w, h, button < 0 ? draw_panel : draw_button, button, state);
    if (button < 0 && panel.open && panel.count) compose(dc, w, h, draw_list, 0, 0);
    if (button == MODELS && panel.busy) busy_bar(dc);
    BitBlt(target, 0, 0, w, h, dc, 0, 0, SRCCOPY);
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
    int shown = panel.open ? visible_rows() : 0;
    panel.first = max(0, min(panel.first, panel.count-shown));
    for (int i = 0; i < CONTROL_COUNT; i++) {
        if (i >= ROW+shown) {
            ShowWindow(panel.button[i], SW_HIDE);
            continue;
        }
        if (i >= ROW) {
            const Item *item = &panel.items[panel.first+i-ROW];
            wchar_t name[300];
            swprintf_s(name, ARRAYSIZE(name), item->flags & ITEM_CHECKED ? L"%ls, loaded" : L"%ls", item->text);
            SetWindowTextW(panel.button[i], name);
            EnableWindow(panel.button[i], !(item->flags & ITEM_DISABLED));
        }
        RECT r = bounds(i);
        MoveWindow(panel.button[i], px(r.left), px(r.top), px(r.right)-px(r.left), px(r.bottom)-px(r.top), TRUE);
        ShowWindow(panel.button[i], SW_SHOWNA);
    }
    RedrawWindow(panel.window, NULL, NULL, RDW_INVALIDATE | RDW_ALLCHILDREN);
}

static int control(HWND hwnd) {
    for (int i = 0; i < CONTROL_COUNT; ++i) if (hwnd && panel.button[i] == hwnd) return i;
    return -1;
}

// kind is MODELS or MORE, or 0 to close. Blood answers the posted event with tray_list().
static void open_list(int kind) {
    int was = panel.open;
    if (was && control(GetFocus()) >= ROW) SetFocus(panel.button[was]);
    panel.open = kind;
    panel.count = panel.first = 0;
    if (kind) PostMessageW(icon.hWnd, ACTION_MSG, kind == MODELS ? SHOW_MODELS : SHOW_COMMANDS, 0);
    layout();
}

static void focus_item(int item) {
    int shown = visible_rows();
    if (item < panel.first) panel.first = item;
    if (item >= panel.first+shown) panel.first = item-shown+1;
    layout();
    SetFocus(panel.button[ROW+item-panel.first]);
}

static void move_focus(int step) {
    int focused = control(GetFocus());
    int i = focused >= ROW ? panel.first+focused-ROW+step : step > 0 ? 0 : panel.count-1;
    while (i >= 0 && i < panel.count && (panel.items[i].flags & ITEM_DISABLED)) i += step;
    if (i >= 0 && i < panel.count) focus_item(i);
}

static BOOL panel_input(MSG *m) {
    if (m->message == WM_MOUSEMOVE || m->message == WM_MOUSELEAVE) {
        int next = m->message == WM_MOUSEMOVE ? control(m->hwnd) : -1;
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
    WPARAM key = m->wParam;
    if (key == VK_ESCAPE) {
        if (panel.open) open_list(0);
        else ShowWindow(panel.window, SW_HIDE);
        return TRUE;
    }
    if (key == VK_RETURN && m->hwnd != panel.window) {
        // A held key must not go on to run the first command of the list it opened.
        if (!(m->lParam & (1 << 30))) SendMessageW(m->hwnd, BM_CLICK, 0, 0);
        return TRUE;
    }
    if (key == VK_TAB || key == VK_LEFT || key == VK_RIGHT || key == VK_UP || key == VK_DOWN) {
        BOOL back = key == VK_LEFT || key == VK_UP || (key == VK_TAB && GetKeyState(VK_SHIFT) < 0);
        if (panel.open) move_focus(back ? -1 : 1);
        else SetFocus(GetNextDlgTabItem(panel.window, m->hwnd, back));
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
        if (LOWORD(w) == WA_INACTIVE) ShowWindow(hwnd, SW_HIDE);
        return 0;
    case WM_LBUTTONDOWN:
        if (panel.open) open_list(0);
        return 0;
    case WM_MOUSEWHEEL:
        if (panel.open && panel.count > visible_rows()) {
            panel.first += GET_WHEEL_DELTA_WPARAM(w) > 0 ? -1 : 1;
            layout();
        }
        return 0;
    case WM_TIMER: {
        if (!panel.busy || !IsWindowVisible(hwnd)) {
            KillTimer(hwnd, w);
            return 0;
        }
        HDC dc = GetDC(panel.button[MODELS]);
        busy_bar(dc);
        ReleaseDC(panel.button[MODELS], dc);
        return 0;
    }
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
        if (d->CtlType != ODT_BUTTON || d->CtlID < 1 || d->CtlID > CONTROL_COUNT) break;
        render(d->hDC, (int)d->CtlID-1, d->itemState, d->rcItem.right, d->rcItem.bottom);
        return TRUE;
    }
    case WM_COMMAND: {
        if (HIWORD(w) != BN_CLICKED) break;
        int i = LOWORD(w)-1;
        if (i == SIMPLE || i == ADVANCED) {
            panel.advanced = i == ADVANCED;
            RegSetKeyValueW(HKEY_CURRENT_USER, PREFS, L"Advanced", REG_DWORD, &panel.advanced, sizeof(DWORD));
            open_list(0);
        } else if (i == MODELS || i == MORE) {
            open_list(panel.open == i ? 0 : i);
        } else if (i == WEB_UI) {
            ShowWindow(hwnd, SW_HIDE);
            PostMessageW(icon.hWnd, ACTION_MSG, OPEN_WEB, 0);
        } else if (i >= ROW && panel.first+i-ROW < panel.count) {
            unsigned id = panel.items[panel.first+i-ROW].id;
            open_list(0);
            PostMessageW(icon.hWnd, ACTION_MSG, COMMAND+id, 0);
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

// Disabling the focused button would drop keyboard focus.
static void sync_busy(void) {
    if (panel.busy && GetFocus() == panel.button[MODELS]) SetFocus(panel.button[panel.advanced ? ADVANCED : SIMPLE]);
    EnableWindow(panel.button[MODELS], !panel.busy);
    BOOL moving = TRUE;
    SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, &moving, 0);
    if (panel.busy && moving) SetTimer(panel.window, 1, 33, NULL);
}

void tray_panel(void) {
    if (!panel.window) {
        static const wchar_t *const names[] = { L"Simple", L"Advanced", L"Load model", L"Web UI", L"More" };
        WNDCLASSW wc = { .lpfnWndProc = panel_proc, .hInstance = GetModuleHandleW(NULL),
                         .hCursor = LoadCursorW(NULL, IDC_ARROW), .lpszClassName = L"BasaltTrayPanel",
                         .style = CS_DROPSHADOW };
        if (!RegisterClassW(&wc)) return;
        panel.window = CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_TOPMOST, wc.lpszClassName,
            L"Basalt Tray", WS_POPUP | WS_CLIPCHILDREN, 0,0,0,0, NULL,NULL,wc.hInstance,NULL);
        if (!panel.window) return;
        panel.advanced = setting(PREFS,L"Advanced") != 0;
        for (int i = 0; i < CONTROL_COUNT; i++) {
            panel.button[i] = CreateWindowExW(0, L"BUTTON", i < ROW ? names[i] : L"",
                WS_CHILD | WS_TABSTOP | BS_OWNERDRAW | (i < ROW ? WS_VISIBLE : 0), 0,0,0,0, panel.window,
                (HMENU)(INT_PTR)(i+1), wc.hInstance, NULL);
        }
    }
    panel.hover = -1;
    panel.open = panel.count = panel.first = 0;
    GetCursorPos(&panel.anchor);
    MONITORINFO mi = { .cbSize = sizeof mi };
    GetMonitorInfoW(MonitorFromPoint(panel.anchor, MONITOR_DEFAULTTONEAREST), &mi);
    panel.work = mi.rcWork;
    SetWindowPos(panel.window, NULL, panel.anchor.x, panel.anchor.y, 1, 1,
                 SWP_NOACTIVATE | SWP_NOZORDER);
    panel.dpi = (int)GetDpiForWindow(panel.window);
    panel.dpi = min(panel.dpi, MulDiv(96, mi.rcWork.bottom-mi.rcWork.top-16, FULL));
    panel.dpi = min(panel.dpi, MulDiv(96, mi.rcWork.right-mi.rcWork.left-16, WIDTH));
    theme();
    layout();
    ShowWindow(panel.window, SW_SHOW);
    SetForegroundWindow(panel.window);
    SendMessageW(panel.window, WM_CHANGEUISTATE, MAKEWPARAM(UIS_SET, UISF_HIDEFOCUS), 0);
    SetFocus(panel.button[panel.advanced ? ADVANCED : SIMPLE]);
    sync_busy();
}

void tray_update(const wchar_t *status, unsigned color, unsigned busy, unsigned sample,
                 const double *values, size_t count) {
    if (count != VALUE_COUNT) return;
    BOOL changed = panel.color != color || panel.busy != (busy != 0) || wcscmp(panel.status, status);
    wcsncpy_s(panel.status, ARRAYSIZE(panel.status), status, _TRUNCATE);
    panel.color = color;
    panel.busy = busy != 0;
    memcpy(panel.value, values, sizeof panel.value);
    if (sample) {
        for (int s = 0; s < 4; ++s) {
            double *row = panel.history[s];
            if (panel.samples == HISTORY) memmove(row, row+1, (HISTORY-1)*sizeof(double));
            double v = values[tracked[s]];
            // Speed traces show live work only. An answering but idle server draws zero.
            if (s > 1 && values[RAM] >= 0 && (v < 0 || values[DECODE_LAST+s-2] > 0)) v = 0;
            row[min(panel.samples,HISTORY-1)] = v;
        }
        if (panel.samples < HISTORY) ++panel.samples;
    }
    if (panel.window && IsWindowVisible(panel.window)) {
        describe_panel();
        if (changed) {
            sync_busy();
            InvalidateRect(panel.button[MODELS], NULL, FALSE);
            // The open list offers different commands in each state.
            if (panel.open == MODELS && panel.busy) open_list(0);
            else if (panel.open) PostMessageW(icon.hWnd, ACTION_MSG, panel.open == MODELS ? SHOW_MODELS : SHOW_COMMANDS, 0);
        }
        InvalidateRect(panel.window, NULL, FALSE);
    }
}

void tray_clear(void) { panel.count = 0; }

void tray_item(unsigned id, unsigned flags, const wchar_t *text) {
    if (panel.count == MAX_ITEMS) return;
    Item *item = &panel.items[panel.count++];
    item->id = id;
    item->flags = flags;
    wcsncpy_s(item->text, ARRAYSIZE(item->text), text, _TRUNCATE);
}

void tray_list(unsigned models) {
    // The list may have closed, or switched, since the request was posted.
    if (panel.open != (models ? MODELS : MORE)) {
        if (!panel.open) panel.count = 0;
        return;
    }
    if (control(GetFocus()) >= ROW) { // A refresh keeps the current row.
        layout();
        if (!IsWindowEnabled(GetFocus()) || !IsWindowVisible(GetFocus())) move_focus(-1);
        return;
    }
    int start = 0;
    for (int i = 0; i < panel.count; ++i) if (panel.items[i].flags & ITEM_CHECKED) start = i;
    while (start < panel.count-1 && (panel.items[start].flags & ITEM_DISABLED)) ++start;
    if (panel.count) focus_item(start);
}

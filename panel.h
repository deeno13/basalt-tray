// Native, modeless flyout. Blood supplies one snapshot on the UI thread, in readings() order.
enum { VRAM, VRAM_CAP, RAM, RAM_CAP, DECODE, PREFILL, GPU, CPU, TEMP_C, WATTS, QUEUE,
       DECODE_LAST, PREFILL_LAST, WATTS_CAP, KV, KV_CAP, REUSE, REQUESTS, VALUE_COUNT };
enum { SIMPLE, ADVANCED, MODELS, WEB_UI, MORE, ROW, ROWS = 12, CONTROL_COUNT = ROW + ROWS };
enum { ITEM_DISABLED = 1, ITEM_GROUP = 2, ITEM_CHECKED = 8, MAX_ITEMS = 64 };
enum { WIDTH = 400, COMPACT = 388, FULL = 668, ROW_HEIGHT = 38, GAP = 9, HISTORY = 41,
       MARGIN = 20 }; // MARGIN is the transparent border that holds the shadow
enum { UI, STRONG, MONO, GLYPH };
static const int tracked[] = { GPU, CPU, DECODE, PREFILL };
typedef struct { unsigned id, flags; wchar_t text[256]; } Item;
typedef struct { double from, to, now; ULONGLONG start; int ms; } Tween;
typedef struct { HDC dc; HBITMAP bmp; DWORD *pixels; int w, h; } Canvas;
enum { FADE, VIEW, LIST, DATA, MOOD, HOVER, PRESS = HOVER + CONTROL_COUNT, TWEENS = PRESS + CONTROL_COUNT };
static struct {
    HWND window, button[CONTROL_COUNT];
    double value[VALUE_COUNT], before[VALUE_COUNT], history[4][HISTORY];
    int samples, dpi, hover;
    unsigned color;
    BOOL advanced, busy, light;
    wchar_t status[512];
    POINT at;    // window position
    BOOL below;  // the panel hangs from the top edge, for a taskbar up there
    BOOL closing, still; // still: Windows animation effects are off
    int open, count, first; // open is MODELS or MORE while that list is open, otherwise 0
    int shown;   // the list being drawn, which outlives open while it fades out
    BOOL fresh;  // open has changed and Blood has not sent the new items yet
    COLORREF tint; // status color before the current one
    Tween tween[TWEENS];
    double ox, oy; // drawing origin, in design units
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

static double now(int t) { return panel.tween[t].now; }
static double lerp(double a, double b, double t) { return a+(b-a)*t; }
static int px(double n) { return (int)lround(n*panel.dpi/96); }
static double height(void) { return lerp(COMPACT, FULL, now(VIEW)); }
static double footer(void) { return height()-52; }

static void request_frame(void) {
    if (panel.window) SetTimer(panel.window, 1, 10, NULL);
}

static void animate(int t, double to, int ms) {
    Tween *a = &panel.tween[t];
    if (a->to == to && (a->now == to || a->ms)) return;
    *a = (Tween){ a->now, to, panel.still ? to : a->now, GetTickCount64(), panel.still ? 0 : ms };
    request_frame();
}

static void jump(int t, double to) { panel.tween[t] = (Tween){ to, to, to, 0, 0 }; }

// Advances every running tween with a cubic ease-out. Returns whether any still runs.
static BOOL advance(void) {
    BOOL running = FALSE;
    ULONGLONG time = GetTickCount64();
    for (int i = 0; i < TWEENS; ++i) {
        Tween *a = &panel.tween[i];
        if (!a->ms) continue;
        double p = min(1.0, (double)(time-a->start)/a->ms);
        a->now = lerp(a->from, a->to, 1-(1-p)*(1-p)*(1-p));
        if (p < 1) running = TRUE;
        else jump(i, a->to);
    }
    return running;
}

// A reading on its way from the previous poll to the latest one.
static double reading(int metric) {
    double a = panel.before[metric], b = panel.value[metric];
    return a < 0 || b < 0 ? b : lerp(a, b, now(DATA));
}

static COLORREF mix(COLORREF a, COLORREF b, double t) {
    return RGB(GetRValue(a)+(GetRValue(b)-GetRValue(a))*t, GetGValue(a)+(GetGValue(b)-GetGValue(a))*t,
               GetBValue(a)+(GetBValue(b)-GetBValue(a))*t);
}

// GDI+ draws the antialiased shapes. The SDK only ships C++ headers for it.
typedef struct { float x, y; } Point;
typedef struct { UINT32 version; void *debug; BOOL no_thread, no_codecs; } Startup;
int WINAPI GdiplusStartup(ULONG_PTR *, const Startup *, void *);
int WINAPI GdipCreateFromHDC(HDC, void **);
int WINAPI GdipDeleteGraphics(void *);
int WINAPI GdipSetSmoothingMode(void *, int);
int WINAPI GdipSetPixelOffsetMode(void *, int);
int WINAPI GdipFlush(void *, int);
int WINAPI GdipSetClipRect(void *, float, float, float, float, int);
int WINAPI GdipResetClip(void *);
int WINAPI GdipCreateSolidFill(DWORD, void **);
int WINAPI GdipCreateLineBrush(const Point *, const Point *, DWORD, DWORD, int, void **);
int WINAPI GdipDeleteBrush(void *);
int WINAPI GdipCreatePath(int, void **);
int WINAPI GdipAddPathArc(void *, float, float, float, float, float, float);
int WINAPI GdipClosePathFigure(void *);
int WINAPI GdipDeletePath(void *);
int WINAPI GdipFillPath(void *, void *, void *);
int WINAPI GdipFillPolygon(void *, void *, const Point *, int, int);
int WINAPI GdipCreatePen1(DWORD, float, int, void **);
int WINAPI GdipSetPenStartCap(void *, int);
int WINAPI GdipSetPenEndCap(void *, int);
int WINAPI GdipSetPenLineJoin(void *, int);
int WINAPI GdipDrawLines(void *, void *, const Point *, int);
int WINAPI GdipDeletePen(void *);

static void *gfx; // draws on the same bitmap as ink
static HDC ink;

static void draw_on(HDC dc) {
    if (gfx) GdipDeleteGraphics(gfx);
    gfx = NULL;
    ink = dc;
    if (!dc) return;
    GdipCreateFromHDC(dc, &gfx);
    GdipSetSmoothingMode(gfx, 4);   // antialias
    GdipSetPixelOffsetMode(gfx, 4); // whole coordinates are pixel edges
}

static float X(double x) { return (float)((x+panel.ox)*panel.dpi/96); }
static float Y(double y) { return (float)((y+panel.oy)*panel.dpi/96); }
static DWORD argb(COLORREF c, double alpha) {
    return (DWORD)lround(alpha*255) << 24 | GetRValue(c) << 16 | GetGValue(c) << 8 | GetBValue(c);
}

static void polygon(const Point *points, int n, COLORREF color) {
    void *brush;
    GdipCreateSolidFill(argb(color,1), &brush);
    GdipFillPolygon(gfx, brush, points, n, 0);
    GdipDeleteBrush(brush);
}

static void blend(double x, double y, double w, double h, double r, COLORREF color, double alpha) {
    // Straight edges land on whole pixels.
    float l = roundf(X(x)), t = roundf(Y(y)), right = roundf(X(x+w)), b = roundf(Y(y+h));
    if (right <= l || b <= t) return;
    float d = min((float)(r*panel.dpi/48), min(right-l, b-t));
    void *brush;
    GdipCreateSolidFill(argb(color,alpha), &brush);
    if (d < 1) {
        GdipFillPolygon(gfx, brush, (Point[]){ {l,t}, {right,t}, {right,b}, {l,b} }, 4, 0);
    } else {
        void *path;
        GdipCreatePath(0, &path);
        GdipAddPathArc(path, l, t, d, d, 180, 90);
        GdipAddPathArc(path, right-d, t, d, d, 270, 90);
        GdipAddPathArc(path, right-d, b-d, d, d, 0, 90);
        GdipAddPathArc(path, l, b-d, d, d, 90, 90);
        GdipClosePathFigure(path);
        GdipFillPath(gfx, brush, path);
        GdipDeletePath(path);
    }
    GdipDeleteBrush(brush);
}

static void box(double x, double y, double w, double h, double r, COLORREF color) { blend(x, y, w, h, r, color, 1); }

static void surface(double x, double y, double w, double h, double r, COLORREF fill, COLORREF border) {
    double line = 96.0/panel.dpi*max(1,px(1));
    box(x, y, w, h, r, border);
    box(x+line, y+line, w-2*line, h-2*line, r-line, fill);
}

static void stroke(const Point *points, int n, double width, COLORREF color) {
    void *pen;
    GdipCreatePen1(argb(color,1), (float)(width*panel.dpi/96), 2, &pen);
    GdipSetPenStartCap(pen, 2);
    GdipSetPenEndCap(pen, 2);
    GdipSetPenLineJoin(pen, 2);
    GdipDrawLines(gfx, pen, points, n);
    GdipDeletePen(pen);
}

static void hexagon(double x, double y, double radius, COLORREF color) {
    double side = radius*.866;
    polygon((Point[]){ {X(x),Y(y-radius)}, {X(x+side),Y(y-radius/2)}, {X(x+side),Y(y+radius/2)},
                       {X(x),Y(y+radius)}, {X(x-side),Y(y+radius/2)}, {X(x-side),Y(y-radius/2)} }, 6, color);
}

static HFONT font(int size, int face) {
    static const wchar_t *const faces[] = { L"Segoe UI", L"Segoe UI Semibold", L"Consolas", L"Segoe MDL2 Assets" };
    static struct { int size, face; HFONT font; } cache[24];
    static int used;
    for (int i = 0; i < used; ++i) if (cache[i].size == size && cache[i].face == face) return cache[i].font;
    if (used == ARRAYSIZE(cache)) while (used) DeleteObject(cache[--used].font); // the display scale changed
    cache[used].size = size;
    cache[used].face = face;
    return cache[used++].font = CreateFontW(-size, 0, 0, 0, face == STRONG ? FW_SEMIBOLD : FW_NORMAL, FALSE, FALSE, FALSE,
        DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS,
        face == GLYPH ? ANTIALIASED_QUALITY : CLEARTYPE_NATURAL_QUALITY, DEFAULT_PITCH, faces[face]);
}

// Returns the width used, so a unit can follow its number.
static double label(double x, double y, double w, double h, int size, int face, COLORREF color,
                    UINT align, const wchar_t *text) {
    GdipFlush(gfx, 1);
    HGDIOBJ old = SelectObject(ink, font(px(size), face));
    SetTextColor(ink, color);
    SetBkMode(ink, TRANSPARENT);
    RECT r = { lroundf(X(x)), lroundf(Y(y)), lroundf(X(x+w)), lroundf(Y(y+h)) };
    DrawTextW(ink, text, -1, &r, align | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS | DT_NOPREFIX);
    SIZE used = {0};
    GetTextExtentPoint32W(ink, text, (int)wcslen(text), &used);
    SelectObject(ink, old);
    return used.cx*96.0/panel.dpi;
}

// The tray icon's stacked layers. The top one carries the status color.
static void logo(double x, double y, double size, COLORREF top) {
    double u = size/16;
    #define P(a,b) { X(x+(a)*u), Y(y+(b)*u) }
    polygon((Point[]){ P(.5,4.5), P(8,1), P(15.5,4.5), P(8,8) }, 4, top);
    stroke((Point[]){ P(1.5,8.1), P(8,11), P(14.5,8.1) }, 3, 1.9*u, colors.ink);
    stroke((Point[]){ P(1.5,11.6), P(8,14.5), P(14.5,11.6) }, 3, 1.9*u, colors.ink);
    #undef P
}

// New samples slide in from the right. The oldest one sits just past the left edge.
static void trace(int series, double x, double y, double w, double h, double top, COLORREF color, BOOL fill) {
    Point line[HISTORY+2];
    int count = 0;
    double step = w/(HISTORY-2), slide = (1-now(DATA))*step;
    GdipFlush(gfx, 1);
    GdipSetClipRect(gfx, X(x), Y(y-4), X(x+w)-X(x), Y(y+h+4)-Y(y-4), 0);
    for (int i = 0; i <= panel.samples; ++i) {
        double v = i == panel.samples ? -1 : panel.history[series][i];
        if (v >= 0) {
            line[count++] = (Point){ X(x+w-(panel.samples-1-i)*step+slide), Y(y+h-min(v,top)/top*h) };
            continue;
        }
        if (count == 1) { // a lone sample still needs a mark
            line[1] = (Point){ line[0].x-1, line[0].y };
            count = 2;
        }
        if (count && fill) {
            void *brush;
            line[count] = (Point){ line[count-1].x, Y(y+h) };
            line[count+1] = (Point){ line[0].x, Y(y+h) };
            GdipCreateLineBrush(&(Point){0,Y(y-1)}, &(Point){0,Y(y+h+1)}, argb(color,.42), argb(color,0), 3, &brush);
            GdipFillPolygon(gfx, brush, line, count+2, 0);
            GdipDeleteBrush(brush);
        }
        if (count) stroke(line, count, 1.75, color);
        count = 0;
    }
    GdipResetClip(gfx);
}

static void speed(double x, const wchar_t *name, int metric, int series, COLORREF color) {
    double v = reading(metric);
    wchar_t value[40] = L"\x2014", heading[32];
    BOOL last = v >= 0 && panel.value[DECODE_LAST+metric-DECODE] > 0;
    swprintf_s(heading, ARRAYSIZE(heading), last ? L"Last %ls" : L"%ls", name);
    if (!last) heading[0] = (wchar_t)towupper(heading[0]);
    label(x, 122, 160, 20, 13, UI, colors.muted, DT_LEFT, heading);
    if (v >= 0) swprintf_s(value, ARRAYSIZE(value), v >= 1000 ? L"%.0f" : L"%.1f", v);
    double used = label(x, 143, 160, 46, wcslen(value) > 6 ? 28 : 38, MONO, v < 0 ? colors.muted : colors.ink, DT_LEFT, value);
    label(x+used+6, 157, 50, 26, 13, UI, colors.muted, DT_LEFT, L"tok/s");
    double grown = max(0, now(VIEW)*4-3); // the card has room for the chart only near the end
    if (grown > 0) {
        double top = 1;
        for (int i = 0; i < panel.samples; ++i) top = max(top, panel.history[series][i]);
        box(x, 231, 160, 1, 0, mix(colors.card, colors.edge, grown));
        trace(series, x, 197, 160, 34, top*1.08, mix(colors.card, color, grown), TRUE);
    }
}

static void memory_meter(double x, double y, int metric, const wchar_t *name, COLORREF accent) {
    enum { COLUMNS = 13, LINES = 4 };
    double used = reading(metric), total = panel.value[metric+1];
    BOOL known = used >= 0 && total > 0;
    double ratio = known ? min(1.0, used/total) : 0;
    wchar_t pct[32] = L"\x2014", amount[64] = L"No reading";
    if (known) {
        swprintf_s(pct, ARRAYSIZE(pct), L"%.0f%%", ratio*100);
        swprintf_s(amount, ARRAYSIZE(amount), L"%.1f of %.1f GiB", used, total);
    }
    label(x, y+10, 90, 22, 13, UI, colors.muted, DT_LEFT, name);
    label(x+80, y+10, 80, 22, 15, STRONG, known ? colors.ink : colors.muted, DT_RIGHT, pct);
    int filled = (int)lround(COLUMNS*LINES*ratio);
    // Each column fills from the bottom.
    for (int col = 0; col < COLUMNS; ++col)
        for (int row = 0; row < LINES; ++row)
            hexagon(x+5.3+col*11.9+(row%2)*5.95, y+74-row*10.3, 6,
                    col*LINES+row < filled ? accent : colors.edge);
    label(x, y+84, 160, 22, 13, UI, colors.muted, DT_LEFT, amount);
}

static void load_chart(void) {
    static const wchar_t *const names[] = { L"GPU", L"CPU" };
    surface(16, 368, 368, 112, 8, colors.card, colors.line);
    for (int i = 0; i < 3; i++) box(32, 406+i*30, 336, 1, 0, colors.line);
    for (int s = 0; s < 2; ++s) {
        COLORREF color = s ? colors.steel : colors.ember;
        wchar_t text[32] = L"\x2014";
        if (panel.value[GPU+s] >= 0) swprintf_s(text, ARRAYSIZE(text), L"%.0f%%", reading(GPU+s));
        double x = 32+s*176;
        box(x, 386, 8, 8, 4, color);
        label(x+15, 379, 50, 22, 13, UI, colors.muted, DT_LEFT, names[s]);
        label(x+46, 379, 70, 22, 15, STRONG, colors.ink, DT_LEFT, text);
        trace(s, 32, 406, 336, 60, 100, color, !s);
    }
}

static void amount(wchar_t *out, size_t n, double v) {
    swprintf_s(out, n, v >= 1e6 ? L"%.1fM" : v >= 1e4 ? L"%.0fK" : v >= 1e3 ? L"%.1fK" : L"%.0f",
               v >= 1e6 ? v/1e6 : v >= 1e3 ? v/1e3 : v);
}

static void statistics(void) {
    static const wchar_t *const names[] = { L"GPU temperature", L"GPU power", L"Queued", L"Context", L"Cache reuse", L"Requests" };
    static const int metrics[] = { TEMP_C, WATTS, QUEUE, KV, REUSE, REQUESTS };
    surface(16, 488, 368, 116, 8, colors.card, colors.line);
    for (int i = 0; i < 6; ++i) {
        int metric = metrics[i];
        double v = reading(metric), x = 32+(i%3)*116, y = 497+i/3*50;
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
        label(x, y, 112, 20, 13, UI, colors.muted, DT_LEFT, names[i]);
        label(x, y+19, 112, 24, 16, STRONG, v < 0 ? colors.muted : colors.ink, DT_LEFT, text);
    }
}

static COLORREF target_color(void) {
    return panel.busy ? colors.warning : panel.color == 2 ? colors.online : panel.color == 1 ? colors.ember : colors.muted;
}

static COLORREF status_color(void) { return mix(panel.tint, target_color(), now(MOOD)); }

static void draw_panel(void) {
    double memory = lerp(212, 248, now(VIEW)), foot = footer();
    // The alpha pass in present() rounds these corners.
    box(0, 0, WIDTH, height(), 0, colors.line);
    double line = 96.0/panel.dpi*max(1,px(1));
    box(line, line, WIDTH-2*line, height()-2*line, 9, colors.bg);
    logo(18, 18, 22, status_color());
    label(50, 14, 170, 30, 16, STRONG, colors.ink, DT_LEFT, L"Basalt Tray");
    surface(228, 13, 156, 32, 7, colors.card, colors.line);
    BOOL flat = colors.card == colors.bg; // High contrast has no fill to show hover or selection.
    surface(231+76*now(VIEW), 16, 74, 26, 5, colors.hover, flat ? colors.ember : colors.hover);
    surface(16, 112, 368, memory-120, 8, colors.card, colors.line);
    speed(32, L"decode", DECODE, 2, colors.ember);
    speed(208, L"prefill", PREFILL, 3, colors.steel);
    surface(16, memory, 368, 112, 8, colors.card, colors.line);
    memory_meter(32, memory, VRAM, L"VRAM", colors.ember);
    memory_meter(208, memory, RAM, L"RAM", colors.steel);
    if (now(VIEW) > 0) {
        load_chart();
        statistics();
        // The footer uncovers these cards as it moves down.
        box(line, foot-12, WIDTH-2*line, 100, 0, colors.bg);
        box(line, height()-line, WIDTH-2*line, 100, 0, colors.line);
    }
}

// The model and command lists open inside the panel, so readings stay live behind them.
static int visible_rows(void) {
    return min(panel.count, panel.shown == MODELS ? min(ROWS, (int)(footer()-135)/ROW_HEIGHT) : ROWS);
}

static RECT list_bounds(void) {
    int h = 12+visible_rows()*ROW_HEIGHT;
    for (int i = 1; i < panel.count; ++i) if (panel.items[i].flags & ITEM_GROUP) h += GAP;
    if (panel.shown == MODELS) return (RECT){ 16, 108, 384, 108+h };
    int foot = (int)lround(footer());
    return (RECT){ 136, foot-6-h, 384, foot-6 };
}

static RECT bounds(int i) {
    int y = (int)lround(footer());
    const RECT fixed[] = { {230,15,306,43}, {306,15,382,43}, {16,56,384,104}, {16,y,196,y+36}, {204,y,384,y+36} };
    if (i < ROW) return fixed[i];
    RECT list = list_bounds();
    y = list.top+6+(i-ROW)*ROW_HEIGHT;
    for (int k = panel.first+1; k <= panel.first+i-ROW; ++k) if (panel.items[k].flags & ITEM_GROUP) y += GAP;
    return (RECT){ list.left+6, y, list.right-(panel.count > visible_rows() ? 14 : 6), y+ROW_HEIGHT };
}

static void draw_button(int i);

static void draw_list(void) {
    RECT r = list_bounds();
    int w = r.right-r.left, h = r.bottom-r.top;
    // The view can grow while a scrolled list fades out, so stop at its last item.
    int shown = min(visible_rows(), panel.count-panel.first);
    for (int i = 7; i > 0; --i)
        blend(r.left-i, r.top-i+4, w+2*i, h+2*i, 10+i, RGB(0,0,0), panel.light ? .024 : .1);
    surface(r.left, r.top, w, h, 9, colors.raised, colors.edge);
    for (int i = 1; i < shown; ++i)
        if (panel.items[panel.first+i].flags & ITEM_GROUP)
            box(r.left+14, bounds(ROW+i).top-GAP/2-1, w-28, 1, 0, colors.edge);
    if (panel.count > shown) {
        double track = h-20, thumb = track*shown/panel.count;
        box(r.right-9, r.top+10+(track-thumb)*panel.first/(panel.count-shown), 3, thumb, 1.5, colors.muted);
    }
    for (int i = 0; i < shown; ++i) draw_button(ROW+i);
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

// A short ember segment travels along the selector while a command runs.
static void busy_bar(double x, double y, double w) {
    double length = 90, head = panel.still ? .5 : (GetTickCount64()%1500)/1500.0;
    double a = -length+(w+length)*head;
    box(x, y, w, 2, 1, colors.edge);
    box(x+max(0,a), y, min(w,a+length)-max(0,a), 2, 1, colors.ember);
}

static void draw_button(int i) {
    RECT r = bounds(i);
    double w = r.right-r.left, h = r.bottom-r.top, hot = now(HOVER+i), inset = now(PRESS+i)*1.5;
    double ox = panel.ox, oy = panel.oy;
    panel.ox += r.left;
    panel.oy += r.top;
    BOOL tab = i <= ADVANCED, row = i >= ROW;
    const Item *item = row ? &panel.items[panel.first+i-ROW] : NULL;
    BOOL off = item && item->flags & ITEM_DISABLED;
    BOOL focus = panel.button[i] && GetFocus() == panel.button[i] &&
                 !(SendMessageW(panel.button[i], WM_QUERYUISTATE, 0, 0) & UISF_HIDEFOCUS);
    // A list's button stays lit while the list is out.
    if (!tab && i == panel.shown) hot = max(hot, now(LIST));
    BOOL flat = colors.card == colors.bg;
    COLORREF rest = row ? colors.raised : colors.card, fill = mix(rest, colors.hover, hot);
    COLORREF border = focus ? colors.ink : flat ? mix(row ? rest : colors.line, colors.ember, hot) :
                      row ? fill : mix(colors.line, colors.hover, hot);
    COLORREF fg = off ? mix(rest, colors.muted, .6) : colors.ink;
    if (tab) {
        double chosen = i == ADVANCED ? now(VIEW) : 1-now(VIEW);
        if (focus || (flat && hot > 0)) surface(1, 1, w-2, h-2, 5, chosen > .5 ? colors.hover : colors.card, border);
        label(0, 0, w, h-1, 13, chosen > .5 ? STRONG : UI, mix(colors.muted, colors.ink, max(chosen, hot)), DT_CENTER,
              i == SIMPLE ? L"Simple" : L"Advanced");
    } else {
        if (!row || hot > 0 || focus) surface(inset, inset, w-2*inset, h-2*inset, i == MODELS ? 8 : 6, fill, border);
    }
    if (i == MODELS) {
        BOOL prompt = !panel.busy && panel.color != 2;
        box(16, 20, 8, 8, 4, status_color());
        label(36, 0, prompt ? 190 : 298, h-1, 14, STRONG, colors.ink, DT_LEFT, panel.status);
        if (prompt) label(226, 0, 106, h-1, 13, STRONG, colors.ember, DT_RIGHT, L"Load model");
        // The arrow flips as the list opens.
        double tip = panel.shown == MODELS ? lerp(3, -3, now(LIST)) : 3;
        if (panel.busy) busy_bar(16, 42, 336);
        else stroke((Point[]){ {X(341),Y(24-tip)}, {X(346.5),Y(24+tip)}, {X(352),Y(24-tip)} }, 3, 1.6, colors.muted);
    } else if (i == WEB_UI || i == MORE) {
        double x = i == WEB_UI ? 53 : 60;
        label(x, 1, 20, h, 15, GLYPH, fg, DT_CENTER, i == WEB_UI ? L"\xE774" : L"\xE712");
        label(x+27, 0, 80, h-1, 14, UI, fg, DT_LEFT, i == WEB_UI ? L"Web UI" : L"More");
    } else if (row) {
        BOOL checked = item->flags & ITEM_CHECKED;
        if (item->id == 5) { // Unload has no glyph in the Windows 10 icon font.
            polygon((Point[]){ {X(19),Y(11)}, {X(25),Y(19)}, {X(13),Y(19)} }, 3, fg);
            box(13, 22, 12, 2, 0, fg);
        } else if (item->id >= 100) {
            hexagon(19, h/2, 6, checked ? colors.online : mix(colors.edge, colors.muted, hot));
            if (checked) stroke((Point[]){ {X(w-28),Y(h/2)}, {X(w-24),Y(h/2+4)}, {X(w-16),Y(h/2-5)} }, 3, 1.75, colors.online);
        } else {
            label(9, 1, 20, h, 15, GLYPH, fg, DT_CENTER, command_glyph(item->id));
        }
        label(38, 0, w-(checked ? 74 : 48), h-1, 14, UI, fg, DT_LEFT, item->text);
    }
    panel.ox = ox;
    panel.oy = oy;
}

static BOOL canvas(Canvas *c, int w, int h) {
    if (c->w == w && c->h == h) return TRUE;
    if (c->dc) DeleteDC(c->dc);
    if (c->bmp) DeleteObject(c->bmp);
    BITMAPINFO info = { .bmiHeader = { .biSize = sizeof(BITMAPINFOHEADER), .biWidth = w, .biHeight = -h,
        .biPlanes = 1, .biBitCount = 32, .biCompression = BI_RGB } };
    *c = (Canvas){ .dc = CreateCompatibleDC(NULL), .w = w, .h = h };
    c->bmp = CreateDIBSection(NULL, &info, DIB_RGB_COLORS, (void **)&c->pixels, NULL, 0);
    if (!c->dc || !c->bmp) {
        c->w = 0;
        return FALSE;
    }
    SelectObject(c->dc, c->bmp);
    return TRUE;
}

static double outside(double x, double y, double l, double t, double r, double b, double radius) {
    double dx = fabs(x-(l+r)/2)-(r-l)/2+radius, dy = fabs(y-(t+b)/2)-(b-t)/2+radius;
    return hypot(max(dx,0), max(dy,0))+min(max(dx,dy),0)-radius;
}

// GDI leaves alpha undefined. Make the panel opaque, round it and lay a soft shadow around it.
static void shape_edges(const Canvas *c, double l, double t, double r, double b) {
    double s = panel.dpi/96.0, radius = 10*s, spread = (MARGIN-4)*s, peak = panel.light ? .16 : .42;
    for (int y = 0; y < c->h; ++y) {
        DWORD *row = c->pixels+(size_t)y*c->w;
        if (y < t-spread || y > b+spread+4*s) {
            memset(row, 0, (size_t)c->w*4);
            continue;
        }
        BOOL core = y >= t+radius && y < b-radius;
        for (int x = 0; x < c->w; ++x) {
            if ((x >= l+radius && x < r-radius && y >= t && y < b) || (core && x >= l && x < r)) {
                row[x] |= 0xff000000;
                continue;
            }
            double cover = max(0, min(1, .5-outside(x+.5, y+.5, l, t, r, b, radius)));
            double fall = 1-max(0, outside(x+.5, y+.5-4*s, l, t, r, b, radius))/spread;
            double alpha = cover+(fall > 0 ? peak*fall*fall : 0)*(1-cover);
            DWORD p = row[x];
            row[x] = (DWORD)(alpha*255+.5) << 24 | (DWORD)(GetRValue(p)*cover+.5) |
                     (DWORD)(GetGValue(p)*cover+.5) << 8 | (DWORD)(GetBValue(p)*cover+.5) << 16;
        }
    }
}

// Draws one complete frame off screen, buttons and open list included.
static const Canvas *frame(void) {
    static Canvas scene, layer;
    static ULONG_PTR token;
    int w = px(WIDTH+2*MARGIN), h = px(FULL+2*MARGIN);
    if (!token && GdiplusStartup(&token, &(Startup){ .version = 1 }, NULL)) return NULL;
    if (!canvas(&scene, w, h) || !canvas(&layer, w, h)) return NULL;
    panel.ox = MARGIN;
    panel.oy = MARGIN+(panel.below ? 0 : FULL-height());
    draw_on(scene.dc);
    draw_panel();
    for (int i = 0; i < ROW; ++i) draw_button(i);
    double out = panel.shown && panel.count ? now(LIST) : 0;
    if (out > 0) {
        // Draw the list over a copy, then blend the copy back, so its parts fade as one.
        GdipFlush(gfx, 1);
        BitBlt(layer.dc, 0, 0, w, h, scene.dc, 0, 0, SRCCOPY);
        draw_on(layer.dc);
        double oy = panel.oy;
        panel.oy += (panel.shown == MODELS ? -8 : 8)*(1-out);
        draw_list();
        panel.oy = oy;
        GdipFlush(gfx, 1);
        GdiAlphaBlend(scene.dc, 0, 0, w, h, layer.dc, 0, 0, w, h, (BLENDFUNCTION){ AC_SRC_OVER, 0, (BYTE)lround(min(1,out*1.8)*255), 0 });
    }
    double l = roundf(X(0)), t = roundf(Y(0)), r = roundf(X(WIDTH)), b = roundf(Y(height()));
    draw_on(NULL);
    GdiFlush();
    shape_edges(&scene, l, t, r, b);
    return &scene;
}

// Windows swaps in the finished frame with its position and opacity in one step.
static void present(void) {
    const Canvas *c = frame();
    if (!c) return;
    double open = now(FADE);
    POINT to = { panel.at.x, panel.at.y+px((panel.below ? -10 : 10)*(1-open)) }, from = {0};
    SIZE size = { c->w, c->h };
    BLENDFUNCTION blend = { AC_SRC_OVER, 0, (BYTE)lround(open*255), AC_SRC_ALPHA };
    UpdateLayeredWindow(panel.window, NULL, &to, &size, c->dc, &from, 0, &blend, ULW_ALPHA);
}

static void close_panel(void) {
    if (panel.closing || !IsWindowVisible(panel.window)) return;
    panel.closing = TRUE;
    animate(FADE, 0, 120);
    request_frame();
}

// Places the invisible child buttons that take input and speak to accessibility clients.
static void layout(void) {
    describe_panel();
    Tween view = panel.tween[VIEW];
    jump(VIEW, view.to); // Input goes to where the controls will come to rest.
    int shown = panel.open && !panel.fresh ? visible_rows() : 0;
    if (shown) panel.first = max(0, min(panel.first, panel.count-shown));
    double top = MARGIN+(panel.below ? 0 : FULL-height());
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
        MoveWindow(panel.button[i], px(MARGIN+r.left), px(top+r.top), px(r.right)-px(r.left), px(r.bottom)-px(r.top), FALSE);
        ShowWindow(panel.button[i], SW_SHOWNA);
    }
    panel.tween[VIEW] = view;
    request_frame();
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
    panel.fresh = kind != 0;
    if (kind) PostMessageW(icon.hWnd, ACTION_MSG, kind == MODELS ? SHOW_MODELS : SHOW_COMMANDS, 0);
    else animate(LIST, 0, 110);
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
    if (panel.fresh) return;
    int focused = control(GetFocus());
    int i = focused >= ROW ? panel.first+focused-ROW+step : step > 0 ? 0 : panel.count-1;
    while (i >= 0 && i < panel.count && (panel.items[i].flags & ITEM_DISABLED)) i += step;
    if (i >= 0 && i < panel.count) focus_item(i);
}

static BOOL panel_input(MSG *m) {
    if (m->message == WM_MOUSEMOVE || m->message == WM_MOUSELEAVE) {
        int next = m->message == WM_MOUSEMOVE ? control(m->hwnd) : -1;
        if (next != panel.hover) {
            if (panel.hover >= 0) animate(HOVER+panel.hover, 0, 160);
            panel.hover = next;
            if (next >= 0) {
                TRACKMOUSEEVENT t = { sizeof(t), TME_LEAVE, m->hwnd, 0 };
                TrackMouseEvent(&t);
                animate(HOVER+next, 1, 90);
            }
        }
    }
    if (m->message != WM_KEYDOWN || (m->hwnd != panel.window && !IsChild(panel.window,m->hwnd))) return FALSE;
    SendMessageW(panel.window, WM_CHANGEUISTATE, MAKEWPARAM(UIS_CLEAR, UISF_HIDEFOCUS), 0);
    WPARAM key = m->wParam;
    if (key == VK_ESCAPE) {
        if (panel.open) open_list(0);
        else close_panel();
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
        close_panel();
        return 0;
    case WM_ACTIVATE:
        if (LOWORD(w) == WA_INACTIVE) close_panel();
        return 0;
    case WM_LBUTTONDOWN: {
        // The shadow around the panel counts as outside.
        double top = MARGIN+(panel.below ? 0 : FULL-height());
        RECT inside = { px(MARGIN), px(top), px(MARGIN+WIDTH), px(top+height()) };
        if (!PtInRect(&inside, (POINT){ GET_X_LPARAM(l), GET_Y_LPARAM(l) })) close_panel();
        else if (panel.open) open_list(0);
        return 0;
    }
    case WM_MOUSEWHEEL:
        if (panel.open && panel.count > visible_rows()) {
            panel.first += GET_WHEEL_DELTA_WPARAM(w) > 0 ? -1 : 1;
            layout();
        }
        return 0;
    case WM_TIMER: {
        BOOL running = advance();
        if (panel.closing && now(FADE) == 0) {
            panel.closing = FALSE;
            ShowWindow(hwnd, SW_HIDE);
        }
        if (!IsWindowVisible(hwnd)) running = FALSE;
        else {
            present();
            // The loading bar alone needs fewer frames.
            if (!running && panel.busy && !panel.still) {
                SetTimer(hwnd, w, 50, NULL);
                return 0;
            }
        }
        if (!running) KillTimer(hwnd, w);
        return 0;
    }
    case WM_DRAWITEM: return TRUE; // frame() draws the buttons
    case WM_COMMAND: {
        if (HIWORD(w) != BN_CLICKED) break;
        int i = LOWORD(w)-1;
        if (i == SIMPLE || i == ADVANCED) {
            panel.advanced = i == ADVANCED;
            animate(VIEW, panel.advanced, 240);
            RegSetKeyValueW(HKEY_CURRENT_USER, PREFS, L"Advanced", REG_DWORD, &panel.advanced, sizeof(DWORD));
            open_list(0);
        } else if (i == MODELS || i == MORE) {
            open_list(panel.open == i ? 0 : i);
        } else if (i == WEB_UI) {
            ShowWindow(hwnd, SW_HIDE); // Opening the browser can block, so skip the fade.
            PostMessageW(icon.hWnd, ACTION_MSG, OPEN_WEB, 0);
        } else if (i >= ROW && panel.open && !panel.fresh && panel.first+i-ROW < panel.count) {
            unsigned id = panel.items[panel.first+i-ROW].id;
            open_list(0);
            PostMessageW(icon.hWnd, ACTION_MSG, COMMAND+id, 0);
        }
        return 0;
    }
    case WM_SETTINGCHANGE:
        theme();
        panel.tint = target_color();
        request_frame();
        return 0;
    }
    return DefWindowProcW(hwnd,msg,w,l);
}

// Buttons keep their input, focus and accessibility behavior but never paint.
static WNDPROC button_base;
static LRESULT CALLBACK button_proc(HWND hwnd, UINT msg, WPARAM w, LPARAM l) {
    if (msg == WM_ERASEBKGND) return 1;
    if (msg == WM_PAINT) {
        ValidateRect(hwnd, NULL);
        return 0;
    }
    LRESULT result = CallWindowProcW(button_base, hwnd, msg, w, l);
    if (msg == BM_SETSTATE) animate(PRESS+control(hwnd), w != 0, w ? 60 : 160);
    if (msg == WM_SETFOCUS || msg == WM_KILLFOCUS || msg == WM_UPDATEUISTATE) request_frame();
    return result;
}

// Disabling the focused button would drop keyboard focus.
static void sync_busy(void) {
    if (panel.busy && GetFocus() == panel.button[MODELS]) SetFocus(panel.button[panel.advanced ? ADVANCED : SIMPLE]);
    EnableWindow(panel.button[MODELS], !panel.busy);
}

void tray_panel(void) {
    if (!panel.window) {
        static const wchar_t *const names[] = { L"Simple", L"Advanced", L"Load model", L"Web UI", L"More" };
        WNDCLASSW wc = { .lpfnWndProc = panel_proc, .hInstance = GetModuleHandleW(NULL),
                         .hCursor = LoadCursorW(NULL, IDC_ARROW), .lpszClassName = L"BasaltTrayPanel" };
        if (!RegisterClassW(&wc)) return;
        panel.window = CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_LAYERED, wc.lpszClassName,
            L"Basalt Tray", WS_POPUP | WS_CLIPCHILDREN, 0,0,0,0, NULL,NULL,wc.hInstance,NULL);
        if (!panel.window) return;
        panel.advanced = setting(PREFS,L"Advanced") != 0;
        for (int i = 0; i < CONTROL_COUNT; i++) {
            panel.button[i] = CreateWindowExW(0, L"BUTTON", i < ROW ? names[i] : L"",
                WS_CHILD | WS_TABSTOP | BS_OWNERDRAW | (i < ROW ? WS_VISIBLE : 0), 0,0,0,0, panel.window,
                (HMENU)(INT_PTR)(i+1), wc.hInstance, NULL);
            button_base = (WNDPROC)SetWindowLongPtrW(panel.button[i], GWLP_WNDPROC, (LONG_PTR)button_proc);
        }
    }
    BOOL moving = TRUE, showing = IsWindowVisible(panel.window);
    SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, &moving, 0);
    panel.still = !moving;
    panel.hover = -1;
    panel.closing = FALSE;
    panel.open = panel.shown = panel.count = panel.first = 0;
    for (int i = LIST; i < TWEENS; ++i) jump(i, 0);
    jump(VIEW, panel.advanced);
    jump(DATA, 1);
    jump(MOOD, 1);
    if (!showing) jump(FADE, 0);
    POINT anchor;
    GetCursorPos(&anchor);
    MONITORINFO mi = { .cbSize = sizeof mi };
    GetMonitorInfoW(MonitorFromPoint(anchor, MONITOR_DEFAULTTONEAREST), &mi);
    RECT work = mi.rcWork;
    SetWindowPos(panel.window, NULL, anchor.x, anchor.y, 1, 1, SWP_NOACTIVATE | SWP_NOZORDER);
    panel.dpi = (int)GetDpiForWindow(panel.window);
    panel.dpi = min(panel.dpi, MulDiv(96, work.bottom-work.top-16, FULL));
    panel.dpi = min(panel.dpi, MulDiv(96, work.right-work.left-16, WIDTH));
    // The window always has room for Advanced, so changing views never resizes it.
    int w = px(WIDTH), h = px(FULL), gap = px(8);
    panel.below = anchor.y < (work.top+work.bottom)/2;
    int x = max(work.left, min(anchor.x-w/2, work.right-w-gap));
    int y = panel.below ? min(anchor.y+gap, work.bottom-h-gap) : min(anchor.y-gap, work.bottom-gap)-h;
    panel.at = (POINT){ x-px(MARGIN), max(work.top, y)-px(MARGIN) };
    SetWindowPos(panel.window, HWND_TOPMOST, panel.at.x, panel.at.y, px(WIDTH+2*MARGIN), px(FULL+2*MARGIN), SWP_NOACTIVATE);
    theme();
    panel.tint = target_color();
    layout();
    present();
    ShowWindow(panel.window, SW_SHOW);
    SetForegroundWindow(panel.window);
    SendMessageW(panel.window, WM_CHANGEUISTATE, MAKEWPARAM(UIS_SET, UISF_HIDEFOCUS), 0);
    SetFocus(panel.button[panel.advanced ? ADVANCED : SIMPLE]);
    sync_busy();
    animate(FADE, 1, 180);
}

void tray_update(const wchar_t *status, unsigned color, unsigned busy, unsigned sample,
                 const double *values, size_t count) {
    if (count != VALUE_COUNT) return;
    BOOL changed = panel.color != color || panel.busy != (busy != 0) || wcscmp(panel.status, status);
    BOOL showing = panel.window && IsWindowVisible(panel.window);
    COLORREF tint = status_color();
    if (sample) for (int i = 0; i < VALUE_COUNT; ++i) panel.before[i] = reading(i);
    wcsncpy_s(panel.status, ARRAYSIZE(panel.status), status, _TRUNCATE);
    panel.color = color;
    panel.busy = busy != 0;
    memcpy(panel.value, values, sizeof panel.value);
    if (tint != target_color()) {
        panel.tint = tint;
        jump(MOOD, 0);
        if (showing) animate(MOOD, 1, 250);
    }
    if (!showing) jump(MOOD, 1);
    if (sample) {
        jump(DATA, 0);
        if (showing) animate(DATA, 1, 450);
        else jump(DATA, 1);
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
    if (!showing) return;
    describe_panel();
    if (changed) {
        sync_busy();
        // The open list offers different commands in each state.
        if (panel.open == MODELS && panel.busy) open_list(0);
        else if (panel.open) PostMessageW(icon.hWnd, ACTION_MSG, panel.open == MODELS ? SHOW_MODELS : SHOW_COMMANDS, 0);
    }
    request_frame();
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
    if (!panel.fresh) { // A refresh keeps the current row.
        layout();
        if (control(GetFocus()) < ROW || !IsWindowEnabled(GetFocus()) || !IsWindowVisible(GetFocus())) move_focus(-1);
        return;
    }
    panel.fresh = FALSE;
    panel.shown = panel.open;
    panel.first = 0;
    for (int i = ROW; i < CONTROL_COUNT; ++i) jump(HOVER+i, 0);
    jump(LIST, 0);
    animate(LIST, 1, 170);
    layout();
    int start = 0;
    for (int i = 0; i < panel.count; ++i) if (panel.items[i].flags & ITEM_CHECKED) start = i;
    while (start < panel.count-1 && (panel.items[start].flags & ITEM_DISABLED)) ++start;
    if (panel.count) focus_item(start);
}

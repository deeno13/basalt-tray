// Draws the panel's states in both themes into PNG files, without opening a window or contacting
// Basalt, then prints what a frame costs. Pass the folder for the pictures.
#define WIN32_LEAN_AND_MEAN
#define UNICODE
#include <winsock2.h>
#include <windows.h>
#include <stdio.h>

// The panel reads the theme from the registry. Answer for it.
static DWORD light;
static LSTATUS read_setting(HKEY root, const wchar_t *path, const wchar_t *name, DWORD flags,
                            DWORD *type, void *value, DWORD *size) {
    (void)root; (void)path; (void)name; (void)flags; (void)type; (void)size;
    *(DWORD *)value = light;
    return 0;
}
#define RegGetValueW read_setting
#include "../win32.c"

int WINAPI GdipCreateBitmapFromScan0(int, int, int, int, BYTE *, void **);
int WINAPI GdipSaveImageToFile(void *, const wchar_t *, const CLSID *, const void *);
int WINAPI GdipDisposeImage(void *);

unsigned tray_work(unsigned kind, const BYTE *input, size_t n, BYTE *output, size_t size) {
    (void)kind; (void)input; (void)n; (void)output; (void)size;
    abort();
}

enum { ACROSS = 1720, DOWN = 1170, COLUMN = 430, SECOND = 440, SHORTER = FULL-COMPACT };
static DWORD sheet[ACROSS*DOWN];

static void clear(void) { for (int i = 0; i < ACROSS*DOWN; ++i) sheet[i] = 0x808890; }

// Lays the current frame over the sheet the way Windows blends it over the desktop.
static void put(int left, int top) {
    const Canvas *c = frame();
    if (!c) abort();
    for (int y = max(0,-top); y < c->h && top+y < DOWN; ++y)
        for (int x = 0; x < c->w && left+x < ACROSS; ++x) {
            DWORD p = c->pixels[y*c->w+x], *under = &sheet[(top+y)*ACROSS+left+x], blended = 0;
            for (int bit = 0; bit < 24; bit += 8)
                blended |= min(255, (p >> bit & 255)+(*under >> bit & 255)*(255-(p >> 24))/255) << bit;
            *under = blended;
        }
}

static void save(const wchar_t *folder, const wchar_t *name, int height) {
    static const CLSID png = { 0x557cf406, 0x1a04, 0x11d3, { 0x9a,0x73,0x00,0x00,0xf8,0x1e,0xf3,0x2e } };
    wchar_t path[MAX_PATH];
    void *image;
    swprintf_s(path, MAX_PATH, L"%ls\\%ls-%ls.png", folder, light ? L"light" : L"dark", name);
    GdipCreateBitmapFromScan0(ACROSS, height, ACROSS*4, 0x22009, (BYTE *)sheet, &image); // 32-bit RGB
    if (GdipSaveImageToFile(image, path, &png, NULL)) {
        fwprintf(stderr, L"Cannot write %ls\n", path);
        exit(1);
    }
    GdipDisposeImage(image);
}

// Opens a list the way Blood's answer does.
static void open(int kind) {
    static const wchar_t models[] = L"Example-35B-A3B Base NVFP4\0Example-35B-A3B Long-Name-LoRA NVFP4\0"
                                    L"Sample-30B STQ-2.00bpw\0Unload shared engine";
    static const wchar_t commands[] = L"Stop server\0Open config\0Open logs folder\0Choose Basalt folder...\0Start with Windows\0Exit tray, keep server\0Stop server and exit";
    Row model_rows[] = { {FIRST_MODEL+1,ITEM_CHECKED,0}, {FIRST_MODEL,ITEM_ADAPTER,0}, {FIRST_MODEL+2,0,0}, {UNLOAD,ITEM_GROUP,0} };
    Row command_rows[] = { {STOP,0,0}, {CONFIG,ITEM_GROUP,0}, {LOGS,0,0}, {FOLDER,0,0}, {AUTOSTART,ITEM_CHECKED,0}, {EXIT,ITEM_GROUP,0}, {STOP_EXIT,0,0} };
    BOOL model = kind == MODELS;
    Row *rows = model ? model_rows : command_rows;
    const wchar_t *labels = model ? models : commands;
    int count = model ? ARRAYSIZE(model_rows) : ARRAYSIZE(command_rows);
    for (int i = 1; i < count; ++i)
        rows[i].label = rows[i-1].label+(unsigned)wcslen(labels+rows[i-1].label)+1;
    expect_list(&panel.list, kind, now(VIEW));
    receive(&panel.list, model ? SHOW_MODELS : SHOW_COMMANDS, rows, count, labels);
    jump(LIST, 1);
}

static void shut(void) {
    expect_list(&panel.list, 0, now(VIEW));
    jump(LIST, 0);
}

static void states(const wchar_t *folder) {
    clear();
    jump(VIEW, 0);
    put(0, -SHORTER);
    open(MODELS);
    jump(HOVER+ROW+1, 1);
    put(COLUMN, -SHORTER);
    jump(HOVER+ROW+1, 0);
    open(MORE);
    jump(HOVER+ROW+2, 1);
    put(2*COLUMN, -SHORTER);
    jump(HOVER+ROW+2, 0);
    shut();
    panel.busy = TRUE;
    put(3*COLUMN, -SHORTER);
    panel.busy = FALSE;
    jump(VIEW, 1);
    put(0, SECOND);
    open(MORE);
    put(COLUMN, SECOND);
    shut();
    // Between two polls, with Web UI held down.
    jump(DATA, .5);
    jump(PRESS+WEB_UI, 1);
    jump(HOVER+WEB_UI, 1);
    put(2*COLUMN, SECOND);
    jump(DATA, 1);
    jump(PRESS+WEB_UI, 0);
    jump(HOVER+WEB_UI, 0);
    save(folder, L"states", DOWN);
}

// Three moments of the view change, then a list halfway open.
static void motion(const wchar_t *folder) {
    static const double moments[] = { .15, .5, .8 };
    clear();
    for (int i = 0; i < 3; ++i) {
        jump(VIEW, moments[i]);
        put(i*COLUMN, 0);
    }
    jump(VIEW, 0);
    open(MODELS);
    jump(LIST, .5);
    put(3*COLUMN, 0);
    shut();
    save(folder, L"motion", 720);
}

static void cost(void) {
    enum { FRAMES = 300 };
    LARGE_INTEGER second, start, end;
    jump(VIEW, 1);
    open(MORE);
    jump(LIST, .5);
    frame();
    DWORD objects = GetGuiResources(GetCurrentProcess(), GR_GDIOBJECTS);
    QueryPerformanceFrequency(&second);
    QueryPerformanceCounter(&start);
    for (int i = 0; i < FRAMES; ++i) frame();
    QueryPerformanceCounter(&end);
    printf("%s, %d dpi: %.2f ms a frame, GDI objects %lu -> %lu\n", light ? "light" : "dark", panel.dpi,
           (end.QuadPart-start.QuadPart)*1000./second.QuadPart/FRAMES, objects,
           GetGuiResources(GetCurrentProcess(), GR_GDIOBJECTS));
    shut();
}

int wmain(int argc, wchar_t **argv) {
    if (argc != 2) {
        fputs("Usage: sheet <folder>\n", stderr);
        return 1;
    }
    double v[VALUE_COUNT] = { [VRAM] = 9.1, [VRAM_CAP] = 12, [RAM] = 18.2, [RAM_CAP] = 31.1, [DECODE] = 46.8,
        [TEMP_C] = 62, [WATTS] = 151, [QUEUE] = 2, [WATTS_CAP] = 220, [KV] = 48200, [KV_CAP] = 262144,
        [REUSE] = 98.5, [REQUESTS] = 298, [ANSWERED] = 1 };
    for (light = 0; light < 2; ++light) {
        panel.dpi = 96;
        theme();
        srand(1); // the same readings every time
        for (int i = 0; i < 45; ++i) {
            double gpu = 15+1.6*i+rand()%24;
            v[GPU] = min(100, gpu);
            v[CPU] = 10+rand()%25;
            v[DECODE] = i < 8 ? -1 : 38+rand()%14;
            v[PREFILL] = i%13 > 9 || i == 44 ? 900+rand()%600 : -1;
            tray_update(L"Example-35B-A3B Base NVFP4", LOADED, 0, 1, v);
        }
        jump(DATA, 1);
        jump(MOOD, 1);
        states(argv[1]);
        motion(argv[1]);
        cost();
        panel.dpi = 144;
        cost();
        clear();
        put(0, 0);
        save(argv[1], L"150-percent", 1062);
    }
    return 0;
}

// Renders README visuals from the real Win32 panel: animated dark/light demo frames (raw BGRA
// for ffmpeg -> animated WebP), a side-by-side dark/light showcase PNG, and supersampled tray
// status icons. Runs offline without opening a window or contacting Basalt.
//
// Usage: demo <output-folder>
#define WIN32_LEAN_AND_MEAN
#define UNICODE
#include <winsock2.h>
#include <windows.h>
#include <stdio.h>

static DWORD light;
static ULONGLONG sim_ms;

static LSTATUS read_setting(HKEY root, const wchar_t *path, const wchar_t *name, DWORD flags,
                            DWORD *type, void *value, DWORD *size) {
    (void)root; (void)path; (void)name; (void)flags; (void)type; (void)size;
    *(DWORD *)value = light;
    return 0;
}

static ULONGLONG fake_ticks(void) { return sim_ms; }

#define RegGetValueW read_setting
#define GetTickCount64 fake_ticks
#include "../win32.c"
#undef GetTickCount64

int WINAPI GdipCreateBitmapFromScan0(int, int, int, int, BYTE *, void **);
int WINAPI GdipSaveImageToFile(void *, const wchar_t *, const CLSID *, const void *);
int WINAPI GdipDisposeImage(void *);

unsigned tray_work(unsigned kind, const BYTE *input, size_t n, BYTE *output, size_t size) {
    (void)kind; (void)input; (void)n; (void)output; (void)size;
    abort();
}

// Converts premultiplied BGRA (from shape_edges / layers) to straight BGRA for PNG & ffmpeg.
static DWORD unpremultiply(DWORD p) {
    unsigned a = p >> 24;
    if (!a) return 0;
    if (a == 255) return p;
    unsigned r = min(255u, ((p >> 16 & 255) * 255 + a / 2) / a);
    unsigned g = min(255u, ((p >> 8 & 255) * 255 + a / 2) / a);
    unsigned b = min(255u, ((p & 255) * 255 + a / 2) / a);
    return a << 24 | r << 16 | g << 8 | b;
}

static void save_png_argb(const wchar_t *path, const DWORD *pixels, int w, int h) {
    static const CLSID png = { 0x557cf406, 0x1a04, 0x11d3, { 0x9a,0x73,0x00,0x00,0xf8,0x1e,0xf3,0x2e } };
    DWORD *straight = malloc((size_t)w * h * 4);
    if (!straight) exit(1);
    for (int i = 0; i < w * h; ++i) straight[i] = unpremultiply(pixels[i]);
    void *image = NULL;
    // PixelFormat32bppARGB = 0x26200A
    GdipCreateBitmapFromScan0(w, h, w * 4, 0x26200A, (BYTE *)straight, &image);
    if (!image || GdipSaveImageToFile(image, path, &png, NULL)) {
        fwprintf(stderr, L"Cannot write %ls\n", path);
        exit(1);
    }
    GdipDisposeImage(image);
    free(straight);
}

// Same 3-layer geometry as win32.c layers(), rendered at arbitrary size for crisp README icons.
static void save_icon_png(const wchar_t *path, int size, COLORREF top, COLORREF rest) {
    DWORD *pixels = calloc((size_t)size * size, 4);
    if (!pixels) exit(1);
    for (int i = 0; i < size * size; ++i) {
        unsigned r = 0, g = 0, b = 0, hits = 0;
        for (int s = 0; s < 64; ++s) {
            float x = (i % size + (s % 8 + .5f) / 8) * 16.f / size;
            float y = (i / size + (s / 8 + .5f) / 8) * 16.f / size;
            float side = x < 8 ? 1.5f : 14.5f;
            COLORREF color;
            if (fabsf(x - 8) / 7.5f + fabsf(y - 4.5f) / 3.5f <= 1) color = top;
            else if (segment(x, y, side, 8.1f, 8, 11) <= .95f || segment(x, y, side, 11.6f, 8, 14.5f) <= .95f) color = rest;
            else continue;
            r += GetRValue(color); g += GetGValue(color); b += GetBValue(color); ++hits;
        }
        pixels[i] = (hits * 255 / 64) << 24 | (r / 64) << 16 | (g / 64) << 8 | b / 64;
    }
    save_png_argb(path, pixels, size, size);
    free(pixels);
}

static void export_icons(const wchar_t *folder) {
    wchar_t path[MAX_PATH];
    for (int l = 0; l < 2; ++l) {
        const wchar_t *mode = l ? L"light" : L"dark";
        COLORREF rest = l ? RGB(36, 40, 44) : RGB(233, 236, 238);
        COLORREF gray = l ? RGB(110, 120, 130) : RGB(150, 160, 170);
        COLORREF ember = l ? RGB(200, 72, 24) : RGB(255, 122, 61);
        COLORREF green = l ? RGB(88, 111, 20) : RGB(163, 184, 75);

        swprintf_s(path, MAX_PATH, L"%ls\\logo-%ls.png", folder, mode);
        save_icon_png(path, 128, ember, rest);
        swprintf_s(path, MAX_PATH, L"%ls\\status-off-%ls.png", folder, mode);
        save_icon_png(path, 48, gray, gray);
        swprintf_s(path, MAX_PATH, L"%ls\\status-idle-%ls.png", folder, mode);
        save_icon_png(path, 48, ember, rest);
        swprintf_s(path, MAX_PATH, L"%ls\\status-loaded-%ls.png", folder, mode);
        save_icon_png(path, 48, green, rest);
    }
}

static void open_models_list(int checked_index) {
    static const wchar_t models[] = L"Qwen4-35B-A3B NVFP4\0DeepSeek-V4.1-Flash\0Gemma-4-27B\0Unload model";
    Row rows[] = {
        { FIRST_MODEL, checked_index == 0 ? ITEM_CHECKED : 0u, 0 },
        { FIRST_MODEL + 1, checked_index == 1 ? ITEM_CHECKED : 0u, 0 },
        { FIRST_MODEL + 2, checked_index == 2 ? ITEM_CHECKED : 0u, 0 },
        { UNLOAD, ITEM_GROUP, 0 },
    };
    for (int i = 1; i < (int)ARRAYSIZE(rows); ++i)
        rows[i].label = rows[i - 1].label + (unsigned)wcslen(models + rows[i - 1].label) + 1;
    expect_list(&panel.list, MODELS, now(VIEW));
    receive(&panel.list, SHOW_MODELS, rows, ARRAYSIZE(rows), models);
    for (int i = ROW; i < CONTROL_COUNT; ++i) jump(HOVER + i, 0);
}

static void open_more_list(void) {
    static const wchar_t commands[] = L"Stop server\0Open config\0Open logs folder\0Choose Basalt folder...\0Start with Windows\0Exit tray, keep server\0Stop server and exit";
    Row rows[] = {
        { STOP, 0, 0 },
        { CONFIG, ITEM_GROUP, 0 },
        { LOGS, 0, 0 },
        { FOLDER, 0, 0 },
        { AUTOSTART, ITEM_CHECKED, 0 },
        { EXIT, ITEM_GROUP, 0 },
        { STOP_EXIT, 0, 0 },
    };
    for (int i = 1; i < (int)ARRAYSIZE(rows); ++i)
        rows[i].label = rows[i - 1].label + (unsigned)wcslen(commands + rows[i - 1].label) + 1;
    expect_list(&panel.list, MORE, now(VIEW));
    receive(&panel.list, SHOW_COMMANDS, rows, ARRAYSIZE(rows), commands);
    for (int i = ROW; i < CONTROL_COUNT; ++i) jump(HOVER + i, 0);
}

static void seed_history(double *v, const wchar_t *model) {
    panel.samples = 0;
    panel.below = TRUE;
    panel.still = FALSE;
    panel.busy = FALSE;
    panel.list.open = 0;
    panel.list.shown = 0;
    panel.list.count = 0;
    for (int i = 0; i < TWEENS; ++i) jump(i, 0);

    double init[VALUE_COUNT] = {
        [VRAM] = 9.6, [VRAM_CAP] = 12.0,
        [RAM] = 18.4, [RAM_CAP] = 32.0,
        [DECODE] = 44.2, [PREFILL] = 1420,
        [TEMP_C] = 61, [WATTS] = 156, [WATTS_CAP] = 220,
        [QUEUE] = 1, [KV] = 48200, [KV_CAP] = 262144,
        [REUSE] = 98.4, [REQUESTS] = 298, [ANSWERED] = 1,
    };
    memcpy(v, init, sizeof init);

    srand(42);
    for (int i = 0; i < 45; ++i) {
        double wave = 24.0 + 1.35 * i + (rand() % 18);
        v[GPU] = min(96.0, wave);
        v[CPU] = 14.0 + (rand() % 18);
        v[DECODE] = i < 5 ? -1 : 41.0 + (rand() % 10) * 0.8;
        v[PREFILL] = (i % 11 > 7 || i == 44) ? 1150.0 + (rand() % 420) : -1;
        tray_update(model, LOADED, 0, 1, v);
    }
    jump(DATA, 1);
    jump(MOOD, 1);
    jump(VIEW, 1);
    panel.tint = target_color();
}

static void push_sample(const wchar_t *model, unsigned color, unsigned busy, const double *v) {
    COLORREF tint = status_color();
    for (int i = 0; i < VALUE_COUNT; ++i) panel.before[i] = reading(i);
    wcsncpy_s(panel.status, ARRAYSIZE(panel.status), model, _TRUNCATE);
    panel.color = color;
    panel.busy = busy != 0;
    memcpy(panel.value, v, VALUE_COUNT * sizeof(double));
    if (tint != target_color()) {
        panel.tint = tint;
        jump(MOOD, 0);
        animate(MOOD, 1, 250);
    }
    jump(DATA, 0);
    animate(DATA, 1, 450);
    for (int s = 0; s < 4; ++s) {
        double *row = panel.history[s];
        if (panel.samples == HISTORY) memmove(row, row + 1, (HISTORY - 1) * sizeof(double));
        double val = v[tracked[s]];
        if (s > 1 && v[ANSWERED] > 0 && (val < 0 || v[DECODE_LAST + s - 2] > 0)) val = 0;
        row[min(panel.samples, HISTORY - 1)] = val;
    }
    if (panel.samples < HISTORY) ++panel.samples;
}

static void set_state_no_sample(const wchar_t *status, unsigned color, unsigned busy) {
    COLORREF tint = status_color();
    wcsncpy_s(panel.status, ARRAYSIZE(panel.status), status, _TRUNCATE);
    panel.color = color;
    panel.busy = busy != 0;
    if (tint != target_color()) {
        panel.tint = tint;
        jump(MOOD, 0);
        animate(MOOD, 1, 250);
    }
}

// Writes a 9.6s @ 30fps raw straight-BGRA stream (288 frames) for ffmpeg -> animated WebP.
static void render_demo_raw(const wchar_t *folder, int is_light) {
    light = (DWORD)is_light;
    panel.dpi = 120; // 125%: 550 x 885 px — razor-sharp at width="390" on GitHub
    theme();
    sim_ms = 1000;

    double v[VALUE_COUNT];
    seed_history(v, L"Qwen4-35B-A3B NVFP4");

    wchar_t path[MAX_PATH];
    swprintf_s(path, MAX_PATH, L"%ls\\demo-%ls.bgra", folder, is_light ? L"light" : L"dark");
    FILE *out = NULL;
    if (_wfopen_s(&out, path, L"wb") || !out) {
        fwprintf(stderr, L"Cannot open %ls\n", path);
        exit(1);
    }

    const int FPS = 30;
    const int FRAMES = 294; // 9.8 seconds
    DWORD *buf = NULL;
    int bw = 0, bh = 0;

    for (int f = 0; f < FRAMES; ++f) {
        sim_ms = 1000 + (ULONGLONG)f * 1000 / FPS;

        // --- Live streaming in Advanced view (0.0s - 1.8s) ---
        if (f == 18) {
            v[DECODE] = 46.8; v[PREFILL] = 1485; v[PREFILL_LAST] = 0; v[GPU] = 91; v[CPU] = 26;
            v[VRAM] = 9.7; v[RAM] = 18.6; v[TEMP_C] = 63; v[WATTS] = 164;
            v[KV] = 52400; v[REQUESTS] = 299;
            push_sample(L"Qwen4-35B-A3B NVFP4", LOADED, 0, v);
        } else if (f == 40) {
            v[DECODE] = 45.1; v[PREFILL] = 1485; v[PREFILL_LAST] = 1; v[GPU] = 88; v[CPU] = 21;
            v[VRAM] = 9.7; v[RAM] = 18.5; v[TEMP_C] = 63; v[WATTS] = 159;
            v[KV] = 54800; v[REQUESTS] = 300;
            push_sample(L"Qwen4-35B-A3B NVFP4", LOADED, 0, v);
        }

        // --- Open model switcher (1.8s - 3.6s) ---
        else if (f == 54) {
            animate(HOVER + MODELS, 1, 90);
        } else if (f == 60) {
            animate(PRESS + MODELS, 1, 60);
        } else if (f == 63) {
            animate(PRESS + MODELS, 0, 120);
            open_models_list(0);
            jump(LIST, 0);
            animate(LIST, 1, 170);
        } else if (f == 78) {
            animate(HOVER + MODELS, 0, 120);
            animate(HOVER + ROW + 1, 1, 90); // hover DeepSeek-V4.1-Flash
        } else if (f == 96) {
            animate(PRESS + ROW + 1, 1, 60);
        } else if (f == 100) {
            animate(PRESS + ROW + 1, 0, 100);
            animate(HOVER + ROW + 1, 0, 100);
            expect_list(&panel.list, 0, now(VIEW));
            animate(LIST, 0, 110);
            set_state_no_sample(L"Loading DeepSeek-V4.1-Flash", LOADED, 1);
        }

        // --- Busy shimmer bar while loading (3.3s - 5.0s) ---
        else if (f == 148) {
            v[DECODE] = 53.6; v[PREFILL] = 1710; v[PREFILL_LAST] = 0; v[GPU] = 94; v[CPU] = 29;
            v[VRAM] = 10.6; v[RAM] = 22.8; v[TEMP_C] = 65; v[WATTS] = 178;
            v[QUEUE] = 0; v[KV] = 14200; v[KV_CAP] = 131072; v[REUSE] = 94.0; v[REQUESTS] = 301;
            push_sample(L"DeepSeek-V4.1-Flash", LOADED, 0, v);
        } else if (f == 172) {
            v[DECODE] = 55.2; v[PREFILL] = 1710; v[PREFILL_LAST] = 1; v[GPU] = 92; v[CPU] = 24;
            v[VRAM] = 10.6; v[RAM] = 22.8; v[TEMP_C] = 66; v[WATTS] = 174;
            v[KV] = 18600; v[REQUESTS] = 302;
            push_sample(L"DeepSeek-V4.1-Flash", LOADED, 0, v);
        }

        // --- Switch to Simple view (6.4s - 8.7s) ---
        else if (f == 192) {
            animate(HOVER + SIMPLE, 1, 90);
        } else if (f == 198) {
            animate(HOVER + SIMPLE, 0, 140);
            animate(VIEW, 0, 240);
        } else if (f == 216) {
            v[DECODE] = 54.4; v[PREFILL] = 1690; v[PREFILL_LAST] = 0; v[GPU] = 89; v[CPU] = 22;
            v[REQUESTS] = 303;
            push_sample(L"DeepSeek-V4.1-Flash", LOADED, 0, v);
        } else if (f == 224) {
            animate(HOVER + MORE, 1, 90);
        } else if (f == 229) {
            animate(PRESS + MORE, 1, 60);
        } else if (f == 232) {
            animate(PRESS + MORE, 0, 120);
            open_more_list();
            jump(LIST, 0);
            animate(LIST, 1, 170);
        } else if (f == 244) {
            animate(HOVER + MORE, 0, 120);
            animate(HOVER + ROW + 2, 1, 90); // hover Open logs folder
        } else if (f == 258) {
            animate(HOVER + ROW + 2, 0, 100);
            expect_list(&panel.list, 0, now(VIEW));
            animate(LIST, 0, 110);
        }

        // --- Expand back to Advanced view (8.8s - 9.8s) ---
        else if (f == 265) {
            animate(HOVER + ADVANCED, 1, 90);
        } else if (f == 270) {
            animate(HOVER + ADVANCED, 0, 140);
            animate(VIEW, 1, 240);
        }

        advance();
        const Canvas *c = frame();
        if (!c) exit(1);
        if (!buf) {
            bw = c->w; bh = c->h;
            buf = malloc((size_t)bw * bh * 4);
            if (!buf) exit(1);
        }
        for (int i = 0; i < bw * bh; ++i) buf[i] = unpremultiply(c->pixels[i]);
        fwrite(buf, 4, (size_t)bw * bh, out);
    }

    fclose(out);
    free(buf);
    printf("demo-%s: %dx%d, %d frames\n", is_light ? "light" : "dark", bw, bh, FRAMES);
}

// Side-by-side static showcase: Dark Advanced (left) + Light Advanced with Model Switcher (right).
static void render_themes_showcase(const wchar_t *folder) {
    panel.dpi = 120; // each panel canvas is 550 x 885
    sim_ms = 5000;
    double v[VALUE_COUNT];

    const int gap = 24;
    light = 0;
    theme();
    seed_history(v, L"Qwen4-35B-A3B NVFP4");
    const Canvas *dark_c = frame();
    if (!dark_c) exit(1);
    int pw = dark_c->w, ph = dark_c->h;
    int total_w = pw * 2 + gap;
    DWORD *out = calloc((size_t)total_w * ph, 4);
    if (!out) exit(1);

    for (int y = 0; y < ph; ++y)
        for (int x = 0; x < pw; ++x)
            out[y * total_w + x] = dark_c->pixels[y * pw + x];

    light = 1;
    theme();
    seed_history(v, L"Qwen4-35B-A3B NVFP4");
    open_models_list(0);
    jump(LIST, 1);
    jump(HOVER + ROW + 1, 1);
    const Canvas *light_c = frame();
    if (!light_c) exit(1);

    for (int y = 0; y < ph; ++y)
        for (int x = 0; x < pw; ++x)
            out[y * total_w + pw + gap + x] = light_c->pixels[y * pw + x];

    wchar_t path[MAX_PATH];
    swprintf_s(path, MAX_PATH, L"%ls\\themes.png", folder);
    save_png_argb(path, out, total_w, ph);
    free(out);
    printf("themes.png: %dx%d\n", total_w, ph);
}

int wmain(int argc, wchar_t **argv) {
    if (argc < 2 || argc > 3) {
        fputs("Usage: demo <img-folder> [raw-folder]\n", stderr);
        return 1;
    }
    const wchar_t *img_dir = argv[1];
    const wchar_t *raw_dir = argc == 3 ? argv[2] : argv[1];
    ULONG_PTR token = 0;
    if (GdiplusStartup(&token, &(Startup){ .version = 1 }, NULL)) return 1;
    export_icons(img_dir);
    render_themes_showcase(img_dir);
    render_demo_raw(raw_dir, 0);
    render_demo_raw(raw_dir, 1);
    return 0;
}

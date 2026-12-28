#pragma once
#include <math.h>
#include <stdlib.h>
#include <wchar.h>
#include <windows.h>
#include "contract.h"

// Where everything in the panel is, and what its lists hold. Drawing, button placement and hit
// testing all read arrange(), so nothing here needs a window. All sizes are in design units,
// which are pixels at 96 dpi.
enum { SIMPLE, ADVANCED, MODELS, WEB_UI, MORE, ROW, ROWS = 12, CONTROL_COUNT = ROW + ROWS };
enum { WIDTH = 400, COMPACT = 388, FULL = 668, ROW_HEIGHT = 38, GAP = 9,
       MARGIN = 20 }; // MARGIN is the transparent border that holds the shadow

typedef struct { unsigned id, flags; wchar_t text[256]; } Item;
typedef struct {
    int open;   // MODELS or MORE while that list is open, otherwise 0
    int shown;  // the list being drawn, which outlives open while it fades out
    BOOL fresh; // open has changed and Blood has not sent the new items yet
    int count, first; // first is the item in the top row
    double view; // the view when the list being drawn closed
    Item *items;
} List;

typedef struct {
    double x, y;      // the panel's corner in its window
    double height, footer;
    RECT list;        // the open or fading list, and the controls below, from the panel's corner
    int rows;         // how many items the list shows, starting at its first
    RECT control[CONTROL_COUNT]; // rows past the last one are empty
} Layout;

static double lerp(double a, double b, double t) { return a+(b-a)*t; }
static int pixel(double n, int dpi) { return (int)lround(n*dpi/96); }

// Whether the rows on screen belong to the open list and take input.
static BOOL live(const List *list) { return list->open && !list->fresh; }

// view runs from 0 for Simple to 1 for Advanced.
static double footer_at(double view) { return lerp(COMPACT, FULL, view)-52; }

// The model list hangs from the selector and stops above the footer.
static int room(const List *list, double view) {
    return list->shown == MODELS ? min(ROWS, (int)(footer_at(view)-135)/ROW_HEIGHT) : ROWS;
}

// below is set when the panel hangs from the top of its window instead of standing at the bottom.
static Layout arrange(const List *list, double view, BOOL below) {
    Layout l = { .x = MARGIN, .height = lerp(COMPACT, FULL, view), .footer = footer_at(view) };
    l.y = MARGIN+(below ? 0 : FULL-l.height);
    int foot = (int)lround(l.footer);
    const RECT fixed[ROW] = { {230,15,306,43}, {306,15,382,43}, {16,56,384,104}, {16,foot,196,foot+36}, {204,foot,384,foot+36} };
    memcpy(l.control, fixed, sizeof fixed);
    // The view can grow while a list fades out. The list must not gain rows then.
    l.rows = max(0, min(room(list, live(list) ? view : min(view, list->view)), list->count-list->first));
    int left = list->shown == MODELS ? 16 : 136, right = list->count > l.rows ? 370 : 378, y = 6;
    for (int i = 0; i < l.rows; ++i) {
        if (i && list->items[list->first+i].flags & ITEM_GROUP) y += GAP;
        l.control[ROW+i] = (RECT){ left+6, y, right, y+ROW_HEIGHT };
        y += ROW_HEIGHT;
    }
    int top = list->shown == MODELS ? 108 : foot-12-y;
    l.list = (RECT){ left, top, 384, top+y+6 };
    for (int i = 0; i < l.rows; ++i) OffsetRect(&l.control[ROW+i], 0, top);
    return l;
}

// Turns a rectangle in the panel into pixels in its window.
static RECT placed(const Layout *l, RECT r, int dpi) {
    int x = pixel(l->x+r.left, dpi), y = pixel(l->y+r.top, dpi);
    return (RECT){ x, y, x+pixel(r.right, dpi)-pixel(r.left, dpi), y+pixel(r.bottom, dpi)-pixel(r.top, dpi) };
}

// The shadow around the panel counts as outside.
static BOOL on_panel(const Layout *l, POINT at, int dpi) {
    RECT inside = { pixel(l->x, dpi), pixel(l->y, dpi), pixel(l->x+WIDTH, dpi), pixel(l->y+l->height, dpi) };
    return PtInRect(&inside, at);
}

static const Item *item_at(const List *list, int row) {
    return live(list) && list->first+row < list->count ? &list->items[list->first+row] : NULL;
}

static void scroll(List *list, int by, double view) {
    list->first = max(0, min(list->first+by, list->count-room(list, view)));
}

static void reveal(List *list, int item, double view) {
    list->first = max(item-room(list, view)+1, min(list->first, item));
}

// The enabled item after or before this one, or the first or last one if from is -1.
// Returns -1 when there is none.
static int next_item(const List *list, int from, int step) {
    int i = from >= 0 ? from+step : step > 0 ? 0 : list->count-1;
    while (i >= 0 && i < list->count && (list->items[i].flags & ITEM_DISABLED)) i += step;
    return i < list->count ? i : -1;
}

// Where focus goes when a list opens: the checked model, or else the first enabled item.
static int start_item(const List *list) {
    int i = 0;
    if (list->shown == MODELS)
        for (int k = 0; k < list->count; ++k) if (list->items[k].flags & ITEM_CHECKED) i = k;
    while (i < list->count-1 && (list->items[i].flags & ITEM_DISABLED)) ++i;
    return i;
}

// kind is MODELS or MORE, or 0 to close. view is the one on screen now, even mid-animation.
static void expect_list(List *list, int kind, double view) {
    if (live(list)) list->view = view;
    list->open = kind;
    list->fresh = kind != 0;
}

// Takes in Blood's answer to SHOW_MODELS or SHOW_COMMANDS.
enum { IGNORED, REFRESHED, OPENED };
static int receive(List *list, unsigned request, const Row *rows, size_t count, const wchar_t *labels) {
    // The list may have closed, or switched, since the request was posted.
    if (list->open != (request == SHOW_MODELS ? MODELS : MORE)) return IGNORED;
    Item *items = realloc(list->items, max(count,1)*sizeof *items);
    if (!items) return IGNORED;
    list->items = items;
    list->count = (int)count;
    for (size_t i = 0; i < count; ++i) {
        items[i].id = rows[i].id;
        items[i].flags = rows[i].flags;
        wcsncpy_s(items[i].text, ARRAYSIZE(items[i].text), labels+rows[i].label, _TRUNCATE);
    }
    if (!list->fresh) return REFRESHED;
    list->fresh = FALSE;
    list->shown = list->open;
    list->first = 0;
    return OPENED;
}

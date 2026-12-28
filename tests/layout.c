// The panel's list and layout rules, without windows or drawing.
#include "../layout.h"
#include <assert.h>

static List list;

// Models with one checked, then a command below a divider.
static int send_models(int count, int checked) {
    Row rows[200];
    assert(count <= (int)ARRAYSIZE(rows));
    for (int i = 0; i < count; ++i) rows[i] = (Row){ FIRST_MODEL+i, i == checked ? ITEM_CHECKED : 0, 0 };
    rows[count-1] = (Row){ UNLOAD, ITEM_GROUP, 6 };
    return receive(&list, SHOW_MODELS, rows, count, L"Model\0Unload model");
}

static void open_models(int count, int checked) {
    expect_list(&list, MODELS, 0);
    assert(send_models(count, checked) == OPENED);
}

static int height_of(RECT r) { return r.bottom-r.top; }

int main(void) {
    // Rows take input only once the items they ask for have arrived.
    expect_list(&list, MODELS, 0);
    assert(!live(&list) && !item_at(&list, 0));
    assert(send_models(100, 9) == OPENED && live(&list));
    // Every item arrives, however long the config is.
    assert(list.count == 100 && list.items[99].id == UNLOAD && !wcscmp(list.items[99].text, L"Unload model"));
    assert(item_at(&list, 0)->id == FIRST_MODEL && !item_at(&list, 100));

    // The fixed controls follow the view, and a list stays between the selector and the footer.
    Layout simple = arrange(&list, 0, FALSE), advanced = arrange(&list, 1, FALSE);
    assert(simple.height == COMPACT && advanced.height == FULL);
    assert(simple.control[MORE].top == COMPACT-52 && advanced.control[MORE].top == FULL-52);
    assert(simple.rows == 5 && advanced.rows == ROWS);
    assert(simple.list.top >= simple.control[MODELS].bottom && simple.list.bottom < simple.control[MORE].top);
    assert(IsRectEmpty(&simple.control[ROW+5]));

    // Opening shows the checked row. Moving past the last row scrolls by one.
    reveal(&list, start_item(&list), 0);
    assert(list.first == 5 && item_at(&list, 4)->id == FIRST_MODEL+9);
    reveal(&list, next_item(&list, 9, 1), 0);
    assert(list.first == 6);
    reveal(&list, 2, 0);
    assert(list.first == 2);
    scroll(&list, -9, 0);
    assert(list.first == 0);

    // The list makes room for a divider only while the row below it shows.
    Layout top = arrange(&list, 0, FALSE);
    scroll(&list, 200, 0);
    Layout end = arrange(&list, 0, FALSE);
    assert(list.first == 95 && height_of(top.list) == 12+5*ROW_HEIGHT && height_of(end.list) == height_of(top.list)+GAP);
    assert(end.control[ROW+4].top == end.control[ROW+3].bottom+GAP);
    assert(end.control[ROW+4].bottom == end.list.bottom-6);

    // A late answer changes nothing in a list that is fading out, or for another list.
    expect_list(&list, 0, 0);
    assert(send_models(3, 0) == IGNORED && list.count == 100 && list.shown == MODELS);
    expect_list(&list, MORE, 0);
    assert(send_models(3, 0) == IGNORED && list.count == 100 && list.fresh);
    expect_list(&list, 0, 0);

    // A list that fades while the view changes never gains rows, even when it opened and closed
    // during the animation, and it stays above the footer.
    for (int closed = 0; closed <= 10; ++closed) for (int first = 0; first <= 80; first += 40) {
        open_models(100, 0);
        scroll(&list, first, 1);
        int height = height_of(arrange(&list, closed/10.0, FALSE).list);
        expect_list(&list, 0, closed/10.0);
        expect_list(&list, 0, 1); // closing twice changes nothing
        for (int i = 0; i <= 10; ++i) {
            Layout fading = arrange(&list, i/10.0, FALSE);
            assert(i >= closed ? height_of(fading.list) == height : fading.list.bottom < fading.control[MORE].top);
        }
    }

    // A refresh keeps the place, and a shorter list pulls it back.
    open_models(20, 0);
    scroll(&list, 10, 0);
    assert(send_models(20, 0) == REFRESHED && list.first == 10);
    assert(send_models(8, 0) == REFRESHED);
    scroll(&list, 0, 0);
    assert(list.first == 3);

    // Keys skip disabled rows and stop at either end. Checked toggles in More do not steal initial focus.
    expect_list(&list, MORE, 0);
    assert(receive(&list, SHOW_COMMANDS, (Row[]){ { STOP, ITEM_DISABLED, 0 }, { CONFIG, ITEM_GROUP, 5 }, { AUTOSTART, ITEM_CHECKED, 12 },
                   { STOP_EXIT, ITEM_DISABLED, 17 } }, 4, L"Stop\0Config\0Auto\0Both") == OPENED);
    assert(start_item(&list) == 1 && next_item(&list, -1, 1) == 1 && next_item(&list, -1, -1) == 2);
    assert(next_item(&list, 1, 1) == 2 && next_item(&list, 2, 1) == -1 && next_item(&list, 1, -1) == -1);
    Layout more = arrange(&list, 0, FALSE);
    assert(more.rows == 4 && more.list.bottom == more.control[MORE].top-6);

    // The shadow counts as outside the panel, which stands at the bottom of its window or hangs from the top.
    Layout hanging = arrange(&list, 0, TRUE);
    assert(hanging.y == MARGIN && more.y == MARGIN+FULL-COMPACT);
    assert(on_panel(&more, (POINT){ 200, 687 }, 96) && !on_panel(&more, (POINT){ 200, 200 }, 96));
    assert(!on_panel(&more, (POINT){ 5, 500 }, 96) && on_panel(&hanging, (POINT){ 200, 200 }, 96));
    assert(on_panel(&more, (POINT){ 30, 450 }, 144) && !on_panel(&more, (POINT){ 29, 450 }, 144));
    RECT web = placed(&more, more.control[WEB_UI], 144);
    assert(web.left == 54 && web.top == 954 && web.right == 324 && web.bottom == 1008);
    free(list.items);
    return 0;
}

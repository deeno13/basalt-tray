// Exercise real Win32 dispatch without registering an icon or contacting Basalt.
#include "../win32.c"
#include <assert.h>

unsigned tray_work(unsigned kind, const BYTE *input, size_t n, BYTE *output, size_t size) {
    (void)kind; (void)input; (void)n; (void)output; (void)size;
    abort();
}

// A list of models, with the current one checked. The last row is a command below a divider.
static void send_models(unsigned request, unsigned count, unsigned checked) {
    Row rows[200];
    assert(count <= ARRAYSIZE(rows));
    for (unsigned i = 0; i < count; ++i) rows[i] = (Row){ FIRST_MODEL+i, i == checked ? ITEM_CHECKED : 0, 0 };
    rows[count-1] = (Row){ UNLOAD, ITEM_GROUP, 6 };
    tray_list(request, rows, count, L"Model\0Unload model");
}

int main(void) {
    WNDCLASSW wc = { .lpfnWndProc = window_proc, .hInstance = GetModuleHandleW(NULL),
                     .lpszClassName = L"BasaltTrayCallbackTest" };
    assert(RegisterClassW(&wc));
    icon.hWnd = CreateWindowExW(WS_EX_TOOLWINDOW, wc.lpszClassName, NULL, WS_OVERLAPPED,
                                0, 0, 0, 0, NULL, NULL, wc.hInstance, NULL);
    assert(icon.hWnd);
    // A timer bounds the wait if the callback is accidentally dropped.
    assert(SetTimer(icon.hWnd, 1, 1000, NULL));
    assert(SendNotifyMessageW(icon.hWnd, ICON_MSG, 1, WM_RBUTTONUP));
    assert(tray_next() == SHOW_MENU);
    assert(SendNotifyMessageW(icon.hWnd, ICON_MSG, 0, MAKELPARAM(WM_CONTEXTMENU, 1)));
    assert(tray_next() == SHOW_MENU);
    assert(SendNotifyMessageW(icon.hWnd, ICON_MSG, 0, MAKELPARAM(NIN_SELECT, 1)));
    assert(SendNotifyMessageW(icon.hWnd, ICON_MSG, 1, WM_LBUTTONUP));
    assert(PostMessageW(icon.hWnd, DONE_MSG, 0, 0));
    assert(tray_next() == OPEN_WEB);
    assert(tray_next() == DONE); // One open for a single gesture.
    assert(PostMessageW(icon.hWnd, ICON_MSG, 1, WM_RBUTTONUP));
    assert(tray_next() == SHOW_MENU);
    // Polling updates the graph once per sample, even while the panel is closed.
    double values[VALUE_COUNT] = {0};
    for (int i = 0; i <= HISTORY; ++i) {
        values[GPU] = i;
        values[CPU] = 100-i;
        tray_update(L"Idle", 1, 0, 1, values);
    }
    tray_update(L"Loading", 1, 4, 0, values);
    assert(panel.samples == HISTORY && panel.history[0][0] == 1);
    assert(panel.history[1][HISTORY-1] == 100-HISTORY && panel.busy);
    // An answering server without a RAM reading still draws zero while idle. A silent one leaves a gap.
    values[RAM] = values[PREFILL] = -1;
    values[DECODE] = values[DECODE_LAST] = values[ANSWERED] = 1;
    tray_update(L"Idle", 1, 0, 1, values);
    assert(panel.history[2][HISTORY-1] == 0 && panel.history[3][HISTORY-1] == 0);
    values[DECODE] = values[ANSWERED] = -1;
    tray_update(L"Idle", 1, 0, 1, values);
    assert(panel.history[2][HISTORY-1] == -1);
    // Starting a job from Load model must leave keyboard focus in the panel.
    panel.window = CreateWindowExW(WS_EX_TOOLWINDOW, wc.lpszClassName, NULL, WS_POPUP | WS_VISIBLE,
                                   -32000, -32000, 1, 1, NULL, NULL, wc.hInstance, NULL);
    for (int i = 0; i < CONTROL_COUNT; ++i)
        panel.button[i] = CreateWindowExW(0, L"BUTTON", NULL, WS_CHILD | WS_VISIBLE, 0, 0, 1, 1,
                                          panel.window, NULL, wc.hInstance, NULL);
    tray_update(L"Idle", 1, 0, 0, values);
    SetFocus(panel.button[MODELS]);
    assert(GetFocus() == panel.button[MODELS]);
    tray_update(L"Loading", 1, 4, 0, values);
    assert(!IsWindowEnabled(panel.button[MODELS]) && GetFocus() == panel.button[SIMPLE]);
    tray_update(L"Idle", 1, 0, 0, values);
    // Each list asks Blood for its own commands, and a choice reports its number.
    panel.dpi = 96;
    assert(panel_proc(panel.window, WM_COMMAND, MODELS+1, 0) == 0);
    assert(panel.open == MODELS && tray_next() == SHOW_MODELS);
    send_models(SHOW_MODELS, 100, 9);
    // Every row arrives, however long the config is.
    assert(panel.count == 100 && panel.items[99].id == UNLOAD && !wcscmp(panel.items[99].text, L"Unload model"));
    int shown = visible_rows();
    assert(shown < 100 && panel.first+shown == 10 && GetFocus() == panel.button[ROW+shown-1]);
    move_focus(1); // Scrolls one row and stays on the last visible button.
    assert(panel.first+shown == 11 && GetFocus() == panel.button[ROW+shown-1]);
    assert(panel_proc(panel.window, WM_COMMAND, ROW+shown, 0) == 0);
    assert(!panel.open && GetFocus() == panel.button[MODELS]);
    assert(tray_next() == COMMAND+110);
    // A late answer must not reopen a closed list, or change the one that is fading out.
    send_models(SHOW_MODELS, 3, 0);
    assert(!panel.open && panel.shown == MODELS && panel.count == 100);
    assert(panel_proc(panel.window, WM_COMMAND, MORE+1, 0) == 0);
    assert(tray_next() == SHOW_COMMANDS);
    send_models(SHOW_MODELS, 3, 0);
    assert(panel.fresh && panel.count == 100); // Still waiting for the commands.
    // Disabled rows are skipped.
    tray_list(SHOW_COMMANDS, (Row[]){ { STOP, ITEM_DISABLED, 0 }, { CONFIG, ITEM_GROUP, 12 } }, 2, L"Stop server\0Open config");
    assert(GetFocus() == panel.button[ROW+1]);
    // Enter runs a command once. The repeats of a held key do nothing.
    SetWindowLongPtrW(panel.window, GWLP_WNDPROC, (LONG_PTR)panel_proc);
    SetWindowLongPtrW(panel.button[ROW+1], GWLP_ID, ROW+2);
    MSG enter = { .hwnd = panel.button[ROW+1], .message = WM_KEYDOWN, .wParam = VK_RETURN, .lParam = 1 << 30 };
    assert(panel_input(&enter) && panel.open == MORE);
    enter.lParam = 0;
    assert(panel_input(&enter) && !panel.open && tray_next() == COMMAND+8);
    // A scrolled list that fades while the view grows must not draw past its last item.
    panel.shown = MODELS;
    jump(VIEW, 0);
    panel.open = MODELS;
    send_models(SHOW_MODELS, 64, 0);
    panel.open = 0;
    panel.first = panel.count-visible_rows();
    jump(LIST, 1);
    jump(VIEW, 1);
    panel.count = panel.first+1;
    assert(frame());
    // The shadow counts as outside the panel.
    ShowWindow(panel.window, SW_SHOWNA);
    assert(panel_proc(panel.window, WM_LBUTTONDOWN, 0, MAKELPARAM(200, 300)) == 0 && !panel.closing);
    assert(panel_proc(panel.window, WM_LBUTTONDOWN, 0, MAKELPARAM(5, 300)) == 0 && panel.closing);
    DestroyWindow(panel.window);
    DestroyWindow(icon.hWnd);
    return 0;
}

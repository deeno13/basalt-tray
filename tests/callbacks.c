// Exercise real Win32 dispatch without registering an icon or contacting Basalt.
#include "../win32.c"
#include <assert.h>

unsigned tray_work(unsigned kind, const BYTE *input, size_t n, BYTE *output, size_t size) {
    (void)kind; (void)input; (void)n; (void)output; (void)size;
    abort();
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
    assert(panel.list.open == MODELS && tray_next() == SHOW_MODELS);
    Row models[20];
    for (unsigned i = 0; i < 20; ++i) models[i] = (Row){ FIRST_MODEL+i, i == 9 ? ITEM_CHECKED : 0, 0 };
    assert(tray_list(SHOW_MODELS, models, 20, L"Model"));
    assert(panel.list.first == 5 && GetFocus() == panel.button[ROW+4]);
    move_focus(1); // Scrolls one row and stays on the last visible button.
    assert(panel.list.first == 6 && GetFocus() == panel.button[ROW+4] && !IsWindowVisible(panel.button[ROW+5]));
    // The invisible buttons sit where the rows are drawn.
    Layout at = arrange(&panel.list, 0, FALSE);
    RECT row = placed(&at, at.control[ROW+4], 96), button;
    GetWindowRect(panel.button[ROW+4], &button);
    MapWindowPoints(NULL, panel.window, (POINT *)&button, 2);
    assert(EqualRect(&row, &button));
    assert(panel_proc(panel.window, WM_COMMAND, ROW+5, 0) == 0);
    assert(!panel.list.open && GetFocus() == panel.button[MODELS]);
    assert(tray_next() == COMMAND+FIRST_MODEL+10);
    // A late answer must not reopen the list, and says so, because the click above names a row of the old one.
    assert(!tray_list(SHOW_MODELS, models, 20, L"Model"));
    assert(!panel.list.open && !IsWindowVisible(panel.button[ROW]));
    assert(panel_proc(panel.window, WM_COMMAND, MORE+1, 0) == 0);
    assert(tray_next() == SHOW_COMMANDS);
    tray_list(SHOW_COMMANDS, (Row[]){ { STOP, ITEM_DISABLED, 0 }, { CONFIG, ITEM_GROUP, 12 }, { AUTOSTART, ITEM_CHECKED, 24 } }, 3,
              L"Stop server\0Open config\0Start with Windows");
    assert(GetFocus() == panel.button[ROW+1]);
    wchar_t text[64] = {0};
    GetWindowTextW(panel.button[ROW+2], text, ARRAYSIZE(text));
    assert(!wcscmp(text, L"Start with Windows, enabled"));
    // Enter runs a command once. The repeats of a held key do nothing.
    SetWindowLongPtrW(panel.window, GWLP_WNDPROC, (LONG_PTR)panel_proc);
    SetWindowLongPtrW(panel.button[ROW+1], GWLP_ID, ROW+2);
    MSG enter = { .hwnd = panel.button[ROW+1], .message = WM_KEYDOWN, .wParam = VK_RETURN, .lParam = 1 << 30 };
    assert(panel_input(&enter) && panel.list.open == MORE);
    enter.lParam = 0;
    assert(panel_input(&enter) && !panel.list.open && tray_next() == COMMAND+CONFIG);
    // Display order differs from config order. Both mouse and keyboard dispatch
    // the exact adapter ID, while initial focus stays on the loaded base.
    Row grouped[] = { {FIRST_MODEL+1, ITEM_CHECKED, 0}, {FIRST_MODEL, ITEM_ADAPTER, 5}, {UNLOAD, ITEM_GROUP, 11} };
    for (int keyboard = 0; keyboard < 2; ++keyboard) {
        panel_proc(panel.window, WM_COMMAND, MODELS+1, 0);
        assert(tray_next() == SHOW_MODELS);
        assert(tray_list(SHOW_MODELS, grouped, ARRAYSIZE(grouped), L"Base\0A & B\0Unload shared engine"));
        assert(GetFocus() == panel.button[ROW]);
        GetWindowTextW(panel.button[ROW+1], text, ARRAYSIZE(text));
        assert(!wcscmp(text, L"A & B, adapter, shared engine"));
        if (keyboard) {
            move_focus(1);
            assert(GetFocus() == enter.hwnd && panel_input(&enter));
        } else {
            SendMessageW(panel.button[ROW+1], BM_CLICK, 0, 0);
        }
        assert(!panel.list.open && tray_next() == COMMAND+FIRST_MODEL);
    }
    // A whole frame draws, with a list half faded.
    jump(LIST, .5);
    assert(frame());
    // A click on the shadow closes the panel.
    ShowWindow(panel.window, SW_SHOWNA);
    assert(panel_proc(panel.window, WM_LBUTTONDOWN, 0, MAKELPARAM(200, 400)) == 0 && !panel.closing);
    assert(panel_proc(panel.window, WM_LBUTTONDOWN, 0, MAKELPARAM(5, 400)) == 0 && panel.closing);
    DestroyWindow(panel.window);
    DestroyWindow(icon.hWnd);
    return 0;
}

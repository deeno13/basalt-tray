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
    assert(tray_next() == 3);
    assert(SendNotifyMessageW(icon.hWnd, ICON_MSG, 0, MAKELPARAM(WM_CONTEXTMENU, 1)));
    assert(tray_next() == 3);
    assert(SendNotifyMessageW(icon.hWnd, ICON_MSG, 0, MAKELPARAM(NIN_SELECT, 1)));
    assert(SendNotifyMessageW(icon.hWnd, ICON_MSG, 1, WM_LBUTTONUP));
    assert(PostMessageW(icon.hWnd, DONE_MSG, 0, 0));
    assert(tray_next() == 4);
    assert(tray_next() == 2); // One open for a single gesture.
    assert(PostMessageW(icon.hWnd, ICON_MSG, 1, WM_RBUTTONUP));
    assert(tray_next() == 3);
    // Polling updates the graph once per sample, even while the panel is closed.
    double values[VALUE_COUNT] = {0};
    for (int i = 0; i <= HISTORY; ++i) {
        values[GPU] = i;
        values[CPU] = 100-i;
        tray_update(L"Idle", 1, 0, 1, values, VALUE_COUNT);
    }
    tray_update(L"Loading", 1, 4, 0, values, VALUE_COUNT);
    assert(panel.samples == HISTORY && panel.history[0][0] == 1);
    assert(panel.history[1][HISTORY-1] == 100-HISTORY && panel.busy);
    // The two menus use different command tables. Neither opens the Web UI.
    assert(panel_proc(icon.hWnd, WM_COMMAND, MODELS+1, 0) == 0);
    assert(tray_next() == SHOW_MODELS);
    assert(panel_proc(icon.hWnd, WM_COMMAND, MORE+1, 0) == 0);
    assert(tray_next() == SHOW_COMMANDS);
    // Starting a job from Load model must leave keyboard focus in the panel.
    panel.window = CreateWindowExW(WS_EX_TOOLWINDOW, wc.lpszClassName, NULL, WS_POPUP | WS_VISIBLE,
                                   -32000, -32000, 1, 1, NULL, NULL, wc.hInstance, NULL);
    for (int i = 0; i < BUTTON_COUNT; ++i)
        panel.button[i] = CreateWindowExW(0, L"BUTTON", NULL, WS_CHILD | WS_VISIBLE, 0, 0, 1, 1,
                                          panel.window, NULL, wc.hInstance, NULL);
    SetFocus(panel.button[MODELS]);
    assert(GetFocus() == panel.button[MODELS]);
    tray_update(L"Loading", 1, 4, 0, values, VALUE_COUNT);
    assert(!IsWindowEnabled(panel.button[MODELS]) && GetFocus() == panel.button[SIMPLE]);
    DestroyWindow(panel.window);
    DestroyWindow(icon.hWnd);
    return 0;
}

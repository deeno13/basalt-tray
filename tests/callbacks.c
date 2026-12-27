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
    DestroyWindow(icon.hWnd);
    return 0;
}

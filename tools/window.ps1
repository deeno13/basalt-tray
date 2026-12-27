# Finds and drives the windows of a running tray. drive.ps1 and flicker.ps1 load this file.
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class Win {
    public struct Rect { public int l, t, r, b; }
    delegate bool Visit(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] static extern bool EnumWindows(Visit v, IntPtr l);
    [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr h, out int pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassNameW(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowTextW(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out Rect r);
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] public static extern bool PostMessageW(IntPtr h, uint m, IntPtr w, IntPtr l);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern IntPtr GetDlgItem(IntPtr h, int id);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(long p);
    public static IntPtr At(int x, int y) { return WindowFromPoint((long)y << 32 | (uint)x); }
    public static Rect Bounds(IntPtr h) { Rect r; GetWindowRect(h, out r); return r; }
    public static string Text(IntPtr h) { var s = new StringBuilder(1024); GetWindowTextW(h, s, 1024); return s.ToString(); }
    public static IntPtr Find(int pid, string name) {
        IntPtr found = IntPtr.Zero;
        EnumWindows((h, l) => {
            int owner;
            GetWindowThreadProcessId(h, out owner);
            var s = new StringBuilder(99);
            GetClassNameW(h, s, 99);
            if (owner != pid || s.ToString() != name) return true;
            found = h;
            return false;
        }, IntPtr.Zero);
        return found;
    }
}
"@
[void][Win]::SetProcessDPIAware()

# Opens the panel the way a right-click on the icon does, and returns its window.
function Open-Panel([int]$ProcId) {
    $tray = [Win]::Find($ProcId, 'BasaltAdaTray')
    if ($tray -eq 0) { throw "Process $ProcId has no tray window." }
    [void][Win]::PostMessageW($tray, 0x8001, 1, 0x205) # ICON_MSG, WM_RBUTTONUP
    Start-Sleep -Milliseconds 900
    [Win]::Find($ProcId, 'BasaltTrayPanel')
}

# Controls count from 1: Simple, Advanced, model selector, Web UI, More, then the rows of the open list.
function Click-Control($Panel, [int]$Control) { [void][Win]::PostMessageW($Panel, 0x111, $Control, 0) }

# Opens the panel of a running tray, clicks controls in order, prints what the panel reports to
# accessibility clients and optionally saves a screenshot. window.ps1 lists the control numbers.
#   .\tools\drive.ps1 -ProcId 1234 -Clicks 2,3 -Out panel.png -Esc
param([Parameter(Mandatory)][int]$ProcId, [int[]]$Clicks, [string]$Out, [switch]$Esc)
. "$PSScriptRoot\window.ps1"
$panel = Open-Panel $ProcId
foreach ($control in $Clicks) { Click-Control $panel $control; Start-Sleep -Milliseconds 600 }
"visible $([Win]::IsWindowVisible($panel)), foreground $([Win]::GetForegroundWindow() -eq $panel)"
[Win]::Text($panel)
if ($Out) {
    $r = [Win]::Bounds($panel)
    $image = New-Object Drawing.Bitmap ($r.r-$r.l), ($r.b-$r.t)
    $screen = [Drawing.Graphics]::FromImage($image)
    $screen.CopyFromScreen($r.l, $r.t, 0, 0, $image.Size)
    # .NET resolves relative paths against the process folder, not the PowerShell location.
    $image.Save($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Out))
}
if ($Esc) { # Closes an open list first, so it can take two.
    foreach ($i in 1, 2) { [void][Win]::PostMessageW($panel, 0x100, 0x1B, 0); Start-Sleep -Milliseconds 400 }
    "visible after Escape $([Win]::IsWindowVisible($panel))"
}

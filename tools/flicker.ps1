# Watches the Web UI and More buttons on screen while the panel changes views and opens a list.
# They are dark in the dark theme, so a bright frame there is flicker. Also checks that the
# buttons take clicks and that the empty space above the Simple view lets them through.
#   .\tools\flicker.ps1 -ProcId 1234
param([Parameter(Mandatory)][int]$ProcId)
. "$PSScriptRoot\window.ps1"
$apps = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize'
if ($apps.AppsUseLightTheme -ne 0) { throw 'Switch Windows apps to the dark theme first.' }
$advanced = (Get-ItemProperty 'HKCU:\Software\BasaltTray' -ErrorAction SilentlyContinue).Advanced
$panel = Open-Panel $ProcId
Click-Control $panel 1
Start-Sleep -Milliseconds 600
$r = [Win]::Bounds($panel)
foreach ($id in 1..5) {
    $button = [Win]::GetDlgItem($panel, $id)
    $b = [Win]::Bounds($button)
    "button $id takes clicks: $([Win]::At(($b.l+$b.r) -shr 1, ($b.t+$b.b) -shr 1) -eq $button)"
}
"space above Simple lets clicks through: $([Win]::At($r.l+200, $r.t+60) -ne $panel)"
$image = New-Object Drawing.Bitmap ($r.r-$r.l), ($r.b-$r.t)
$screen = [Drawing.Graphics]::FromImage($image)
$bright = 0
foreach ($control in 2, 1, 2, 5, 5, 1) {
    Click-Control $panel $control
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $frames = $flashes = $peak = 0
    while ($clock.ElapsedMilliseconds -lt 420) {
        $screen.CopyFromScreen($r.l, $r.t, 0, 0, $image.Size)
        $frames++
        $brightest = 0
        foreach ($id in 4, 5) {
            $b = [Win]::Bounds([Win]::GetDlgItem($panel, $id))
            $x = $b.l-$r.l+7; $y = $b.t-$r.t+9
            if ($x -lt 0 -or $y -lt 0 -or $x -ge $image.Width -or $y -ge $image.Height) { continue }
            $pixel = $image.GetPixel($x, $y)
            $brightest = [Math]::Max($brightest, ($pixel.R+$pixel.G+$pixel.B)/3)
        }
        if ($brightest -gt 150) { $flashes++ }
        $peak = [Math]::Max($peak, $brightest)
    }
    $bright += $flashes
    "click ${control}: $frames frames, $flashes bright, peak $([int]$peak)"
}
if ($advanced) { Click-Control $panel 2; Start-Sleep -Milliseconds 600 } # The tray remembers the view.
[void][Win]::PostMessageW($panel, 0x10, 0, 0) # WM_CLOSE
if ($bright) { throw "$bright bright frames." }

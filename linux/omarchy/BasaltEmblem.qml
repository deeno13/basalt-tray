import QtQuick
import qs.Commons
import qs.Commons as Commons

// Three stacked basalt layers on a 16x16 design grid. The top diamond carries
// the live status color while the lower two layers follow the active theme's
// foreground (or barForeground on transparent bars).
Canvas {
  id: root

  property real size: Style.bar.iconCanvas
  property color topColor: Commons.Color.muted
  property color baseColor: Commons.Color.foreground

  implicitWidth: size
  implicitHeight: size
  width: size
  height: size
  antialiasing: true

  onTopColorChanged: requestPaint()
  onBaseColorChanged: requestPaint()
  onWidthChanged: requestPaint()
  onHeightChanged: requestPaint()

  onPaint: {
    var ctx = getContext("2d")
    ctx.reset()
    var s = Math.min(width, height)
    if (s <= 0) return
    var u = s / 16.0
    var ox = (width - s) / 2.0
    var oy = (height - s) / 2.0

    // Top diamond
    ctx.beginPath()
    ctx.moveTo(ox + 0.5 * u, oy + 4.5 * u)
    ctx.lineTo(ox + 8.0 * u, oy + 1.0 * u)
    ctx.lineTo(ox + 15.5 * u, oy + 4.5 * u)
    ctx.lineTo(ox + 8.0 * u, oy + 8.0 * u)
    ctx.closePath()
    ctx.fillStyle = root.topColor
    ctx.fill()

    // Middle and bottom chevrons
    ctx.strokeStyle = root.baseColor
    ctx.lineWidth = Math.max(1.2, 1.85 * u)
    ctx.lineCap = "round"
    ctx.lineJoin = "round"

    ctx.beginPath()
    ctx.moveTo(ox + 1.5 * u, oy + 8.1 * u)
    ctx.lineTo(ox + 8.0 * u, oy + 11.0 * u)
    ctx.lineTo(ox + 14.5 * u, oy + 8.1 * u)
    ctx.stroke()

    ctx.beginPath()
    ctx.moveTo(ox + 1.5 * u, oy + 11.6 * u)
    ctx.lineTo(ox + 8.0 * u, oy + 14.5 * u)
    ctx.lineTo(ox + 14.5 * u, oy + 11.6 * u)
    ctx.stroke()
  }
}

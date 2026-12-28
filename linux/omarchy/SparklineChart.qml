import QtQuick
import qs.Commons
import qs.Commons as Commons

// Rolling 40-sample line + area sparkline chart. Supports a primary series and
// an optional secondary series (used for GPU/CPU load in Advanced view).
Canvas {
  id: root

  property var seriesA: []
  property var seriesB: []
  property color colorA: Commons.Color.accent
  property color colorB: Commons.Color.warning
  property color gridColor: Util.alpha(Commons.Color.popups.text, 0.1)
  property bool fillA: true
  property bool showGrid: false
  property real fixedMax: 0  // 0 = auto-scale from series values
  property int maxSamples: 41

  antialiasing: true

  onSeriesAChanged: requestPaint()
  onSeriesBChanged: requestPaint()
  onColorAChanged: requestPaint()
  onColorBChanged: requestPaint()
  onGridColorChanged: requestPaint()
  onWidthChanged: requestPaint()
  onHeightChanged: requestPaint()

  function drawSeries(ctx, values, top, strokeColor, shouldFill) {
    if (!values || values.length === 0) return
    var step = width / Math.max(1, maxSamples - 2)
    var n = values.length
    var seg = []

    function flush() {
      if (seg.length === 0) return
      if (seg.length === 1) seg.push({ x: seg[0].x - 1.5, y: seg[0].y })

      if (shouldFill) {
        var grad = ctx.createLinearGradient(0, 0, 0, height)
        grad.addColorStop(0, Qt.rgba(strokeColor.r, strokeColor.g, strokeColor.b, 0.36))
        grad.addColorStop(1, Qt.rgba(strokeColor.r, strokeColor.g, strokeColor.b, 0.0))
        ctx.beginPath()
        ctx.moveTo(seg[0].x, height)
        for (var k = 0; k < seg.length; k++) ctx.lineTo(seg[k].x, seg[k].y)
        ctx.lineTo(seg[seg.length - 1].x, height)
        ctx.closePath()
        ctx.fillStyle = grad
        ctx.fill()
      }

      ctx.beginPath()
      ctx.moveTo(seg[0].x, seg[0].y)
      for (var j = 1; j < seg.length; j++) ctx.lineTo(seg[j].x, seg[j].y)
      ctx.strokeStyle = strokeColor
      ctx.lineWidth = Math.max(1.4, Style.spaceReal(1.6))
      ctx.lineCap = "round"
      ctx.lineJoin = "round"
      ctx.stroke()
      seg = []
    }

    for (var i = 0; i < n; i++) {
      var v = values[i]
      if (v === undefined || v === null || v < 0) {
        flush()
        continue
      }
      var px = width - (n - 1 - i) * step
      var clamped = Math.max(0, Math.min(v, top))
      var py = height - 2 - (clamped / top) * Math.max(1, height - 4)
      seg.push({ x: px, y: py })
    }
    flush()
  }

  onPaint: {
    var ctx = getContext("2d")
    ctx.reset()
    if (width <= 0 || height <= 0) return

    if (showGrid) {
      ctx.fillStyle = gridColor
      for (var g = 0; g < 3; g++) {
        var gy = Math.round(g * (height - 1) / 2)
        ctx.fillRect(0, gy, width, 1)
      }
    } else {
      // Subtle baseline
      ctx.fillStyle = gridColor
      ctx.fillRect(0, height - 1, width, 1)
    }

    var top = fixedMax > 0 ? fixedMax : 1.0
    if (fixedMax <= 0) {
      var lists = [seriesA, seriesB]
      for (var l = 0; l < lists.length; l++) {
        var arr = lists[l]
        if (!arr) continue
        for (var i = 0; i < arr.length; i++) {
          if (arr[i] > top) top = arr[i]
        }
      }
      top = top * 1.08
    }

    if (seriesB && seriesB.length > 0) drawSeries(ctx, seriesB, top, colorB, false)
    if (seriesA && seriesA.length > 0) drawSeries(ctx, seriesA, top, colorA, fillA)
  }
}

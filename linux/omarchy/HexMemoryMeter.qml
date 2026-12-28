import QtQuick
import qs.Commons
import qs.Commons as Commons
import "BasaltModel.js" as Model

// Signature 13x4 hexagonal memory meter (VRAM / RAM) matching Basalt Tray's
// visual identity while adapting to Omarchy's active theme tokens.
Column {
  id: root

  property var host: null
  property string title: "VRAM"
  property real usedGib: -1
  property real totalGib: -1
  property color fillColor: "#ff7a3d"
  property color emptyColor: Util.alpha(Commons.Color.popups.text, 0.13)
  property color textColor: Commons.Color.popups.text
  property color mutedColor: Util.alpha(Commons.Color.popups.text, 0.56)
  property string fontFamily: Style.font.family

  readonly property bool known: usedGib >= 0 && totalGib > 0
  readonly property real ratio: known ? Math.max(0, Math.min(1, usedGib / totalGib)) : 0
  readonly property int filledCells: Math.round(52 * ratio)

  spacing: Style.space(6)

  Row {
    width: parent.width

    Text {
      textFormat: Text.PlainText
      text: root.title
      color: root.mutedColor
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
      width: parent.width * 0.55
      anchors.verticalCenter: parent.verticalCenter
    }

    Text {
      textFormat: Text.PlainText
      text: root.known ? (Commons.I18n.formatNumber(Math.round(root.ratio * 100), 0) + "%") : "—"
      color: root.known ? root.textColor : root.mutedColor
      font.family: root.fontFamily
      font.pixelSize: Style.font.title
      font.bold: true
      horizontalAlignment: Text.AlignRight
      width: parent.width * 0.45
      anchors.verticalCenter: parent.verticalCenter
    }
  }

  Canvas {
    id: hexCanvas
    width: parent.width
    height: Style.space(52)
    antialiasing: true

    property int filled: root.filledCells
    property color activeClr: root.fillColor
    property color idleClr: root.emptyColor

    onFilledChanged: requestPaint()
    onActiveClrChanged: requestPaint()
    onIdleClrChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    onPaint: {
      var ctx = getContext("2d")
      ctx.reset()
      if (width <= 0 || height <= 0) return

      var cols = 13
      var rows = 4
      var dx = width / (cols + 0.52)
      var radius = Math.min(dx / 1.96, height / (rows * 1.72 + 0.5))
      var dy = radius * 1.66
      var gridW = (cols - 1) * dx + dx * 0.5 + radius * 1.732
      var gridH = (rows - 1) * dy + radius * 2.0
      var ox = Math.max(radius * 0.9, (width - gridW) / 2.0 + radius * 0.866)
      var oy = Math.max(radius, (height - gridH) / 2.0 + gridH - radius)

      for (var c = 0; c < cols; c++) {
        for (var r = 0; r < rows; r++) {
          var cx = ox + c * dx + (r % 2) * (dx * 0.5)
          var cy = oy - r * dy
          var idx = c * rows + r
          ctx.beginPath()
          var side = radius * 0.866
          ctx.moveTo(cx, cy - radius)
          ctx.lineTo(cx + side, cy - radius * 0.5)
          ctx.lineTo(cx + side, cy + radius * 0.5)
          ctx.lineTo(cx, cy + radius)
          ctx.lineTo(cx - side, cy + radius * 0.5)
          ctx.lineTo(cx - side, cy - radius * 0.5)
          ctx.closePath()
          ctx.fillStyle = idx < root.filledCells ? root.fillColor : root.emptyColor
          ctx.fill()
        }
      }
    }
  }

  Text {
    textFormat: Text.PlainText
    width: parent.width
    text: {
      var _lang = Commons.I18n.language
      void _lang
      var trFn = root.host ? function(k) { return root.host.t(k) } : null
      if (!root.known) return Model.tr(trFn, "metric.noReading")
      return Model.formatTemplate(Model.tr(trFn, "metric.memoryOf"), [
        Model.formatGib(root.usedGib, Commons.I18n.formatNumber),
        Model.formatGib(root.totalGib, Commons.I18n.formatNumber)
      ])
    }
    color: root.mutedColor
    font.family: root.fontFamily
    font.pixelSize: Style.font.bodySmall
    elide: Text.ElideRight
  }
}

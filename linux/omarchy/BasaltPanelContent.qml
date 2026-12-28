import QtQuick
import qs.Ui
import qs.Commons
import qs.Commons as Commons
import "BasaltModel.js" as Model

// Lazy-loaded popout body for Basalt Tray. Matches Omarchy's native panel
// rhythm (PanelHero, ButtonGroup, BorderSurface/card surfaces, PanelKeyCatcher)
// while preserving Basalt Tray's Simple/Advanced telemetry, hexagonal memory
// meters, model switcher, folder setup, and safe local server controls.
Item {
  id: content

  required property var host

  property bool modelListOpen: false
  property bool moreMenuOpen: false
  property bool folderEditorOpen: false
  property int listCursor: -1

  readonly property var strings: host.strings
  readonly property color fg: Commons.Color.popups.text
  readonly property color muted: Util.alpha(fg, 0.58)
  readonly property color secondaryAccent: Commons.Color.warning
  readonly property color cardFill: Style.normalFill
  readonly property color cardBorder: Style.normalBorderColor
  readonly property string monoFont: Style.font.family
  readonly property bool busy: host.pendingCommand !== ""
  readonly property bool isRunning: host.phase === "idle" || host.phase === "loaded"
  readonly property bool isLoaded: host.phase === "loaded"
  readonly property bool needsFolder: !host.configExists && !host.engineExists && host.phase === "stopped"
  readonly property var figs: host.figures

  readonly property var modelRows: {
    var _lang = Commons.I18n.language
    var _cat = strings ? strings.strings : null
    void _lang
    void _cat
    var rows = []
    var list = host.configModels || []
    for (var i = 0; i < list.length; i++) {
      rows.push({
        kind: "model",
        alias: list[i],
        label: Model.sanitizePlainText(list[i], Model.MAX_ALIAS_LEN),
        checked: list[i] === host.loadedModel
      })
    }
    if (list.length === 0) {
      rows.push({
        kind: "empty",
        alias: "",
        label: host.configExists ? tr("modelList.emptyConfig") : tr("modelList.missingFolder"),
        disabled: true
      })
      rows.push({ kind: "folder", alias: "", label: tr("action.chooseFolder") })
      if (host.configExists) {
        rows.push({ kind: "config", alias: "", label: tr("action.openConfig") })
      }
    }
    if (isLoaded) {
      rows.push({ kind: "unload", alias: host.loadedModel, label: tr("modelList.unload"), divider: true })
    }
    return rows
  }

  readonly property var moreRows: {
    var _lang = Commons.I18n.language
    var _cat = strings ? strings.strings : null
    void _lang
    void _cat
    return [
      { kind: isRunning ? "stop" : "start", label: isRunning ? tr("action.stopServer") : tr("action.startServer"), disabled: busy },
      { kind: "config", label: tr("action.openConfig"), divider: true },
      { kind: "logs", label: tr("action.openLogs") },
      { kind: "folder", label: tr("action.chooseFolder"), disabled: busy },
      { kind: "refresh", label: tr("action.refreshNow"), divider: true }
    ]
  }

  implicitWidth: Style.space(388)
  implicitHeight: mainCol.implicitHeight

  function tr(key) {
    return strings ? strings.t(key) : key
  }

  function resetDrawers() {
    modelListOpen = false
    moreMenuOpen = false
    folderEditorOpen = false
    listCursor = -1
  }

  function openFolderEditor(initialPath) {
    modelListOpen = false
    moreMenuOpen = false
    listCursor = -1
    folderEditorOpen = true
    folderPathInput.text = initialPath || host.resolvedRoot || ""
    Qt.callLater(function() {
      folderPathInput.forceActiveFocus()
      folderPathInput.selectAll()
    })
  }

  function toggleModelList() {
    if (busy) return
    moreMenuOpen = false
    folderEditorOpen = false
    modelListOpen = !modelListOpen
    if (modelListOpen) {
      host.refreshConfig()
      listCursor = initialRowIndex(modelRows)
    } else {
      listCursor = -1
    }
  }

  function toggleMoreMenu() {
    modelListOpen = false
    folderEditorOpen = false
    moreMenuOpen = !moreMenuOpen
    listCursor = moreMenuOpen ? initialRowIndex(moreRows) : -1
  }

  function initialRowIndex(rows) {
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].checked && !rows[i].disabled) return i
    }
    for (var j = 0; j < rows.length; j++) {
      if (!rows[j].disabled) return j
    }
    return -1
  }

  function moveListCursor(delta) {
    var rows = modelListOpen ? modelRows : (moreMenuOpen ? moreRows : null)
    if (!rows || rows.length === 0) return
    var idx = listCursor
    for (var tries = 0; tries < rows.length; tries++) {
      idx = idx < 0 ? (delta > 0 ? 0 : rows.length - 1) : (idx + delta + rows.length) % rows.length
      if (!rows[idx].disabled) {
        listCursor = idx
        return
      }
    }
  }

  function activateRow(row) {
    if (!row || row.disabled) return
    resetDrawers()
    if (row.kind === "model") host.loadModel(row.alias)
    else if (row.kind === "unload") host.unloadModel(row.alias)
    else if (row.kind === "start") host.startServer()
    else if (row.kind === "stop") host.stopServer()
    else if (row.kind === "folder") host.pickBasaltFolder()
    else if (row.kind === "config") host.openConfig()
    else if (row.kind === "logs") host.openLogs()
    else if (row.kind === "refresh") host.pollNow()
  }

  PanelKeyCatcher {
    id: keyCatcher
    anchors.fill: parent
    blocked: folderPathInput.activeFocus

    onCloseRequested: {
      if (content.modelListOpen || content.moreMenuOpen || content.folderEditorOpen) content.resetDrawers()
      else content.host.close()
    }

    onMoveRequested: function(dx, dy) {
      if (dy !== 0 && (content.modelListOpen || content.moreMenuOpen)) {
        content.moveListCursor(dy > 0 ? 1 : -1)
        return
      }
      if (dx !== 0 && !content.modelListOpen && !content.moreMenuOpen) {
        if (!content.host.switchPanel(dx)) {
          content.host.setAdvancedView(dx > 0)
        }
      }
    }

    onActivateRequested: function() {
      if (content.modelListOpen && content.listCursor >= 0 && content.listCursor < content.modelRows.length) {
        content.activateRow(content.modelRows[content.listCursor])
      } else if (content.moreMenuOpen && content.listCursor >= 0 && content.listCursor < content.moreRows.length) {
        content.activateRow(content.moreRows[content.listCursor])
      } else {
        content.toggleModelList()
      }
    }

    onTextKey: function(text) {
      if (text === "s" || text === "1") content.host.setAdvancedView(false)
      else if (text === "a" || text === "2") content.host.setAdvancedView(true)
      else if (text === "m") content.toggleModelList()
      else if (text === "w") { content.host.close(); content.host.openWebUi() }
      else if (text === "r") content.host.pollNow()
    }
  }

  property alias focusCatcher: keyCatcher

  Column {
    id: mainCol
    width: parent.width
    spacing: Style.space(10)

    // --- Header: Basalt hero + Simple / Advanced switch --------------------
    PanelHero {
      width: parent.width
      title: content.tr("panel.title")
      meta: Model.sanitizePlainText(
        Model.phaseLabel(content.host.phase, content.tr).toUpperCase() + " · 127.0.0.1:" + content.host.port,
        120
      )
      foreground: content.fg
      fontFamily: content.monoFont
      iconComponent: Component {
        BasaltEmblem {
          size: Style.font.display
          topColor: content.host.statusColor
          baseColor: content.fg
        }
      }
      trailingControl: Component {
        ButtonGroup {
          options: [
            { value: "simple", label: content.tr("view.simple") },
            { value: "advanced", label: content.tr("view.advanced") }
          ]
          value: content.host.advancedView ? "advanced" : "simple"
          foreground: content.fg
          accent: Commons.Color.accent
          fontFamily: content.monoFont
          fontSize: Style.font.bodySmall
          focusable: false
          onChanged: function(val) {
            content.resetDrawers()
            content.host.setAdvancedView(val === "advanced")
          }
        }
      }
    }

    // --- Dismissible error banner -----------------------------------------
    Rectangle {
      visible: content.host.errorBanner !== ""
      width: parent.width
      implicitHeight: visible ? errRow.implicitHeight + Style.space(14) : 0
      radius: Style.cornerRadius
      color: Util.alpha(Commons.Color.urgent, 0.14)
      border.color: Util.alpha(Commons.Color.urgent, 0.55)
      border.width: Math.max(1, Style.normalBorderWidth)

      Row {
        id: errRow
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.margins: Style.space(10)
        spacing: Style.space(8)

        Text {
          textFormat: Text.PlainText
          text: content.host.errorBanner
          color: content.fg
          font.family: content.monoFont
          font.pixelSize: Style.font.bodySmall
          wrapMode: Text.WordWrap
          width: parent.width - dismissBtn.width - Style.space(8)
        }

        PanelActionButton {
          id: dismissBtn
          iconText: "✕"
          fontSize: Style.font.bodySmall
          foreground: content.fg
          hoverColor: Commons.Color.urgent
          onClicked: content.host.errorBanner = ""
        }
      }
    }

    // --- Inline Basalt folder editor (fallback when no GUI picker exists) -
    Rectangle {
      visible: content.folderEditorOpen
      width: parent.width
      implicitHeight: visible ? folderCol.implicitHeight + Style.space(20) : 0
      radius: Style.cornerRadius
      color: Style.hoverFill
      border.color: content.cardBorder
      border.width: Math.max(1, Style.normalBorderWidth)

      Column {
        id: folderCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(10)
        spacing: Style.space(8)

        Text {
          textFormat: Text.PlainText
          text: content.tr("folder.label")
          color: content.muted
          font.family: content.monoFont
          font.pixelSize: Style.font.bodySmall
        }

        TextField {
          id: folderPathInput
          width: parent.width
          foreground: content.fg
          accent: Commons.Color.accent
          placeholderText: "~/Basalt-Ada"
          onAccepted: content.host.saveBasaltFolder(text)
          Keys.onEscapePressed: {
            content.folderEditorOpen = false
            keyCatcher.forceActiveFocus()
          }
        }

        Row {
          width: parent.width
          spacing: Style.space(8)

          Button {
            width: (parent.width - Style.space(8)) / 2
            text: content.tr("folder.save")
            bordered: true
            foreground: content.fg
            accent: Commons.Color.accent
            fontFamily: content.monoFont
            fontSize: Style.font.bodySmall
            onClicked: content.host.saveBasaltFolder(folderPathInput.text)
          }

          Button {
            width: (parent.width - Style.space(8)) / 2
            text: content.tr("folder.cancel")
            bordered: true
            foreground: content.fg
            accent: Commons.Color.accent
            fontFamily: content.monoFont
            fontSize: Style.font.bodySmall
            onClicked: {
              content.folderEditorOpen = false
              keyCatcher.forceActiveFocus()
            }
          }
        }
      }
    }

    // --- Model selector trigger -------------------------------------------
    BorderSurface {
      id: modelSelector
      width: parent.width
      implicitHeight: Style.space(42)
      radius: Style.cornerRadius
      color: selectorMouse.containsMouse || content.modelListOpen ? Style.hoverFill : content.cardFill
      borderSpec: Border.controlSpec(
        content.modelListOpen ? "focus" : (selectorMouse.containsMouse ? "hover-cursor" : "normal"),
        content.fg,
        Commons.Color.accent
      )

      Behavior on color { ColorAnimation { duration: Style.duration(80); easing.type: Easing.OutCubic } }

      Row {
        anchors.fill: parent
        anchors.leftMargin: Style.space(12)
        anchors.rightMargin: Style.space(12)
        spacing: Style.space(10)

        Rectangle {
          width: Style.space(8)
          height: Style.space(8)
          radius: width / 2
          anchors.verticalCenter: parent.verticalCenter
          color: content.host.statusColor
        }

        Text {
          textFormat: Text.PlainText
          text: Model.selectorHeadline(
            content.host.phase,
            content.host.loadedModel,
            content.host.pendingCommand,
            content.host.pendingTarget,
            content.tr
          )
          color: content.fg
          font.family: content.monoFont
          font.pixelSize: Style.font.subtitle
          font.bold: true
          elide: Text.ElideRight
          anchors.verticalCenter: parent.verticalCenter
          width: parent.width
            - Style.space(8)
            - (promptHint.visible ? promptHint.implicitWidth + Style.space(10) : 0)
            - chevronText.implicitWidth
            - Style.space(20)
        }

        Text {
          id: promptHint
          visible: !content.busy && !content.isLoaded
          textFormat: Text.PlainText
          text: content.needsFolder ? content.tr("selector.chooseFolder") : content.tr("selector.loadModel")
          color: Commons.Color.accent
          font.family: content.monoFont
          font.pixelSize: Style.font.bodySmall
          font.bold: true
          anchors.verticalCenter: parent.verticalCenter
        }

        Text {
          id: chevronText
          visible: !content.busy
          textFormat: Text.PlainText
          text: content.modelListOpen ? "▴" : "▾"
          color: content.muted
          font.family: content.monoFont
          font.pixelSize: Style.font.body
          anchors.verticalCenter: parent.verticalCenter
        }
      }

      // Animated busy sweep bar along the bottom edge while a command runs
      Item {
        visible: content.busy
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.leftMargin: Style.space(10)
        anchors.rightMargin: Style.space(10)
        anchors.bottomMargin: Style.space(3)
        height: Style.space(2)
        clip: true

        Rectangle {
          anchors.fill: parent
          radius: 1
          color: Util.alpha(content.fg, 0.14)
        }

        Rectangle {
          id: busySegment
          width: parent.width * 0.28
          height: parent.height
          radius: 1
          color: Commons.Color.accent
          x: Style.reduceMotion ? (parent.width - width) / 2 : 0

          SequentialAnimation on x {
            running: content.busy && !Style.reduceMotion
            loops: Animation.Infinite
            NumberAnimation {
              from: -busySegment.width
              to: modelSelector.width
              duration: Style.duration(1400)
              easing.type: Easing.Linear
            }
          }
        }
      }

      MouseArea {
        id: selectorMouse
        anchors.fill: parent
        hoverEnabled: true
        enabled: !content.busy
        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: content.toggleModelList()
      }
    }

    // --- Inline expandable model list -------------------------------------
    Rectangle {
      visible: content.modelListOpen
      width: parent.width
      implicitHeight: visible ? modelListCol.implicitHeight + Style.space(8) : 0
      radius: Style.cornerRadius
      color: Style.hoverFill
      border.color: content.cardBorder
      border.width: Math.max(1, Style.normalBorderWidth)

      Column {
        id: modelListCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(4)
        spacing: Style.space(2)

        Repeater {
          model: content.modelRows

          delegate: Column {
            required property var modelData
            required property int index
            width: parent.width
            spacing: Style.space(2)

            PanelSeparator {
              visible: !!modelData.divider && index > 0
              width: parent.width
              foreground: content.fg
            }

            PopupMenuRow {
              width: parent.width
              text: modelData.kind === "unload" ? ("\u{F01EA}  " + modelData.label) : modelData.label
              checked: !!modelData.checked
              highlighted: content.listCursor === index
              enabled: !modelData.disabled
              opacity: modelData.disabled ? 0.5 : 1.0
              onTriggered: content.activateRow(modelData)
            }
          }
        }
      }
    }

    // --- Throughput card (Decode & Prefill + optional Advanced charts) ----
    Rectangle {
      width: parent.width
      implicitHeight: throughputCol.implicitHeight + Style.space(22)
      radius: Style.cornerRadius
      color: content.cardFill
      border.color: content.cardBorder
      border.width: Math.max(1, Style.normalBorderWidth)

      Column {
        id: throughputCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(11)
        spacing: Style.space(8)

        Row {
          width: parent.width
          spacing: Style.space(14)

          // Decode
          Column {
            width: (parent.width - Style.space(14)) / 2
            spacing: Style.space(2)

            Text {
              textFormat: Text.PlainText
              text: (content.figs.decode >= 0 && content.figs.decodeLast)
                ? content.tr("metric.lastDecode")
                : content.tr("metric.decode")
              color: content.muted
              font.family: content.monoFont
              font.pixelSize: Style.font.bodySmall
            }

            Row {
              spacing: Style.space(5)
              Text {
                textFormat: Text.PlainText
                text: Model.formatRate(content.figs.decode, Commons.I18n.formatNumber)
                color: content.figs.decode >= 0 ? content.fg : content.muted
                font.family: content.monoFont
                font.pixelSize: Style.font.display
                font.bold: true
              }
              Text {
                textFormat: Text.PlainText
                text: "tok/s"
                color: content.muted
                font.family: content.monoFont
                font.pixelSize: Style.font.caption
                anchors.baseline: parent.children[0].baseline
              }
            }

            SparklineChart {
              visible: content.host.advancedView
              width: parent.width
              height: Style.space(34)
              seriesA: content.host.decodeHistory
              colorA: Commons.Color.accent
              fillA: true
            }
          }

          // Prefill
          Column {
            width: (parent.width - Style.space(14)) / 2
            spacing: Style.space(2)

            Text {
              textFormat: Text.PlainText
              text: (content.figs.prefill >= 0 && content.figs.prefillLast)
                ? content.tr("metric.lastPrefill")
                : content.tr("metric.prefill")
              color: content.muted
              font.family: content.monoFont
              font.pixelSize: Style.font.bodySmall
            }

            Row {
              spacing: Style.space(5)
              Text {
                textFormat: Text.PlainText
                text: Model.formatRate(content.figs.prefill, Commons.I18n.formatNumber)
                color: content.figs.prefill >= 0 ? content.fg : content.muted
                font.family: content.monoFont
                font.pixelSize: Style.font.display
                font.bold: true
              }
              Text {
                textFormat: Text.PlainText
                text: "tok/s"
                color: content.muted
                font.family: content.monoFont
                font.pixelSize: Style.font.caption
                anchors.baseline: parent.children[0].baseline
              }
            }

            SparklineChart {
              visible: content.host.advancedView
              width: parent.width
              height: Style.space(34)
              seriesA: content.host.prefillHistory
              colorA: content.secondaryAccent
              fillA: true
            }
          }
        }
      }
    }

    // --- Memory card (Hexagonal VRAM & RAM meters) ------------------------
    Rectangle {
      width: parent.width
      implicitHeight: memoryRow.implicitHeight + Style.space(22)
      radius: Style.cornerRadius
      color: content.cardFill
      border.color: content.cardBorder
      border.width: Math.max(1, Style.normalBorderWidth)

      Row {
        id: memoryRow
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(11)
        spacing: Style.space(14)

        HexMemoryMeter {
          width: (parent.width - Style.space(14)) / 2
          strings: content.strings
          title: "VRAM"
          usedGib: content.figs.vramUsed
          totalGib: content.figs.vramTotal
          fillColor: Commons.Color.accent
          textColor: content.fg
          mutedColor: content.muted
          fontFamily: content.monoFont
        }

        HexMemoryMeter {
          width: (parent.width - Style.space(14)) / 2
          strings: content.strings
          title: "RAM"
          usedGib: content.figs.ramUsed
          totalGib: content.figs.ramTotal
          fillColor: content.secondaryAccent
          textColor: content.fg
          mutedColor: content.muted
          fontFamily: content.monoFont
        }
      }
    }

    // --- Advanced: GPU & CPU rolling utilization chart --------------------
    Rectangle {
      visible: content.host.advancedView
      width: parent.width
      implicitHeight: visible ? loadCol.implicitHeight + Style.space(20) : 0
      radius: Style.cornerRadius
      color: content.cardFill
      border.color: content.cardBorder
      border.width: Math.max(1, Style.normalBorderWidth)

      Column {
        id: loadCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(10)
        spacing: Style.space(8)

        Row {
          width: parent.width
          spacing: Style.space(18)

          Row {
            spacing: Style.space(6)
            Rectangle {
              width: Style.space(7); height: Style.space(7); radius: width / 2
              anchors.verticalCenter: parent.verticalCenter
              color: Commons.Color.accent
            }
            Text {
              textFormat: Text.PlainText
              text: "GPU"
              color: content.muted
              font.family: content.monoFont
              font.pixelSize: Style.font.bodySmall
              anchors.verticalCenter: parent.verticalCenter
            }
            Text {
              textFormat: Text.PlainText
              text: content.figs.gpu >= 0 ? (Commons.I18n.formatNumber(Math.round(content.figs.gpu), 0) + "%") : "—"
              color: content.fg
              font.family: content.monoFont
              font.pixelSize: Style.font.subtitle
              font.bold: true
              anchors.verticalCenter: parent.verticalCenter
            }
          }

          Row {
            spacing: Style.space(6)
            Rectangle {
              width: Style.space(7); height: Style.space(7); radius: width / 2
              anchors.verticalCenter: parent.verticalCenter
              color: content.secondaryAccent
            }
            Text {
              textFormat: Text.PlainText
              text: "CPU"
              color: content.muted
              font.family: content.monoFont
              font.pixelSize: Style.font.bodySmall
              anchors.verticalCenter: parent.verticalCenter
            }
            Text {
              textFormat: Text.PlainText
              text: content.figs.cpu >= 0 ? (Commons.I18n.formatNumber(Math.round(content.figs.cpu), 0) + "%") : "—"
              color: content.fg
              font.family: content.monoFont
              font.pixelSize: Style.font.subtitle
              font.bold: true
              anchors.verticalCenter: parent.verticalCenter
            }
          }
        }

        SparklineChart {
          width: parent.width
          height: Style.space(56)
          seriesA: content.host.gpuHistory
          seriesB: content.host.cpuHistory
          colorA: Commons.Color.accent
          colorB: content.secondaryAccent
          fillA: true
          showGrid: true
          fixedMax: 100
        }
      }
    }

    // --- Advanced: 6-stat telemetry grid ----------------------------------
    Rectangle {
      visible: content.host.advancedView
      width: parent.width
      implicitHeight: visible ? statsGrid.implicitHeight + Style.space(20) : 0
      radius: Style.cornerRadius
      color: content.cardFill
      border.color: content.cardBorder
      border.width: Math.max(1, Style.normalBorderWidth)

      Grid {
        id: statsGrid
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(10)
        columns: 3
        rowSpacing: Style.space(10)
        columnSpacing: Style.space(8)

        readonly property real cellWidth: (width - columnSpacing * 2) / 3

        // 1. GPU temperature
        Column {
          width: statsGrid.cellWidth
          spacing: Style.space(2)
          Text { textFormat: Text.PlainText; text: content.tr("metric.gpuTemp"); color: content.muted; font.family: content.monoFont; font.pixelSize: Style.font.caption }
          Text {
            textFormat: Text.PlainText
            text: content.figs.temperature >= 0 ? (Commons.I18n.formatNumber(Math.round(content.figs.temperature), 0) + " °C") : "—"
            color: content.figs.temperature >= 0 ? content.fg : content.muted
            font.family: content.monoFont; font.pixelSize: Style.font.subtitle; font.bold: true
          }
        }

        // 2. GPU power
        Column {
          width: statsGrid.cellWidth
          spacing: Style.space(2)
          Text { textFormat: Text.PlainText; text: content.tr("metric.gpuPower"); color: content.muted; font.family: content.monoFont; font.pixelSize: Style.font.caption }
          Text {
            textFormat: Text.PlainText
            text: content.figs.watts >= 0
              ? (content.figs.wattsCap > 0
                ? (Commons.I18n.formatNumber(Math.round(content.figs.watts), 0) + "/" + Commons.I18n.formatNumber(Math.round(content.figs.wattsCap), 0) + " W")
                : (Commons.I18n.formatNumber(Math.round(content.figs.watts), 0) + " W"))
              : "—"
            color: content.figs.watts >= 0 ? content.fg : content.muted
            font.family: content.monoFont; font.pixelSize: Style.font.subtitle; font.bold: true
            elide: Text.ElideRight; width: parent.width
          }
        }

        // 3. Queued
        Column {
          width: statsGrid.cellWidth
          spacing: Style.space(2)
          Text { textFormat: Text.PlainText; text: content.tr("metric.queued"); color: content.muted; font.family: content.monoFont; font.pixelSize: Style.font.caption }
          Text {
            textFormat: Text.PlainText
            text: Model.formatAmount(content.figs.queued, Commons.I18n.formatNumber)
            color: content.figs.queued >= 0 ? content.fg : content.muted
            font.family: content.monoFont; font.pixelSize: Style.font.subtitle; font.bold: true
          }
        }

        // 4. KV Context
        Column {
          width: statsGrid.cellWidth
          spacing: Style.space(2)
          Text { textFormat: Text.PlainText; text: content.tr("metric.context"); color: content.muted; font.family: content.monoFont; font.pixelSize: Style.font.caption }
          Text {
            textFormat: Text.PlainText
            text: content.figs.context >= 0
              ? (content.figs.contextCap > 0
                ? (Model.formatAmount(content.figs.context, Commons.I18n.formatNumber) + "/" + Model.formatAmount(content.figs.contextCap, Commons.I18n.formatNumber))
                : Model.formatAmount(content.figs.context, Commons.I18n.formatNumber))
              : "—"
            color: content.figs.context >= 0 ? content.fg : content.muted
            font.family: content.monoFont; font.pixelSize: Style.font.subtitle; font.bold: true
            elide: Text.ElideRight; width: parent.width
          }
        }

        // 5. Cache reuse
        Column {
          width: statsGrid.cellWidth
          spacing: Style.space(2)
          Text { textFormat: Text.PlainText; text: content.tr("metric.cacheReuse"); color: content.muted; font.family: content.monoFont; font.pixelSize: Style.font.caption }
          Text {
            textFormat: Text.PlainText
            text: content.figs.reuse >= 0 ? (Commons.I18n.formatNumber(Math.round(content.figs.reuse), 0) + "%") : "—"
            color: content.figs.reuse >= 0 ? content.fg : content.muted
            font.family: content.monoFont; font.pixelSize: Style.font.subtitle; font.bold: true
          }
        }

        // 6. Total requests
        Column {
          width: statsGrid.cellWidth
          spacing: Style.space(2)
          Text { textFormat: Text.PlainText; text: content.tr("metric.requests"); color: content.muted; font.family: content.monoFont; font.pixelSize: Style.font.caption }
          Text {
            textFormat: Text.PlainText
            text: Model.formatAmount(content.figs.requests, Commons.I18n.formatNumber)
            color: content.figs.requests >= 0 ? content.fg : content.muted
            font.family: content.monoFont; font.pixelSize: Style.font.subtitle; font.bold: true
          }
        }
      }
    }

    // --- Inline More menu drawer ------------------------------------------
    Rectangle {
      visible: content.moreMenuOpen
      width: parent.width
      implicitHeight: visible ? moreListCol.implicitHeight + Style.space(8) : 0
      radius: Style.cornerRadius
      color: Style.hoverFill
      border.color: content.cardBorder
      border.width: Math.max(1, Style.normalBorderWidth)

      Column {
        id: moreListCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(4)
        spacing: Style.space(2)

        Repeater {
          model: content.moreRows

          delegate: Column {
            required property var modelData
            required property int index
            width: parent.width
            spacing: Style.space(2)

            PanelSeparator {
              visible: !!modelData.divider && index > 0
              width: parent.width
              foreground: content.fg
            }

            PopupMenuRow {
              width: parent.width
              text: modelData.label
              highlighted: content.listCursor === index
              enabled: !modelData.disabled
              opacity: modelData.disabled ? 0.5 : 1.0
              onTriggered: content.activateRow(modelData)
            }
          }
        }
      }
    }

    // --- Footer action buttons --------------------------------------------
    Row {
      width: parent.width
      spacing: Style.space(8)

      Button {
        width: (parent.width - moreBtn.width - Style.space(16)) / 2
        text: content.tr("action.webUi")
        bordered: true
        foreground: content.fg
        accent: Commons.Color.accent
        fontFamily: content.monoFont
        fontSize: Style.font.body
        onClicked: {
          content.host.close()
          content.host.openWebUi()
        }
      }

      Button {
        width: (parent.width - moreBtn.width - Style.space(16)) / 2
        text: content.isRunning ? content.tr("action.stop") : content.tr("action.start")
        bordered: true
        enabled: !content.busy
        opacity: enabled ? 1.0 : 0.55
        foreground: content.fg
        accent: content.isRunning ? Commons.Color.urgent : Commons.Color.accent
        fontFamily: content.monoFont
        fontSize: Style.font.body
        onClicked: {
          content.resetDrawers()
          if (content.isRunning) content.host.stopServer()
          else content.host.startServer()
        }
      }

      PanelActionButton {
        id: moreBtn
        iconText: "⋯"
        tooltipText: content.tr("action.more")
        bordered: true
        outlined: content.moreMenuOpen
        size: Style.spacing.controlHeight + Style.space(4)
        foreground: content.fg
        fontFamily: content.monoFont
        onClicked: content.toggleMoreMenu()
      }
    }
  }
}

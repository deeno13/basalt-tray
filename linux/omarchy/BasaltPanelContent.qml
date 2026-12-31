import QtQuick
import qs.Ui
import qs.Commons
import qs.Commons as Commons
import "BasaltModel.js" as Model

// Lazy-loaded popout body for Basalt Tray. Matches the Windows panel's craft
// (signature Ember/Steel/Online palette, clean single-row header with sliding
// Simple/Advanced segmented switch, floating overlay model & More popovers over
// live telemetry, 13x4 hexagonal memory meters, large display figures, and a
// calm 50/50 Web UI / More footer) while staying 100% native to Omarchy's
// KeyboardPanel, theme surfaces, fonts, RTL mirroring, and motion tokens.
Item {
  id: content

  required property var host

  property bool modelListOpen: false
  property bool moreMenuOpen: false
  property bool folderEditorOpen: false
  property int listCursor: -1

  readonly property bool lightTheme: host.lightPopup !== undefined ? !!host.lightPopup : false
  readonly property color fg: Commons.Color.popups.text
  readonly property color muted: Util.alpha(fg, lightTheme ? 0.62 : 0.58)
  readonly property color ember: host.emberColor !== undefined ? host.emberColor : (lightTheme ? "#b23c14" : "#ff7a3d")
  readonly property color steel: host.steelColor !== undefined ? host.steelColor : (lightTheme ? "#495c6f" : "#c2cad0")
  readonly property color online: host.onlineColor !== undefined ? host.onlineColor : (lightTheme ? "#586f14" : "#a3b84b")
  readonly property color cardFill: lightTheme ? Util.alpha("#ffffff", 0.85) : Util.alpha(fg, 0.045)
  readonly property color cardHoverFill: lightTheme ? Util.alpha(fg, 0.06) : Util.alpha(fg, 0.085)
  readonly property color cardBorder: Util.alpha(fg, lightTheme ? 0.11 : 0.10)
  readonly property color popoverFill: lightTheme ? "#ffffff" : Qt.lighter(Commons.Color.popups.background, 1.45)
  readonly property color popoverBorder: Util.alpha(fg, lightTheme ? 0.14 : 0.16)
  readonly property color dividerColor: Util.alpha(fg, lightTheme ? 0.10 : 0.11)
  readonly property int cardRadius: Style.cornerRadius > 0 ? Style.cornerRadius : Style.space(8)
  readonly property int innerRadius: Math.max(Style.space(4), cardRadius - Style.space(2))
  readonly property string uiFont: Style.font.family

  readonly property bool busy: host.pendingCommand !== ""
  readonly property bool isRunning: host.phase === "idle" || host.phase === "loaded"
  readonly property bool isLoaded: host.phase === "loaded"
  readonly property bool needsFolder: !host.configExists && !host.engineExists && host.phase === "stopped"
  readonly property var figs: host.figures
  readonly property bool anyPopoverOpen: modelListOpen || moreMenuOpen

  function t(key) {
    var _lang = Commons.I18n.language
    var _map = host ? host.i18nMap : null
    void _lang
    void _map
    if (host && typeof host.t === "function") {
      var val = host.t(key)
      if (typeof val === "string" && val.length > 0 && val !== key) return val
    }
    return Model.defaultString(key)
  }

  readonly property var modelRows: {
    var _lang = Commons.I18n.language
    var _map = host ? host.i18nMap : null
    void _lang
    void _map
    var list = host.configModels || []
    var rows = Model.modelRows(list, host.configBases, host.loadedModel)
    if (list.length === 0) {
      rows.push({
        kind: "empty",
        alias: "",
        label: host.configExists ? content.t("modelList.emptyConfig") : content.t("modelList.missingFolder"),
        disabled: true
      })
      rows.push({ kind: "folder", alias: "", icon: "\u{F0968}", label: content.t("action.chooseFolder") })
      if (host.configExists) {
        rows.push({ kind: "config", alias: "", icon: "\u{F0493}", label: content.t("action.openConfig") })
      }
    }
    if (isLoaded) {
      var shared = rows.some(function(row) { return row.checked && row.shared })
      rows.push({ kind: "unload", alias: host.loadedModel, icon: "\u{F01EA}",
        label: content.t(shared ? "modelList.unloadShared" : "modelList.unload"), divider: true })
    }
    return rows
  }

  readonly property var moreRows: {
    var _lang = Commons.I18n.language
    var _map = host ? host.i18nMap : null
    void _lang
    void _map
    return [
      {
        kind: isRunning ? "stop" : "start",
        icon: isRunning ? "\u{F04DB}" : "\u{F040A}",
        label: isRunning ? content.t("action.stopServer") : content.t("action.startServer"),
        disabled: busy
      },
      { kind: "config", icon: "\u{F0493}", label: content.t("action.openConfig"), divider: true },
      { kind: "logs", icon: "\u{F0770}", label: content.t("action.openLogs") },
      { kind: "folder", icon: "\u{F0968}", label: content.t("action.chooseFolder"), disabled: busy },
      { kind: "refresh", icon: "\u{F0450}", label: content.t("action.refreshNow"), divider: true }
    ]
  }

  implicitWidth: Style.space(372)
  implicitHeight: mainCol.implicitHeight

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
      Qt.callLater(revealModelRow)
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

  function revealModelRow() {
    if (!modelListOpen || listCursor < 0) return
    var item = modelRepeater.itemAt(listCursor)
    if (!item) return
    if (item.y < modelFlick.contentY) modelFlick.contentY = item.y
    else if (item.y + item.height > modelFlick.contentY + modelFlick.height)
      modelFlick.contentY = item.y + item.height - modelFlick.height
  }

  function moveListCursor(delta) {
    var rows = modelListOpen ? modelRows : (moreMenuOpen ? moreRows : null)
    if (!rows || rows.length === 0) return
    var idx = listCursor
    for (var tries = 0; tries < rows.length; tries++) {
      idx = idx < 0 ? (delta > 0 ? 0 : rows.length - 1) : (idx + delta + rows.length) % rows.length
      if (!rows[idx].disabled) {
        listCursor = idx
        if (modelListOpen) revealModelRow()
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
      if (text === "s" || text === "1") { content.resetDrawers(); content.host.setAdvancedView(false) }
      else if (text === "a" || text === "2") { content.resetDrawers(); content.host.setAdvancedView(true) }
      else if (text === "m") content.toggleModelList()
      else if (text === "w") { content.host.close(); content.host.openWebUi() }
      else if (text === "r") content.host.pollNow()
    }
  }

  property alias focusCatcher: keyCatcher

  // =========================================================================
  // Main stacked telemetry layout
  // =========================================================================
  Column {
    id: mainCol
    width: parent.width
    spacing: Style.space(10)

    // --- Header: Basalt emblem + Title + sliding Simple/Advanced pill ------
    Item {
      id: headerRow
      width: parent.width
      height: Style.space(34)

      Row {
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        spacing: Style.space(10)

        BasaltEmblem {
          size: Style.space(22)
          topColor: content.host.statusColor
          baseColor: content.fg
          anchors.verticalCenter: parent.verticalCenter
        }

        Text {
          textFormat: Text.PlainText
          text: content.t("panel.title")
          color: content.fg
          font.family: content.uiFont
          font.pixelSize: Style.font.heading
          font.bold: true
          anchors.verticalCenter: parent.verticalCenter
        }
      }

      // Segmented Simple / Advanced switch with sliding pill
      Rectangle {
        id: viewSwitch
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        width: simpleBtn.implicitWidth + advancedBtn.implicitWidth + Style.space(6)
        height: Style.space(30)
        radius: content.cardRadius
        color: content.cardFill
        border.color: content.cardBorder
        border.width: 1

        Rectangle {
          id: activePill
          y: Style.space(3)
          x: content.host.advancedView ? (Style.space(3) + simpleBtn.width) : Style.space(3)
          width: content.host.advancedView ? advancedBtn.width : simpleBtn.width
          height: parent.height - Style.space(6)
          radius: Math.max(Style.space(3), content.cardRadius - Style.space(2))
          color: content.lightTheme ? "#ffffff" : Util.alpha(content.fg, 0.14)
          border.color: content.lightTheme ? Util.alpha(content.fg, 0.12) : "transparent"
          border.width: content.lightTheme ? 1 : 0

          Behavior on x {
            NumberAnimation {
              duration: Style.duration(180)
              easing.type: Easing.Bezier
              easing.bezierCurve: Style.easeOut
            }
          }
          Behavior on width {
            NumberAnimation {
              duration: Style.duration(180)
              easing.type: Easing.Bezier
              easing.bezierCurve: Style.easeOut
            }
          }
        }

        Row {
          anchors.fill: parent
          anchors.margins: Style.space(3)

          Item {
            id: simpleBtn
            height: parent.height
            implicitWidth: Math.max(Style.space(66), simpleLabel.implicitWidth + Style.space(18))
            width: implicitWidth

            Text {
              id: simpleLabel
              anchors.centerIn: parent
              textFormat: Text.PlainText
              text: content.t("view.simple")
              font.family: content.uiFont
              font.pixelSize: Style.font.bodySmall
              font.bold: !content.host.advancedView
              color: (!content.host.advancedView || simpleMouse.containsMouse) ? content.fg : content.muted
              Behavior on color { ColorAnimation { duration: Style.duration(120); easing.type: Easing.OutCubic } }
            }

            MouseArea {
              id: simpleMouse
              anchors.fill: parent
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: {
                content.resetDrawers()
                content.host.setAdvancedView(false)
              }
            }
          }

          Item {
            id: advancedBtn
            height: parent.height
            implicitWidth: Math.max(Style.space(76), advancedLabel.implicitWidth + Style.space(18))
            width: implicitWidth

            Text {
              id: advancedLabel
              anchors.centerIn: parent
              textFormat: Text.PlainText
              text: content.t("view.advanced")
              font.family: content.uiFont
              font.pixelSize: Style.font.bodySmall
              font.bold: content.host.advancedView
              color: (content.host.advancedView || advancedMouse.containsMouse) ? content.fg : content.muted
              Behavior on color { ColorAnimation { duration: Style.duration(120); easing.type: Easing.OutCubic } }
            }

            MouseArea {
              id: advancedMouse
              anchors.fill: parent
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: {
                content.resetDrawers()
                content.host.setAdvancedView(true)
              }
            }
          }
        }
      }
    }

    // --- Dismissible error banner -----------------------------------------
    Rectangle {
      visible: content.host.errorBanner !== ""
      width: parent.width
      implicitHeight: visible ? errRow.implicitHeight + Style.space(16) : 0
      radius: content.cardRadius
      color: Util.alpha(Commons.Color.urgent, 0.14)
      border.color: Util.alpha(Commons.Color.urgent, 0.45)
      border.width: 1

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
          font.family: content.uiFont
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
      radius: content.cardRadius
      color: content.cardFill
      border.color: content.popoverBorder
      border.width: 1

      Column {
        id: folderCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(10)
        spacing: Style.space(8)

        Text {
          textFormat: Text.PlainText
          text: content.t("folder.label")
          color: content.muted
          font.family: content.uiFont
          font.pixelSize: Style.font.bodySmall
        }

        TextField {
          id: folderPathInput
          width: parent.width
          foreground: content.fg
          accent: content.ember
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
            text: content.t("folder.save")
            bordered: true
            foreground: content.fg
            accent: content.ember
            fontFamily: content.uiFont
            fontSize: Style.font.bodySmall
            onClicked: content.host.saveBasaltFolder(folderPathInput.text)
          }

          Button {
            width: (parent.width - Style.space(8)) / 2
            text: content.t("folder.cancel")
            bordered: true
            foreground: content.fg
            accent: content.ember
            fontFamily: content.uiFont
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
    Rectangle {
      id: modelSelector
      width: parent.width
      implicitHeight: Style.space(46)
      radius: content.cardRadius
      color: (selectorMouse.containsMouse || content.modelListOpen) ? content.cardHoverFill : content.cardFill
      border.color: content.modelListOpen ? Util.alpha(content.fg, 0.22) : content.cardBorder
      border.width: 1

      Behavior on color { ColorAnimation { duration: Style.duration(100); easing.type: Easing.OutCubic } }
      Behavior on border.color { ColorAnimation { duration: Style.duration(120); easing.type: Easing.OutCubic } }

      Row {
        anchors.fill: parent
        anchors.leftMargin: Style.space(14)
        anchors.rightMargin: Style.space(14)
        spacing: Style.space(10)

        Rectangle {
          id: statusDot
          width: Style.space(8)
          height: Style.space(8)
          radius: width / 2
          anchors.verticalCenter: parent.verticalCenter
          color: content.host.statusColor

          Behavior on color { ColorAnimation { duration: Style.duration(220); easing.type: Easing.OutCubic } }
        }

        Text {
          textFormat: Text.PlainText
          text: Model.selectorHeadline(
            content.host.phase,
            content.host.loadedModel,
            content.host.pendingCommand,
            content.host.pendingTarget,
            content.t
          )
          color: content.fg
          font.family: content.uiFont
          font.pixelSize: Style.font.title
          font.bold: true
          elide: Text.ElideRight
          anchors.verticalCenter: parent.verticalCenter
          width: Math.max(Style.space(60), parent.width
            - statusDot.width
            - (promptHint.visible ? promptHint.implicitWidth + Style.space(10) : 0)
            - chevronCanvas.width
            - Style.space(20))
        }

        Text {
          id: promptHint
          visible: !content.busy && !content.isLoaded
          textFormat: Text.PlainText
          text: content.needsFolder ? content.t("selector.chooseFolder") : content.t("selector.loadModel")
          color: content.ember
          font.family: content.uiFont
          font.pixelSize: Style.font.bodySmall
          font.bold: true
          anchors.verticalCenter: parent.verticalCenter
        }

        // Crisp drawn V-chevron that smoothly flips when the model list opens
        Canvas {
          id: chevronCanvas
          visible: !content.busy
          width: Style.space(14)
          height: Style.space(14)
          anchors.verticalCenter: parent.verticalCenter
          antialiasing: true
          rotation: content.modelListOpen ? 180 : 0

          Behavior on rotation {
            NumberAnimation {
              duration: Style.duration(160)
              easing.type: Easing.OutCubic
            }
          }

          property color strokeClr: content.muted
          onStrokeClrChanged: requestPaint()
          onWidthChanged: requestPaint()
          onHeightChanged: requestPaint()

          onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            ctx.strokeStyle = strokeClr
            ctx.lineWidth = Math.max(1.5, Style.spaceReal(1.6))
            ctx.lineCap = "round"
            ctx.lineJoin = "round"
            ctx.beginPath()
            ctx.moveTo(width * 0.2, height * 0.36)
            ctx.lineTo(width * 0.5, height * 0.66)
            ctx.lineTo(width * 0.8, height * 0.36)
            ctx.stroke()
          }
        }
      }

      // Animated ember busy sweep bar along the bottom edge while a command runs
      Item {
        visible: content.busy
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.leftMargin: Style.space(12)
        anchors.rightMargin: Style.space(12)
        anchors.bottomMargin: Style.space(4)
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
          color: content.ember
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

    // --- Throughput card (Decode & Prefill + optional Advanced charts) ----
    Rectangle {
      width: parent.width
      implicitHeight: throughputCol.implicitHeight + Style.space(26)
      radius: content.cardRadius
      color: content.cardFill
      border.color: content.cardBorder
      border.width: 1

      Column {
        id: throughputCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(13)
        spacing: Style.space(8)

        Row {
          width: parent.width
          spacing: Style.space(16)

          // Decode
          Column {
            width: (parent.width - Style.space(16)) / 2
            spacing: Style.space(4)

            Text {
              textFormat: Text.PlainText
              text: (content.figs.decode >= 0 && content.figs.decodeLast)
                ? content.t("metric.lastDecode")
                : content.t("metric.decode")
              color: content.muted
              font.family: content.uiFont
              font.pixelSize: Style.font.bodySmall
            }

            Row {
              spacing: Style.space(5)
              readonly property string formattedDecode: Model.formatRate(content.figs.decode, Commons.I18n.formatNumber)

              Text {
                id: decodeValueText
                textFormat: Text.PlainText
                text: parent.formattedDecode
                color: content.figs.decode >= 0 ? content.fg : content.muted
                font.family: content.uiFont
                font.pixelSize: parent.formattedDecode.length > 6 ? Style.space(24) : Style.space(32)
                font.bold: true
              }

              Text {
                textFormat: Text.PlainText
                text: "tok/s"
                color: content.muted
                font.family: content.uiFont
                font.pixelSize: Style.font.bodySmall
                anchors.baseline: decodeValueText.baseline
              }
            }

            SparklineChart {
              visible: content.host.advancedView
              width: parent.width
              height: Style.space(36)
              seriesA: content.host.decodeHistory
              colorA: content.ember
              fillA: true
            }
          }

          // Prefill
          Column {
            width: (parent.width - Style.space(16)) / 2
            spacing: Style.space(4)

            Text {
              textFormat: Text.PlainText
              text: (content.figs.prefill >= 0 && content.figs.prefillLast)
                ? content.t("metric.lastPrefill")
                : content.t("metric.prefill")
              color: content.muted
              font.family: content.uiFont
              font.pixelSize: Style.font.bodySmall
            }

            Row {
              spacing: Style.space(5)
              readonly property string formattedPrefill: Model.formatRate(content.figs.prefill, Commons.I18n.formatNumber)

              Text {
                id: prefillValueText
                textFormat: Text.PlainText
                text: parent.formattedPrefill
                color: content.figs.prefill >= 0 ? content.fg : content.muted
                font.family: content.uiFont
                font.pixelSize: parent.formattedPrefill.length > 6 ? Style.space(24) : Style.space(32)
                font.bold: true
              }

              Text {
                textFormat: Text.PlainText
                text: "tok/s"
                color: content.muted
                font.family: content.uiFont
                font.pixelSize: Style.font.bodySmall
                anchors.baseline: prefillValueText.baseline
              }
            }

            SparklineChart {
              visible: content.host.advancedView
              width: parent.width
              height: Style.space(36)
              seriesA: content.host.prefillHistory
              colorA: content.steel
              fillA: true
            }
          }
        }
      }
    }

    // --- Memory card (Hexagonal VRAM & RAM meters) ------------------------
    Rectangle {
      width: parent.width
      implicitHeight: memoryRow.implicitHeight + Style.space(24)
      radius: content.cardRadius
      color: content.cardFill
      border.color: content.cardBorder
      border.width: 1

      Row {
        id: memoryRow
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(12)
        spacing: Style.space(16)

        HexMemoryMeter {
          width: (parent.width - Style.space(16)) / 2
          host: content.host
          title: "VRAM"
          usedGib: content.figs.vramUsed
          totalGib: content.figs.vramTotal
          fillColor: content.ember
          emptyColor: Util.alpha(content.fg, content.lightTheme ? 0.13 : 0.12)
          textColor: content.fg
          mutedColor: content.muted
          fontFamily: content.uiFont
        }

        HexMemoryMeter {
          width: (parent.width - Style.space(16)) / 2
          host: content.host
          title: "RAM"
          usedGib: content.figs.ramUsed
          totalGib: content.figs.ramTotal
          fillColor: content.steel
          emptyColor: Util.alpha(content.fg, content.lightTheme ? 0.13 : 0.12)
          textColor: content.fg
          mutedColor: content.muted
          fontFamily: content.uiFont
        }
      }
    }

    // --- Advanced: GPU & CPU rolling utilization chart --------------------
    Rectangle {
      visible: content.host.advancedView
      width: parent.width
      implicitHeight: visible ? loadCol.implicitHeight + Style.space(24) : 0
      radius: content.cardRadius
      color: content.cardFill
      border.color: content.cardBorder
      border.width: 1

      Column {
        id: loadCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(12)
        spacing: Style.space(10)

        Row {
          width: parent.width
          spacing: Style.space(22)

          Row {
            spacing: Style.space(7)
            Rectangle {
              width: Style.space(8); height: Style.space(8); radius: width / 2
              anchors.verticalCenter: parent.verticalCenter
              color: content.ember
            }
            Text {
              textFormat: Text.PlainText
              text: "GPU"
              color: content.muted
              font.family: content.uiFont
              font.pixelSize: Style.font.bodySmall
              anchors.verticalCenter: parent.verticalCenter
            }
            Text {
              textFormat: Text.PlainText
              text: content.figs.gpu >= 0 ? (Commons.I18n.formatNumber(Math.round(content.figs.gpu), 0) + "%") : "—"
              color: content.fg
              font.family: content.uiFont
              font.pixelSize: Style.font.title
              font.bold: true
              anchors.verticalCenter: parent.verticalCenter
            }
          }

          Row {
            spacing: Style.space(7)
            Rectangle {
              width: Style.space(8); height: Style.space(8); radius: width / 2
              anchors.verticalCenter: parent.verticalCenter
              color: content.steel
            }
            Text {
              textFormat: Text.PlainText
              text: "CPU"
              color: content.muted
              font.family: content.uiFont
              font.pixelSize: Style.font.bodySmall
              anchors.verticalCenter: parent.verticalCenter
            }
            Text {
              textFormat: Text.PlainText
              text: content.figs.cpu >= 0 ? (Commons.I18n.formatNumber(Math.round(content.figs.cpu), 0) + "%") : "—"
              color: content.fg
              font.family: content.uiFont
              font.pixelSize: Style.font.title
              font.bold: true
              anchors.verticalCenter: parent.verticalCenter
            }
          }
        }

        SparklineChart {
          width: parent.width
          height: Style.space(60)
          seriesA: content.host.gpuHistory
          seriesB: content.host.cpuHistory
          colorA: content.ember
          colorB: content.steel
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
      implicitHeight: visible ? statsGrid.implicitHeight + Style.space(24) : 0
      radius: content.cardRadius
      color: content.cardFill
      border.color: content.cardBorder
      border.width: 1

      Grid {
        id: statsGrid
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(12)
        columns: 3
        rowSpacing: Style.space(12)
        columnSpacing: Style.space(10)

        readonly property real cellWidth: (width - columnSpacing * 2) / 3

        // 1. GPU temperature
        Column {
          width: statsGrid.cellWidth
          spacing: Style.space(3)
          Text { textFormat: Text.PlainText; text: content.t("metric.gpuTemp"); color: content.muted; font.family: content.uiFont; font.pixelSize: Style.font.caption; elide: Text.ElideRight; width: parent.width }
          Text {
            textFormat: Text.PlainText
            text: content.figs.temperature >= 0 ? (Commons.I18n.formatNumber(Math.round(content.figs.temperature), 0) + " °C") : "—"
            color: content.figs.temperature >= 0 ? content.fg : content.muted
            font.family: content.uiFont; font.pixelSize: Style.font.title; font.bold: true
          }
        }

        // 2. GPU power
        Column {
          width: statsGrid.cellWidth
          spacing: Style.space(3)
          Text { textFormat: Text.PlainText; text: content.t("metric.gpuPower"); color: content.muted; font.family: content.uiFont; font.pixelSize: Style.font.caption; elide: Text.ElideRight; width: parent.width }
          Text {
            textFormat: Text.PlainText
            text: content.figs.watts >= 0
              ? (content.figs.wattsCap > 0
                ? Model.formatTemplate(content.t("metric.powerOf"), [
                    Commons.I18n.formatNumber(Math.round(content.figs.watts), 0),
                    Commons.I18n.formatNumber(Math.round(content.figs.wattsCap), 0)
                  ])
                : Model.formatTemplate(content.t("metric.powerSolo"), [
                    Commons.I18n.formatNumber(Math.round(content.figs.watts), 0)
                  ]))
              : "—"
            color: content.figs.watts >= 0 ? content.fg : content.muted
            font.family: content.uiFont; font.pixelSize: Style.font.title; font.bold: true
            elide: Text.ElideRight; width: parent.width
          }
        }

        // 3. Queued
        Column {
          width: statsGrid.cellWidth
          spacing: Style.space(3)
          Text { textFormat: Text.PlainText; text: content.t("metric.queued"); color: content.muted; font.family: content.uiFont; font.pixelSize: Style.font.caption; elide: Text.ElideRight; width: parent.width }
          Text {
            textFormat: Text.PlainText
            text: Model.formatAmount(content.figs.queued, Commons.I18n.formatNumber)
            color: content.figs.queued >= 0 ? content.fg : content.muted
            font.family: content.uiFont; font.pixelSize: Style.font.title; font.bold: true
          }
        }

        // 4. KV Context
        Column {
          width: statsGrid.cellWidth
          spacing: Style.space(3)
          Text { textFormat: Text.PlainText; text: content.t("metric.context"); color: content.muted; font.family: content.uiFont; font.pixelSize: Style.font.caption; elide: Text.ElideRight; width: parent.width }
          Text {
            textFormat: Text.PlainText
            text: content.figs.context >= 0
              ? (content.figs.contextCap > 0
                ? Model.formatTemplate(content.t("metric.contextOf"), [
                    Model.formatAmount(content.figs.context, Commons.I18n.formatNumber),
                    Model.formatAmount(content.figs.contextCap, Commons.I18n.formatNumber)
                  ])
                : Model.formatAmount(content.figs.context, Commons.I18n.formatNumber))
              : "—"
            color: content.figs.context >= 0 ? content.fg : content.muted
            font.family: content.uiFont; font.pixelSize: Style.font.title; font.bold: true
            elide: Text.ElideRight; width: parent.width
          }
        }

        // 5. Cache reuse
        Column {
          width: statsGrid.cellWidth
          spacing: Style.space(3)
          Text { textFormat: Text.PlainText; text: content.t("metric.cacheReuse"); color: content.muted; font.family: content.uiFont; font.pixelSize: Style.font.caption; elide: Text.ElideRight; width: parent.width }
          Text {
            textFormat: Text.PlainText
            text: content.figs.reuse >= 0 ? (Commons.I18n.formatNumber(Math.round(content.figs.reuse), 0) + "%") : "—"
            color: content.figs.reuse >= 0 ? content.fg : content.muted
            font.family: content.uiFont; font.pixelSize: Style.font.title; font.bold: true
          }
        }

        // 6. Total requests
        Column {
          width: statsGrid.cellWidth
          spacing: Style.space(3)
          Text { textFormat: Text.PlainText; text: content.t("metric.requests"); color: content.muted; font.family: content.uiFont; font.pixelSize: Style.font.caption; elide: Text.ElideRight; width: parent.width }
          Text {
            textFormat: Text.PlainText
            text: Model.formatAmount(content.figs.requests, Commons.I18n.formatNumber)
            color: content.figs.requests >= 0 ? content.fg : content.muted
            font.family: content.uiFont; font.pixelSize: Style.font.title; font.bold: true
          }
        }
      }
    }

    // --- Balanced 50/50 footer: Web UI & More -----------------------------
    Row {
      id: footerRow
      width: parent.width
      spacing: Style.space(10)

      // Web UI button
      Rectangle {
        id: webBtn
        width: (parent.width - Style.space(10)) / 2
        height: Style.space(38)
        radius: content.cardRadius
        color: webMouse.containsMouse ? content.cardHoverFill : content.cardFill
        border.color: webMouse.containsMouse ? Util.alpha(content.fg, 0.20) : content.cardBorder
        border.width: 1
        scale: webMouse.pressed ? 0.985 : 1.0

        Behavior on color { ColorAnimation { duration: Style.duration(100); easing.type: Easing.OutCubic } }
        Behavior on border.color { ColorAnimation { duration: Style.duration(100); easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: Style.duration(80); easing.type: Easing.OutCubic } }

        Row {
          anchors.centerIn: parent
          spacing: Style.space(8)

          Text {
            textFormat: Text.PlainText
            text: "\u{F059F}"
            color: content.fg
            font.family: content.uiFont
            font.pixelSize: Style.font.icon
            anchors.verticalCenter: parent.verticalCenter
          }

          Text {
            textFormat: Text.PlainText
            text: content.t("action.webUi")
            color: content.fg
            font.family: content.uiFont
            font.pixelSize: Style.font.subtitle
            anchors.verticalCenter: parent.verticalCenter
          }
        }

        MouseArea {
          id: webMouse
          anchors.fill: parent
          hoverEnabled: true
          cursorShape: Qt.PointingHandCursor
          onClicked: {
            content.host.close()
            content.host.openWebUi()
          }
        }
      }

      // More menu button
      Rectangle {
        id: moreBtn
        width: (parent.width - Style.space(10)) / 2
        height: Style.space(38)
        radius: content.cardRadius
        color: (moreMouse.containsMouse || content.moreMenuOpen) ? content.cardHoverFill : content.cardFill
        border.color: (moreMouse.containsMouse || content.moreMenuOpen) ? Util.alpha(content.fg, 0.22) : content.cardBorder
        border.width: 1
        scale: moreMouse.pressed ? 0.985 : 1.0

        Behavior on color { ColorAnimation { duration: Style.duration(100); easing.type: Easing.OutCubic } }
        Behavior on border.color { ColorAnimation { duration: Style.duration(100); easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: Style.duration(80); easing.type: Easing.OutCubic } }

        Row {
          anchors.centerIn: parent
          spacing: Style.space(8)

          Text {
            textFormat: Text.PlainText
            text: "\u{F01D8}"
            color: content.fg
            font.family: content.uiFont
            font.pixelSize: Style.font.icon
            anchors.verticalCenter: parent.verticalCenter
          }

          Text {
            textFormat: Text.PlainText
            text: content.t("action.more")
            color: content.fg
            font.family: content.uiFont
            font.pixelSize: Style.font.subtitle
            anchors.verticalCenter: parent.verticalCenter
          }
        }

        MouseArea {
          id: moreMouse
          anchors.fill: parent
          hoverEnabled: true
          cursorShape: Qt.PointingHandCursor
          onClicked: content.toggleMoreMenu()
        }
      }
    }
  }

  // =========================================================================
  // Click-outside dismissal backdrop when a floating popover is open
  // =========================================================================
  MouseArea {
    visible: content.anyPopoverOpen
    anchors.fill: parent
    z: 10
    onClicked: content.resetDrawers()
  }

  // =========================================================================
  // Floating Model Switcher Popover (overlays live telemetry without jumping)
  // =========================================================================
  Item {
    id: modelPopoverWrap
    z: 20
    x: 0
    y: modelSelector.y + modelSelector.height + Style.space(6) + (content.modelListOpen ? 0 : -Style.space(6))
    width: parent.width
    height: modelPopoverCard.height
    opacity: content.modelListOpen ? 1.0 : 0.0
    visible: opacity > 0.01

    Behavior on opacity {
      NumberAnimation {
        duration: Style.duration(content.modelListOpen ? 160 : 110)
        easing.type: Easing.Bezier
        easing.bezierCurve: Style.easeOut
      }
    }
    Behavior on y {
      NumberAnimation {
        duration: Style.duration(content.modelListOpen ? 160 : 110)
        easing.type: Easing.Bezier
        easing.bezierCurve: Style.easeOut
      }
    }

    // Soft layered elevation shadow
    Rectangle {
      x: -Style.space(4); y: Style.space(4)
      width: modelPopoverCard.width + Style.space(8)
      height: modelPopoverCard.height + Style.space(6)
      radius: content.cardRadius + Style.space(3)
      color: Qt.rgba(0, 0, 0, content.lightTheme ? 0.10 : 0.34)
    }
    Rectangle {
      x: -Style.space(1); y: Style.space(2)
      width: modelPopoverCard.width + Style.space(2)
      height: modelPopoverCard.height + Style.space(2)
      radius: content.cardRadius + Style.space(1)
      color: Qt.rgba(0, 0, 0, content.lightTheme ? 0.08 : 0.24)
    }

    Rectangle {
      id: modelPopoverCard
      width: parent.width
      readonly property real maxListHeight: Math.max(Style.space(140), content.height - modelSelector.y - modelSelector.height - footerRow.height - Style.space(24))
      height: Math.min(modelListCol.implicitHeight, maxListHeight) + Style.space(12)
      radius: content.cardRadius
      color: content.popoverFill
      border.color: content.popoverBorder
      border.width: 1

      // Absorb clicks inside the popover card
      MouseArea { anchors.fill: parent }

      Flickable {
        id: modelFlick
        anchors.fill: parent
        anchors.margins: Style.space(6)
        clip: true
        contentWidth: width
        contentHeight: modelListCol.implicitHeight
        interactive: contentHeight > height
        boundsBehavior: Flickable.StopAtBounds

        Column {
          id: modelListCol
          width: parent.width
          spacing: Style.space(2)

          Repeater {
            id: modelRepeater
            model: content.modelRows

            delegate: Column {
              required property var modelData
              required property int index
              width: parent.width
              spacing: Style.space(2)

              Rectangle {
                visible: !!modelData.divider && index > 0
                width: parent.width - Style.space(16)
                height: 1
                anchors.horizontalCenter: parent.horizontalCenter
                color: content.dividerColor
              }

              Item {
                visible: !!modelData.divider && index > 0
                width: 1; height: Style.space(2)
              }

              Rectangle {
                id: mRow
                width: parent.width
                height: Style.space(36)
                radius: content.innerRadius
                readonly property bool hot: !modelData.disabled && (mRowMouse.containsMouse || content.listCursor === index)
                color: hot ? content.cardHoverFill : "transparent"

                Behavior on color { ColorAnimation { duration: Style.duration(90); easing.type: Easing.OutCubic } }

                Row {
                  anchors.fill: parent
                  anchors.leftMargin: Style.space(modelData.adapter ? 30 : 10)
                  anchors.rightMargin: Style.space(10)
                  spacing: Style.space(10)

                  // Leading icon: signature hexagon for models, Nerd Font icon for actions
                  Item {
                    width: Style.space(16)
                    height: parent.height

                    Canvas {
                      visible: modelData.kind === "model"
                      anchors.centerIn: parent
                      width: Style.space(14)
                      height: Style.space(14)
                      antialiasing: true
                      property color hexFill: modelData.checked
                        ? content.online
                        : (mRow.hot ? content.steel : Util.alpha(content.fg, content.lightTheme ? 0.25 : 0.26))
                      onHexFillChanged: requestPaint()
                      onPaint: {
                        var ctx = getContext("2d")
                        ctx.reset()
                        var cx = width / 2, cy = height / 2
                        var r = Math.min(width, height) * 0.44
                        var side = r * 0.866
                        ctx.beginPath()
                        ctx.moveTo(cx, cy - r)
                        ctx.lineTo(cx + side, cy - r * 0.5)
                        ctx.lineTo(cx + side, cy + r * 0.5)
                        ctx.lineTo(cx, cy + r)
                        ctx.lineTo(cx - side, cy + r * 0.5)
                        ctx.lineTo(cx - side, cy - r * 0.5)
                        ctx.closePath()
                        ctx.fillStyle = hexFill
                        ctx.fill()
                      }
                    }

                    Text {
                      visible: modelData.kind !== "model" && !!modelData.icon
                      anchors.centerIn: parent
                      textFormat: Text.PlainText
                      text: modelData.icon || ""
                      color: modelData.disabled ? content.muted : content.fg
                      font.family: content.uiFont
                      font.pixelSize: Style.font.icon
                    }
                  }

                  Text {
                    textFormat: Text.PlainText
                    text: modelData.label
                    color: modelData.disabled ? content.muted : content.fg
                    font.family: content.uiFont
                    font.pixelSize: Style.font.subtitle
                    font.bold: !!modelData.checked
                    elide: Text.ElideRight
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.max(0, parent.width - Style.space(26) - (checkGlyph.visible ? checkGlyph.implicitWidth + Style.space(10) : 0))
                  }

                  Text {
                    id: checkGlyph
                    visible: !!modelData.checked || !!modelData.adapter
                    textFormat: Text.PlainText
                    text: modelData.adapter ? content.t("modelList.adapter") : "\u{F012C}"
                    color: modelData.adapter ? content.muted : content.online
                    font.family: content.uiFont
                    font.pixelSize: modelData.adapter ? Style.font.bodySmall : Style.font.icon
                    anchors.verticalCenter: parent.verticalCenter
                  }
                }

                MouseArea {
                  id: mRowMouse
                  anchors.fill: parent
                  hoverEnabled: true
                  enabled: !modelData.disabled
                  cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                  onEntered: content.listCursor = index
                  onClicked: content.activateRow(modelData)
                }
              }
            }
          }
        }
      }
    }
  }

  // =========================================================================
  // Floating More Menu Popover (anchored cleanly above the footer More button)
  // =========================================================================
  Item {
    id: morePopoverWrap
    z: 20
    width: Math.min(parent.width, Style.space(256))
    x: parent.width - width
    y: footerRow.y - morePopoverCard.height - Style.space(8) + (content.moreMenuOpen ? 0 : Style.space(6))
    height: morePopoverCard.height
    opacity: content.moreMenuOpen ? 1.0 : 0.0
    visible: opacity > 0.01

    Behavior on opacity {
      NumberAnimation {
        duration: Style.duration(content.moreMenuOpen ? 160 : 110)
        easing.type: Easing.Bezier
        easing.bezierCurve: Style.easeOut
      }
    }
    Behavior on y {
      NumberAnimation {
        duration: Style.duration(content.moreMenuOpen ? 160 : 110)
        easing.type: Easing.Bezier
        easing.bezierCurve: Style.easeOut
      }
    }

    Rectangle {
      x: -Style.space(4); y: Style.space(4)
      width: morePopoverCard.width + Style.space(8)
      height: morePopoverCard.height + Style.space(6)
      radius: content.cardRadius + Style.space(3)
      color: Qt.rgba(0, 0, 0, content.lightTheme ? 0.10 : 0.34)
    }
    Rectangle {
      x: -Style.space(1); y: Style.space(2)
      width: morePopoverCard.width + Style.space(2)
      height: morePopoverCard.height + Style.space(2)
      radius: content.cardRadius + Style.space(1)
      color: Qt.rgba(0, 0, 0, content.lightTheme ? 0.08 : 0.24)
    }

    Rectangle {
      id: morePopoverCard
      width: parent.width
      height: moreListCol.implicitHeight + Style.space(12)
      radius: content.cardRadius
      color: content.popoverFill
      border.color: content.popoverBorder
      border.width: 1

      MouseArea { anchors.fill: parent }

      Column {
        id: moreListCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.space(6)
        spacing: Style.space(2)

        Repeater {
          model: content.moreRows

          delegate: Column {
            required property var modelData
            required property int index
            width: parent.width
            spacing: Style.space(2)

            Rectangle {
              visible: !!modelData.divider && index > 0
              width: parent.width - Style.space(16)
              height: 1
              anchors.horizontalCenter: parent.horizontalCenter
              color: content.dividerColor
            }

            Item {
              visible: !!modelData.divider && index > 0
              width: 1; height: Style.space(2)
            }

            Rectangle {
              id: cmdRow
              width: parent.width
              height: Style.space(34)
              radius: content.innerRadius
              readonly property bool hot: !modelData.disabled && (cmdMouse.containsMouse || content.listCursor === index)
              color: hot ? content.cardHoverFill : "transparent"
              opacity: modelData.disabled ? 0.45 : 1.0

              Behavior on color { ColorAnimation { duration: Style.duration(90); easing.type: Easing.OutCubic } }

              Row {
                anchors.fill: parent
                anchors.leftMargin: Style.space(10)
                anchors.rightMargin: Style.space(10)
                spacing: Style.space(10)

                Text {
                  width: Style.space(16)
                  horizontalAlignment: Text.AlignHCenter
                  textFormat: Text.PlainText
                  text: modelData.icon || ""
                  color: modelData.disabled ? content.muted : content.fg
                  font.family: content.uiFont
                  font.pixelSize: Style.font.icon
                  anchors.verticalCenter: parent.verticalCenter
                }

                Text {
                  textFormat: Text.PlainText
                  text: modelData.label
                  color: content.fg
                  font.family: content.uiFont
                  font.pixelSize: Style.font.subtitle
                  elide: Text.ElideRight
                  anchors.verticalCenter: parent.verticalCenter
                  width: parent.width - Style.space(26)
                }
              }

              MouseArea {
                id: cmdMouse
                anchors.fill: parent
                hoverEnabled: true
                enabled: !modelData.disabled
                cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                onEntered: content.listCursor = index
                onClicked: content.activateRow(modelData)
              }
            }
          }
        }

        // Subtle local endpoint footnote inside More menu
        Rectangle {
          width: parent.width - Style.space(16)
          height: 1
          anchors.horizontalCenter: parent.horizontalCenter
          color: content.dividerColor
        }

        Text {
          textFormat: Text.PlainText
          text: Model.sanitizePlainText("127.0.0.1:" + content.host.port, 64)
          color: content.muted
          font.family: content.uiFont
          font.pixelSize: Style.font.caption
          leftPadding: Style.space(10)
          topPadding: Style.space(4)
          bottomPadding: Style.space(2)
        }
      }
    }
  }
}

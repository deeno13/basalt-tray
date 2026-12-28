import QtQuick
import Quickshell
import Quickshell.Io
import qs.Ui
import qs.Commons
import qs.Commons as Commons
import "BasaltModel.js" as Model

// Native Omarchy 4.5 / 4.6+ bar widget & floating panel for Basalt / Basalt-Ada.
//
// - Left-click toggles the telemetry & model-switcher panel (KeyboardPanel).
// - Right-click or middle-click opens the local Basalt Web UI directly.
// - Polls 127.0.0.1:<port>/v1/models and /metrics in-process via XMLHttpRequest
//   (zero subprocesses per tick) and pauses when the bar is hidden, locked, or
//   covered by a fullscreen window while the panel is closed.
// - Delegates detached server launch and /proc-verified safe shutdown to the
//   bundled linux/basalt-ctl.py helper.
Panel {
  id: root
  moduleName: "io.github.deeno13.basalt-tray"
  ipcTarget: "io.github.deeno13.basalt-tray"

  property string fixedEdge: "end"
  property bool inTraySection: false
  property bool underFullscreen: false
  readonly property bool acceptsUnderFullscreen: true

  readonly property bool vertical: bar ? bar.vertical : false
  readonly property int barSize: bar ? bar.barSize : Style.bar.sizeHorizontal
  readonly property string barFontFamily: bar ? bar.fontFamily : Style.font.family

  // Inline shell.json widget settings
  readonly property string installRootSetting: String(setting("installRoot", "") || "").trim()
  readonly property int pollIntervalMs: Math.max(1, Math.min(30, Number(setting("pollIntervalSec", 3)) || 3)) * 1000
  readonly property string barDisplaySetting: String(setting("barDisplay", "icon") || "icon")
  property bool advancedView: String(setting("defaultView", "simple")) === "advanced"

  // Resolved installation & config state
  property string resolvedRoot: ""
  property string configPath: ""
  property int port: Model.DEFAULT_PORT
  property var configModels: []

  // Live server telemetry state
  property string phase: "checking"   // checking | stopped | unavailable | idle | loaded
  property string loadedModel: ""
  property var figures: Model.blankFigures("")
  property string pendingCommand: ""  // "" | start | stop | load | unload
  property string pendingTarget: ""
  property string errorBanner: ""

  // Rolling 40-sample history for Advanced charts
  property var decodeHistory: []
  property var prefillHistory: []
  property var gpuHistory: []
  property var cpuHistory: []

  property bool _pollInFlight: false

  readonly property string ctlScriptPath: {
    var url = String(Qt.resolvedUrl("../basalt-ctl.py"))
    return decodeURIComponent(url.replace(/^file:\/\//, ""))
  }

  readonly property color statusColor: {
    if (pendingCommand !== "") return Commons.Color.warning
    if (phase === "loaded") return Commons.Color.accent
    if (phase === "idle") return Commons.Color.warning
    return Commons.Color.muted
  }

  readonly property color barEmblemTopColor: {
    if (pendingCommand !== "") return Commons.Color.warning
    if (phase === "loaded") return Commons.Color.accent
    if (phase === "idle") return Commons.Color.warning
    return Util.alpha(root.barForeground, 0.42)
  }

  readonly property string liveTooltip: Model.tooltipText(
    phase, loadedModel, pendingCommand, pendingTarget, figures
  )

  readonly property string compactBarLabel: {
    if (vertical) return ""
    return Model.barLabel(barDisplaySetting, phase, figures)
  }

  readonly property bool pollingAllowed: {
    if (opened) return true
    if (bar && (bar.barHidden || bar.sessionLocked)) return false
    if (underFullscreen) return false
    return true
  }

  implicitWidth: barButton.implicitWidth
  implicitHeight: barButton.implicitHeight

  function setAdvancedView(next) {
    advancedView = !!next
  }

  function ctlBaseArgs() {
    var args = ["python3", ctlScriptPath]
    if (installRootSetting !== "") {
      args.push("--root")
      args.push(installRootSetting)
    }
    return args
  }

  function refreshConfig() {
    if (configProbe.running) return
    var args = ctlBaseArgs()
    args.push("config-info")
    configProbe.command = args
    configProbe.running = true
  }

  function applyConfigText(raw) {
    var parsed = Model.parseConfig(raw)
    port = parsed.port
    configModels = parsed.models
  }

  function pollNow() {
    if (_pollInFlight) return
    _pollInFlight = true
    var activePort = port
    var req = new XMLHttpRequest()
    req.timeout = 2500
    req.onreadystatechange = function() {
      if (req.readyState !== XMLHttpRequest.DONE) return
      if (req.status === 0) {
        _pollInFlight = false
        phase = "stopped"
        loadedModel = ""
        figures = Model.blankFigures("")
        return
      }
      if (req.status !== 200) {
        _pollInFlight = false
        phase = "unavailable"
        loadedModel = ""
        figures = Model.blankFigures("")
        return
      }
      var m = Model.parseModelsResponse(req.responseText)
      if (!m.ok) {
        _pollInFlight = false
        phase = "unavailable"
        loadedModel = ""
        figures = Model.blankFigures("")
        return
      }
      loadedModel = m.loaded
      phase = m.loaded ? "loaded" : "idle"
      fetchMetrics(activePort, m.loaded)
    }
    req.open("GET", "http://127.0.0.1:" + activePort + "/v1/models")
    req.send()
  }

  function fetchMetrics(activePort, loadedName) {
    var req = new XMLHttpRequest()
    req.timeout = 2500
    req.onreadystatechange = function() {
      if (req.readyState !== XMLHttpRequest.DONE) return
      _pollInFlight = false
      var nextFigs = (req.status === 200)
        ? Model.parseMetrics(req.responseText, loadedName)
        : Model.blankFigures(loadedName)
      figures = nextFigs
      decodeHistory = Model.pushSample(decodeHistory, nextFigs.ok ? nextFigs.decode : -1)
      prefillHistory = Model.pushSample(prefillHistory, nextFigs.ok ? nextFigs.prefill : -1)
      gpuHistory = Model.pushSample(gpuHistory, nextFigs.ok ? nextFigs.gpu : -1)
      cpuHistory = Model.pushSample(cpuHistory, nextFigs.ok ? nextFigs.cpu : -1)
    }
    req.open("GET", "http://127.0.0.1:" + activePort + "/metrics")
    req.send()
  }

  function runServerAction(cmd, targetAlias) {
    if (pendingCommand !== "" || actionRunner.running) return
    errorBanner = ""
    pendingCommand = cmd
    pendingTarget = targetAlias || ""
    var args = ctlBaseArgs()
    args.push(cmd)
    if (targetAlias) args.push(targetAlias)
    actionRunner.command = args
    actionRunner.running = true
  }

  function startServer() { runServerAction("start", "") }
  function stopServer() { runServerAction("stop", "") }
  function loadModel(alias) { if (alias) runServerAction("load", alias) }
  function unloadModel(alias) { if (alias) runServerAction("unload", alias) }

  function runFireAndForget(subcmd) {
    if (launcherRunner.running) return
    var args = ctlBaseArgs()
    args.push(subcmd)
    launcherRunner.command = args
    launcherRunner.running = true
  }

  function openWebUi() { runFireAndForget("open-web") }
  function openConfig() { runFireAndForget("open-config") }
  function openLogs() { runFireAndForget("open-logs") }

  onInstallRootSettingChanged: refreshConfig()
  onOpenedChanged: {
    if (opened) {
      refreshConfig()
      pollNow()
    } else if (popup.loadedContent) {
      popup.loadedContent.resetDrawers()
    }
  }
  onPollingAllowedChanged: {
    if (pollingAllowed) pollNow()
  }
  onLiveTooltipChanged: {
    if (barButton.tooltipHovered && root.bar) root.bar.showTooltip(barButton, root.liveTooltip)
  }

  Component.onCompleted: {
    refreshConfig()
    pollNow()
  }

  // Live watch on basalt_config.json once resolved so edits apply immediately
  FileView {
    id: configFile
    path: root.configPath
    watchChanges: root.configPath !== ""
    printErrors: false
    onLoaded: root.applyConfigText(text())
    onFileChanged: reload()
  }

  // Discovers install root, config path, port, and model aliases
  Process {
    id: configProbe
    stdout: StdioCollector {
      onStreamFinished: {
        try {
          var info = JSON.parse(String(text || ""))
          if (info && typeof info === "object") {
            if (typeof info.root === "string") root.resolvedRoot = info.root
            if (typeof info.configPath === "string") root.configPath = info.configPath
            if (typeof info.port === "number" && info.port > 0) root.port = info.port
            if (Array.isArray(info.models)) root.configModels = info.models
          }
        } catch (e) {}
      }
    }
  }

  // Runs start / stop / load / unload safely without blocking the shell
  Process {
    id: actionRunner
    property string _output: ""
    stdout: StdioCollector {
      onStreamFinished: actionRunner._output = String(text || "")
    }
    onExited: function(exitCode) {
      var msg = ""
      try {
        var parsed = JSON.parse(actionRunner._output || "{}")
        if (parsed && typeof parsed.message === "string") msg = parsed.message
      } catch (e) {}
      actionRunner._output = ""
      root.pendingCommand = ""
      root.pendingTarget = ""
      if (exitCode !== 0) {
        root.errorBanner = msg || "Basalt did not complete the request. Check config and logs."
      }
      root.pollNow()
    }
  }

  // Opens Web UI, config file, or logs folder via xdg-open
  Process {
    id: launcherRunner
  }

  Timer {
    id: pollTimer
    interval: root.pollIntervalMs
    repeat: true
    running: root.pollingAllowed
    onTriggered: root.pollNow()
  }

  // --- Bar trigger button -------------------------------------------------
  BarIconButton {
    id: barButton
    bar: root.bar
    foreground: root.barForeground
    fontFamily: root.barFontFamily
    labelText: root.compactBarLabel
    tooltipText: root.liveTooltip
    active: root.opened
    useActiveColor: false
    iconComponent: Component {
      BasaltEmblem {
        size: Style.bar.iconCanvas
        topColor: root.barEmblemTopColor
        baseColor: root.barForeground
      }
    }
    onPressed: function(button) {
      if (button === Qt.RightButton || button === Qt.MiddleButton) {
        root.openWebUi()
      } else if (button === Qt.LeftButton) {
        root.toggle()
      }
    }
  }

  // --- Anchored native Omarchy floating panel -----------------------------
  KeyboardPanel {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.opened
    popoutSwitching: root.popoutSwitching
    popoutSwitchClosing: root.popoutSwitchClosing
    contentWidth: Style.space(388)
    contentHeight: loadedContentHeight > 0 ? loadedContentHeight : Style.space(340)
    focusTarget: loadedContent ? loadedContent.focusCatcher : null

    content: Component {
      BasaltPanelContent {
        host: root
      }
    }
  }
}

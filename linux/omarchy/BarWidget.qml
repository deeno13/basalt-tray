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
// - Delegates detached server launch, /proc-verified safe shutdown, XDG folder
//   preferences, and native folder picking to linux/basalt-ctl.py.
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

  // Live-reloading translations following Setup > Region > Language
  Commons.Translations {
    id: i18n
    directory: Qt.resolvedUrl("i18n")
  }
  readonly property alias strings: i18n

  // Inline shell.json widget settings
  readonly property string installRootSetting: String(setting("installRoot", "") || "").trim()
  readonly property int pollIntervalMs: Math.max(1, Math.min(30, Number(setting("pollIntervalSec", 3)) || 3)) * 1000
  readonly property string barDisplaySetting: String(setting("barDisplay", "icon") || "icon")
  readonly property string defaultViewSetting: String(setting("defaultView", "auto") || "auto")
  property bool advancedView: defaultViewSetting === "advanced"
  property bool _viewInitialized: false

  // Resolved installation & config state
  property string resolvedRoot: ""
  property string rootSource: "default"
  property string configPath: ""
  property bool configExists: false
  property bool engineExists: false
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
  property bool _pickingFolder: false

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

  readonly property string liveTooltip: {
    // Touch reactive i18n properties so language switches update tooltips live.
    var _lang = Commons.I18n.language
    var _catalog = i18n.strings
    void _lang
    void _catalog
    return Model.tooltipText(
      phase,
      loadedModel,
      pendingCommand,
      pendingTarget,
      figures,
      function(key) { return i18n.t(key) },
      Commons.I18n.formatNumber
    )
  }

  readonly property string compactBarLabel: {
    if (vertical) return ""
    var _lang = Commons.I18n.language
    void _lang
    return Model.barLabel(barDisplaySetting, phase, figures, Commons.I18n.formatNumber)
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
    var val = !!next
    advancedView = val
    _viewInitialized = true
    if (defaultViewSetting === "auto" && !viewSaver.running) {
      viewSaver.command = ["python3", ctlScriptPath, "set-view", val ? "advanced" : "simple"]
      viewSaver.running = true
    }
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
      var body = String(req.responseText || "")
      if (body.length > Model.MAX_RESPONSE_CHARS) {
        _pollInFlight = false
        phase = "unavailable"
        loadedModel = ""
        figures = Model.blankFigures("")
        return
      }
      var m = Model.parseModelsResponse(body)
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
      var body = String(req.responseText || "")
      var nextFigs = (req.status === 200 && body.length <= Model.MAX_RESPONSE_CHARS)
        ? Model.parseMetrics(body, loadedName)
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

  function pickBasaltFolder() {
    if (installRootSetting !== "") {
      errorBanner = i18n.t("folder.pinnedError")
      return
    }
    if (folderPickerRunner.running) return
    errorBanner = ""
    _pickingFolder = true
    var args = ctlBaseArgs()
    args.push("pick-folder")
    folderPickerRunner.command = args
    folderPickerRunner.running = true
  }

  function saveBasaltFolder(pathText) {
    var trimmed = String(pathText || "").trim()
    if (!trimmed || folderSaveRunner.running) return
    errorBanner = ""
    folderSaveRunner.command = ["python3", ctlScriptPath, "set-root", trimmed]
    folderSaveRunner.running = true
  }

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
  onDefaultViewSettingChanged: {
    if (defaultViewSetting === "simple") advancedView = false
    else if (defaultViewSetting === "advanced") advancedView = true
  }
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

  // Discovers install root, config path, port, model aliases, and saved view
  Process {
    id: configProbe
    stdout: StdioCollector {
      onStreamFinished: {
        var raw = String(text || "")
        if (raw.length > Model.MAX_CONFIG_CHARS) return
        try {
          var info = JSON.parse(raw)
          if (info && typeof info === "object") {
            if (typeof info.root === "string") root.resolvedRoot = info.root.slice(0, 4096)
            if (typeof info.rootSource === "string") root.rootSource = info.rootSource.slice(0, 32)
            if (typeof info.configPath === "string") root.configPath = info.configPath.slice(0, 4096)
            root.configExists = !!info.configExists
            root.engineExists = !!info.engineExists
            if (typeof info.port === "number" && info.port >= 1 && info.port <= 65535) root.port = Math.floor(info.port)
            if (Array.isArray(info.models)) {
              var bounded = []
              var cap = Math.min(info.models.length, Model.MAX_MODELS)
              for (var i = 0; i < cap; i++) {
                if (typeof info.models[i] === "string" && info.models[i].length > 0 && info.models[i].length <= Model.MAX_ALIAS_LEN) {
                  bounded.push(info.models[i])
                }
              }
              root.configModels = bounded
            }
            if (!root._viewInitialized && root.defaultViewSetting === "auto" && info.hasSavedView) {
              root.advancedView = !!info.advanced
              root._viewInitialized = true
            }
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
      onStreamFinished: actionRunner._output = String(text || "").slice(0, 8192)
    }
    onExited: function(exitCode) {
      var msg = ""
      try {
        var parsed = JSON.parse(actionRunner._output || "{}")
        if (parsed && typeof parsed.message === "string") msg = Model.sanitizePlainText(parsed.message)
      } catch (e) {}
      actionRunner._output = ""
      root.pendingCommand = ""
      root.pendingTarget = ""
      if (exitCode !== 0) {
        root.errorBanner = msg || root.strings.t("error.requestFailed")
      }
      root.pollNow()
    }
  }

  // Launches a native desktop folder picker while KeyboardPanel yields focus
  Process {
    id: folderPickerRunner
    property string _output: ""
    stdout: StdioCollector {
      onStreamFinished: folderPickerRunner._output = String(text || "").slice(0, 8192)
    }
    onExited: function(exitCode) {
      root._pickingFolder = false
      var payload = {}
      try { payload = JSON.parse(folderPickerRunner._output || "{}") } catch (e) {}
      folderPickerRunner._output = ""
      if (exitCode === 3 || payload.status === "no-picker") {
        if (popup.loadedContent) popup.loadedContent.openFolderEditor(root.resolvedRoot)
        return
      }
      if (payload.status === "selected") {
        if (payload.warning) root.errorBanner = Model.sanitizePlainText(payload.warning)
        root.refreshConfig()
        root.pollNow()
      } else if (payload.status === "error" && payload.message) {
        root.errorBanner = Model.sanitizePlainText(payload.message)
      }
    }
  }

  // Saves a manually entered Basalt folder path from the inline fallback editor
  Process {
    id: folderSaveRunner
    property string _output: ""
    stdout: StdioCollector {
      onStreamFinished: folderSaveRunner._output = String(text || "").slice(0, 8192)
    }
    onExited: function(exitCode) {
      var payload = {}
      try { payload = JSON.parse(folderSaveRunner._output || "{}") } catch (e) {}
      folderSaveRunner._output = ""
      if (exitCode === 0 && payload.status === "selected") {
        if (popup.loadedContent) popup.loadedContent.folderEditorOpen = false
        if (payload.warning) root.errorBanner = Model.sanitizePlainText(payload.warning)
        root.refreshConfig()
        root.pollNow()
      } else {
        root.errorBanner = Model.sanitizePlainText(payload.message) || root.strings.t("error.saveFolderFailed")
      }
    }
  }

  // Persists Simple/Advanced toggle in XDG config
  Process {
    id: viewSaver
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
    yielding: root._pickingFolder
    popoutSwitching: root.popoutSwitching
    popoutSwitchClosing: root.popoutSwitchClosing
    contentWidth: popup.fittedContentWidth(Style.space(388))
    contentHeight: popup.fittedContentHeight(popup.loadedContentHeight > 0 ? popup.loadedContentHeight : Style.space(340))
    focusTarget: loadedContent ? loadedContent.focusCatcher : null

    content: Component {
      BasaltPanelContent {
        host: root
      }
    }
  }
}

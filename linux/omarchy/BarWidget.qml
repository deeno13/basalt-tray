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
// - Polls 127.0.0.1:<port>/v1/models and /metrics via linux/basalt-ctl.py with
//   streaming response size caps and per-request deadlines (pauses when the bar
//   is hidden, locked, or covered by a fullscreen window while the panel is closed).
// - Delegates detached server launch, /proc-verified safe shutdown, bounded
//   model actions, XDG folder preferences, and native folder picking to
//   linux/basalt-ctl.py with shell-side watchdog deadlines.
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

  // Live-reloading translations following Setup > Region > Language.
  // Every lookup passes an embedded English fallback from BasaltModel.js so raw
  // i18n keys can never surface on screen even mid-reload or after a git update.
  Commons.Translations {
    id: i18n
    directory: Qt.resolvedUrl("i18n")
  }
  readonly property alias strings: i18n
  readonly property var i18nMap: i18n.strings

  function t(key) {
    var fallback = Model.defaultString(key)
    // Read reactive map so bindings re-evaluate when the catalog loads or swaps.
    var map = root.i18nMap
    if (map && typeof map[key] === "string" && map[key].length > 0) return map[key]
    return i18n.t(key, fallback)
  }

  // Signature Basalt semantic palette calibrated to dark vs light Omarchy
  // surfaces so status and telemetry stay unmistakable on every theme
  // (including monochrome themes) while panel chrome follows Omarchy natively.
  readonly property bool lightBar: (Commons.Color.bar.background.r * 0.299
    + Commons.Color.bar.background.g * 0.587
    + Commons.Color.bar.background.b * 0.114) > 0.5
  readonly property bool lightPopup: (Commons.Color.popups.background.r * 0.299
    + Commons.Color.popups.background.g * 0.587
    + Commons.Color.popups.background.b * 0.114) > 0.5

  readonly property color emberColor: lightPopup ? "#b23c14" : "#ff7a3d"
  readonly property color steelColor: lightPopup ? "#495c6f" : "#c2cad0"
  readonly property color onlineColor: lightPopup ? "#586f14" : "#a3b84b"
  readonly property color busyColor: lightPopup ? "#935f08" : "#e9c341"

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
  property var configBases: ({})

  // Live server telemetry state
  property string phase: "checking"   // checking | stopped | unavailable | idle | loaded
  property string loadedModel: ""
  property var figures: Model.blankFigures("")
  property string pendingCommand: ""  // "" | start | stop | load | unload
  property string pendingTarget: ""
  property string errorBanner: ""
  property bool _webErrorActive: false
  onErrorBannerChanged: _webErrorActive = false

  // Rolling 40-sample history for Advanced charts
  property var decodeHistory: []
  property var prefillHistory: []
  property var gpuHistory: []
  property var cpuHistory: []

  property bool _pollInFlight: false
  property bool _pollErrorActive: false
  property bool _pickingFolder: false

  readonly property string ctlScriptPath: {
    var url = String(Qt.resolvedUrl("../basalt-ctl.py"))
    return decodeURIComponent(url.replace(/^file:\/\//, ""))
  }

  readonly property color statusColor: {
    if (pendingCommand !== "") return busyColor
    if (phase === "loaded") return onlineColor
    if (phase === "idle") return emberColor
    return Commons.Color.muted
  }

  readonly property color barEmblemTopColor: {
    if (pendingCommand !== "") return lightBar ? "#935f08" : "#e9c341"
    if (phase === "loaded") return lightBar ? "#586f14" : "#a3b84b"
    if (phase === "idle") return lightBar ? "#b23c14" : "#ff7a3d"
    return Util.alpha(root.barForeground, 0.38)
  }

  readonly property string liveTooltip: {
    var _lang = Commons.I18n.language
    var _map = root.i18nMap
    void _lang
    void _map
    return Model.tooltipText(
      phase,
      loadedModel,
      pendingCommand,
      pendingTarget,
      figures,
      function(key) { return root.t(key) },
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
    configBases = parsed.modelBases || {}
  }

  function pollNow() {
    if (_pollInFlight || statusPoller.running) return
    _pollInFlight = true
    statusPoller._output = ""
    statusPoller._oversize = false
    statusPoller._timedOut = false
    var args = ctlBaseArgs()
    args.push("status")
    statusPoller.command = args
    statusPoller.running = true
    pollDeadlineTimer.restart()
  }

  function runServerAction(cmd, targetAlias) {
    if (pendingCommand !== "" || actionRunner.running) return
    _pollErrorActive = false
    errorBanner = ""
    pendingCommand = cmd
    pendingTarget = targetAlias || ""
    actionRunner._output = ""
    actionRunner._timedOut = false
    var args = ctlBaseArgs()
    args.push(cmd)
    if (targetAlias) args.push("--", targetAlias)
    actionRunner.command = args
    actionRunner.running = true
    actionDeadlineTimer.interval = Model.actionDeadlineMs(cmd)
    actionDeadlineTimer.restart()
  }

  function startServer() { runServerAction("start", "") }
  function stopServer() { runServerAction("stop", "") }
  function loadModel(alias) { if (alias) runServerAction("load", alias) }
  function unloadModel(alias) { if (alias) runServerAction("unload", alias) }

  function pickBasaltFolder() {
    if (installRootSetting !== "") {
      errorBanner = root.t("folder.pinnedError")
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
      if (Object.keys(i18n.strings || {}).length === 0 && i18n.englishFile) {
        i18n.englishFile.reread()
      }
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
              var bases = Object.create(null)
              var cap = Math.min(info.models.length, Model.MAX_MODELS)
              for (var i = 0; i < cap; i++) {
                if (typeof info.models[i] === "string" && info.models[i].length > 0 && info.models[i].length <= Model.MAX_ALIAS_LEN) {
                  bounded.push(info.models[i])
                  var base = info.modelBases && info.modelBases[info.models[i]]
                  if (typeof base === "string" && base.length > 0 && base.length <= Model.MAX_ALIAS_LEN) {
                    bases[info.models[i]] = base
                  }
                }
              }
              root.configModels = bounded
              root.configBases = bases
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

  // Polls /v1/models and /metrics with streaming size limits and deadline caps
  Process {
    id: statusPoller
    property string _output: ""
    property bool _oversize: false
    property bool _timedOut: false
    stdout: StdioCollector {
      onStreamFinished: {
        var raw = String(text || "")
        if (raw.length > Model.MAX_STATUS_CHARS) {
          statusPoller._oversize = true
          statusPoller._output = ""
        } else {
          statusPoller._output = raw
        }
      }
    }
    onExited: function(exitCode) {
      pollDeadlineTimer.stop()
      pollKillTimer.stop()
      if (statusPoller._timedOut) {
        statusPoller._timedOut = false
        statusPoller._output = ""
        return
      }
      root._pollInFlight = false
      var raw = statusPoller._output
      var oversize = statusPoller._oversize
      statusPoller._output = ""
      statusPoller._oversize = false
      if (oversize) {
        root.phase = "unavailable"
        root.loadedModel = ""
        root.figures = Model.blankFigures("")
        root._pollErrorActive = true
        root.errorBanner = root.t("error.responseTooLarge")
        return
      }
      var parsed = Model.parseStatusPayload(raw)
      if (!parsed.ok) {
        root.phase = "unavailable"
        root.loadedModel = ""
        root.figures = Model.blankFigures("")
        if (parsed.errorKey) {
          root._pollErrorActive = true
          root.errorBanner = root.t(parsed.errorKey)
        } else if (exitCode !== 0) {
          root._pollErrorActive = true
          root.errorBanner = root.t("error.requestFailed")
        }
        return
      }
      if (parsed.port > 0) root.port = parsed.port
      root.phase = parsed.phase
      root.loadedModel = parsed.loaded
      root.figures = parsed.figures
      if (parsed.phase === "idle" || parsed.phase === "loaded") {
        root.decodeHistory = Model.pushSample(
          root.decodeHistory,
          Model.liveSpeedSample(parsed.figures, parsed.figures.decode, parsed.figures.decodeLast)
        )
        root.prefillHistory = Model.pushSample(
          root.prefillHistory,
          Model.liveSpeedSample(parsed.figures, parsed.figures.prefill, parsed.figures.prefillLast)
        )
        root.gpuHistory = Model.pushSample(root.gpuHistory, parsed.figures.ok ? parsed.figures.gpu : -1)
        root.cpuHistory = Model.pushSample(root.cpuHistory, parsed.figures.ok ? parsed.figures.cpu : -1)
      }
      if (parsed.message) {
        root._pollErrorActive = true
        root.errorBanner = parsed.message
      } else if (parsed.errorKey) {
        root._pollErrorActive = true
        root.errorBanner = root.t(parsed.errorKey)
      } else if (root._pollErrorActive) {
        root._pollErrorActive = false
        root.errorBanner = ""
      }
    }
  }

  Timer {
    id: pollDeadlineTimer
    interval: Model.POLL_DEADLINE_MS
    repeat: false
    onTriggered: {
      if (!statusPoller.running && !root._pollInFlight) return
      statusPoller._timedOut = true
      statusPoller._output = ""
      if (statusPoller.running) {
        statusPoller.running = false
        pollKillTimer.restart()
      }
      root._pollInFlight = false
      root.phase = "unavailable"
      root.loadedModel = ""
      root.figures = Model.blankFigures("")
      root._pollErrorActive = true
      root.errorBanner = root.t("error.pollTimedOut")
    }
  }

  Timer {
    id: pollKillTimer
    interval: 1500
    repeat: false
    onTriggered: {
      if (statusPoller.running) statusPoller.signal(9)
    }
  }

  // Runs start / stop / load / unload safely with an overall watchdog deadline
  Process {
    id: actionRunner
    property string _output: ""
    property bool _timedOut: false
    stdout: StdioCollector {
      onStreamFinished: actionRunner._output = String(text || "").slice(0, 8192)
    }
    onExited: function(exitCode) {
      actionDeadlineTimer.stop()
      actionKillTimer.stop()
      if (actionRunner._timedOut) {
        actionRunner._timedOut = false
        actionRunner._output = ""
        root.pendingCommand = ""
        root.pendingTarget = ""
        root.pollNow()
        return
      }
      var msg = ""
      try {
        var parsed = JSON.parse(actionRunner._output || "{}")
        if (parsed && typeof parsed.message === "string") msg = Model.sanitizePlainText(parsed.message)
      } catch (e) {}
      actionRunner._output = ""
      root.pendingCommand = ""
      root.pendingTarget = ""
      if (exitCode !== 0) {
        root._pollErrorActive = false
        root.errorBanner = msg || root.t("error.requestFailed")
      }
      root.pollNow()
    }
  }

  Timer {
    id: actionDeadlineTimer
    interval: Model.DEFAULT_ACTION_DEADLINE_MS
    repeat: false
    onTriggered: {
      if (!actionRunner.running && root.pendingCommand === "") return
      actionRunner._timedOut = true
      actionRunner._output = ""
      if (actionRunner.running) {
        actionRunner.running = false
        actionKillTimer.restart()
      }
      root.pendingCommand = ""
      root.pendingTarget = ""
      root._pollErrorActive = false
      root.errorBanner = root.t("error.actionTimedOut")
      root.pollNow()
    }
  }

  Timer {
    id: actionKillTimer
    interval: 1500
    repeat: false
    onTriggered: {
      if (actionRunner.running) actionRunner.signal(9)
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
        root.errorBanner = Model.sanitizePlainText(payload.message) || root.t("error.saveFolderFailed")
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
    property string _output: ""
    stdout: StdioCollector {
      onStreamFinished: launcherRunner._output = String(text || "").slice(0, 8192)
    }
    onExited: function(exitCode) {
      var cmd = launcherRunner.command[launcherRunner.command.length - 1]
      var warning = Model.webUiWarning(cmd, exitCode, launcherRunner._output, root._webErrorActive)
      launcherRunner._output = ""
      if (warning === null) return
      root._pollErrorActive = false
      root.errorBanner = warning
      root._webErrorActive = warning !== ""
      if (warning && !root.opened) root.toggle()
    }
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
    contentWidth: popup.fittedContentWidth(Style.space(400))
    contentHeight: popup.fittedContentHeight(popup.loadedContentHeight > 0 ? popup.loadedContentHeight : Style.space(360))
    focusTarget: loadedContent ? loadedContent.focusCatcher : null

    content: Component {
      BasaltPanelContent {
        host: root
      }
    }
  }
}

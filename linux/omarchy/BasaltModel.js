.pragma library

// Pure telemetry, config, safety, i18n fallback, and formatting logic for the
// Omarchy Basalt Tray plugin. Mirrors server.blood, state.blood, and panel.h
// so Windows and Linux show identical readings, polish, and state transitions.

var GIB = 1073741824.0
var DEFAULT_PORT = 8080
var HISTORY_LIMIT = 41

// Bounds for untrusted local HTTP/file/IPC inputs.
var MAX_RESPONSE_CHARS = 4 * 1024 * 1024
var MAX_STATUS_CHARS = 16 * 1024
var MAX_CONFIG_CHARS = 1 * 1024 * 1024
var MAX_MODELS = 128
var MAX_GPUS = 32
var MAX_REQUESTS = 1000
var MAX_ALIAS_LEN = 160
var MAX_ERROR_LEN = 320

// Result codes mirrored from linux/basalt-ctl.py.
var CODE_OK = 0
var CODE_UNREACHABLE = 1
var CODE_REFUSED = 2
var CODE_OVERSIZE = 13
var CODE_TIMED_OUT = 14
var CODE_API_ONLY = 15

// Watchdog deadlines (ms) slightly above linux/basalt-ctl.py internal deadlines
// so the helper reports structured errors first while the shell never hangs.
var POLL_DEADLINE_MS = 7000
var DEFAULT_ACTION_DEADLINE_MS = 60000
var ACTION_DEADLINES_MS = {
  start: 95000,
  stop: 50000,
  load: 185000,
  unload: 35000
}

// Complete English fallback table matching linux/omarchy/i18n/en.json.
// Guarantees raw i18n keys can never render on screen even if a catalog file
// is mid-reload, replaced during git checkout, or unavailable.
var DEFAULT_STRINGS = {
  "panel.title": "Basalt Tray",
  "view.simple": "Simple",
  "view.advanced": "Advanced",
  "phase.checking": "Checking",
  "phase.stopped": "Stopped",
  "phase.unavailable": "Unavailable",
  "phase.idle": "Idle",
  "phase.loaded": "Loaded",
  "status.loadingModel": "Loading %1",
  "status.loadingGeneric": "Loading model...",
  "status.unloading": "Unloading model...",
  "status.starting": "Starting server...",
  "status.stopping": "Stopping server...",
  "status.checking": "Checking server...",
  "status.stopped": "Server stopped",
  "status.unavailable": "Server unavailable",
  "status.idle": "Idle (no model loaded)",
  "status.loaded": "Loaded: %1",
  "selector.noModel": "No model loaded",
  "selector.chooseFolder": "Choose folder",
  "selector.loadModel": "Load model",
  "modelList.emptyConfig": "No models in basalt_config.json",
  "modelList.missingFolder": "Basalt folder not found",
  "modelList.unload": "Unload model",
  "modelList.adapter": "Adapter",
  "modelList.unloadShared": "Unload shared engine",
  "action.startServer": "Start server",
  "action.stopServer": "Stop server",
  "action.openConfig": "Open config",
  "action.openLogs": "Open logs folder",
  "action.chooseFolder": "Choose Basalt folder…",
  "action.refreshNow": "Refresh now",
  "action.webUi": "Web UI",
  "action.more": "More",
  "folder.label": "Basalt installation folder",
  "folder.save": "Save folder",
  "folder.cancel": "Cancel",
  "folder.pinnedError": "Basalt folder is pinned in shell.json (installRoot). Clear it there to pick a folder from the panel.",
  "error.requestFailed": "Basalt did not complete the request. Check config and logs.",
  "error.saveFolderFailed": "Could not save Basalt folder.",
  "error.responseTooLarge": "Basalt returned an oversized response. Check the configured port and server.",
  "error.actionTimedOut": "Basalt took too long to respond. Controls were unlocked; check the server logs.",
  "error.pollTimedOut": "Timed out reading Basalt status. Check the configured port and server.",
  "metric.decode": "Decode",
  "metric.lastDecode": "Last decode",
  "metric.prefill": "Prefill",
  "metric.lastPrefill": "Last prefill",
  "metric.memoryOf": "%1 of %2 GiB",
  "metric.noReading": "No reading",
  "metric.gpuTemp": "GPU temperature",
  "metric.gpuPower": "GPU power",
  "metric.powerOf": "%1 of %2 W",
  "metric.powerSolo": "%1 W",
  "metric.queued": "Queued",
  "metric.context": "Context",
  "metric.contextOf": "%1 of %2",
  "metric.cacheReuse": "Cache reuse",
  "metric.requests": "Requests",
  "tooltip.base": "Basalt | %1",
  "tooltip.metrics": "%1 | VRAM %2/%3 GiB | RAM %4/%5 GiB | %6 tok/s"
}

function defaultString(key) {
  return DEFAULT_STRINGS[key] !== undefined ? DEFAULT_STRINGS[key] : String(key || "")
}

function tr(translateFn, key) {
  var fallback = defaultString(key)
  if (typeof translateFn === "function") {
    var val = translateFn(key, fallback)
    if (typeof val === "string" && val.length > 0 && val !== key) return val
  }
  return fallback
}

// Single-pass %1..%9 substitution so inserted text containing %2 is untouched.
function formatTemplate(template, args) {
  var list = args || []
  return String(template || "").replace(/%([1-9])/g, function(token, idxStr) {
    var idx = Number(idxStr) - 1
    return idx >= 0 && idx < list.length && list[idx] !== undefined ? String(list[idx]) : token
  })
}

// Neutralize control characters and markup-shaped text before passing dynamic
// strings to any Omarchy-owned component (tooltips, menu rows, headers).
// Inserting a zero-width space after "<" breaks Qt's Text.AutoText / rich-text
// tag detection (e.g. `<img src="...">`, `<b>`) without escaping visible text
// into `&lt;` inside Text.PlainText sinks.
function sanitizePlainText(value, maxLen) {
  var limit = (typeof maxLen === "number" && maxLen > 0) ? Math.floor(maxLen) : MAX_ERROR_LEN
  var s = String(value === undefined || value === null ? "" : value)
  s = s.replace(/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/g, "")
  s = s.replace(/[\r\n\t]+/g, " ").replace(/ {2,}/g, " ").trim()
  if (s.length > limit) {
    s = s.slice(0, Math.max(1, limit - 1)) + "…"
  }
  s = s.replace(/</g, "<\u200B")
  return s
}

// null leaves the current banner alone. Only a successful retry clears our warning.
function webUiWarning(cmd, exitCode, output, active) {
  if (cmd !== "open-web") return null
  if (exitCode === 0) return active ? "" : null
  if (exitCode !== CODE_API_ONLY) return null
  try {
    var message = JSON.parse(output).message
    return typeof message === "string" ? sanitizePlainText(message) || null : null
  } catch (e) {
    return null
  }
}

function stripJsonComments(text) {
  var s = String(text || "")
  var out = ""
  var inString = false
  var escaped = false
  for (var i = 0; i < s.length; i++) {
    var ch = s.charAt(i)
    if (inString) {
      out += ch
      if (escaped) escaped = false
      else if (ch === "\\") escaped = true
      else if (ch === "\"") inString = false
      continue
    }
    if (ch === "\"") {
      inString = true
      out += ch
      continue
    }
    if (ch === "/" && i + 1 < s.length && s.charAt(i + 1) === "/") {
      i += 2
      while (i < s.length && s.charAt(i) !== "\n") i++
      if (i < s.length) out += "\n"
      continue
    }
    out += ch
  }
  return out
}

function parseConfig(text) {
  if (typeof text !== "string" || !text.trim() || text.length > MAX_CONFIG_CHARS) {
    return { port: DEFAULT_PORT, models: [] }
  }
  try {
    var cfg = JSON.parse(stripJsonComments(text.replace(/^\uFEFF/, "")))
    if (!cfg || typeof cfg !== "object") return { port: DEFAULT_PORT, models: [] }
    var port = DEFAULT_PORT
    if (cfg.server && typeof cfg.server === "object") {
      for (var key in cfg.server) {
        if (key.trim().toLowerCase().replace(/^--/, "") !== "port") continue
        var p = cfg.server[key]
        if (typeof p === "string" && /^\d+$/.test(p.trim())) p = Number(p)
        if (typeof p === "number" && Math.floor(p) === p && p >= 1 && p <= 65535) port = p
        break
      }
    }
    var models = []
    var bases = Object.create(null)
    if (Array.isArray(cfg.models)) {
      var cap = Math.min(cfg.models.length, MAX_MODELS)
      for (var i = 0; i < cap; i++) {
        var entry = cfg.models[i]
        if (entry && typeof entry === "object" && typeof entry.alias === "string" && entry.alias.length > 0 && entry.alias.length <= MAX_ALIAS_LEN) {
          models.push(entry.alias)
          if (typeof entry.base === "string" && entry.base.length > 0 && entry.base.length <= MAX_ALIAS_LEN) {
            bases[entry.alias] = entry.base
          }
        }
      }
    }
    return { port: port, models: models, modelBases: bases }
  } catch (e) {
    return { port: DEFAULT_PORT, models: [] }
  }
}

// Keep the original alias for load commands. Only the label is display text.
function modelRows(aliases, bases, loaded) {
  var groups = new Map()
  for (var i = 0; i < aliases.length; i++) {
    var name = aliases[i]
    if (!bases || typeof bases[name] !== "string" || !bases[name]) groups.set(name, [])
  }
  var rows = []
  for (var j = 0; j < aliases.length; j++) {
    var alias = aliases[j]
    var parent = bases && groups.get(bases[alias])
    var row = {
      kind: "model", alias: alias, label: sanitizePlainText(alias, MAX_ALIAS_LEN),
      adapter: !!parent, checked: !parent && alias === loaded
    }
    if (parent) parent.push(row)
    else rows.push(row)
  }
  var result = []
  for (var k = 0; k < rows.length; k++) {
    var base = rows[k]
    result.push(base)
    var children = groups.get(base.alias)
    if (children && children.length) {
      for (var n = 0; n < children.length; n++) result.push(children[n])
      groups.delete(base.alias)
    }
  }
  return result
}

function actionDeadlineMs(cmd) {
  var key = String(cmd || "")
  var ms = ACTION_DEADLINES_MS[key]
  return (typeof ms === "number" && ms > 0) ? ms : DEFAULT_ACTION_DEADLINE_MS
}

function figuresFromCtl(raw, loadedName) {
  if (!raw || typeof raw !== "object" || !raw.ok) {
    return blankFigures(loadedName)
  }
  var vramUsedBytes = uintVal(raw.vram_used)
  var vramTotalBytes = uintVal(raw.vram_total)
  var ramUsedBytes = uintVal(raw.ram_used)
  var ramTotalBytes = uintVal(raw.ram_total)
  return {
    name: loadedName || "",
    ok: true,
    vramUsed: vramUsedBytes >= 0 ? vramUsedBytes / GIB : -1,
    vramTotal: vramTotalBytes >= 0 ? vramTotalBytes / GIB : -1,
    ramUsed: ramUsedBytes >= 0 ? ramUsedBytes / GIB : -1,
    ramTotal: ramTotalBytes >= 0 ? ramTotalBytes / GIB : -1,
    decode: numVal(raw.decode),
    prefill: numVal(raw.prefill),
    gpu: numVal(raw.gpu),
    cpu: numVal(raw.cpu),
    temperature: numVal(raw.temperature),
    watts: numVal(raw.watts),
    wattsCap: numVal(raw.watts_cap),
    queued: uintVal(raw.queued),
    decodeLast: !!raw.decode_last,
    prefillLast: !!raw.prefill_last,
    context: uintVal(raw.context),
    contextCap: uintVal(raw.context_cap),
    reuse: numVal(raw.reuse),
    requests: uintVal(raw.requests)
  }
}

function parseStatusPayload(text) {
  if (typeof text !== "string" || text.length === 0) {
    return { ok: false, phase: "unavailable", loaded: "", figures: blankFigures(""), port: 0, message: "", errorKey: "" }
  }
  if (text.length > MAX_STATUS_CHARS) {
    return {
      ok: false,
      phase: "unavailable",
      loaded: "",
      figures: blankFigures(""),
      port: 0,
      message: "",
      errorKey: "error.responseTooLarge"
    }
  }
  try {
    var data = JSON.parse(text)
    if (!data || typeof data !== "object") {
      return { ok: false, phase: "unavailable", loaded: "", figures: blankFigures(""), port: 0, message: "", errorKey: "" }
    }
    var rawPhase = String(data.phase || "unavailable")
    var phase = (rawPhase === "stopped" || rawPhase === "unavailable" || rawPhase === "idle" || rawPhase === "loaded")
      ? rawPhase
      : "unavailable"
    var loaded = (typeof data.loaded === "string" && data.loaded.length <= MAX_ALIAS_LEN) ? data.loaded : ""
    if (phase !== "loaded") loaded = ""
    var port = (typeof data.port === "number" && Math.floor(data.port) === data.port && data.port >= 1 && data.port <= 65535)
      ? data.port
      : 0
    var code = (typeof data.code === "number") ? data.code : CODE_REFUSED
    var metricsCode = (typeof data.metrics_code === "number") ? data.metrics_code : CODE_OK
    var msg = (typeof data.message === "string" && data.message.trim().length > 0)
      ? sanitizePlainText(data.message, MAX_ERROR_LEN)
      : ""
    var errorKey = ""
    if (code === CODE_OVERSIZE || metricsCode === CODE_OVERSIZE) {
      errorKey = "error.responseTooLarge"
    } else if (code === CODE_TIMED_OUT || metricsCode === CODE_TIMED_OUT) {
      errorKey = "error.pollTimedOut"
    }
    var figs = (phase === "idle" || phase === "loaded")
      ? figuresFromCtl(data.figures, loaded)
      : blankFigures("")
    // The running engine can still be shared after an edit to the config.
    figs.shared = loaded !== "" && data.shared === true
    return {
      ok: true,
      code: code,
      metricsCode: metricsCode,
      phase: phase,
      loaded: loaded,
      figures: figs,
      port: port,
      message: msg,
      errorKey: errorKey
    }
  } catch (e) {
    return { ok: false, phase: "unavailable", loaded: "", figures: blankFigures(""), port: 0, message: "", errorKey: "" }
  }
}

function parseModelsResponse(text) {
  if (typeof text !== "string" || text.length === 0 || text.length > MAX_RESPONSE_CHARS) {
    return { ok: false, loaded: "", loading: false }
  }
  try {
    var parsed = JSON.parse(text)
    if (!parsed || typeof parsed !== "object" || !Array.isArray(parsed.data) || parsed.data.length === 0 || parsed.data.length > MAX_MODELS) {
      return { ok: false, loaded: "", loading: false }
    }
    var loaded = ""
    var parent = ""
    var bases = new Set()
    var loading = false
    for (var i = 0; i < parsed.data.length; i++) {
      var row = parsed.data[i]
      if (!row || typeof row !== "object" || row.owned_by !== "basalt") {
        return { ok: false, loaded: "", loading: false }
      }
      if (!row.status || typeof row.status.value !== "string" || typeof row.id !== "string" || row.id.length > MAX_ALIAS_LEN) {
        return { ok: false, loaded: "", loading: false }
      }
      if (!row.parent) bases.add(row.id)
      if (row.status.value === "loaded" && !loaded) {
        loaded = row.id
        parent = row.parent
      }
      if (row.status.value === "loading") loading = true
    }
    return { ok: true, loaded: parent && bases.has(parent) ? parent : loaded, loading: loading }
  } catch (e) {
    return { ok: false, loaded: "", loading: false }
  }
}

function blankFigures(name) {
  return {
    name: name || "",
    ok: false,
    vramUsed: -1,
    vramTotal: -1,
    ramUsed: -1,
    ramTotal: -1,
    decode: -1,
    prefill: -1,
    gpu: -1,
    cpu: -1,
    temperature: -1,
    watts: -1,
    wattsCap: -1,
    queued: -1,
    decodeLast: false,
    prefillLast: false,
    context: -1,
    contextCap: -1,
    reuse: -1,
    requests: -1
  }
}

function numVal(v) {
  return (typeof v === "number" && isFinite(v)) ? v : -1
}

function uintVal(v) {
  return (typeof v === "number" && isFinite(v) && v >= 0) ? v : -1
}

function parseMetrics(text, loadedName) {
  if (typeof text !== "string" || text.length === 0 || text.length > MAX_RESPONSE_CHARS) {
    return blankFigures(loadedName)
  }
  try {
    var data = JSON.parse(text)
    if (!data || typeof data !== "object" || !data.live || !data.hardware || !Array.isArray(data.hardware.gpus)) {
      return blankFigures(loadedName)
    }
    var live = data.live
    var hw = data.hardware
    var gpus = hw.gpus
    var used = 0
    var total = 0
    var cards = 0
    var gpuMax = -1
    var tempMax = -1
    var watts = -1
    var wattsCap = -1

    var gpuCount = Math.min(gpus.length, MAX_GPUS)
    for (var i = 0; i < gpuCount; i++) {
      var g = gpus[i]
      if (!g || typeof g !== "object") continue
      var mu = uintVal(g.mem_used)
      var mt = uintVal(g.mem_total)
      if (mu >= 0) used += mu
      if (mt >= 0) total += mt
      var util = numVal(g.util)
      if (util >= 0 && util > gpuMax) gpuMax = util
      var temp = numVal(g.temp)
      if (temp >= 0 && temp > tempMax) tempMax = temp
      var power = numVal(g.power)
      if (power >= 0) watts = (watts < 0 ? 0 : watts) + power
      var limit = numVal(g.power_limit)
      if (limit >= 0) wattsCap = (wattsCap < 0 ? 0 : wattsCap) + limit
      cards++
    }

    var reqs = Array.isArray(data.requests) ? data.requests : []
    var reqCount = Math.min(reqs.length, MAX_REQUESTS)
    var liveDecode = numVal(live.tok_s)
    var decode = liveDecode > 0 ? liveDecode : -1
    var decodeLast = decode < 0
    if (decodeLast) {
      for (var d = 0; d < reqCount; d++) {
        var dr = reqs[d]
        var dv = dr ? numVal(dr.decode_tok_s) : -1
        if (dv > 0) {
          decode = dv
          break
        }
      }
    }

    var livePrefill = numVal(live.prefill_tok_s_mean)
    var prefill = livePrefill > 0 ? livePrefill : -1
    var prefillLast = prefill < 0
    if (prefillLast) {
      for (var p = 0; p < reqCount; p++) {
        var pr = reqs[p]
        if (!pr) continue
        var ms = numVal(pr.prompt_ms)
        var pt = uintVal(pr.prompt_tokens)
        var rt = uintVal(pr.reused)
        var read = (pt >= 0 ? pt : 0) - (rt >= 0 ? rt : 0)
        if (ms > 0 && read >= 512) {
          prefill = read / (ms / 1000.0)
          break
        }
      }
    }

    var kv = (live.kv && typeof live.kv === "object") ? live.kv : {}
    var totals = (data.totals && typeof data.totals === "object") ? data.totals : {}
    var promptTotal = uintVal(totals.prompt)
    var reusedTotal = uintVal(totals.reused)
    var reusePct = (promptTotal > 0 && reusedTotal >= 0) ? (reusedTotal / promptTotal * 100.0) : -1

    return {
      name: loadedName || "",
      ok: true,
      vramUsed: cards > 0 ? used / GIB : -1,
      vramTotal: cards > 0 ? total / GIB : -1,
      ramUsed: uintVal(hw.ram_used) >= 0 ? hw.ram_used / GIB : -1,
      ramTotal: uintVal(hw.ram_total) >= 0 ? hw.ram_total / GIB : -1,
      decode: decode,
      prefill: prefill,
      gpu: gpuMax,
      cpu: numVal(hw.cpu),
      temperature: tempMax,
      watts: watts,
      wattsCap: wattsCap,
      queued: uintVal(live.queued),
      decodeLast: decodeLast,
      prefillLast: prefillLast,
      context: uintVal(kv.used_tokens),
      contextCap: uintVal(kv.capacity_tokens),
      reuse: reusePct,
      requests: uintVal(totals.requests)
    }
  } catch (e) {
    return blankFigures(loadedName)
  }
}

function pushSample(arr, value) {
  var next = arr ? arr.slice() : []
  next.push(value >= 0 ? value : -1)
  if (next.length > HISTORY_LIMIT) next = next.slice(next.length - HISTORY_LIMIT)
  return next
}

// Speed traces show live work only: an answering idle server plots 0 rather
// than leaving a blank gap, matching panel.h.
function liveSpeedSample(figs, metricVal, isLast) {
  if (!figs || !figs.ok) return -1
  if (metricVal < 0 || isLast) return 0
  return metricVal
}

function fmtNum(v, decimals, numberFmtFn) {
  if (typeof numberFmtFn === "function") return numberFmtFn(v, decimals)
  return decimals === undefined ? String(v) : Number(v).toFixed(decimals)
}

function formatRate(v, numberFmtFn) {
  if (v === undefined || v === null || v < 0) return "—"
  return v >= 1000 ? fmtNum(Math.round(v), 0, numberFmtFn) : fmtNum(v, 1, numberFmtFn)
}

function formatGib(v, numberFmtFn) {
  if (v === undefined || v === null || v < 0) return "—"
  return fmtNum(v, 1, numberFmtFn)
}

function formatAmount(v, numberFmtFn) {
  if (v === undefined || v === null || v < 0) return "—"
  if (v >= 1000000) return fmtNum(v / 1000000, 1, numberFmtFn) + "M"
  if (v >= 10000) return fmtNum(Math.round(v / 1000), 0, numberFmtFn) + "K"
  if (v >= 1000) return fmtNum(v / 1000, 1, numberFmtFn) + "K"
  return fmtNum(Math.round(v), 0, numberFmtFn)
}

function phaseLabel(phase, translateFn) {
  var key = "phase." + String(phase || "stopped")
  return tr(translateFn, key)
}

function statusDisplay(phase, loadedModel, pendingCmd, pendingTarget, translateFn) {
  if (pendingCmd === "load") {
    var cleanTarget = sanitizePlainText(pendingTarget, MAX_ALIAS_LEN)
    return cleanTarget
      ? formatTemplate(tr(translateFn, "status.loadingModel"), [cleanTarget])
      : tr(translateFn, "status.loadingGeneric")
  }
  if (pendingCmd === "unload") return tr(translateFn, "status.unloading")
  if (pendingCmd === "start") return tr(translateFn, "status.starting")
  if (pendingCmd === "stop") return tr(translateFn, "status.stopping")
  if (phase === "checking") return tr(translateFn, "status.checking")
  if (phase === "stopped") return tr(translateFn, "status.stopped")
  if (phase === "unavailable") return tr(translateFn, "status.unavailable")
  if (phase === "idle") return tr(translateFn, "status.idle")
  if (phase === "loaded") {
    return formatTemplate(tr(translateFn, "status.loaded"), [sanitizePlainText(loadedModel, MAX_ALIAS_LEN)])
  }
  return tr(translateFn, "status.stopped")
}

function selectorHeadline(phase, loadedModel, pendingCmd, pendingTarget, translateFn) {
  if (pendingCmd === "load") {
    var cleanTarget = sanitizePlainText(pendingTarget, MAX_ALIAS_LEN)
    return cleanTarget
      ? formatTemplate(tr(translateFn, "status.loadingModel"), [cleanTarget])
      : tr(translateFn, "status.loadingGeneric")
  }
  if (pendingCmd) return statusDisplay(phase, loadedModel, pendingCmd, pendingTarget, translateFn)
  if (phase === "loaded") return sanitizePlainText(loadedModel, MAX_ALIAS_LEN)
  if (phase === "idle") return tr(translateFn, "selector.noModel")
  return statusDisplay(phase, loadedModel, "", "", translateFn)
}

function tooltipText(phase, loadedModel, pendingCmd, pendingTarget, figures, translateFn, numberFmtFn) {
  var status = statusDisplay(phase, loadedModel, pendingCmd, pendingTarget, translateFn)
  var base = formatTemplate(tr(translateFn, "tooltip.base"), [status])
  if (!figures || !figures.ok) return sanitizePlainText(base, MAX_ERROR_LEN)
  var full = formatTemplate(tr(translateFn, "tooltip.metrics"), [
    base,
    formatGib(figures.vramUsed, numberFmtFn),
    formatGib(figures.vramTotal, numberFmtFn),
    formatGib(figures.ramUsed, numberFmtFn),
    formatGib(figures.ramTotal, numberFmtFn),
    formatRate(figures.decode, numberFmtFn)
  ])
  return sanitizePlainText(full, MAX_ERROR_LEN)
}

function barLabel(barDisplay, phase, figures, numberFmtFn) {
  if (barDisplay === "rate") {
    if (phase === "loaded" && figures && figures.ok && figures.decode >= 0) {
      return formatRate(figures.decode, numberFmtFn) + " t/s"
    }
    return ""
  }
  if (barDisplay === "vram") {
    if (figures && figures.ok && figures.vramUsed >= 0 && figures.vramTotal > 0) {
      return fmtNum(Math.round(Math.min(1, figures.vramUsed / figures.vramTotal) * 100), 0, numberFmtFn) + "%"
    }
    return ""
  }
  return ""
}

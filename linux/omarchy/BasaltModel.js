.pragma library

// Pure telemetry, config, and formatting logic for the Omarchy Basalt Tray
// plugin. Mirrors server.blood and state.blood so Windows and Linux show
// identical readings and state transitions.

var GIB = 1073741824.0
var DEFAULT_PORT = 8080
var HISTORY_LIMIT = 41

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
  if (!text || !String(text).trim()) return { port: DEFAULT_PORT, models: [] }
  try {
    var cfg = JSON.parse(stripJsonComments(text))
    if (!cfg || typeof cfg !== "object") return { port: DEFAULT_PORT, models: [] }
    var port = DEFAULT_PORT
    if (cfg.server && typeof cfg.server === "object") {
      var p = cfg.server.port
      if (typeof p === "number" && Math.floor(p) === p && p >= 1 && p <= 65535) port = p
    }
    var models = []
    if (Array.isArray(cfg.models)) {
      for (var i = 0; i < cfg.models.length; i++) {
        var entry = cfg.models[i]
        if (entry && typeof entry === "object" && typeof entry.alias === "string" && entry.alias.length > 0) {
          models.push(entry.alias)
        }
      }
    }
    return { port: port, models: models }
  } catch (e) {
    return { port: DEFAULT_PORT, models: [] }
  }
}

function parseModelsResponse(text) {
  try {
    var parsed = JSON.parse(String(text || ""))
    if (!parsed || typeof parsed !== "object" || !Array.isArray(parsed.data) || parsed.data.length === 0) {
      return { ok: false, loaded: "", loading: false }
    }
    var loaded = ""
    var loading = false
    for (var i = 0; i < parsed.data.length; i++) {
      var row = parsed.data[i]
      if (!row || typeof row !== "object" || row.owned_by !== "basalt") {
        return { ok: false, loaded: "", loading: false }
      }
      if (!row.status || typeof row.status.value !== "string" || typeof row.id !== "string") {
        return { ok: false, loaded: "", loading: false }
      }
      if (row.status.value === "loaded" && !loaded) loaded = row.id
      if (row.status.value === "loading") loading = true
    }
    return { ok: true, loaded: loaded, loading: loading }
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
  try {
    var data = JSON.parse(String(text || ""))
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

    for (var i = 0; i < gpus.length; i++) {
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
    var liveDecode = numVal(live.tok_s)
    var decode = liveDecode > 0 ? liveDecode : -1
    var decodeLast = decode < 0
    if (decodeLast) {
      for (var d = 0; d < reqs.length; d++) {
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
      for (var p = 0; p < reqs.length; p++) {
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

function formatRate(v) {
  if (v === undefined || v === null || v < 0) return "—"
  return v >= 1000 ? Math.round(v).toString() : v.toFixed(1)
}

function formatGib(v) {
  if (v === undefined || v === null || v < 0) return "—"
  return v.toFixed(1)
}

function formatAmount(v) {
  if (v === undefined || v === null || v < 0) return "—"
  if (v >= 1000000) return (v / 1000000).toFixed(1) + "M"
  if (v >= 10000) return Math.round(v / 1000).toString() + "K"
  if (v >= 1000) return (v / 1000).toFixed(1) + "K"
  return Math.round(v).toString()
}

function statusDisplay(phase, loadedModel, pendingCmd, pendingTarget) {
  if (pendingCmd === "load") return pendingTarget ? ("Loading " + pendingTarget) : "Loading model..."
  if (pendingCmd === "unload") return "Unloading model..."
  if (pendingCmd === "start") return "Starting server..."
  if (pendingCmd === "stop") return "Stopping server..."
  if (phase === "checking") return "Checking server..."
  if (phase === "stopped") return "Server stopped"
  if (phase === "unavailable") return "Server unavailable"
  if (phase === "idle") return "Idle (no model loaded)"
  if (phase === "loaded") return "Loaded: " + loadedModel
  return "Server stopped"
}

function selectorHeadline(phase, loadedModel, pendingCmd, pendingTarget) {
  if (pendingCmd === "load") return pendingTarget ? ("Loading " + pendingTarget) : "Loading model..."
  if (pendingCmd) return statusDisplay(phase, loadedModel, pendingCmd, pendingTarget)
  if (phase === "loaded") return loadedModel
  if (phase === "idle") return "No model loaded"
  return statusDisplay(phase, loadedModel, "", "")
}

function tooltipText(phase, loadedModel, pendingCmd, pendingTarget, figures) {
  var base = "Basalt | " + statusDisplay(phase, loadedModel, pendingCmd, pendingTarget)
  if (!figures || !figures.ok) return base
  return base
    + " | VRAM " + formatGib(figures.vramUsed) + "/" + formatGib(figures.vramTotal) + " GiB"
    + " | RAM " + formatGib(figures.ramUsed) + "/" + formatGib(figures.ramTotal) + " GiB"
    + " | " + formatRate(figures.decode) + " tok/s"
}

function barLabel(barDisplay, phase, figures) {
  if (barDisplay === "rate") {
    if (phase === "loaded" && figures && figures.ok && figures.decode >= 0) {
      return formatRate(figures.decode) + " t/s"
    }
    return ""
  }
  if (barDisplay === "vram") {
    if (figures && figures.ok && figures.vramUsed >= 0 && figures.vramTotal > 0) {
      return Math.round(Math.min(1, figures.vramUsed / figures.vramTotal) * 100) + "%"
    }
    return ""
  }
  return ""
}

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";

const MODEL_PATH = path.resolve(import.meta.dirname, "../omarchy/BasaltModel.js");
const I18N_EN_PATH = path.resolve(import.meta.dirname, "../omarchy/i18n/en.json");

function loadModel() {
  const src = fs.readFileSync(MODEL_PATH, "utf8").replace(/^\.pragma library\s*/m, "");
  const ctx = vm.createContext({});
  vm.runInContext(src, ctx);
  return ctx;
}

const Model = loadModel();
const en = JSON.parse(fs.readFileSync(I18N_EN_PATH, "utf8"));
const translateEn = (k) => en[k] ?? k;

test("DEFAULT_STRINGS covers every key in i18n/en.json so raw keys can never render", () => {
  for (const [key, value] of Object.entries(en)) {
    assert.equal(
      Model.defaultString(key),
      value,
      `missing or mismatched embedded fallback for i18n key "${key}"`,
    );
    // Even if a broken/empty translator returns the raw key, Model.tr must fall back to English.
    assert.equal(Model.tr((k) => k, key), value);
    assert.equal(Model.tr(() => "", key), value);
  }
});

test("only a successful Web UI retry clears the Web UI warning", () => {
  const error = JSON.stringify({ code: 15, message: "API-only port" });
  assert.equal(Model.webUiWarning("open-web", 15, error, false), "API-only port");
  assert.equal(Model.webUiWarning("open-web", 0, "", true), "");
  assert.equal(Model.webUiWarning("open-web", 0, "", false), null);
  assert.equal(Model.webUiWarning("open-web", 2, "", true), null);
  assert.equal(Model.webUiWarning("open-config", 0, "", true), null);
});

test("parseConfig strips // comments, enforces bounds, and preserves URLs", () => {
  const raw = `{
    // header comment
    "server": { "port": 9123 },
    "models": [
      { "alias": "http://not-a-comment" },
      { "alias": "${"a".repeat(200)}" },
      { "alias": "valid-model" }
    ]
  }`;
  const cfg = Model.parseConfig("\uFEFF" + raw);
  assert.equal(cfg.port, 9123);
  assert.deepEqual([...cfg.models], ["http://not-a-comment", "valid-model"]);
});

test("parseConfig reads a string API port separately from the web port", () => {
  for (const key of ["port", " --PORT "]) {
    assert.equal(Model.parseConfig(JSON.stringify({ server: { [key]: "9123", "web-port": 8080 } })).port, 9123);
  }
  for (const port of [true, false, "0", "65536", "1.5"]) {
    assert.equal(Model.parseConfig(JSON.stringify({ server: { port } })).port, 8080);
  }
});

test("parseConfig rejects oversized configs and caps model list", () => {
  const huge = " ".repeat(Model.MAX_CONFIG_CHARS + 1);
  const res = Model.parseConfig(huge);
  assert.equal(res.port, 8080);
  assert.equal(res.models.length, 0);

  const manyModels = Array.from({ length: 200 }, (_, i) => ({ alias: `m-${i}` }));
  const cfg = Model.parseConfig(JSON.stringify({ models: manyModels }));
  assert.equal(cfg.models.length, Model.MAX_MODELS);
});

test("unordered adapter groups retain exact aliases and check only the engine", () => {
  const cfg = Model.parseConfig(JSON.stringify({ models: [
    { alias: "A  <B>", base: "Q", adapter: "a.gguf" },
    { alias: "Other", model: "m.basalt", adapter: "always.gguf" },
    { alias: "Q", model: "q.basalt" },
    { alias: "Q-2", base: "Q", adapter: ["b.gguf"] },
    { alias: "Unknown", base: "Missing" },
  ] }));
  const rows = Model.modelRows(cfg.models, cfg.modelBases, "Q");
  assert.deepEqual(Array.from(rows, r => r.alias), ["Other", "Q", "A  <B>", "Q-2", "Unknown"]);
  assert.deepEqual(Array.from(rows, r => r.adapter), [false, false, true, true, false]);
  assert.deepEqual(Array.from(rows.filter(r => r.checked), r => r.alias), ["Q"]);
  assert.notEqual(rows[2].label, rows[2].alias);
  assert.deepEqual(Array.from(Model.modelRows(cfg.models, undefined, ""), r => r.alias), [...cfg.models]);
});

test("live sharing survives missing metrics and stays independent of picker groups", () => {
  const status = shared => Model.parseStatusPayload(JSON.stringify({
    phase: "loaded", loaded: "Q", shared, figures: { ok: false },
  }));
  const live = status(true);
  assert.equal(live.figures.shared, true);
  assert.equal(live.figures.ok, false);
  assert.equal(Model.modelRows(["Q"], {}, live.loaded).length, 1);

  const ordinary = status(false);
  const rows = Model.modelRows(["Variant", "Q"], { Variant: "Q" }, ordinary.loaded);
  assert.equal(rows[1].adapter, true);
  assert.equal(ordinary.figures.shared, false);
  assert.equal(status(undefined).figures.shared, false);
});

test("model status resolves a listed parent without hiding a later loading row", () => {
  const row = (id, value, parent) => ({ id, parent, owned_by: "basalt", status: { value } });
  const data = [row("Variant", "loaded", "Q"), row("Q", "loaded"), row("Second", "loading", "Q")];
  const status = Model.parseModelsResponse(JSON.stringify({ data }));
  assert.equal(status.loaded, "Q");
  assert.equal(status.loading, true);
  assert.equal(Model.parseModelsResponse(JSON.stringify({ data: data.slice(0, 1) })).loaded, "Variant");
});

test("parseModelsResponse validates ownership and bounds", () => {
  const ok = Model.parseModelsResponse(JSON.stringify({
    data: [{ id: "Qwen4", owned_by: "basalt", status: { value: "loaded" } }],
  }));
  assert.equal(ok.ok, true);
  assert.equal(ok.loaded, "Qwen4");

  const foreign = Model.parseModelsResponse(JSON.stringify({
    data: [{ id: "Qwen4", owned_by: "other", status: { value: "loaded" } }],
  }));
  assert.equal(foreign.ok, false);

  const tooLong = Model.parseModelsResponse(JSON.stringify({
    data: [{ id: "x".repeat(Model.MAX_ALIAS_LEN + 1), owned_by: "basalt", status: { value: "loaded" } }],
  }));
  assert.equal(tooLong.ok, false);
});

test("liveSpeedSample plots 0 for an answering idle server and live value when active", () => {
  assert.equal(Model.liveSpeedSample({ ok: false }, 42, false), -1);
  assert.equal(Model.liveSpeedSample({ ok: true }, -1, true), 0);
  assert.equal(Model.liveSpeedSample({ ok: true }, 42.5, true), 0);
  assert.equal(Model.liveSpeedSample({ ok: true }, 42.5, false), 42.5);
});

test("sanitizePlainText neutralizes markup-shaped input and strips control chars", () => {
  const payload = '<img src="https://example.invalid/tracker">\n<b>evil</b>\u0007';
  const clean = Model.sanitizePlainText(payload, 200);
  assert.equal(/<[A-Za-z!/]/.test(clean), false);
  assert.equal(/[\x00-\x1f\x7f]/.test(clean), false);
  assert.ok(clean.includes("example.invalid/tracker"));

  const truncated = Model.sanitizePlainText("a".repeat(400), 40);
  assert.ok(truncated.length <= 40);
  assert.ok(truncated.endsWith("…"));
});

test("tooltipText, selectorHeadline, and statusDisplay neutralize markup in dynamic model names", () => {
  const evilAlias = '<img src="https://example.invalid/tracker">Qwen4';
  const figs = Model.parseMetrics(JSON.stringify({
    live: { tok_s: 42.3, prefill_tok_s_mean: 1200 },
    hardware: {
      gpus: [{ mem_used: 4 * Model.GIB, mem_total: 12 * Model.GIB }],
      ram_used: 8 * Model.GIB,
      ram_total: 32 * Model.GIB,
    },
  }), evilAlias);

  const tip = Model.tooltipText("loaded", evilAlias, "", "", figs, translateEn);
  const headline = Model.selectorHeadline("loaded", evilAlias, "", "", translateEn);
  const loading = Model.statusDisplay("idle", "", "load", evilAlias, translateEn);

  for (const sinkText of [tip, headline, loading]) {
    assert.equal(/<[A-Za-z!/]/.test(sinkText), false, `un-neutralized tag in: ${sinkText}`);
    assert.equal(/[\x00-\x1f\x7f]/.test(sinkText), false);
  }
  assert.ok(tip.includes("VRAM 4.0/12.0 GiB"));
  assert.ok(tip.includes("42.3 tok/s"));
});

test("locale number formatting hook flows through formatRate, formatGib, formatAmount, barLabel, and tooltipText", () => {
  const daFmt = (v, decimals) => {
    const s = decimals === undefined ? String(v) : Number(v).toFixed(decimals);
    return s.replace(".", ",");
  };
  assert.equal(Model.formatRate(13.14, daFmt), "13,1");
  assert.equal(Model.formatGib(9.5, daFmt), "9,5");
  assert.equal(Model.formatAmount(1500, daFmt), "1,5K");

  const figs = Model.parseMetrics(JSON.stringify({
    live: { tok_s: 13.14 },
    hardware: {
      gpus: [{ mem_used: 6 * Model.GIB, mem_total: 12 * Model.GIB }],
      ram_used: 16 * Model.GIB,
      ram_total: 32 * Model.GIB,
    },
  }), "M");

  assert.equal(Model.barLabel("rate", "loaded", figs, daFmt), "13,1 t/s");
  assert.equal(Model.barLabel("vram", "loaded", figs, daFmt), "50%");
  const tip = Model.tooltipText("loaded", "M", "", "", figs, translateEn, daFmt);
  assert.ok(tip.includes("VRAM 6,0/12,0 GiB"));
  assert.ok(tip.includes("13,1 tok/s"));
});

test("parseStatusPayload converts basalt-ctl status JSON, flags oversize/timeout errors, and sanitizes messages", () => {
  const okPayload = Model.parseStatusPayload(JSON.stringify({
    code: 0,
    metrics_code: 0,
    phase: "loaded",
    loaded: "Qwen4",
    port: 9123,
    message: "",
    figures: {
      name: "Qwen4",
      ok: true,
      vram_used: 4 * Model.GIB,
      vram_total: 12 * Model.GIB,
      ram_used: 8 * Model.GIB,
      ram_total: 32 * Model.GIB,
      decode: 47.4,
      prefill: 1500,
      gpu: 82,
      cpu: 19,
      temperature: 61,
      watts: 110,
      watts_cap: 220,
      queued: 0,
      decode_last: false,
      prefill_last: true,
      context: 1024,
      context_cap: 32768,
      reuse: 50,
      requests: 12,
    },
  }));
  assert.equal(okPayload.ok, true);
  assert.equal(okPayload.phase, "loaded");
  assert.equal(okPayload.loaded, "Qwen4");
  assert.equal(okPayload.port, 9123);
  assert.equal(okPayload.errorKey, "");
  assert.equal(okPayload.figures.ok, true);
  assert.equal(okPayload.figures.vramUsed, 4);
  assert.equal(okPayload.figures.vramTotal, 12);
  assert.equal(okPayload.figures.ramUsed, 8);
  assert.equal(okPayload.figures.ramTotal, 32);
  assert.equal(okPayload.figures.decode, 47.4);
  assert.equal(okPayload.figures.prefillLast, true);

  const oversizeRaw = " ".repeat(Model.MAX_STATUS_CHARS + 1);
  const oversizeStatus = Model.parseStatusPayload(oversizeRaw);
  assert.equal(oversizeStatus.ok, false);
  assert.equal(oversizeStatus.errorKey, "error.responseTooLarge");

  const oversizeModels = Model.parseStatusPayload(JSON.stringify({
    code: Model.CODE_OVERSIZE,
    phase: "unavailable",
    loaded: "",
    figures: null,
    message: "<b>Oversized</b> response",
  }));
  assert.equal(oversizeModels.ok, true);
  assert.equal(oversizeModels.phase, "unavailable");
  assert.equal(oversizeModels.errorKey, "error.responseTooLarge");
  assert.equal(/<[A-Za-z!/]/.test(oversizeModels.message), false);

  const timeoutMetrics = Model.parseStatusPayload(JSON.stringify({
    code: Model.CODE_OK,
    metrics_code: Model.CODE_TIMED_OUT,
    phase: "loaded",
    loaded: "Qwen4",
    figures: { name: "Qwen4", ok: false },
    message: "",
  }));
  assert.equal(timeoutMetrics.ok, true);
  assert.equal(timeoutMetrics.phase, "loaded");
  assert.equal(timeoutMetrics.errorKey, "error.pollTimedOut");
  assert.equal(timeoutMetrics.figures.ok, false);
});

test("actionDeadlineMs bounds every server action and BarWidget avoids unbounded XHR", () => {
  assert.ok(Model.actionDeadlineMs("start") > 0);
  assert.ok(Model.actionDeadlineMs("stop") > 0);
  assert.ok(Model.actionDeadlineMs("load") > Model.actionDeadlineMs("start"));
  assert.ok(Model.actionDeadlineMs("unload") > 0);
  assert.equal(Model.actionDeadlineMs("unknown"), Model.DEFAULT_ACTION_DEADLINE_MS);

  const widgetSrc = fs.readFileSync(
    path.resolve(import.meta.dirname, "../omarchy/BarWidget.qml"),
    "utf8",
  );
  assert.equal(/\bXMLHttpRequest\b/.test(widgetSrc), false, "BarWidget.qml must not buffer raw responses via XMLHttpRequest");
  assert.match(widgetSrc, /\bid:\s*statusPoller\b/);
  assert.match(widgetSrc, /\bid:\s*pollDeadlineTimer\b/);
  assert.match(widgetSrc, /\bid:\s*actionDeadlineTimer\b/);
});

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
  const cfg = Model.parseConfig(raw);
  assert.equal(cfg.port, 9123);
  assert.deepEqual([...cfg.models], ["http://not-a-comment", "valid-model"]);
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

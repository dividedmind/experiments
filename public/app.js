"use strict";

const RAW_MAX_SPAN = 4 * 86400; // show raw readings up to this visible span
const MAX_BUCKETS = 800; // otherwise pick the smallest step giving at most this many buckets
const LANE_HEIGHT = 14;

const el = document.getElementById("chart");
const statusEl = document.getElementById("status");
let chart, meta, thermostats, loaded = null, reqSeq = 0;
const lines = {}; // sensor id -> { data: [[t,c,s,h]...], step }
const OVERVIEW_ID = "outside"; // sensor drawn as the sparkline in the pan slider
const OVERVIEW_BUCKETS = 400;
const overview = { data: [], step: 0 };

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

function theme() {
  const palette = css("--series").split(/\s+/);
  const colors = {};
  thermostats.forEach((s, i) => (colors[s.id] = s.color || palette[i % palette.length]));
  for (const s of meta.sensors) if (s.kind === "weather") colors[s.id] = s.color || css("--outside");
  return { colors, text: css("--text-primary"), text2: css("--text-secondary"), grid: css("--grid"), surface: css("--surface-1") };
}

const label = (s) => s.name || s.id;

// ---------- data shaping ----------

function gapFor(sensor, step) {
  return step === 0 ? sensor.gap : Math.max(sensor.gap, 1.5 * step);
}

// [[t, value]] in ms, with a null inserted wherever readings are further apart than the gap
function lineData(rows, col, gap) {
  const out = [];
  let prev = null;
  for (const r of rows) {
    // break at the last reading's own time, so step lines don't extend into the gap
    if (prev !== null && r[0] - prev > gap) out.push([prev * 1000, null]);
    out.push([r[0] * 1000, r[col]]);
    prev = r[0];
  }
  return out;
}

// heating lane rectangles: [startMs, endMs, laneIndex, opacity]
function laneData(rows, lane, gap, step) {
  const out = [];
  if (step > 0) {
    for (const r of rows) if (r[3] > 0) out.push([r[0] * 1000, (r[0] + step) * 1000, lane, 0.15 + 0.85 * r[3]]);
    return out;
  }
  // a raw reading's heating state holds until the next reading, unless that's past the gap
  for (let i = 0; i < rows.length; i++) {
    if (rows[i][3] !== 1) continue;
    const t = rows[i][0];
    const end = i + 1 < rows.length ? Math.min(rows[i + 1][0], t + gap) : t + gap / 4;
    const last = out[out.length - 1];
    if (last && last[1] === t * 1000) last[1] = end * 1000;
    else out.push([t * 1000, end * 1000, lane, 1]);
  }
  return out;
}

// ---------- chart ----------

function buildOption() {
  const th = theme();
  const laneBlock = thermostats.length * LANE_HEIGHT + 8;
  const axisCommon = {
    axisLine: { lineStyle: { color: th.grid } },
    axisTick: { lineStyle: { color: th.grid } },
    axisLabel: { color: th.text2 },
    splitLine: { lineStyle: { color: th.grid } },
  };
  const series = [{
    // hidden; only feeds the slider's sparkline (data shadow), which uses the first series
    id: "overview", type: "line", xAxisIndex: 0, yAxisIndex: 0, silent: true, showSymbol: false,
    lineStyle: { opacity: 0 }, itemStyle: { opacity: 0 }, emphasis: { disabled: true }, z: 0,
    data: lineData(overview.data, 1, gapFor(overviewSensor(), overview.step)),
  }];
  for (const s of meta.sensors) {
    const color = th.colors[s.id];
    series.push({
      id: `c:${s.id}`, name: label(s), type: "line", xAxisIndex: 0, yAxisIndex: 0,
      showSymbol: false, symbolSize: 8, connectNulls: false,
      lineStyle: { width: 2, color }, itemStyle: { color }, emphasis: { disabled: true }, data: [],
    });
    if (s.kind !== "thermostat") continue;
    series.push({
      id: `s:${s.id}`, name: label(s), type: "line", xAxisIndex: 0, yAxisIndex: 0, step: "end",
      showSymbol: false, connectNulls: false,
      lineStyle: { width: 1.5, type: "dashed", color }, itemStyle: { color }, emphasis: { disabled: true }, data: [],
    });
    series.push({
      id: `h:${s.id}`, name: label(s), type: "custom", xAxisIndex: 1, yAxisIndex: 1,
      encode: { x: [0, 1], y: 2 }, silent: true, data: [],
      renderItem(params, api) {
        const a = api.coord([api.value(0), api.value(2)]);
        const b = api.coord([api.value(1), api.value(2)]);
        const h = api.size([0, 1])[1] * 0.7;
        const shape = echarts.graphic.clipRectByRect(
          { x: a[0], y: a[1] - h / 2, width: Math.max(b[0] - a[0], 1), height: h },
          params.coordSys,
        );
        return shape && { type: "rect", shape, style: { fill: color, opacity: api.value(3) } };
      },
    });
  }

  const xMin = meta.extent[0] * 1000;
  const xMax = Math.max(meta.extent[1], Date.now() / 1000) * 1000;
  return {
    animation: false,
    backgroundColor: th.surface,
    textStyle: { color: th.text },
    legend: {
      top: 4, left: 56, textStyle: { color: th.text }, icon: "roundRect", itemHeight: 4, itemWidth: 16,
      data: meta.sensors.map(label),
    },
    tooltip: {
      trigger: "axis", axisPointer: { type: "line", link: [{ xAxisIndex: "all" }], lineStyle: { color: th.text2 } },
      backgroundColor: th.surface, borderColor: th.grid, textStyle: { color: th.text },
      formatter: tooltip,
    },
    axisPointer: { link: [{ xAxisIndex: "all" }] },
    grid: [
      { left: 56, right: 24, top: 36, bottom: 64 + laneBlock + 8 },
      { left: 56, right: 24, height: laneBlock - 8, bottom: 64 },
    ],
    xAxis: [
      { type: "time", gridIndex: 0, min: xMin, max: xMax, ...axisCommon, axisLabel: { show: false }, axisTick: { show: false } },
      { type: "time", gridIndex: 1, min: xMin, max: xMax, ...axisCommon, splitLine: { show: false } },
    ],
    yAxis: [
      { type: "value", gridIndex: 0, scale: true, ...axisCommon, axisLabel: { color: th.text2, formatter: "{value} °C" } },
      {
        type: "category", gridIndex: 1, inverse: true, data: thermostats.map(label),
        axisLine: { show: false }, axisTick: { show: false }, splitLine: { show: false },
        axisLabel: { show: thermostats.length > 1, color: th.text2, fontSize: 10 },
      },
    ],
    dataZoom: [
      { type: "inside", xAxisIndex: [0, 1], filterMode: "none" },
      {
        type: "slider", xAxisIndex: [0, 1], filterMode: "none", bottom: 12, height: 22,
        textStyle: { color: th.text2 }, borderColor: th.grid, showDataShadow: true,
        dataBackground: {
          lineStyle: { color: th.text2, opacity: 0.6, width: 1 },
          areaStyle: { color: th.text2, opacity: 0.12 },
        },
        selectedDataBackground: {
          lineStyle: { color: th.text, opacity: 0.8, width: 1 },
          areaStyle: { color: th.text2, opacity: 0.2 },
        },
        labelFormatter: (v) => echarts.time.format(v, "{yyyy}-{MM}-{dd} {HH}:{mm}", false),
      },
    ],
    series,
  };
}

const fmtT = (v) => (v == null ? "–" : `${v.toFixed(1)} °C`);

// the reading in effect at time t (if any), searched in the loaded rows
function at(id, tSec) {
  const L = lines[id];
  if (!L) return null;
  const rows = L.data;
  let lo = 0, hi = rows.length - 1, best = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (rows[mid][0] <= tSec) { best = mid; lo = mid + 1; } else hi = mid - 1;
  }
  if (best < 0) return null;
  const s = meta.sensors.find((x) => x.id === id);
  const reach = L.step > 0 ? L.step : gapFor(s, 0);
  return tSec - rows[best][0] <= reach ? rows[best] : null;
}

function tooltip(params) {
  const p = Array.isArray(params) ? params[0] : params;
  if (!p) return "";
  const tSec = p.axisValue / 1000;
  const th = theme();
  const selected = chart.getOption().legend[0].selected || {};
  const step = lines[meta.sensors[0]?.id]?.step ?? 0;
  const when = echarts.time.format(p.axisValue, "{yyyy}-{MM}-{dd} {HH}:{mm}", false);
  let html = `<div style="font-weight:600;margin-bottom:4px">${when}${step ? ` <span style="font-weight:400;opacity:.7">(${step / 3600 >= 1 ? step / 3600 + " h" : step / 60 + " min"} avg)</span>` : ""}</div>`;
  for (const s of meta.sensors) {
    if (selected[label(s)] === false) continue;
    const r = at(s.id, tSec);
    const dot = `<span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:${th.colors[s.id]};margin-right:6px"></span>`;
    let v = "offline";
    if (r) {
      v = fmtT(r[1]);
      if (s.kind === "thermostat") {
        v += ` · set ${fmtT(r[2])}`;
        if (r[3] != null) v += step ? ` · heating ${Math.round(r[3] * 100)}%` : r[3] ? " · heating" : "";
      }
    }
    html += `<div>${dot}${label(s)}: ${v}</div>`;
  }
  return html;
}

function applyData() {
  const updates = [];
  thermostats.forEach((s, lane) => {
    const L = lines[s.id] || { data: [], step: 0 };
    const gap = gapFor(s, L.step);
    updates.push({ id: `s:${s.id}`, data: lineData(L.data, 2, gap) });
    updates.push({ id: `h:${s.id}`, data: laneData(L.data, lane, gap, L.step) });
  });
  for (const s of meta.sensors) {
    const L = lines[s.id] || { data: [], step: 0 };
    updates.push({ id: `c:${s.id}`, data: lineData(L.data, 1, gapFor(s, L.step)) });
  }
  chart.setOption({ series: updates });
  fitY();
}

// fit the temperature axis to what's visible (dataZoom with filterMode "none" doesn't)
function fitY() {
  const [s, e] = visible();
  const selected = chart.getOption().legend[0].selected || {};
  let lo = Infinity, hi = -Infinity;
  for (const sen of meta.sensors) {
    if (selected[label(sen)] === false) continue;
    for (const r of lines[sen.id]?.data || []) {
      if (r[0] < s || r[0] > e) continue;
      for (const v of [r[1], sen.kind === "thermostat" ? r[2] : null]) {
        if (v == null) continue;
        if (v < lo) lo = v;
        if (v > hi) hi = v;
      }
    }
  }
  if (lo === Infinity) return chart.setOption({ yAxis: [{ min: null, max: null }] });
  const pad = Math.max((hi - lo) * 0.08, 0.5);
  chart.setOption({ yAxis: [{ min: Math.floor(lo - pad), max: Math.ceil(hi + pad) }] });
}

// visible window in unix seconds
function visible() {
  const o = chart.getOption();
  const dz = o.dataZoom[0];
  const min = o.xAxis[0].min, max = o.xAxis[0].max;
  return [(min + ((max - min) * dz.start) / 100) / 1000, (min + ((max - min) * dz.end) / 100) / 1000];
}

const overviewSensor = () => meta.sensors.find((s) => s.id === OVERVIEW_ID) || { gap: 3600 };

async function fetchSeries(from, to, step, ids) {
  const q = new URLSearchParams({ from: Math.floor(from), to: Math.ceil(to), step });
  if (ids) q.set("ids", ids.join(","));
  const r = await fetch(`/api/series?${q}`);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

// replace everything from `fromT` on with `rows`
const mergeTail = (old, rows, fromT) => old.filter((r) => r[0] < fromT).concat(rows);

async function loadOverview(tailOnly = false) {
  const now = Date.now() / 1000;
  if (!tailOnly) {
    const span = now - meta.extent[0];
    overview.step = meta.steps.find((st) => st >= 900 && span / st <= OVERVIEW_BUCKETS) ?? meta.steps[meta.steps.length - 1];
    overview.data = [];
  }
  const last = overview.data[overview.data.length - 1];
  const from = last ? last[0] : meta.extent[0] - overview.step;
  const body = await fetchSeries(from, now, overview.step, [OVERVIEW_ID]);
  overview.data = mergeTail(overview.data, body.data[OVERVIEW_ID] || [], from);
  chart.setOption({ series: [{ id: "overview", data: lineData(overview.data, 1, gapFor(overviewSensor(), overview.step)) }] });
}

// append readings newer than what's loaded (cheap on D1 reads, unlike reloading the window)
async function loadTail() {
  if (!loaded) return;
  const now = Date.now() / 1000;
  // pushes are stamped with arrival time, so nothing new lands before the newest loaded reading
  const lastTs = Math.max(loaded.from, ...meta.sensors.map((s) => lines[s.id]?.data.at(-1)?.[0] ?? 0));
  const from = Math.max(loaded.from, lastTs - Math.max(loaded.step, 600));
  const body = await fetchSeries(from, now, loaded.step);
  for (const [id, data] of Object.entries(body.data)) {
    const L = (lines[id] ||= { data: [], step: loaded.step });
    L.data = mergeTail(L.data, data, from);
  }
  loaded.to = Math.max(loaded.to, Math.ceil(now));
  applyData();
}

function pickStep(span) {
  if (span <= RAW_MAX_SPAN) return 0;
  return meta.steps.find((st) => st > 0 && span / st <= MAX_BUCKETS) ?? meta.steps[meta.steps.length - 1];
}

async function load(force = false) {
  const [s, e] = visible();
  const span = e - s;
  const step = pickStep(span);
  if (!force && loaded && loaded.step === step && loaded.from <= s && loaded.to >= e) return fitY();
  // fetch a margin on both sides so panning doesn't immediately show blanks
  const from = Math.floor(s - span), to = Math.ceil(e + span);
  const seq = ++reqSeq;
  statusEl.textContent = "loading…";
  try {
    const body = await fetchSeries(from, to, step);
    if (seq !== reqSeq) return;
    for (const [id, data] of Object.entries(body.data)) lines[id] = { data, step: body.step };
    loaded = { from, to, step };
    applyData();
    statusEl.textContent = step ? `${step >= 3600 ? step / 3600 + " h" : step / 60 + " min"} averages` : "";
  } catch (err) {
    if (seq === reqSeq) statusEl.textContent = `load failed: ${err.message}`;
  }
}

function zoomTo(spanSec) {
  const o = chart.getOption();
  const min = o.xAxis[0].min, max = o.xAxis[0].max;
  const start = spanSec === "all" ? 0 : Math.max(0, 100 - (spanSec * 1000 * 100) / (max - min));
  chart.dispatchAction({ type: "dataZoom", start, end: 100 });
}

let debounce;
function onZoom() {
  clearTimeout(debounce);
  debounce = setTimeout(load, 200);
  fitY();
}

async function refreshMeta() {
  const r = await fetch("/api/sensors");
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

async function init() {
  meta = await refreshMeta();
  thermostats = meta.sensors.filter((s) => s.kind === "thermostat");
  if (!meta.extent) {
    el.outerHTML = `<p id="empty">No readings yet.</p>`;
    return;
  }
  chart?.dispose();
  chart = echarts.init(el, null, { renderer: "canvas" });
  chart.setOption(buildOption());
  zoomTo(2 * 86400);
  chart.on("datazoom", onZoom);
  chart.on("legendselectchanged", fitY);
  await Promise.all([load(true), loadOverview()]);
}

// keep following new data; if the view ends at "now", slide it along
setInterval(async () => {
  if (!chart) return init();
  const fresh = await refreshMeta().catch(() => null);
  if (!fresh?.extent) return;
  if (fresh.sensors.length !== meta.sensors.length) return init();
  const o = chart.getOption();
  const dz = o.dataZoom[0];
  const oldMin = o.xAxis[0].min, oldMax = o.xAxis[0].max;
  const newMax = Math.max(fresh.extent[1], Date.now() / 1000) * 1000;
  meta = fresh;
  const a = oldMin + ((oldMax - oldMin) * dz.start) / 100, b = oldMin + ((oldMax - oldMin) * dz.end) / 100;
  const follow = dz.end > 99.5;
  chart.setOption({ xAxis: [{ max: newMax }, { max: newMax }] });
  const [s, e] = follow ? [a + newMax - oldMax, newMax] : [a, b];
  chart.dispatchAction({
    type: "dataZoom",
    start: ((s - oldMin) / (newMax - oldMin)) * 100,
    end: ((e - oldMin) / (newMax - oldMin)) * 100,
  });
  await Promise.all([loadTail(), loadOverview(true)]).catch((err) => (statusEl.textContent = `refresh failed: ${err.message}`));
}, 5 * 60 * 1000);

document.querySelectorAll("header button").forEach((b) =>
  b.addEventListener("click", () => zoomTo(b.dataset.span === "all" ? "all" : Number(b.dataset.span))),
);
window.addEventListener("resize", () => chart?.resize());
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  if (!chart) return;
  const { start, end } = chart.getOption().dataZoom[0];
  chart.setOption(buildOption(), { notMerge: true });
  chart.dispatchAction({ type: "dataZoom", start, end });
  applyData();
});

init().catch((err) => (statusEl.textContent = `failed: ${err.message}`));

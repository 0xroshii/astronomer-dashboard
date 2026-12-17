/* Public Astronomer Study Dashboard — TradingView Lightweight Charts (Apache 2.0) */

const state = {
  study: null,
  candles: {},
  mode: "follower", // "follower" | "stated"
  tab: "overview",
  seriesKey: "btc-4h",
  markerFilter: "primary",
  selectedCallId: null,
  chart: null,
  candleSeries: null,
  priceLines: [],
  barCallMap: new Map(), // exact bar timestamp -> primary displayed call on that bar
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtPrice(v) {
  if (v == null || Number.isNaN(Number(v))) return "—";
  const n = Number(v);
  if (n >= 1000) return "$" + n.toLocaleString("en-US", { maximumFractionDigits: 0 });
  if (n >= 1) return "$" + n.toLocaleString("en-US", { maximumFractionDigits: 2 });
  if (n >= 0.01) return "$" + n.toFixed(4);
  return "$" + n.toFixed(6);
}

function fmtR(v) {
  if (v == null || Number.isNaN(Number(v))) return "—";
  const n = Number(v);
  return `${n > 0 ? "+" : ""}${n.toFixed(2)}R`;
}

function fmtPct(v, signed = true) {
  if (v == null || Number.isNaN(Number(v))) return "—";
  const n = Number(v);
  return `${signed && n > 0 ? "+" : ""}${n.toFixed(2)}%`;
}

function fmtDate(iso) {
  if (!iso) return "—";
  return iso.slice(0, 16).replace("T", " ");
}

function rClass(v) {
  if (v == null) return "";
  return Number(v) > 0 ? "pos" : Number(v) < 0 ? "neg" : "";
}

function groupRow(mode, name) {
  const rows = state.study.scorecard[mode] || [];
  return rows.find((r) => r.group === name) || {};
}

function activeLevels(call) {
  return (call && call[state.mode]) || {};
}

/* ---------- KPI STRIP ---------- */
function renderKpis() {
  const s = state.study;
  const p = s.primary;
  const m = p.matched;
  const isF = state.mode === "follower";
  const avgR = isF ? m.follower_mean_r : m.stated_mean_r;
  const medR = isF ? m.follower_median_r : m.stated_median_r;
  const ladR = isF ? m.follower_ladder_r : m.stated_ladder_r;
  const modeLabel = isF ? "Prior-close follower" : "Stated entry";

  const rrObj = isF ? p.trade_shape.r_tp1_follower : p.trade_shape.r_tp1_stated;
  const stopObj = isF ? p.trade_shape.stop_pct_follower : p.trade_shape.stop_pct_stated;

  $("#kpi-strip").innerHTML = `
    <div class="kpi">
      <span class="kpi-label">Avg single-TP return (matched n=${m.n})</span>
      <strong class="kpi-value ${rClass(avgR)}">${fmtR(avgR)}</strong>
      <span class="kpi-sub">${modeLabel} · median ${fmtR(medR)} · ladder ${fmtR(ladR)}</span>
    </div>
    <div class="kpi">
      <span class="kpi-label">Median planned TP1 R:R</span>
      <strong class="kpi-value">${rrObj.median.toFixed(2)}R</strong>
      <span class="kpi-sub">IQR ${rrObj.q25.toFixed(2)}–${rrObj.q75.toFixed(2)}R (n=${rrObj.n}) · stop median ${stopObj.median.toFixed(2)}%</span>
    </div>
    <div class="kpi">
      <span class="kpi-label">BTC entry-to-post lag (zero-lookahead)</span>
      <strong class="kpi-value warn">${fmtPct(p.lag.median_pct)}</strong>
      <span class="kpi-sub">${p.lag.gt_1_pct}% arrive &gt;1% in favor (n=${p.lag.btc_executed_n} unique)</span>
    </div>
    <div class="kpi">
      <span class="kpi-label">Unique campaigns audited</span>
      <strong class="kpi-value">${p.status_counts.scored} / ${s.meta.calls_unique_campaigns}</strong>
      <span class="kpi-sub">${s.meta.posts_archived.toLocaleString()} posts · ${p.exits_ok_exact}/${p.exits_checked} exits exact (${p.exits_ok_tol}/${p.exits_checked} ±0.2%)</span>
    </div>
  `;
}

/* ---------- LIGHTWEIGHT CHARTS ---------- */
async function loadCandles(seriesKey) {
  if (state.candles[seriesKey]) return state.candles[seriesKey];
  const res = await fetch(`./data/candles-${seriesKey}.json`);
  if (!res.ok) throw new Error(`Failed to load candles-${seriesKey}.json`);
  const raw = await res.json();
  const formatted = raw.map(([time, open, high, low, close]) => ({ time, open, high, low, close }));
  state.candles[seriesKey] = formatted;
  return formatted;
}

function initChart() {
  const container = $("#tv-chart");
  if (!container || !window.LightweightCharts) return;
  if (state.chart) {
    state.chart.remove();
    state.chart = null;
  }

  const chart = window.LightweightCharts.createChart(container, {
    width: container.clientWidth,
    height: container.clientHeight || 460,
    layout: {
      background: { type: "solid", color: "#121814" },
      textColor: "#98a89d",
      fontFamily: "-apple-system, BlinkMacSystemFont, Inter, Segoe UI, sans-serif",
      fontSize: 12,
    },
    grid: {
      vertLines: { color: "rgba(39, 50, 42, 0.55)" },
      horzLines: { color: "rgba(39, 50, 42, 0.55)" },
    },
    crosshair: {
      mode: window.LightweightCharts.CrosshairMode.Normal,
      vertLine: { color: "#4d6153", labelBackgroundColor: "#243127" },
      horzLine: { color: "#4d6153", labelBackgroundColor: "#243127" },
    },
    rightPriceScale: { borderColor: "#27322a" },
    timeScale: { borderColor: "#27322a", timeVisible: true, secondsVisible: false },
  });

  const candleSeries = chart.addCandlestickSeries({
    upColor: "#50b88a",
    downColor: "#d96b64",
    borderUpColor: "#50b88a",
    borderDownColor: "#d96b64",
    wickUpColor: "#50b88a",
    wickDownColor: "#d96b64",
  });

  state.chart = chart;
  state.candleSeries = candleSeries;

  const ro = new ResizeObserver(() => {
    if (state.chart && container.clientWidth > 0) {
      state.chart.applyOptions({ width: container.clientWidth, height: container.clientHeight });
    }
  });
  ro.observe(container);

  // Exact marker click binding: select ONLY a call actually rendered on the clicked bar
  chart.subscribeClick((param) => {
    if (!param.time) return;
    const clickedTime = Number(param.time);
    const barCalls = state.barCallMap.get(clickedTime);
    if (!barCalls || !barCalls.length) return;
    // If multiple calls share a bar, cycle through them on repeated clicks
    const curIdx = barCalls.findIndex((c) => c.id === state.selectedCallId);
    const nextCall = barCalls[(curIdx + 1) % barCalls.length];
    selectCall(nextCall.id, false);
  });
}

function getFilteredChartCalls(asset) {
  return state.study.calls.filter((c) => {
    if (c.status !== "scored" || c.asset !== asset) return false;
    if (state.markerFilter !== "all" && c.is_campaign_dup) return false;
    if (state.markerFilter === "with_stop" && activeLevels(c).stop == null) return false;
    if (state.markerFilter === "dec2026" && c.at < "2026-12-04T00:00:00") return false;
    if (state.markerFilter === "long" && c.direction !== "long") return false;
    if (state.markerFilter === "short" && c.direction !== "short") return false;
    return true;
  });
}

/** Floor timestamp to the bar that CONTAINS targetSec (bars[i].time <= targetSec). */
function floorBarTime(bars, targetSec) {
  if (!bars.length || targetSec < bars[0].time) return null;
  let lo = 0;
  let hi = bars.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (bars[mid].time <= targetSec) lo = mid;
    else hi = mid - 1;
  }
  return bars[lo].time;
}

async function renderChartSeries(focusCall = null) {
  if (!state.chart) initChart();
  const bars = await loadCandles(state.seriesKey);
  state.candleSeries.setData(bars);

  const asset = state.seriesKey.startsWith("eth") ? "ETH" : "BTC";
  const minTime = bars[0].time;
  const calls = getFilteredChartCalls(asset)
    .filter((c) => Math.floor(new Date(c.at).getTime() / 1000) >= minTime)
    .sort((a, b) => a.at.localeCompare(b.at));

  // Ensure the currently selected call is included even if filter would hide it
  const selectedObj = state.study.calls.find((c) => c.id === state.selectedCallId);
  if (selectedObj && selectedObj.status === "scored" && selectedObj.asset === asset) {
    const stSec = Math.floor(new Date(selectedObj.at).getTime() / 1000);
    if (stSec >= minTime && !calls.some((c) => c.id === selectedObj.id)) {
      calls.push(selectedObj);
      calls.sort((a, b) => a.at.localeCompare(b.at));
    }
  }

  // Group calls by (barTime, direction) and track exact barCallMap for click precision
  const barCallMap = new Map();
  const grouped = new Map();
  for (const c of calls) {
    const rawSec = Math.floor(new Date(c.at).getTime() / 1000);
    const t = floorBarTime(bars, rawSec);
    if (t == null) continue;
    if (!barCallMap.has(t)) barCallMap.set(t, []);
    barCallMap.get(t).push(c);
    const gk = `${t}:${c.direction}`;
    if (!grouped.has(gk)) grouped.set(gk, { time: t, direction: c.direction, calls: [] });
    grouped.get(gk).calls.push(c);
  }
  state.barCallMap = barCallMap;

  const markers = [];
  for (const g of grouped.values()) {
    const isLong = g.direction === "long";
    const sel = g.calls.find((c) => c.id === state.selectedCallId);
    const lead = sel || g.calls[0];
    const countLabel = g.calls.length > 1 ? ` (${g.calls.length}×)` : "";
    markers.push({
      time: g.time,
      position: isLong ? "belowBar" : "aboveBar",
      color: sel ? "#d5f58b" : isLong ? "#6fd6a7" : "#f28b82",
      shape: isLong ? "arrowUp" : "arrowDown",
      text: sel ? `${isLong ? "L" : "S"} ${fmtPrice(sel.stated_entry)}${countLabel}` : (g.calls.length > 1 ? `${g.calls.length}×` : ""),
      size: sel ? 2 : 1,
    });
  }
  markers.sort((a, b) => a.time - b.time);
  state.candleSeries.setMarkers(markers);

  clearPriceLines();
  const active = focusCall || selectedObj;
  if (active && active.asset === asset) {
    drawCallLines(active);
    if (focusCall) {
      const t = Math.floor(new Date(active.at).getTime() / 1000);
      const padBefore = state.seriesKey === "btc-4h" ? 6 * 86400 : 28 * 86400;
      const padAfter = state.seriesKey === "btc-4h" ? 14 * 86400 : 45 * 86400;
      const from = Math.max(bars[0].time, t - padBefore);
      const to = Math.min(bars[bars.length - 1].time, t + padAfter);
      state.chart.timeScale().setVisibleRange({ from, to });
    }
  } else {
    fitDefaultRange(bars);
  }
}

function fitDefaultRange(bars) {
  if (!bars.length || !state.chart) return;
  if (state.seriesKey === "btc-4h") {
    const end = bars[bars.length - 1].time;
    const start = Math.max(bars[0].time, end - 75 * 86400);
    state.chart.timeScale().setVisibleRange({ from: start, to: end });
  } else {
    state.chart.timeScale().fitContent();
  }
}

function clearPriceLines() {
  for (const pl of state.priceLines) {
    try { state.candleSeries.removePriceLine(pl); } catch (_) {}
  }
  state.priceLines = [];
}

function drawCallLines(call) {
  if (!state.candleSeries || !call) return;
  const LS = window.LightweightCharts.LineStyle;
  const lv = activeLevels(call);
  if (call.stated_entry != null) {
    const lbl = call.kind === "executed" && call.has_stated_entry ? "Stated" : call.kind === "executed" ? "Proxy" : "Plan fill";
    state.priceLines.push(state.candleSeries.createPriceLine({
      price: call.stated_entry,
      color: "#edf2ee",
      lineWidth: 2,
      lineStyle: LS.Solid,
      axisLabelVisible: true,
      title: `${lbl} ${fmtPrice(call.stated_entry)}`,
    }));
  }
  if (call.follower_entry != null && call.follower_entry !== call.stated_entry) {
    state.priceLines.push(state.candleSeries.createPriceLine({
      price: call.follower_entry,
      color: "#e8c170",
      lineWidth: 1,
      lineStyle: LS.Dashed,
      axisLabelVisible: true,
      title: `Prior close ${fmtPrice(call.follower_entry)}`,
    }));
  }
  if (lv.stop != null) {
    state.priceLines.push(state.candleSeries.createPriceLine({
      price: lv.stop,
      color: "#f28b82",
      lineWidth: 1,
      lineStyle: LS.Dashed,
      axisLabelVisible: true,
      title: `SL ${fmtPrice(lv.stop)}`,
    }));
  }
  (lv.targets || []).slice(0, 3).forEach((tp, idx) => {
    state.priceLines.push(state.candleSeries.createPriceLine({
      price: tp,
      color: "#6fd6a7",
      lineWidth: 1,
      lineStyle: LS.Dotted,
      axisLabelVisible: true,
      title: `TP${idx + 1} ${fmtPrice(tp)}`,
    }));
  });
}

async function selectCall(callId, shouldFocus = true) {
  const call = state.study.calls.find((c) => c.id === callId);
  if (!call) return;
  state.selectedCallId = call.id;
  renderInspector(call);
  renderQuickPicks();

  if (call.asset === "BTC" || call.asset === "ETH") {
    const year = Number(call.at.slice(0, 4));
    const desired = call.asset === "ETH" ? "eth-1d" : year >= 2024 ? "btc-4h" : "btc-1d";
    if (shouldFocus && state.seriesKey !== desired) {
      state.seriesKey = desired;
      syncSeriesButtons();
    }
    if (state.tab !== "overview" && shouldFocus) {
      switchTab("overview");
    }
    await renderChartSeries(shouldFocus ? call : null);
  }
}

function renderInspector(call) {
  if (!call) {
    $("#inspector-body").innerHTML = `<p class="muted">No call selected. Click a chart marker, quick-pick, or Trade Explorer row.</p>`;
    return;
  }
  const st = call.stated || {};
  const fo = call.follower || {};
  const lv = activeLevels(call);
  const tps = (lv.targets || []).length ? lv.targets.slice(0, 3).map(fmtPrice).join(" · ") + (lv.targets.length > 3 ? ` (+${lv.targets.length - 3})` : "") : "None";
  const entryLabel = call.kind === "executed" ? (call.has_stated_entry ? "Stated entry" : "Market proxy (no text entry)") : "Simulated plan fill";
  const postLabel = call.kind === "executed" ? "Prior-close post price" : "Fill price";
  const stopLabel = lv.stop != null ? `Stop (${call.stop_src})` : "Stop";

  $("#inspector-body").innerHTML = `
    <div class="insp-title">
      <strong class="${call.direction === "long" ? "pos" : "neg"}">${esc(call.asset)} ${esc(call.direction)} · ${esc(call.kind)}${call.is_campaign_dup ? " (recap)" : ""}</strong>
      <span class="muted">${esc(fmtDate(call.at))} UTC</span>
    </div>
    <div class="insp-grid">
      <div class="insp-item"><small>${entryLabel}</small><span>${fmtPrice(call.stated_entry)}</span></div>
      <div class="insp-item"><small>${postLabel}</small><span class="warn">${fmtPrice(call.follower_entry)}${call.lag_pct != null ? ` (${fmtPct(call.lag_pct)})` : ""}</span></div>
      <div class="insp-item"><small>${esc(stopLabel)}</small><span class="neg">${fmtPrice(lv.stop)}</span></div>
      <div class="insp-item"><small>Targets (${esc(call.targets_src)})</small><span class="pos">${esc(tps)}</span></div>
      <div class="insp-item"><small>Stated R (single / TP1 R:R)</small><span class="${rClass(st.single_r)}">${fmtR(st.single_r)} · ${st.r_tp1 != null ? st.r_tp1.toFixed(1) + "R" : "—"}</span></div>
      <div class="insp-item"><small>Follower R (single / TP1 R:R)</small><span class="${rClass(fo.single_r)}">${fmtR(fo.single_r)} · ${fo.r_tp1 != null ? fo.r_tp1.toFixed(1) + "R" : "—"}</span></div>
      <div class="insp-item"><small>Pre-res MFE / MAE (stated)</small><span>${fmtPct(st.mfe_pct)} / ${fmtPct(st.mae_pct)}</span></div>
      <div class="insp-item"><small>Pre-res MFE / MAE (follower)</small><span>${fmtPct(fo.mfe_pct)} / ${fmtPct(fo.mae_pct)}</span></div>
    </div>
    <p class="insp-thesis">${esc(call.thesis || "No thesis text extracted.")}${!call.full_horizon && call.status === "scored" ? " (Inside 30-day window.)" : ""}</p>
    <div class="insp-actions">
      <span class="muted">Outcome: ${esc(call.outcome_stated)} · Tags: ${esc((call.setup_tags || []).join(", ") || "—")}</span>
      ${call.post_url ? `<a href="${esc(call.post_url)}" target="_blank" rel="noopener noreferrer">View X post ↗</a>` : ""}
    </div>
  `;
}

function renderQuickPicks() {
  const picks = [
    state.study.calls.find((c) => c.post_id === "2132759475480326197"), // Dec 15 44.3k flip long
    state.study.calls.find((c) => c.post_id === "2130629289817296976"), // Dec 9 48.7k starter short
    state.study.calls.find((c) => c.post_id === "2129467876797202675"), // Dec 6 Short III early loss
    state.study.calls.find((c) => c.post_id === "2128469052800790610"), // Dec 3 52.3k long (with SL/TP)
    state.study.calls.find((c) => c.post_id === "2102692562339598743"), // Sep 23 86k macro short
  ].filter(Boolean);

  $("#quick-pick-list").innerHTML = picks.map((c) => {
    const active = c.id === state.selectedCallId ? "active" : "";
    const lag = c.lag_pct != null ? `Lag ${fmtPct(c.lag_pct)}` : c.kind;
    const lv = activeLevels(c);
    return `
      <button type="button" class="pick-row ${active}" data-pick="${c.id}">
        <span>
          <strong>${esc(c.at.slice(0, 10))} · ${esc(c.asset)} ${esc(c.direction)} ${fmtPrice(c.stated_entry)}</strong>
          <small>${esc(lag)}${lv.stop != null ? " · SL " + fmtPrice(lv.stop) : ""}</small>
        </span>
        <span class="${rClass(lv.single_r)}">${lv.single_r != null ? fmtR(lv.single_r) : esc(lv.first_event || "—")}</span>
      </button>
    `;
  }).join("");

  $$("[data-pick]").forEach((btn) => {
    btn.addEventListener("click", () => selectCall(Number(btn.dataset.pick), true));
  });
}

/* ---------- BESPOKE SVG VISUALS ---------- */
function renderLagHistogram() {
  const lg = state.study.primary.lag;
  const vals = lg.values || [];
  $("#lag-summary").textContent = `Across ${vals.length} unique executed BTC calls with stated entries (prior completed 15m close): median ${fmtPct(lg.median_pct)}, mean ${fmtPct(lg.mean_pct)}, ${lg.gt_1_pct}% arrive >1% in profit.`;

  const bins = [
    { label: "<-2%", lo: -Infinity, hi: -2 },
    { label: "-2 to 0%", lo: -2, hi: 0 },
    { label: "0%", lo: 0, hi: 0.0001 },
    { label: "0 to 0.5%", lo: 0.0001, hi: 0.5 },
    { label: "0.5 to 1%", lo: 0.5, hi: 1 },
    { label: "1 to 2%", lo: 1, hi: 2 },
    { label: "2 to 4%", lo: 2, hi: 4 },
    { label: "≥4%", lo: 4, hi: Infinity },
  ];
  const counts = bins.map((b) => vals.filter((v) => v >= b.lo && v < b.hi).length);
  const maxC = Math.max(...counts, 1);

  const W = 560, H = 215, padL = 28, padR = 12, padT = 20, padB = 42;
  const chartW = W - padL - padR;
  const chartH = H - padT - padB;
  const bw = chartW / bins.length;

  const bars = bins.map((b, i) => {
    const c = counts[i];
    const h = (c / maxC) * chartH;
    const x = padL + i * bw + 6;
    const y = padT + chartH - h;
    const w = bw - 12;
    const fill = b.lo >= 1 ? "#e8c170" : b.lo > 0 ? "#6fd6a7" : "#6c8073";
    return `
      <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" rx="4" fill="${fill}" opacity="0.88" />
      <text x="${(x + w / 2).toFixed(1)}" y="${(y - 6).toFixed(1)}" text-anchor="middle" fill="#edf2ee" font-size="11" font-weight="600">${c}</text>
      <text x="${(x + w / 2).toFixed(1)}" y="${H - 16}" text-anchor="middle" fill="#98a89d" font-size="10">${b.label}</text>
    `;
  }).join("");

  $("#lag-chart").innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Histogram of BTC entry-to-post favorable price movement">
      <line x1="${padL}" y1="${padT + chartH}" x2="${W - padR}" y2="${padT + chartH}" stroke="#27322a" />
      ${bars}
    </svg>
  `;
}

function renderRrAndYearChart() {
  const ts = state.study.primary.trade_shape;
  const y24 = groupRow("follower", "year:2024");
  const y25 = groupRow("follower", "year:2025");
  const y26 = groupRow("follower", "year:2026");

  const rows = [
    { label: `Planned TP1 R:R stated (n=${ts.r_tp1_stated.n})`, val: ts.r_tp1_stated.median, max: 4.5, color: "#6fd6a7", txt: `${ts.r_tp1_stated.median.toFixed(2)}R` },
    { label: `Planned TP1 R:R follower (n=${ts.r_tp1_follower.n})`, val: ts.r_tp1_follower.median, max: 4.5, color: "#e8c170", txt: `${ts.r_tp1_follower.median.toFixed(2)}R` },
    { label: `2024 follower avg R (n=${y24.with_stop})`, val: y24.avg_R_tp1_only, max: 1.0, color: "#f28b82", txt: fmtR(y24.avg_R_tp1_only), signed: true },
    { label: `2025 follower avg R (n=${y25.with_stop})`, val: y25.avg_R_tp1_only, max: 1.0, color: "#6fd6a7", txt: fmtR(y25.avg_R_tp1_only), signed: true },
    { label: `2026 follower avg R (n=${y26.with_stop})`, val: y26.avg_R_tp1_only, max: 1.0, color: "#d5f58b", txt: fmtR(y26.avg_R_tp1_only), signed: true },
  ];

  const W = 560, rowH = 38, padL = 228, padR = 66, padT = 10;
  const H = padT + rows.length * rowH + 14;
  const barW = W - padL - padR;

  const items = rows.map((r, i) => {
    const y = padT + i * rowH;
    let rectHtml = "";
    if (r.signed) {
      const zeroX = padL + barW * 0.48;
      const span = (Math.abs(r.val) / r.max) * (barW * 0.46);
      const x = r.val >= 0 ? zeroX : zeroX - span;
      rectHtml = `
        <line x1="${zeroX}" y1="${y + 4}" x2="${zeroX}" y2="${y + 26}" stroke="#37463b" />
        <rect x="${x.toFixed(1)}" y="${y + 8}" width="${Math.max(span, 3).toFixed(1)}" height="14" rx="3" fill="${r.color}" opacity="0.9" />
      `;
    } else {
      const w = (Math.max(r.val, 0) / r.max) * barW;
      rectHtml = `
        <rect x="${padL}" y="${y + 8}" width="${barW}" height="14" rx="3" fill="#0e1310" />
        <rect x="${padL}" y="${y + 8}" width="${w.toFixed(1)}" height="14" rx="3" fill="${r.color}" opacity="0.9" />
      `;
    }
    return `
      <text x="${padL - 12}" y="${y + 19}" text-anchor="end" fill="#c9d5cc" font-size="11.5">${r.label}</text>
      ${rectHtml}
      <text x="${W - 8}" y="${y + 19}" text-anchor="end" fill="${r.color}" font-size="12" font-weight="600">${r.txt}</text>
    `;
  }).join("");

  $("#rr-year-chart").innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Planned TP1 R:R comparison and yearly follower average R">
      ${items}
    </svg>
  `;
}

function renderMethodologyDigest() {
  const s = state.study;
  const pm = s.primary.matched;
  const rm = s.raw.matched;
  const execS = groupRow("stated", "kind:executed");
  const execF = groupRow("follower", "kind:executed");
  const ca = s.meta.chart_applied;
  $("#method-summary").textContent = `Archive: ${s.meta.posts_archived.toLocaleString()} posts (${s.meta.coverage_start} to ${s.meta.coverage_end_utc} UTC), ${s.meta.originals.toLocaleString()} originals across ${s.meta.chains} chains (${s.meta.multi_post_chains} multi-post update threads). Chart vision pass applied ${ca.stops} stops, ${ca.targets} target sets, and ${ca.entries} entries across ${s.meta.chart_unique_keys} unique chart keys.`;
  $("#method-prose").innerHTML = `
    <div>
      <h3>Primary unique campaigns vs. raw records</h3>
      <p>Unquoted update and recap posts referencing an existing campaign inflate both stated returns and lag tails when scored independently. Primary headline metrics deduplicate ${s.meta.calls_excluded_dups} campaign recaps (${s.meta.calls_unique_campaigns} unique campaigns, ${pm.n} matched stop-bearing calls: <strong>${fmtR(pm.stated_mean_r)}</strong> stated vs. <strong>${fmtR(pm.follower_mean_r)}</strong> follower; executed-only n=${execS.with_stop}: <strong>${fmtR(execS.avg_R_tp1_only)}</strong> vs. <strong>${fmtR(execF.avg_R_tp1_only)}</strong>). Including all ${s.meta.calls_total} raw records yields <strong>${fmtR(rm.stated_mean_r)}</strong> stated vs. <strong>${fmtR(rm.follower_mean_r)}</strong> follower (n=${rm.n}).</p>
    </div>
    <div>
      <h3>Zero-lookahead scoring rules</h3>
      <p>Follower entries use the last completed 15m candle close strictly before publication time (no future bar close). Plan fills clamp inside the triggering candle's traded range and begin stop/target walks on the next bar. Thirds ladders enforce the breakeven stop on every candle after TP1 and reuse the last target when fewer than three targets are given. Exit-price checks use strictly completed candles prior to the exit post (${s.primary.exits_ok_exact}/${s.primary.exits_checked} exact; ${s.primary.exits_ok_tol}/${s.primary.exits_checked} within ±0.2%).</p>
    </div>
  `;
}

/* ---------- TRADE EXPLORER ---------- */
function renderTradesTable() {
  const q = ($("#trade-search").value || "").trim().toLowerCase();
  const asset = $("#filter-asset").value;
  const dir = $("#filter-dir").value;
  const kind = $("#filter-kind").value;
  const scope = $("#filter-scope").value;
  const sort = $("#filter-sort").value;

  $("#th-r").textContent = state.mode === "follower" ? "Follower R" : "Stated R";

  let list = state.study.calls.filter((c) => {
    if (asset === "BTC" && c.asset !== "BTC") return false;
    if (asset === "ETH" && c.asset !== "ETH") return false;
    if (asset === "ALT" && (c.asset === "BTC" || c.asset === "ETH")) return false;
    if (dir !== "all" && c.direction !== dir) return false;
    if (kind !== "all" && c.kind !== kind) return false;
    if (scope === "primary_scored" && (c.is_campaign_dup || c.status !== "scored")) return false;
    if (scope === "primary_all" && c.is_campaign_dup) return false;
    if (scope === "with_stop" && (c.is_campaign_dup || c.status !== "scored" || activeLevels(c).single_r == null)) return false;
    if (scope === "dec2026" && c.at < "2026-12-04T00:00:00") return false;
    if (q) {
      const lv = activeLevels(c);
      const hay = `${c.at} ${c.post_id} ${c.asset} ${c.direction} ${c.thesis} ${(c.setup_tags || []).join(" ")} ${c.stated_entry ?? ""} ${c.follower_entry ?? ""} ${lv.stop ?? ""} ${(lv.targets || []).join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  list.sort((a, b) => {
    const ra = a[state.mode]?.single_r;
    const rb = b[state.mode]?.single_r;
    if (sort === "oldest") return a.at.localeCompare(b.at);
    if (sort === "lag_desc") return (b.lag_pct ?? -999) - (a.lag_pct ?? -999);
    if (sort === "r_desc") return (rb ?? -999) - (ra ?? -999);
    if (sort === "r_asc") return (ra ?? 999) - (rb ?? 999);
    return b.at.localeCompare(a.at);
  });

  $("#trade-count").textContent = `Showing ${list.length} records (${state.mode === "follower" ? "prior-close follower" : "stated entry"} view).`;

  $("#trades-tbody").innerHTML = list.map((c) => {
    const m = activeLevels(c);
    const dirCls = c.direction === "long" ? "status-long" : "status-short";
    const chartable = c.status === "scored" && (c.asset === "BTC" || c.asset === "ETH");
    const stopTp = `${m.stop != null ? fmtPrice(m.stop) : "—"} / ${m.targets?.length ? fmtPrice(m.targets[0]) : "—"}`;
    const outcome = c.status === "scored" ? (m.first_event || "neither") : c.status.replace(/_/g, " ");
    const outCls = outcome === "tp1" ? "status-long" : outcome === "stop" ? "status-short" : "status-neutral";
    const dupTag = c.is_campaign_dup ? ` <span class="muted">(recap)</span>` : "";

    return `
      <tr class="${chartable ? "clickable" : ""}" ${chartable ? `data-call-id="${c.id}"` : ""}>
        <td>${esc(fmtDate(c.at))}</td>
        <td><span class="status-cell ${dirCls}">${esc(c.asset)} ${esc(c.direction)}</span> <span class="muted">${esc(c.kind)}</span>${dupTag}</td>
        <td class="num">${fmtPrice(c.stated_entry)}${c.kind === "executed" && !c.has_stated_entry && c.status === "scored" ? ' <span class="muted">(px)</span>' : ""}</td>
        <td class="num">${c.status === "scored" ? fmtPrice(c.follower_entry) : "—"}</td>
        <td class="num ${c.lag_pct != null && c.lag_pct >= 1 ? "warn" : ""}">${c.lag_pct != null ? fmtPct(c.lag_pct) : "—"}</td>
        <td class="num">${esc(stopTp)}</td>
        <td class="num ${rClass(m.single_r)}">${fmtR(m.single_r)}</td>
        <td class="num">${c.status === "scored" ? `${fmtPct(m.mfe_pct)} / ${fmtPct(m.mae_pct)}` : "—"}</td>
        <td><span class="status-cell ${outCls}">${esc(outcome)}</span></td>
        <td class="wrap">
          <span>${esc((c.setup_tags || []).slice(0, 3).join(", ") || "—")}</span>
          <span class="thesis-snippet">${esc(c.thesis || "")}</span>
        </td>
        <td>${c.post_url ? `<a href="${esc(c.post_url)}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()">X ↗</a>` : "—"}</td>
      </tr>
    `;
  }).join("");

  $$("#trades-tbody tr[data-call-id]").forEach((tr) => {
    tr.addEventListener("click", () => selectCall(Number(tr.dataset.callId), true));
  });
}

/* ---------- SETUP SCORECARD ---------- */
function renderSetups() {
  const rows = state.study.scorecard[state.mode] || [];
  const tags = rows
    .filter((r) => r.group.startsWith("tag:") && r.scored >= 10)
    .sort((a, b) => (b.avg_R_tp1_only ?? -99) - (a.avg_R_tp1_only ?? -99));

  const m = state.study.primary.matched;
  $("#setup-mode-note").textContent =
    `${state.mode === "follower" ? "Prior-close follower" : "Stated-entry"} view across ${state.study.primary.status_counts.scored} unique scored campaigns (${m.n} with usable stops). Note the small stop-bearing sample sizes per tag — treat R values as descriptive, not validated edge.`;

  const maxAbs = Math.max(...tags.map((t) => Math.abs(t.avg_R_tp1_only || 0)), 1);
  $("#setup-tbody").innerHTML = tags.map((r) => {
    const val = r.avg_R_tp1_only;
    const pct = val != null ? Math.min(100, (Math.abs(val) / maxAbs) * 50) : 0;
    const left = val != null && val >= 0 ? 50 : 50 - pct;
    const fill = val >= 0 ? "var(--green)" : "var(--red)";
    return `
      <tr>
        <td><strong>${esc(r.group.slice(4))}</strong></td>
        <td class="num">${r.scored}</td>
        <td class="num">${r.with_stop}</td>
        <td class="num">${r.tp1_first_pct}%</td>
        <td class="num">${r.stop_first_pct}%</td>
        <td class="num ${rClass(val)}">
          <span class="r-bar-cell">
            <span>${fmtR(val)}</span>
            <span class="r-bar-track"><span class="r-bar-fill" style="left:${left}%;width:${pct}%;background:${fill}"></span></span>
          </span>
        </td>
        <td class="num ${rClass(r.med_R_tp1_only)}">${fmtR(r.med_R_tp1_only)}</td>
        <td class="num ${rClass(r.avg_R_ladder)}">${fmtR(r.avg_R_ladder)}</td>
        <td class="num neg">${Number(r.mae_med).toFixed(1)}%</td>
      </tr>
    `;
  }).join("");

  const segOrder = ["ALL", "BTC long", "BTC short", "ETH long", "ALT long", "kind:executed", "kind:plan", "levels:chart", "levels:text", "year:2024", "year:2025", "year:2026"];
  const segRows = segOrder.map((k) => rows.find((r) => r.group === k)).filter(Boolean);
  $("#segment-tbody").innerHTML = segRows.map((r) => `
    <tr>
      <td><strong>${esc(r.group)}</strong></td>
      <td class="num">${r.scored}</td>
      <td class="num">${r.with_stop}</td>
      <td class="num">${r.tp1_first_pct}%</td>
      <td class="num ${rClass(r.avg_R_tp1_only)}">${fmtR(r.avg_R_tp1_only)}</td>
      <td class="num neg">${Number(r.mae_med).toFixed(1)}%</td>
    </tr>
  `).join("");

  const p = state.study.primary;
  const ts = p.trade_shape;
  const oc = p.outcomes_scored;
  $("#shape-caption").textContent = `Measured on unique campaigns: stops n=${ts.stop_pct_stated.n}, planned TP1 R:R n=${ts.r_tp1_stated.n}, first known partial n=${ts.first_partial_pct.n}, leverage n=${ts.leverage.n}. Quartiles use inclusive linear interpolation.`;
  $("#shape-summary").innerHTML = `
    <div class="shape-item"><small>Stop distance (n=${ts.stop_pct_stated.n})</small><strong>${ts.stop_pct_stated.median}% → ${ts.stop_pct_follower.median}%</strong><small>Stated IQR ${ts.stop_pct_stated.q25}–${ts.stop_pct_stated.q75}% · follower IQR ${ts.stop_pct_follower.q25}–${ts.stop_pct_follower.q75}%</small></div>
    <div class="shape-item"><small>Planned TP1 R:R (n=${ts.r_tp1_stated.n})</small><strong>${ts.r_tp1_stated.median}R → ${ts.r_tp1_follower.median}R</strong><small>Stated median vs. prior-close follower</small></div>
    <div class="shape-item"><small>First known partial (n=${ts.first_partial_pct.n})</small><strong>${ts.first_partial_pct.median}%</strong><small>IQR ${ts.first_partial_pct.q25}–${ts.first_partial_pct.q75}%</small></div>
    <div class="shape-item"><small>Stated leverage (n=${ts.leverage.n})</small><strong>${ts.leverage.median.toFixed(2)}x</strong><small>IQR ${ts.leverage.q25.toFixed(2)}–${ts.leverage.q75.toFixed(2)}x</small></div>
    <div class="shape-item"><small>Update events (unique campaigns)</small><strong>${ts.events.partial} partials / ${ts.events.stopped} stops</strong><small>${ts.events.closed} full closes · ${ts.events.target_hit} target hits</small></div>
    <div class="shape-item"><small>Extracted outcomes (${p.status_counts.scored} scored)</small><strong>${oc.win || 0}W / ${oc.loss || 0}L / ${oc.breakeven || 0}BE</strong><small>${oc.open || 0} open · ${oc.unknown || 0} unknown (no inferred win rate)</small></div>
  `;
}

/* ---------- SWEEP & LIQUIDITY TESTS ---------- */
function renderTests() {
  const sw = state.study.sweep;
  if (sw) {
    const best = sw.best_config;
    const alLive = sw.level_alignment_unconsumed;
    const alHist = sw.level_alignment_historical;
    $("#sweep-kpis").innerHTML = `
      <div class="mini-kpi"><small>Positive configs (train → test)</small><strong>${Math.round(100 * sw.positive_train / sw.qualified_configs)}% → ${Math.round(100 * sw.positive_test / sw.qualified_configs)}%</strong><small>${sw.positive_train} train · ${sw.positive_test} test of ${sw.qualified_configs}</small></div>
      <div class="mini-kpi"><small>Mean config R (train / test)</small><strong class="neg">${sw.mean_train_r.toFixed(2)}R / ${sw.mean_test_r.toFixed(2)}R</strong><small>Train/test correlation r = ${sw.train_test_corr}</small></div>
      <div class="mini-kpi"><small>Best train config holdout</small><strong class="neg">${fmtR(best.test.avgR)}</strong><small>Train ${fmtR(best.train.avgR)} · random baseline ${fmtR(sw.random_baseline_test_r)}</small></div>
      <div class="mini-kpi"><small>Live unconsumed levels (0.2%)</small><strong>${alLive.all_levels.on_level_pct}% vs ${alLive.all_levels.chance_pct}%</strong><small>Across ${alLive.all_levels.calls} unique BTC entries (random chance)</small></div>
    `;

    // Unclamped scatter plot computed from data bounds
    const xs = sw.scatter.map((d) => d[0]);
    const ys = sw.scatter.map((d) => d[1]);
    const minX = Math.min(...xs, -0.5) - 0.03;
    const maxX = Math.max(...xs, 0.25) + 0.03;
    const minY = Math.min(...ys, -0.6) - 0.04;
    const maxY = Math.max(...ys, 0.25) + 0.04;
    const W = 540, H = 260, pL = 44, pR = 16, pT = 16, pB = 34;
    const sx = (x) => pL + ((x - minX) / (maxX - minX)) * (W - pL - pR);
    const sy = (y) => pT + (1 - (y - minY) / (maxY - minY)) * (H - pT - pB);

    const dots = sw.scatter.map(([tr, te]) => {
      const col = tr > 0 && te > 0 ? "#6fd6a7" : tr > 0 ? "#e8c170" : "#5e7063";
      return `<circle cx="${sx(tr).toFixed(1)}" cy="${sy(te).toFixed(1)}" r="2.3" fill="${col}" opacity="0.65" />`;
    }).join("");

    $("#sweep-scatter").innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Scatter plot of training vs holdout average R across 792 mechanical sweep configs">
        <line x1="${sx(0).toFixed(1)}" y1="${pT}" x2="${sx(0).toFixed(1)}" y2="${H - pB}" stroke="#37463b" stroke-dasharray="3,3" />
        <line x1="${pL}" y1="${sy(0).toFixed(1)}" x2="${W - pR}" y2="${sy(0).toFixed(1)}" stroke="#37463b" stroke-dasharray="3,3" />
        ${dots}
        <text x="${W / 2}" y="${H - 8}" text-anchor="middle" fill="#98a89d" font-size="11">Training avg R (exits &lt; 2025-01-01)</text>
        <text x="14" y="${H / 2}" text-anchor="middle" fill="#98a89d" font-size="11" transform="rotate(-90 14 ${H / 2})">Holdout avg R (2025–26)</text>
      </svg>
    `;

    $("#sweep-align").innerHTML = `
      <table class="data-table compact">
        <thead><tr><th>Level family (0.2%, n=${alLive.all_levels.calls})</th><th class="num">Unconsumed live</th><th class="num">Historical 180d</th></tr></thead>
        <tbody>
          <tr><td>Previous week / month highs &amp; lows</td><td class="num">${alLive.week_month.on_level_pct}% vs ${alLive.week_month.chance_pct}%</td><td class="num">${alHist.week_month.on_level_pct}% vs ${alHist.week_month.chance_pct}%</td></tr>
          <tr><td>Confirmed daily pivots</td><td class="num">${alLive.pivots.on_level_pct}% vs ${alLive.pivots.chance_pct}%</td><td class="num">${alHist.pivots.on_level_pct}% vs ${alHist.pivots.chance_pct}%</td></tr>
          <tr><td>All detector levels</td><td class="num">${alLive.all_levels.on_level_pct}% vs ${alLive.all_levels.chance_pct}%</td><td class="num">${alHist.all_levels.on_level_pct}% vs ${alHist.all_levels.chance_pct}%</td></tr>
        </tbody>
      </table>
    `;

    $("#sweep-top-tbody").innerHTML = sw.top8.map((c) => `
      <tr>
        <td>${esc(c.levels)} · d=${c.depth} · rec=${c.reclaim} · ${esc(c.entry)} · buf=${c.buf} · ${c.tp1R.toFixed(1)}R · mr=${c.maxrisk}</td>
        <td class="num ${rClass(c.train.avgR)}">${fmtR(c.train.avgR)}</td>
        <td class="num ${rClass(c.test.avgR)}">${fmtR(c.test.avgR)}</td>
        <td class="num">${c.test.n}</td>
      </tr>
    `).join("");
  }

  const lq = state.study.liqtest;
  if (lq) {
    const a = lq.summary.all;
    $("#liq-subtitle").textContent = `${a.n} deduplicated executed BTC entries (Sep 20 – Dec 16, 2026) measured against strictly completed pre-arrival hourly heatmaps (k ≥ 1h before publication). 50p = random chance.`;
    $("#liq-kpis").innerHTML = `
      <div class="mini-kpi"><small>Executed BTC entries</small><strong>${a.n}</strong><small>Strict prior hours (k ≥ 1h)</small></div>
      <div class="mini-kpi"><small>Mean at-level fuel</small><strong>${Math.round(a.at_mean)}p</strong><small>50p = random chance</small></div>
      <div class="mini-kpi"><small>Mean run-in fuel (1% prior)</small><strong>${Math.round(a.run_mean)}p</strong><small>Fuel swept to reach level</small></div>
      <div class="mini-kpi"><small>Top-20% cluster hits</small><strong>${a.at_top20} / ${a.n}</strong><small>${(a.n * 0.2).toFixed(1)} expected (p=${a.at_p})</small></div>
    `;

    const W = 900, H = 92, pL = 24, pR = 24;
    const sx = (p) => pL + (p / 100) * (W - pL - pR);
    const pts = lq.rows.map((r, i) => {
      const y = 30 + (i % 3) * 14;
      const col = r.at_pct >= 80 ? "#6fd6a7" : r.direction === "long" ? "#98b8a6" : "#d98d86";
      return `<circle cx="${sx(r.at_pct).toFixed(1)}" cy="${y}" r="4.5" fill="${col}" opacity="0.88"><title>${esc(r.at.slice(0, 10))} ${r.direction} ${fmtPrice(r.entry)}: ${Math.round(r.at_pct)}p at-level</title></circle>`;
    }).join("");
    $("#liq-strip").innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Distribution of pre-arrival Hyperliquid cluster percentiles across executed BTC entries">
        <rect x="${sx(80)}" y="14" width="${sx(100) - sx(80)}" height="56" fill="rgba(111,214,167,0.08)" rx="4" />
        <line x1="${pL}" y1="44" x2="${W - pR}" y2="44" stroke="#27322a" />
        <line x1="${sx(50)}" y1="14" x2="${sx(50)}" y2="70" stroke="#98a89d" stroke-dasharray="3,3" />
        <line x1="${sx(80)}" y1="14" x2="${sx(80)}" y2="70" stroke="#6fd6a7" stroke-dasharray="3,3" />
        ${pts}
        <text x="${sx(0)}" y="84" fill="#98a89d" font-size="11">0p</text>
        <text x="${sx(50)}" y="84" text-anchor="middle" fill="#98a89d" font-size="11">50p (chance)</text>
        <text x="${sx(80)}" y="84" text-anchor="middle" fill="#6fd6a7" font-size="11">80p (top-20% cluster)</text>
        <text x="${sx(100)}" y="84" text-anchor="end" fill="#98a89d" font-size="11">100p</text>
      </svg>
    `;

    const groups = [
      ["All executed entries", lq.summary.all],
      ["Longs", lq.summary.long],
      ["Shorts", lq.summary.short],
      ["Tagged liquidity_sweep", lq.summary.liquidity_sweep_tag],
      ["Fades (reversals)", lq.summary.fade_entries],
      ["Breakouts / breakdowns", lq.summary.breakout_entries],
    ];
    $("#liq-group-tbody").innerHTML = groups.map(([name, g]) => `
      <tr>
        <td>${esc(name)}</td>
        <td class="num">${g.n}</td>
        <td class="num">${Math.round(g.at_mean)}p</td>
        <td class="num">${Math.round(g.run_mean)}p</td>
        <td class="num">${g.at_top20} <span class="muted">(${(g.n * 0.2).toFixed(1)})</span></td>
      </tr>
    `).join("");

    const fmtM = (x) => (x >= 1e6 ? "$" + (x / 1e6).toFixed(1) + "M" : "$" + Math.round(x / 1e3) + "k");
    $("#liq-rows-tbody").innerHTML = [...lq.rows].reverse().map((r) => {
      const dirCls = r.direction === "long" ? "status-long" : "status-short";
      return `
        <tr>
          <td>${esc(fmtDate(r.at))}</td>
          <td><span class="status-cell ${dirCls}">${esc(r.direction)}</span> <span class="muted">${r.hours_before_post}h prior</span></td>
          <td class="num">${fmtPrice(r.entry)}</td>
          <td class="num">${fmtPrice(r.mark)} <span class="muted">(${r.dist_pct > 0 ? "+" : ""}${r.dist_pct}%)</span></td>
          <td class="num ${r.at_pct >= 80 ? "pos" : ""}">${Math.round(r.at_pct)}p <span class="muted">${fmtM(r.at_usd)}</span></td>
          <td class="num ${r.run_pct >= 80 ? "pos" : ""}">${Math.round(r.run_pct)}p <span class="muted">${fmtM(r.run_usd)}</span></td>
          <td>${r.post_url ? `<a href="${esc(r.post_url)}" target="_blank" rel="noopener noreferrer">X ↗</a>` : "—"}</td>
        </tr>
      `;
    }).join("");
  }
}

/* ---------- NAVIGATION & WIRING ---------- */
function switchTab(tabName) {
  state.tab = tabName;
  $$(".tab").forEach((b) => {
    const active = b.dataset.tab === tabName;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", String(active));
  });
  $$(".tab-panel").forEach((p) => {
    p.hidden = p.id !== `panel-${tabName}`;
  });
  if (tabName === "overview" && state.chart) {
    const el = $("#tv-chart");
    state.chart.applyOptions({ width: el.clientWidth, height: el.clientHeight });
  }
}

function syncSeriesButtons() {
  $$("#series-switch button").forEach((b) => {
    b.classList.toggle("active", b.dataset.series === state.seriesKey);
  });
}

function wireEvents() {
  $$(".tab").forEach((b) => {
    b.addEventListener("click", () => switchTab(b.dataset.tab));
  });
  $('[data-nav="overview"]').addEventListener("click", (e) => {
    e.preventDefault();
    switchTab("overview");
  });

  $$(".mode-switch button").forEach((b) => {
    b.addEventListener("click", async () => {
      state.mode = b.dataset.mode;
      $$(".mode-switch button").forEach((x) => x.classList.toggle("active", x.dataset.mode === state.mode));
      renderKpis();
      renderQuickPicks();
      renderTradesTable();
      renderSetups();
      const sel = state.study.calls.find((c) => c.id === state.selectedCallId);
      if (sel) renderInspector(sel);
      await renderChartSeries(null);
    });
  });

  $$("#series-switch button").forEach((b) => {
    b.addEventListener("click", async () => {
      state.seriesKey = b.dataset.series;
      syncSeriesButtons();
      const asset = state.seriesKey.startsWith("eth") ? "ETH" : "BTC";
      const sel = state.study.calls.find((c) => c.id === state.selectedCallId);
      if (sel && sel.asset !== asset) {
        state.selectedCallId = null;
        renderInspector(null);
        renderQuickPicks();
      }
      await renderChartSeries(null);
    });
  });

  $("#marker-filter").addEventListener("change", async (e) => {
    state.markerFilter = e.target.value;
    await renderChartSeries(null);
  });

  $("#reset-zoom").addEventListener("click", async () => {
    state.selectedCallId = null;
    clearPriceLines();
    renderInspector(null);
    renderQuickPicks();
    const bars = await loadCandles(state.seriesKey);
    await renderChartSeries(null);
    fitDefaultRange(bars);
  });

  ["#trade-search", "#filter-asset", "#filter-dir", "#filter-kind", "#filter-scope", "#filter-sort"].forEach((id) => {
    $(id).addEventListener("input", renderTradesTable);
    $(id).addEventListener("change", renderTradesTable);
  });
}

async function boot() {
  try {
    const res = await fetch("./data/study.json");
    if (!res.ok) throw new Error(`HTTP ${res.status} loading study.json`);
    state.study = await res.json();

    wireEvents();
    renderKpis();
    renderLagHistogram();
    renderRrAndYearChart();
    renderMethodologyDigest();
    renderTradesTable();
    renderSetups();
    renderTests();

    const defaultCall =
      state.study.calls.find((c) => c.post_id === "2128469052800790610") ||
      state.study.calls.find((c) => !c.is_campaign_dup && c.status === "scored" && c.asset === "BTC");
    if (defaultCall) {
      state.selectedCallId = defaultCall.id;
      renderInspector(defaultCall);
    }
    renderQuickPicks();
    await renderChartSeries(defaultCall);
  } catch (err) {
    $("#kpi-strip").innerHTML = `<div class="kpi"><span class="kpi-label">Load error</span><strong class="kpi-value neg">${esc(err.message)}</strong><span class="kpi-sub">Run <code>python3 serve.py</code> from the repo root.</span></div>`;
  }
}

boot();

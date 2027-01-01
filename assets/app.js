"use strict";
(function () {
  const C = { blue: "#1a34e8", gray: "#8c8c8c", red: "#e0281e", asr: "#7c3aed", dam: "#9f1239", tum: "#0d9488", ddm: "#d97706", axis: "#1a34e8" };
  const DAY = 864e5;
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const ms = (n) => Date.UTC(Math.floor(n / 1e4), Math.floor(n / 100) % 100 - 1, n % 100);
  const iso = (t) => new Date(t).toISOString().slice(0, 10);
  const pc = (v, n = 2) => (v == null ? "—" : v.toFixed(n).replace("-", "−") + "%");
  const sg = (v, n = 2) => (v == null ? "—" : !+v.toFixed(n) ? (0).toFixed(n) : (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(n));
  const LV = {
    green: ["平静", "bg-emerald-50 text-emerald-700 border-emerald-300"],
    amber: ["观察", "bg-amber-50 text-amber-800 border-amber-300"],
    red: ["触发", "bg-rose-50 text-rose-700 border-rose-300"],
  };
  const badge = (lv) => `<span class="text-[11px] font-bold px-2 py-0.5 rounded border whitespace-nowrap ${LV[lv][1]}">${LV[lv][0]}</span>`;

  // 主要周期标记：[起, 止, 文字]
  const EVENTS = [
    ["1994-02-04", "1995-02-01", "94 加息"], ["2000-03-24", null, "科网顶"], ["2008-09-15", "2009-06-30", "金融危机"],
    ["2011-08-05", null, "美债降级"], ["2018-10-03", "2018-12-24", "18Q4"], ["2020-03-23", null, "疫情"],
    ["2022-03-16", "2023-07-26", "急加息"],
  ];
  const RANGES = [["1Y", 1], ["5Y", 5], ["10Y", 10], ["20Y", 20], ["ALL", 0]];

  const S = { range: "ALL", events: true, redKey: "asr", redAll: false, hide: {}, hover: null };
  let D, P, chart;

  fetch("data/erp_data.json?t=" + Math.floor(Date.now() / 6e5) + "&v=4")
    .then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
    .then((d) => { D = d; render(); })
    .catch((e) => {
      $("dataDate").textContent = "读取失败";
      $("stateText").textContent = "暂无数据";
      showBanner("数据文件读取失败（" + e.message + "），请刷新页面重试。");
    });

  function showBanner(t) { const b = $("banner"); b.textContent = t; b.classList.remove("hidden"); }

  function render() {
    S.redKey = D.red_models[0].key;      // 第一个是默认红线
    header(); prepare(); lineCards(); ranges(); drawChart(); insight(); guide(); framework(); sources();
  }

  function header() {
    const L = D.latest, up = new Date(D.meta.updated_at_utc);
    $("dataDate").textContent = L.date + "（美股收盘）";
    $("updatedAt").textContent = up.toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short" });
    gauge();
    const msg = [], stale = D.sources.filter((x) => x.status === "stale");
    if ((Date.now() - up) / DAY > 5) msg.push("本页已超过五天没有更新，下面显示的是最后一次有效数据。");
    if (stale.length) msg.push("以下来源已过期，沿用上次有效数据：" + stale.map((x) => `${x.name}（${x.as_of}）`).join("、") + "。");
    if (D.red_models[0].key !== "asr") msg.push("默认红线（ASR 方法重建）暂时没有数据，改为显示参考模型 " + D.red_models[0].name + "。");
    else if (!D.red_info.ok) msg.push(`红线没有更新：${D.red_info.error}。现在显示的是 ${D.red_info.date} 的值。`);
    if (msg.length) showBanner(msg.join(""));
  }

  // 当前红线模型对应的一整套判定与解读
  const view = () => D.views[S.redKey];
  const isMain = () => S.redKey === D.red_models[0].key;

  function gauge() {
    const s = view().summary;
    $("cushion").textContent = s.cushion;
    $("cushionBar").style.width = s.cushion + "%";
    const col = s.cushion < 35 ? ["text-amber-600", "bg-amber-500"] : s.cushion < 65 ? ["text-slate-700", "bg-slate-500"] : ["text-emerald-600", "bg-emerald-500"];
    $("cushion").className = "text-2xl font-black num " + col[0];
    $("cushionBar").className = "h-full " + col[1];
    const t = { green: ["border-emerald-300 bg-emerald-50", "text-emerald-800"], amber: ["border-amber-300 bg-amber-50", "text-amber-800"], red: ["border-rose-300 bg-rose-50", "text-rose-800"] }[s.tone];
    $("stateBox").className = "rounded-lg px-4 py-3 border max-w-[320px] " + t[0];
    $("stateText").className = "text-sm font-bold mt-0.5 " + t[1];
    $("stateText").textContent = "● " + s.state;
  }

  function prepare() {
    const s = D.series, x = s.d.map(ms), pts = (a) => a.map(([d, v]) => ({ x: ms(d), y: v }));
    const blue = [], gray = [];
    x.forEach((t, i) => { blue.push({ x: t, y: s.blue[i] }); if (s.gray[i] != null) gray.push({ x: t, y: s.gray[i] }); });
    const red = pts(s.red_m), redY = pts(s.red_y);
    P = { blue, gray, reds: { asr: pts(s.red_asr || []), dam: red, tum: pts(s.red_tum), ddm: pts(s.red_ddm) }, damY: redY, last: x[x.length - 1] };
    pickRed(S.redKey);
  }

  // 选中的红线模型；只有 Damodaran 在 2008 年 9 月以前是年末值
  const redModel = () => D.red_models.find((m) => m.key === S.redKey);
  function pickRed(k) {
    S.redKey = k; P.red = P.reds[k];
    P.redYonly = k === "dam" ? P.damY : []; P.redY = k === "dam" ? P.damY.concat(P.red.slice(0, 1)) : [];
  }

  function lineCards() {
    const L = D.latest, R = redModel();
    const defs = [
      ["blue", "蓝线：前瞻 ERP", "前瞻盈利收益率 − 10 年期美债", L.blue, L.blue_pct, L.blue_since + " 年以来", L.blue_1m, L.date + " · 日频"],
      ["gray", "灰线：实际利率口径", "前瞻盈利收益率 − 10 年期 TIPS", L.gray, L.gray_pct, L.gray_since + " 年以来", L.gray_1m, L.date + " · 日频"],
      ["red", `红线：事前 ERP（${R.name}）`, R.how + (isMain() ? "" : "；参考模型"), R.value, R.pct, R.since + " 年以来", R.m1, R.date + " · 月频，非每日"],
    ];
    $("lineCards").innerHTML = defs.map(([k, n, f, v, p, since, m, dt]) => `
      <button data-k="${k}" aria-pressed="${!S.hide[k]}" class="flex flex-col justify-start items-stretch text-left rounded-lg border border-slate-200 bg-white hover:bg-slate-50 p-3 ${S.hide[k] ? "opacity-50" : ""}">
        <div class="flex items-center justify-between gap-2"><span class="text-xs font-bold text-slate-800 flex items-center gap-2"><i class="inline-block w-4 h-1 rounded" style="background:${C[k]}"></i>${n}</span><span class="tg text-[11px] text-slate-400 whitespace-nowrap">${S.hide[k] ? "已隐藏" : "显示中"}</span></div>
        <div class="text-[11px] text-slate-500 mt-0.5">${f}</div>
        <div class="flex items-baseline gap-3 mt-1.5 num"><span class="text-2xl font-black" style="color:${k === "gray" ? "#5f6670" : C[k]}">${pc(v)}</span>
          <span class="text-xs text-slate-600">${since}第 <strong>${Math.round(p)}</strong> 百分位</span></div>
        <div class="text-[11px] text-slate-500 mt-1 num">近一个月 ${sg(m)} 个百分点 · ${dt}</div>
      </button>`).join("");
    $("lineCards").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
      const k = b.dataset.k; S.hide[k] = !S.hide[k];
      b.setAttribute("aria-pressed", String(!S.hide[k]));
      b.classList.toggle("opacity-50", !!S.hide[k]);
      b.querySelector(".tg").textContent = S.hide[k] ? "已隐藏" : "显示中";
      refresh();
    }));
  }

  function ranges() {
    const on = "px-3 py-1.5 rounded-lg text-xs font-bold bg-slate-900 text-white", off = "px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 text-slate-700 hover:bg-slate-200";
    const paint = () => $("ranges").querySelectorAll("button").forEach((b) => { b.className = b.dataset.r === S.range ? on : off; });
    $("ranges").innerHTML = RANGES.map(([r]) => `<button data-r="${r}">${r}</button>`).join("");
    $("ranges").addEventListener("click", (e) => { const r = e.target.dataset.r; if (r) { S.range = r; paint(); refresh(); } });
    paint();
    $("btnEvents").addEventListener("click", (e) => { S.events = !S.events; e.target.textContent = S.events ? "隐藏周期标记" : "显示周期标记"; refresh(); });
    const paintRed = () => $("redPick").querySelectorAll("button").forEach((b) => { const s = b.dataset.m === S.redKey; b.className = s ? on : off; b.setAttribute("aria-pressed", String(s)); });
    $("redPick").innerHTML = D.red_models.map((m) => `<button data-m="${m.key}">${m.name}${m === D.red_models[0] ? "（默认）" : "（参考）"}</button>`).join("");
    $("redPick").addEventListener("click", (e) => { const m = e.target.dataset.m; if (m) { pickRed(m); S.hide.red = false; paintRed(); gauge(); lineCards(); refresh(); insight(); framework(); } });
    $("btnRedAll").addEventListener("click", (e) => { S.redAll = !S.redAll; e.target.className = S.redAll ? on : off; e.target.setAttribute("aria-pressed", String(S.redAll)); refresh(); });
    paintRed();
    const rows = D.red_models[0].periods.map((p, i) => `<tr class="border-t border-slate-100"><td class="py-1.5 pr-3 font-semibold text-slate-800 whitespace-nowrap">${p[0]}</td>${D.red_models.map((m) => { const q = m.periods[i]; return `<td class="py-1.5 pr-3 whitespace-nowrap">${q[1] == null ? "没有数据" : pc(q[1]) + " 至 " + pc(q[2])}</td>`; }).join("")}</tr>`);
    rows.push(`<tr class="border-t border-slate-100"><td class="py-1.5 pr-3 font-semibold text-slate-800 whitespace-nowrap">最新值</td>${D.red_models.map((m) => `<td class="py-1.5 pr-3 whitespace-nowrap"><strong>${pc(m.value)}</strong>，2008 年 9 月以来第 ${Math.round(m.pct_2008)} 百分位</td>`).join("")}</tr>`);
    $("redPeriods").innerHTML = `<table class="w-full min-w-[640px] text-left num"><thead class="text-slate-500"><tr><th class="py-1.5 pr-3 font-medium">时期</th>${D.red_models.map((m) => `<th class="py-1.5 pr-3 font-medium">${m.name}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table>`;
  }

  // ---------- 图表 ----------
  function xrange() {
    const y = RANGES.find((r) => r[0] === S.range)[1], end = P.last;
    if (!y) return [Date.UTC(1988, 0, 1), end + 90 * DAY];
    const d = new Date(end); d.setUTCFullYear(d.getUTCFullYear() - y);
    return [+d, end + y * 3 * DAY];
  }
  const slice = (a, lo, hi) => {
    let i = a.findIndex((p) => p.x >= lo); if (i < 0) return a.slice(-1); i = Math.max(0, i - 1);
    return a.slice(i).filter((p) => p.x <= hi);
  };
  const nearest = (a, t, before) => {
    let lo = 0, hi = a.length - 1; if (hi < 0 || (before && t < a[0].x)) return null;
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (a[m].x <= t) lo = m; else hi = m - 1; }
    if (!before && lo + 1 < a.length && Math.abs(a[lo + 1].x - t) < Math.abs(a[lo].x - t)) lo++;
    return a[lo];
  };

  function datasets(lo, hi) {
    const short = S.range === "1Y" || S.range === "5Y";
    const base = { borderWidth: 1.4, pointRadius: 0, tension: 0, parsing: false, normalized: true };
    return [
      { ...base, label: "gray", data: slice(P.gray, lo, hi), borderColor: C.gray, hidden: S.hide.gray },
      { ...base, label: "blue", data: slice(P.blue, lo, hi), borderColor: C.blue, hidden: S.hide.blue },
      { ...base, label: "redY", data: lo < P.red[0].x ? slice(P.redY, lo, hi) : [], borderColor: C.red, borderDash: [5, 4], pointRadius: 2, pointBackgroundColor: C.red, hidden: S.hide.red },
      { ...base, label: "red", data: slice(P.red, lo, hi), borderColor: C.red, borderWidth: 1.8, pointRadius: short ? 2.2 : 0, pointBackgroundColor: C.red, hidden: S.hide.red },
      ...(S.redAll ? D.red_models.filter((m) => m.key !== S.redKey).map((m) => ({ ...base, label: m.key, data: slice(P.reds[m.key], lo, hi), borderColor: C[m.key], borderDash: [4, 3], borderWidth: 1.5 })) : []),
    ];
  }

  function ybounds(ds, lo) {
    if (S.range === "ALL") return [-4, 10];
    let a = 0, b = 2.5;
    ds.forEach((d) => { if (!d.hidden) d.data.forEach((p) => { if (p.x >= lo) { a = Math.min(a, p.y); b = Math.max(b, p.y); } }); });
    return [Math.floor(a - .3), Math.ceil(b + .4)];
  }

  function xticks(lo, hi) {
    const out = [], narrow = $("chartBox").clientWidth < 560;
    if (S.range === "1Y") {
      const d = new Date(lo); let y = d.getUTCFullYear(), m = d.getUTCMonth() + 1;
      for (;; m++) { const t = Date.UTC(y, m, 1); if (t > hi) break; if (!(m % (narrow ? 3 : 2))) out.push({ value: t }); }
      return out;
    }
    const step = { "5Y": 1, "10Y": narrow ? 2 : 1, "20Y": narrow ? 5 : 2, ALL: narrow ? 10 : 5 }[S.range];
    for (let y = new Date(lo).getUTCFullYear(); y <= new Date(hi).getUTCFullYear(); y++) if (y % step === 0) { const t = Date.UTC(y, 0, 1); if (t >= lo && t <= hi) out.push({ value: t }); }
    return out;
  }

  const overlay = {
    id: "overlay",
    beforeDatasetsDraw(ch) {
      const { ctx, chartArea: a, scales: { x, y } } = ch, font = "-apple-system, 'PingFang SC', sans-serif";
      ctx.save();
      ctx.beginPath(); ctx.rect(a.left, a.top, a.width, a.height); ctx.clip();
      if (S.events) {
        let row = 0, lastX = -1e9;
        ctx.font = `11px ${font}`;
        EVENTS.forEach(([s, e, t]) => {
          const x0 = x.getPixelForValue(Date.parse(s)), x1 = e ? x.getPixelForValue(Date.parse(e)) : x0;
          if (x1 < a.left || x0 > a.right) return;
          if (e) { ctx.fillStyle = "rgba(100,116,139,.12)"; ctx.fillRect(x0, a.top, Math.max(2, x1 - x0), a.height); }
          else { ctx.strokeStyle = "rgba(100,116,139,.55)"; ctx.lineWidth = 1; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(x0, a.top); ctx.lineTo(x0, a.bottom); ctx.stroke(); ctx.setLineDash([]); }
          const w = ctx.measureText(t).width; let lx = Math.max(x0, a.left) + 3;
          if (lx + w > a.right) lx = a.right - w - 2;
          row = lx < lastX + 6 ? (row + 1) % 3 : 0; lastX = Math.max(row ? lastX : -1e9, lx + w);
          ctx.fillStyle = "#475569"; ctx.textAlign = "left"; ctx.fillText(t, lx, a.bottom - 8 - row * 14);
        });
      }
      const y0 = y.getPixelForValue(0), y2 = y.getPixelForValue(2);
      ctx.strokeStyle = C.axis; ctx.lineWidth = 1.2; ctx.beginPath(); ctx.moveTo(a.left, y0); ctx.lineTo(a.right, y0); ctx.stroke();
      ctx.strokeStyle = "#64748b"; ctx.lineWidth = 1; ctx.setLineDash([6, 4]); ctx.beginPath(); ctx.moveTo(a.left, y2); ctx.lineTo(a.right, y2); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = "#475569"; ctx.font = `11px ${font}`; ctx.textAlign = "left"; ctx.fillText("2% 研究参考线", a.left + 5, y2 - 5);
      ctx.restore();
    },
    afterDatasetsDraw(ch) {
      const { ctx, chartArea: a, scales: { x, y } } = ch;
      const labs = [["gray", P.gray], ["red", P.red], ["blue", P.blue]].filter(([k]) => !S.hide[k]).map(([k, d]) => { const p = d[d.length - 1]; return { k, v: p.y, px: x.getPixelForValue(p.x), y: y.getPixelForValue(p.y) }; });
      labs.sort((p, q) => p.y - q.y); labs.forEach((l, i) => { l.ly = i ? Math.max(l.y, labs[i - 1].ly + 20) : l.y; });
      ctx.save(); ctx.font = "bold 12px -apple-system, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      labs.forEach((l) => {
        ctx.fillStyle = C[l.k]; ctx.beginPath(); ctx.arc(l.px, l.y, 3.5, 0, 7); ctx.fill();
        ctx.fillRect(a.right + 26, l.ly - 9, 40, 18); ctx.fillStyle = "#fff"; ctx.fillText(l.v.toFixed(2).replace("-", "−"), a.right + 46, l.ly + .5);
      });
      if (S.hover != null) {
        const hx = x.getPixelForValue(S.hover);
        ctx.strokeStyle = "#334155"; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(hx, a.top); ctx.lineTo(hx, a.bottom); ctx.stroke();
      }
      ctx.restore();
    },
  };

  function config() {
    const [lo, hi] = xrange(), ds = datasets(lo, hi), [ya, yb] = ybounds(ds, lo);
    const step = yb - ya > 9 ? 2 : 1;
    const y = { min: ya, max: yb, ticks: { stepSize: step, color: C.axis, font: { size: 12 }, callback: (v) => String(v).replace("-", "−") }, border: { color: C.axis }, grid: { color: "rgba(148,163,184,.18)", tickColor: C.axis } };
    return {
      type: "line", data: { datasets: ds }, plugins: [overlay],
      options: {
        responsive: true, maintainAspectRatio: false, animation: false, events: [],
        layout: { padding: { right: 44, top: 6 } },
        plugins: { legend: { display: false }, tooltip: { enabled: false }, decimation: { enabled: true, algorithm: "min-max" } },
        scales: {
          x: { type: "linear", min: lo, max: hi, grid: { display: false, drawTicks: true, tickColor: C.axis }, border: { color: C.axis },
            afterBuildTicks: (ax) => { ax.ticks = xticks(lo, hi); },
            ticks: { color: C.axis, autoSkip: false, maxRotation: 0, font: { size: 12 }, callback: (v) => { const d = new Date(v); return S.range === "1Y" ? `${String(d.getUTCFullYear()).slice(2)}-${String(d.getUTCMonth() + 1).padStart(2, "0")}` : d.getUTCFullYear(); } } },
          y, y2: { ...y, position: "right", grid: { drawOnChartArea: false, tickColor: C.axis } },
        },
      },
    };
  }

  function refresh() {
    S.hover = null; $("tip").style.display = "none";
    if (chart) chart.destroy();
    chart = new Chart($("erpChart"), config());
    note();
  }

  function note() {
    const m = D.meta;
    $("chartNote").textContent = `蓝线自 ${m.blue_start.slice(0, 4)} 年起；灰线自 ${m.gray_start.slice(0, 4)} 年起，更早没有公开 TIPS 日度数据，留空。${{ asr: "红线为月末值，自 1988 年起", dam: "红线虚线段为年末值，实线段为月度值", tum: "红线为月度值，自 2002 年起，更早没有数据，留空", ddm: "红线每月一个值，股息与增长率用最近一个年末值" }[S.redKey]}，不逐日更新。` + (S.redKey === "asr" ? redNote() : "") +
      (S.redAll ? `虚线为其他模型：${D.red_models.filter((m) => m.key !== S.redKey).map((m) => `${{ asr: "紫色", dam: "深红", tum: "青色", ddm: "橙色" }[m.key]}是 ${m.name}`).join("，")}。` : "") +
      (m.daily_from > "1995-01-01" ? `目前 ${m.daily_from} 之后为逐日数据，之前每月一个观测点；首次自动更新后，历史段会补成逐日。` : "");
  }

  // 默认红线当月用了哪些输入
  function redNote() {
    const r = D.red_info;
    return r.mid ? `${r.date.slice(0, 7)} 的中位数来自“${r.mid}”；盈利用到 ${r.quarter}，CPI 用到 ${r.cpi}，增长预测为 ${r.growth_date} 公布的 ${r.growth}%。` + (r.notes.length ? `注意：${r.notes.join("；")}。` : "") : "";
  }

  function drawChart() {
    refresh();
    const box = $("chartBox"), tip = $("tip");
    const move = (cx) => {
      if (!chart) return;
      const r = box.getBoundingClientRect(), px = cx - r.left, a = chart.chartArea;
      if (px < a.left || px > a.right) return leave();
      const p = nearest(P.blue, chart.scales.x.getValueForPixel(px)), t = p.x;
      S.hover = t; chart.draw();
      const g = nearest(P.gray, t, true), rm = nearest(P.red, t, true), ry = rm ? null : nearest(P.redYonly, t, true);
      const row = (k, n, v, x) => `<div class="flex justify-between gap-4"><span style="color:${k === "gray" ? "#5f6670" : C[k]}">${n}</span><strong>${pc(v)}</strong></div>${x ? `<div class="text-[11px] text-slate-400 text-right">${x}</div>` : ""}`;
      tip.innerHTML = `<div class="font-bold text-slate-800 mb-1">${iso(t)}</div>` + row("blue", "蓝线", p.y) + row("gray", "灰线", g && Math.abs(g.x - t) < 7 * DAY ? g.y : null) +
        row("red", "红线", rm ? rm.y : ry && ry.y, rm ? iso(rm.x).slice(0, 7) + " 月值" : ry ? iso(ry.x).slice(0, 4) + " 年末值" : "") + (S.redAll ? D.red_models.filter((m) => m.key !== S.redKey).map((m) => { const q = nearest(P.reds[m.key], t, true); return q ? row(m.key, m.name, q.y, iso(q.x).slice(0, 7) + " 月值") : ""; }).join("") : "");
      tip.style.display = "block";
      const w = tip.offsetWidth, hx = chart.scales.x.getPixelForValue(t);
      tip.style.left = (hx + w + 16 > a.right ? hx - w - 12 : hx + 12) + "px"; tip.style.top = a.top + 6 + "px";
    };
    const leave = () => { tip.style.display = "none"; if (S.hover != null) { S.hover = null; chart.draw(); } };
    box.addEventListener("pointermove", (e) => move(e.clientX));
    box.addEventListener("pointerdown", (e) => move(e.clientX));
    box.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") leave(); });
    let w = box.clientWidth;
    new ResizeObserver(() => { if (Math.abs(box.clientWidth - w) > 40) { w = box.clientWidth; refresh(); } }).observe(box);
  }

  // ---------- 每日解读 ----------
  function insight() {
    $("insightModel").textContent = `当前红线：${redModel().name}${isMain() ? "（默认）" : "（参考模型）"}。`;
    $("insight").innerHTML = view().insight.map((x) => `
      <div class="py-3.5 first:pt-0 last:pb-0 sm:flex sm:gap-4">
        <div class="sm:w-24 shrink-0"><div class="text-sm font-bold text-slate-900">${x.title}</div><div class="text-[11px] text-slate-400">${x.key}</div></div>
        <div class="text-xs leading-relaxed mt-1 sm:mt-0"><div class="text-sm font-semibold text-slate-900 num">${esc(x.headline)}</div>
          <p class="text-slate-600 mt-1 num">${esc(x.body)}</p>${x.alt ? `<p class="text-slate-500 mt-1.5 border-l-2 border-slate-200 pl-2.5 num">${esc(x.alt)}</p>` : ""}</div>
      </div>`).join("");
    const W = [["1m", "1 个月"], ["3m", "3 个月"], ["12m", "1 年"]].filter(([k]) => D.windows[k]);
    const rows = [["eps", "盈利预期"], ["price", "股价"], ["real", "实际利率"], ["be", "通胀补偿"]];
    const max = Math.max(...W.flatMap(([k]) => rows.map(([r]) => Math.abs(D.windows[k][r]))), .5);
    const bar = (v) => `<div class="relative h-1.5 bg-slate-200 rounded mt-1"><i class="absolute top-0 h-1.5 rounded ${v >= 0 ? "bg-emerald-500" : "bg-rose-500"}" style="${v >= 0 ? "left:50%" : "right:50%"};width:${Math.abs(v) / max * 50}%"></i><i class="absolute left-1/2 -top-0.5 w-px h-2.5 bg-slate-500"></i></div>`;
    const cols = `grid-template-columns:4.2rem repeat(${W.length},minmax(0,1fr))`;
    $("drivers").innerHTML = `<div class="grid gap-x-3 gap-y-2.5 text-xs num" style="${cols}"><span></span>${W.map(([, n]) => `<span class="text-[11px] text-slate-500 text-right">${n}</span>`).join("")}` +
      rows.map(([r, n]) => `<span class="text-slate-600">${n}</span>` + W.map(([k]) => `<div class="text-right"><span class="${D.windows[k][r] >= 0 ? "text-emerald-700" : "text-rose-700"} font-semibold">${sg(D.windows[k][r])}</span>${bar(D.windows[k][r])}</div>`).join("")).join("") +
      `<span class="font-bold text-blue-700 border-t border-slate-200 pt-2">蓝线合计</span>` + W.map(([k]) => `<span class="text-right font-bold text-blue-700 border-t border-slate-200 pt-2">${sg(D.windows[k].blue)}</span>`).join("") +
      `<span class="font-bold text-slate-500">灰线合计</span>` + W.map(([k]) => `<span class="text-right font-bold text-slate-500">${sg(D.windows[k].gray)}</span>`).join("") + "</div>";
    const L = D.latest;
    $("pathsBox").innerHTML = `<h3 class="text-sm font-bold text-slate-800">今天的算式</h3><div class="mt-2 text-xs text-slate-600 space-y-1 num leading-relaxed">
      <div>前瞻盈利 ${L.eps.toFixed(1)} 美元 ÷ 标普 ${L.spx.toLocaleString("en-US")} = <strong>${pc(L.ey)}</strong>（市盈率 ${L.pe.toFixed(1)} 倍）</div>
      <div class="text-blue-700">减 10 年期美债 ${pc(L.y10)} = 蓝线 <strong>${pc(L.blue)}</strong></div>
      <div class="text-slate-500">减 10 年期 TIPS ${pc(L.tips)} = 灰线 <strong>${pc(L.gray)}</strong></div>
      <div class="text-[11px] text-slate-400">盈利预期观测日 ${L.eps_date}，两次发布之间沿用。</div></div>`;
  }

  // ---------- 读图指南里的动态部分 ----------
  function guide() {
    const b = D.latest.blue;
    const zones = [
      [5, 99, "高位", "5% 以上", "危机或刚过危机，人人悲观。长期赔率高，短期仍可能继续跌。", "bg-emerald-50 border-emerald-300"],
      [3, 5, "舒适", "3% 至 5%", "补偿厚。估值合理的好公司，盈利增长容易变成股价。", "bg-emerald-50/50 border-emerald-200"],
      [1, 3, "中低", "1% 至 3%", "有补偿但不厚，选股比买指数重要。", "bg-slate-50 border-slate-200"],
      [0, 1, "贴地", "0% 至 1%", "容错率低。不必看空，但不追高，不加杠杆。", "bg-amber-50 border-amber-300"],
      [-99, 0, "倒挂", "0% 以下", "股票当期盈利回报低于国债，全靠增长支撑。1997 至 2000 年大多如此。", "bg-rose-50 border-rose-300"],
    ];
    $("ladder").innerHTML = zones.map(([lo, hi, n, r, t, c]) => {
      const on = b >= lo && b < hi;
      return `<div class="rounded-lg border px-3 py-2 text-xs leading-relaxed ${on ? c + " ring-2 ring-slate-800" : "bg-white border-slate-200"} flex gap-3"><div class="w-20 shrink-0"><div class="font-bold text-slate-800">${n}</div><div class="text-[11px] text-slate-500 num">${r}</div></div><div class="text-slate-600">${t}${on ? `<strong class="text-slate-900 num"> 蓝线现在 ${pc(b)}。</strong>` : ""}</div></div>`;
    }).join("");
    const p = D.paths;
    $("livePaths").innerHTML = p ? `<strong class="text-slate-800">以今天的数据算，蓝线从 ${pc(b)} 回到 ${pc(p.target, 0)}，单靠一项需要：</strong><span class="num">盈利上升 ${p.eps_pct.toFixed(0)}%，或 10 年期美债从 ${pc(D.latest.y10)} 降到 ${pc(p.y10_to)}，或股价下跌 ${Math.abs(p.price_pct).toFixed(0)}%。</span>` : `<strong class="text-slate-800">蓝线 ${pc(b)}，已在 2% 参考线以上。</strong>`;
    const lesson = {
      "1994–1995": "急加息后指数横盘一年，靠盈利增长消化估值。1995 年转向降息，牛市重启。最接近“无痛”的一次。",
      "2000": "三条线都在底部时，增长故事裂开。先杀估值，后杀盈利，随后几年都没有回来。",
      "2008–2009": "溢价冲高是股价崩、盈利塌、利率降共同造成的。补偿极厚，但还要再熬几个月才见底。",
      "2011–2012": "欧债危机与美国评级下调，恐慌大于实际损失。盈利没有塌，高溢价兑现成高回报。",
      "2018 Q4": "加息尾声急跌近 20%，美联储随即转向。没有衰退，修复很快。",
      "2020": "溢价尖峰只维持了几周，政策救市极快。机会窗口短，事先有清单的人才来得及。",
      "2022": "股价大跌，溢价却没有变厚，因为利率涨得更猛。跌了不等于便宜了。",
    };
    const cell = (v) => v == null ? `<td class="py-2 pr-3 text-right text-slate-400">—</td>` : `<td class="py-2 pr-3 text-right font-semibold ${v >= 0 ? "text-emerald-700" : "text-rose-700"}">${sg(v, 0)}%</td>`;
    $("cases").innerHTML = D.cases.map((c) => `<tr class="border-t border-slate-100"><td class="py-2 pr-3 font-semibold text-slate-800 whitespace-nowrap">${c.label}</td><td class="py-2 pr-3 whitespace-nowrap">${c.date}</td><td class="py-2 pr-3 text-right font-semibold text-blue-700">${pc(c.blue)}</td><td class="py-2 pr-3 text-right">${pc(c.gray)}</td>${cell(c.y1)}${cell(c.y3)}<td class="py-2">${lesson[c.label] || ""}</td></tr>`).join("");
  }

  // ---------- 宏观框架 ----------
  function framework() {
    const L = D.latest, I = Object.fromEntries(D.indicators.map((x) => [x.key, x]));
    const chip = (t) => `<span class="inline-block bg-amber-100 text-amber-900 font-semibold rounded px-1.5 py-0.5 num mt-1.5">${t}</span>`;
    const node = (t, d, c, x) => `<div class="rounded-lg border p-3 ${c || "border-slate-300 bg-white"}"><div class="font-bold text-slate-800">${t}</div><div class="text-slate-600 mt-0.5">${d}</div>${x ? chip(x) : ""}</div>`;
    const down = `<div class="text-center text-slate-400 leading-none py-1.5" aria-hidden="true">▼</div>`;
    const v = (k, i) => I[k].metrics[i][1];
    $("flow").innerHTML = `
      ${node("高利率停留得够久（Higher for Longer）", "通胀决定利率升多高，就业决定何时降。杀伤力来自时间：债务到期要按新利率续借，现金一直有国债利息可拿。", "border-slate-800 bg-slate-50", "10 年期美债 " + pc(L.y10))}
      ${down}
      ${node("实际利率被动抬升", "通胀回落而政策利率不动，真实资金成本反而变贵，直接压低灰线。", "border-slate-400 bg-slate-50", "10 年期 TIPS " + pc(L.tips) + " · 灰线 " + pc(L.gray))}
      ${down}
      <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div class="rounded-lg border border-rose-200 bg-rose-50/40 p-3"><div class="font-bold text-rose-800">中小企业：贴着锅底</div>
          <ol class="mt-1.5 space-y-1 text-slate-600"><li>借的多是浮动利率，加息立刻变成利息支出。</li><li>原报告称罗素 2000 约四分之三的存量债务要在 2029 年前续借，利率大约翻倍。</li><li>信用利差先反应，裁员随后。</li></ol>${chip("高收益债利差 " + v("credit", 0))}</div>
        <div class="rounded-lg border border-blue-200 bg-blue-50/40 p-3"><div class="font-bold text-blue-800">科技巨头：隔热层在变薄</div>
          <ol class="mt-1.5 space-y-1 text-slate-600"><li>过去锁定低息长债，手里现金吃高息，所以指数没有倒。</li><li>AI 让它们变重：资本开支上升，自由现金流下降，折旧跟着爬坡。</li><li>考验在 ROIIC：新投进去的钱，回报能不能高过资本成本。</li></ol>${chip("单季自由现金流 " + v("tech", 1))}</div>
      </div>
      ${down}
      ${node("低 ERP：估值没有容错", "缓冲薄的时候，一个小裂缝就能引发大幅重新定价。", "border-amber-300 bg-amber-50", "蓝线 " + pc(L.blue) + " · 红线 " + pc(redModel().value))}
      ${down}
      <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
        ${node("① 触发", "利率急升、信用走阔、就业拐点，或龙头盈利故事开裂。", "border-rose-300 bg-white")}
        ${node("② 再平衡", "涨盈利、降利率、跌股价，三条路选一条或同时走。", "border-slate-300 bg-white")}
        ${node("③ 政策转向", "下跌收紧金融条件，倒逼美联储降息。低估值叠加低利率，形成戴维斯双击。", "border-emerald-300 bg-white")}
      </div>`;

    const st = [
      ["2027 Q1–Q2", "经济放缓与高息压力", "高息传导到利润率和 AI 投资的变现考验，通胀黏性让美联储继续等待。先杀估值，盈利预期开始松动。", "border-slate-300"],
      ["2027 Q3", "盈利与估值双杀，金融条件收紧", "就业或信用出现非线性恶化。2 年期与 10 年期美债先行下行，股市仍在杀盈利，ERP 被砸出空间。", "border-rose-300"],
      ["2027 Q4", "政策转向与潜在戴维斯双击", "就业与金融稳定压过通胀顾虑，美联储松口。估值低、利率降、2028 年盈利修复预期同时出现。", "border-emerald-300"],
    ];
    $("stages").innerHTML = st.map(([q, t, d, c], i) => {
      const cs = D.stages[i], n = cs.filter((x) => x.met).length;
      return `<div class="rounded-lg border-2 ${c} p-4 text-xs leading-relaxed"><div class="flex items-center justify-between gap-2"><span class="text-sm font-bold text-slate-900">${q}</span><span class="text-[11px] font-bold px-2 py-0.5 rounded bg-slate-100 text-slate-600 num">已出现 ${n} / ${cs.length}</span></div>
        <div class="font-semibold text-slate-800 mt-1">${t}</div><p class="text-slate-600 mt-1">${d}</p>
        <ul class="mt-2.5 pt-2.5 border-t border-slate-100 space-y-1.5">${cs.map((x) => `<li class="flex gap-2"><span class="${x.met ? "text-rose-600" : "text-slate-400"} font-bold shrink-0">${x.met ? "●" : "○"}</span><span class="text-slate-600">${esc(x.text)}<span class="text-slate-900 font-semibold num whitespace-nowrap">　现为 ${esc(x.now)}</span></span></li>`).join("")}</ul></div>`;
    }).join("");

    $("indicators").innerHTML = D.indicators.map((x, i) => `
      <div class="panel p-4"><div class="flex items-start justify-between gap-2"><div><h4 class="text-sm font-bold text-slate-900">${i + 1}. ${x.title}</h4><div class="text-[11px] text-slate-500 num">${x.freq}更新 · 观测日 ${x.dates || x.date}</div></div>${badge(x.level)}</div>
        <div class="grid grid-cols-2 ${x.metrics.length > 3 ? "sm:grid-cols-4" : "sm:grid-cols-3"} gap-3 mt-3 num">${x.metrics.map(([n, a, b]) => `<div><div class="text-[11px] text-slate-500">${n}</div><div class="text-base font-bold text-slate-900">${a}</div><div class="text-[11px] text-slate-500">${b}</div></div>`).join("")}</div>
        ${sparkSvg(x)}
        ${x.each ? eachTable(x.each) : ""}
        <p class="text-xs text-slate-600 mt-2.5 leading-relaxed num">${esc(x.text)}</p></div>`).join("");
    const li = (a) => a.length ? a.map((t) => `<li class="border-l-2 border-slate-200 pl-3 num">${esc(t)}</li>`).join("") : `<li class="text-slate-400">目前没有。</li>`;
    $("evSup").innerHTML = li(view().evidence.support); $("evCon").innerHTML = li(view().evidence.against);
  }

  function sparkSvg(x) {
    const s = x.spark, v = s.map((p) => p[1]), W = 300, H = 56, bars = x.key === "tech";
    let lo = Math.min(...v), hi = Math.max(...v); if (bars) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    const k = hi - lo || 1, Y = (a) => 4 + (hi - a) / k * (H - 8), t0 = Date.parse(s[0][0]), t1 = Date.parse(s[s.length - 1][0]);
    const X = (d) => 2 + (Date.parse(d) - t0) / (t1 - t0 || 1) * (W - 6);
    const g = bars ? s.map(([, a], i) => { const w = W / s.length; return `<rect x="${i * w + 3}" y="${Math.min(Y(a), Y(0))}" width="${w - 6}" height="${Math.max(1, Math.abs(Y(a) - Y(0)))}" fill="${a >= 0 ? "#10b981" : "#f43f5e"}"/>`; }).join("") + `<line x1="0" x2="${W}" y1="${Y(0)}" y2="${Y(0)}" stroke="#94a3b8" vector-effect="non-scaling-stroke"/>`
      : `<polyline fill="none" stroke="#334155" stroke-width="1.6" vector-effect="non-scaling-stroke" points="${s.map(([d, a]) => X(d).toFixed(1) + "," + Y(a).toFixed(1)).join(" ")}"/>`;
    const f = (a) => (Math.abs(a) >= 1e4 ? (a / 1e4).toFixed(1) + " 万" : a.toFixed(bars ? 1 : 2)).replace("-", "−");
    return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" class="w-full h-14 mt-3" role="img" aria-label="${x.spark_label}">${g}</svg>
      <div class="flex justify-between text-[11px] text-slate-400 num"><span class="whitespace-nowrap">${s[0][0].slice(0, 7)}</span><span class="text-center px-2">${x.spark_label} · 区间 ${f(Math.min(...v))} 至 ${f(Math.max(...v))}</span><span class="whitespace-nowrap">${s[s.length - 1][0].slice(0, 7)}</span></div>`;
  }

  function eachTable(e) {
    const n = { MSFT: "微软", GOOGL: "谷歌", AMZN: "亚马逊", META: "Meta" };
    return `<table class="w-full mt-2.5 text-[11px] text-slate-600 num"><thead class="text-slate-400"><tr><th class="text-left font-medium py-1">亿美元，单季</th><th class="text-right font-medium">资本开支</th><th class="text-right font-medium">同比</th><th class="text-right font-medium">自由现金流</th><th class="text-right font-medium">折旧同比</th></tr></thead><tbody>` +
      e.map((x) => `<tr class="border-t border-slate-100"><td class="py-1">${n[x.name]}</td><td class="text-right">${(x.capex * 10).toFixed(0)}</td><td class="text-right">${sg(x.capex_yoy, 0)}%</td><td class="text-right font-semibold ${x.fcf < 0 ? "text-rose-700" : "text-slate-800"}">${sg(x.fcf * 10, 0)}</td><td class="text-right">${sg(x.dep_yoy, 0)}%</td></tr>`).join("") +
      `</tbody></table><p class="text-[11px] text-slate-400 mt-1">增量税前回报＝过去一年营业利润增加额 ÷ 固定资产净额增加额，用来近似 ROIIC。</p>`;
  }

  function sources() {
    const lab = { ok: ["正常", "text-emerald-700"], retry: ["本次获取失败，沿用上次", "text-amber-700"], stale: ["已过期", "text-rose-700"] };
    const bad = D.sources.filter((x) => x.status !== "ok").length, qb = D.qa.filter((x) => !x.ok).length;
    $("srcSummary").textContent = `${D.sources.length} 个来源，${bad ? bad + " 个异常" : "全部正常"}；自检 ${D.qa.length} 项，${qb ? qb + " 项未通过" : "全部通过"}`;
    $("sources").innerHTML = D.sources.map((x) => `<tr class="border-t border-slate-100"><td class="py-2 pr-3"><a class="text-blue-700 hover:underline" target="_blank" rel="noopener" href="${esc(x.url)}">${esc(x.name)}</a></td><td class="py-2 pr-3">${esc(x.use)}</td><td class="py-2 pr-3 whitespace-nowrap">${esc(x.freq)}</td><td class="py-2 pr-3 whitespace-nowrap">${esc(x.as_of || "—")}</td><td class="py-2 pr-3 whitespace-nowrap">${x.checked ? new Date(x.checked).toLocaleDateString("zh-CN") : "—"}</td><td class="py-2 font-semibold ${lab[x.status][1]}" title="${esc(x.error || x.note)}">${lab[x.status][0]}</td></tr>`).join("");
    $("qa").innerHTML = D.qa.map((x) => `<li><span class="${x.ok ? "text-emerald-700" : "text-rose-700"} font-bold">${x.ok ? "✓" : "✗"}</span> ${esc(x.name)}：${esc(x.detail)}</li>`).join("");
  }
})();

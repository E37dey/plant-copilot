// plug-in screen: optim. Registers itself with Hub.registerView (see hub.js and docs/PLUGIN_SCREENS.md).
// Part 1: the hourly production of a day against the official time-of-use tariff, optimised on a model with example
// assumptions (the optimum of the problem on a tank grid). Part 2: when a degrading pump signal crosses its datasheet
// limit, a trend forecast with its backtest. Every number comes from /api/optim (optim.py); the screen only draws it.
(() => {
  if (!window.Hub || !Hub.registerView) return;
  const P = () => window.PC;
  const $ = id => document.getElementById(id);
  const { svg, tile, outcome } = Hub.ui;
  const IC = {
    main: "M3 3v18h18M7 15l4-4 3 3 6-7M17 7h3v3",
    coin: "M12 3c4.4 0 8 1.3 8 3s-3.6 3-8 3-8-1.3-8-3 3.6-3 8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3",
    week: "M4 5h16v15H4zM4 9h16M9 3v4M15 3v4",
    sens: "M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0M14 4v4M8 10v4M16 16v4",
    pulse: "M3 12h4l3-8 4 16 3-8h4",
  };
  let D = null, F = null, day = null, fT = "A", fS = "vib";
  const charts = {};
  const fx = (v, d = 0) => v == null || Number.isNaN(+v) ? "-" : (+v).toLocaleString("he-IL", { minimumFractionDigits: d, maximumFractionDigits: d });
  const shek = (v, d = 0) => v == null ? "-" : (v < 0 ? "−" : "") + "₪" + fx(Math.abs(v), d);
  const dmy = iso => iso ? `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(0, 4)}` : "";
  const col = k => P().col(k);
  const DATED = ["range", "range_open", "line_at"];

  function chart(id, cfg) {
    if (charts[id]) { charts[id].destroy(); delete charts[id]; }
    charts[id] = new Chart($(id), cfg);
  }
  const axisFont = { font: { size: 10 } };
  const legend = { display: true, position: "bottom", labels: { boxWidth: 10, font: { size: 11 }, color: col("--muted"), filter: i => !!i.text } };
  // peak hours as shaded columns behind the lines (from the official tariff of each hour)
  const bands = (flags, color) => ({ id: "opBands", beforeDatasetsDraw(c) {
    const x = c.scales.x, a = c.chartArea, ctx = c.ctx; if (!x || !a) return;
    const w = (x.getPixelForValue(1) - x.getPixelForValue(0)) || 0;
    ctx.save(); ctx.fillStyle = color;
    flags.forEach((on, i) => { if (!on) return; const px = x.getPixelForValue(i); ctx.fillRect(Math.min(px - w / 2, px + w / 2), a.top, Math.abs(w), a.bottom - a.top); });
    ctx.restore(); } });
  // a forecast as dates: both ends when they differ, never the lower one alone
  const datesOf = l => !l.date_lo ? "" : l.status === "range_open" ? `לא לפני ${dmy(l.date_lo)}, בלי גבול עליון`
    : l.date_hi && l.date_hi !== l.date_lo ? `${dmy(l.date_lo)} עד ${dmy(l.date_hi)}` : dmy(l.date_lo);

  // ---------- KPI tiles ----------
  function drawKpis() {
    const p = D.day_plan, w = D.week, s = D.sensitivity, e = P().esc;
    const sv = p.status === "saving";
    const nxt = F && F.limits ? F.limits.find(x => x.v === F.next) : null;
    const fv = !nxt ? "-" : nxt.status === "line_at" ? "קו המגמה כבר בסף" : nxt.date_lo ? datesOf(nxt)
      : { no_trend: "אין מגמה", away: "מתרחק מהסף", above: "מעל הסף (נמדד)", short: "חסרה היסטוריה", beyond: "מעבר לאופק", stalled: "המגמה נעצרה" }[nxt.status] || "-";
    const fl = s && s.max_flow ? s.max_flow : [];
    // "X עד Y" with a Hebrew word between: the tile isolates each number, so a right-to-left reader meets 105% first
    const sv1 = x => x.saving == null ? "אין פתרון" : shek(x.saving);
    const sens = fl.length ? fl.map(sv1).join(" עד ") : "-";
    const sensNote = fl.map(x => `${P().num(sv1(x))} ב-${P().num(fx(100 * x.frac) + "%")}`).join(", ");
    $("opKpis").innerHTML =
      tile(IC.coin, "חיסכון אפשרי ביום הנבחר", sv ? `${shek(p.saving_ils)} · ${fx(p.saving_pct, 1)}%` : p.status === "near_optimal" ? `${fx(p.saving_pct, 2)}% בלבד` : "₪0",
        `${e(dmy(p.day))}, ${e(p.day_type_he)}, ${e(p.season_he)} · ${sv ? "על מודל עם הנחות" : p.status === "near_optimal" ? "כבר קרוב לאופטימום" : "אין מה להזיז"}`)
      + tile(IC.week, `${w.days.length} הימים האחרונים`, `${shek(w.saving_ils)} · ${fx(w.saving_pct, 1)}%`, `מתוך עלות בפועל ${shek(w.measured_ils)} · ${w.near_optimal_days} מתוך ${w.days.length} כבר קרובים לאופטימום`)
      + tile(IC.sens, "החיסכון ביום הנבחר לפי הספיקה המרבית", sens, fl.length ? `${sensNote} מספיקת התכנון לקו. את הספיקה המרבית צריך לקבל מהיצרן` : "יום בלי שעות פסגה: אין מה לחשב")
      + tile(IC.pulse, F ? `${e(F.name)}, קו ${e(F.train)}` : "חיזוי", fv, nxt ? `${e(nxt.name)} ${fx(nxt.v, F.decimals)} ${e(F.unit)} · נמדד ${fx(F.now_v, F.decimals)} · חיזוי מגמה, לא מודל תקלות` : "");
  }

  // ---------- 1. the day ----------
  function propBtn() {
    const e = P().esc, p = D.day_plan, pr = D.proposal, pt = D.pattern;
    const lbl = pt ? e(pt.label_he) : "";
    if (pr && (pr.status === "PENDING" || pr.status === "RETURNED")) return `<a class="px-opt-state wait" href="#/approvals" data-oc-go="${e(pr.id)}">דפוס ל${lbl} ממתין לאישור · פתח את ${e(pr.id)}</a>`;
    if (pr && pr.status === "APPROVED") return `<span class="px-opt-state on">הדפוס ל${lbl} אושר (${e(pr.id)}). הפיילוט ידני, ה-Hub לא כותב לבקר</span>`;
    if (p.status !== "saving" || !pt) return `<span class="px-opt-state">אין דפוס הפעלה להציע לפי היום הזה</span>`;
    if (!D.can_propose) return `<button type="button" class="ghost" disabled title="מפעיל או מהנדס">הצע דפוס הפעלה ל${lbl}</button><span class="small muted">הצעה: מפעיל או מהנדס</span>`;
    return `<button type="button" data-op-prop="${e(p.day)}">${pr && pr.status === "REJECTED" ? "הצע שוב" : "הצע"} דפוס הפעלה ל${lbl}</button><span class="small muted">היום הזה כדוגמה. בקשה במרכז האישורים, שום דבר לא משתנה במתקן</span>`;
  }
  function drawDay() {
    const e = P().esc, n = P().num, p = D.day_plan, a = D.assumptions;
    $("opDay").innerHTML = D.choices.map(c => `<option value="${e(c.d)}" ${c.d === D.day ? "selected" : ""}>${e(dmy(c.d))} · ${e(c.day_type_he)} · ${e(c.season_he)}${c.has_peak ? "" : " · בלי פסגה"}</option>`).join("");
    const summer = [...D.choices].reverse().find(c => c.season_he === "קיץ" && c.has_peak);
    const last = D.choices[D.choices.length - 1];
    $("opQuick").innerHTML = `<button type="button" class="chip ${D.day === last.d ? "px-opt-on" : ""}" data-op-day="${e(last.d)}">היום המלא האחרון</button>`
      + (summer ? `<button type="button" class="chip ${D.day === summer.d ? "px-opt-on" : ""}" data-op-day="${e(summer.d)}">יום חול אחרון בקיץ (${e(dmy(summer.d))})</button>` : "");
    $("opHint").textContent = `${dmy(p.day)} · ${p.peak_hours} שעות פסגה · ⁦${fx(p.m3)} m³⁩ · ⁦${fx(p.sec_kwh_m3, 3)} kWh/m³⁩`;
    const tone = p.status === "saving" ? "save" : p.status === "near_optimal" ? "near" : "none";
    const tag = { saving: "יש חיסכון", near_optimal: "קרוב לאופטימום", no_move: "אין מה להזיז", infeasible: "אין פתרון" }[p.status];
    const moved = p.status === "saving" || p.status === "near_optimal";
    $("opFind").innerHTML = `<div class="px-opt-find ${tone}"><div class="px-opt-fh">${svg(IC.coin)}<b>${e(tag)}</b><span class="px-opt-lbl">${e(D.label)}</span></div>
      <p class="px-opt-st">${e(p.statement)}</p>
      <div class="px-opt-nums">
        <div><span>עלות בפועל</span><b>${n(shek(p.measured_ils))}</b><i>האנרגיה שנמדדה בכל שעה × התעריף של אותה שעה</i></div>
        <div><span>עלות לפי התוכנית</span><b>${n(shek(p.plan_ils))}</b><i>${moved ? `בפועל פחות החיסכון במודל (${n(fx(p.sec_kwh_m3, 3) + " kWh/m³")} ממוצע היום)` : "כמו בפועל"} · אותה כמות, ${n(fx(p.plan_m3) + " m³")}</i></div>
        <div><span>ירידה בייצור בשעות הפסגה</span><b>${n(fx(p.shifted_m3 || 0) + " m³")}</b><i>בפסגה: ${n(fx(p.peak_actual_m3 || 0))} בפועל, ${n(fx(p.peak_plan_m3 || 0) + " m³")} בתוכנית</i></div>
        <div><span>עצירות והפעלות</span><b>${n(fx(p.switches || 0))}</b><i>מתוך ${n(fx(a.max_switches))} מותרות · מיכל ${n(fx(p.tank_min_m3) + "-" + fx(p.tank_max_m3) + " m³")}</i></div>
      </div>
      <div class="px-opt-act">${propBtn()}</div></div>`;
    // the chart: actual and plan per hour, the tank level, peak hours shaded
    const hrs = p.hours, lb = hrs.map(h => String(h.h).padStart(2, "0"));
    const peak = hrs.map(h => h.block === "peak");
    chart("opChart", { type: "line", data: { labels: lb, datasets: [
      { label: "ייצור בפועל (m³/h)", data: hrs.map(h => h.actual_m3), borderColor: col("--muted"), backgroundColor: "transparent", stepped: "middle", borderWidth: 2, pointRadius: 0, yAxisID: "y" },
      { label: "ייצור בתוכנית (m³/h)", data: hrs.map(h => h.plan_m3), borderColor: col("--cyan"), backgroundColor: "transparent", stepped: "middle", borderWidth: 2.5, pointRadius: 0, yAxisID: "y" },
      { label: "מיכל בתוכנית (m³, ימין)", data: hrs.map(h => h.tank_m3), borderColor: col("--purple"), borderDash: [5, 4], backgroundColor: "transparent", borderWidth: 1.5, pointRadius: 0, yAxisID: "y1" },
      { label: "שעות פסגה (רקע)", data: [], borderColor: "rgba(245,158,11,.55)", backgroundColor: "rgba(245,158,11,.18)" }] },
      options: { animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false }, plugins: { legend,
        tooltip: { callbacks: { afterBody: it => { const h = hrs[it[0].dataIndex]; return `תעריף: ₪${fx(h.rate_ils_kwh, 4)} ל-kWh (${h.block === "peak" ? "פסגה" : "שפל"})\nקווים: ${h.n_actual} בפועל, ${h.n_plan} בתוכנית`; } } } },
        scales: { x: { ticks: { maxTicksLimit: 12, ...axisFont }, title: { display: true, text: "שעה", font: { size: 10 } } },
          y: { position: "left", suggestedMin: 0, ticks: { maxTicksLimit: 5, ...axisFont } },
          y1: { position: "right", min: 0, max: a.tank_usable_m3 || undefined, grid: { drawOnChartArea: false }, ticks: { maxTicksLimit: 4, ...axisFont } } } },
      plugins: [bands(peak, "rgba(245,158,11,.13)")] });
    // the plan as a strip of 24 hours: fill the tank, draw from it, or as actual
    const way = h => h.plan_m3 - h.actual_m3 > 0.5 ? "fill" : h.plan_m3 - h.actual_m3 < -0.5 ? "draw" : "same";
    $("opStrip").innerHTML = hrs.map(h => `<i class="px-opt-h ${way(h)} ${h.block === "peak" ? "pk" : ""}" title="${String(h.h).padStart(2, "0")}:00 · ${h.n_plan} קווים · ${fx(h.plan_m3, 0)} m³/h"><span>${h.h % 3 === 0 ? String(h.h).padStart(2, "0") : ""}</span></i>`).join("");
    $("opSeg").innerHTML = D.segments.map(s => `<span class="chip px-opt-seg ${s.way}">${n(String(s.from).padStart(2, "0") + ":00-" + String(s.to + 1).padStart(2, "0") + ":00")} · ${s.n === 1 ? "קו אחד" : s.n === 2 ? "שני קווים" : s.n + " קווים"} · ${n(fx(s.per_train_m3h) + " m³/h")} לקו</span>`).join(" ");
    drawSens();
  }
  // what drives the saving of this day: the assumed maximum flow per train above all
  function drawSens() {
    const e = P().esc, n = P().num, s = D.sensitivity;
    if (!s) { $("opSens").innerHTML = `<p class="small muted">ביום בלי שעות פסגה אין מה להזיז, ולכן אין רגישות לחשב.</p>`; return; }
    const v = x => x == null ? "אין פתרון" : n(shek(x));
    const g = s.grid || {};
    const chips = s.max_flow.map(x => `<span class="chip px-opt-sv ${x.assumed ? "on" : ""}">ספיקה מרבית ${n(fx(100 * x.frac) + "%")} (${n(fx(x.m3h) + " m³/h")} לקו): ${v(x.saving)}</span>`)
      .concat(s.tank.map(x => `<span class="chip px-opt-sv">מיכל ${n(fx(x.m3) + " m³")}: ${v(x.saving)}</span>`))
      .concat([`<span class="chip px-opt-sv">בלי עצירת קו: ${v(s.no_switches)}</span>`])
      .concat(g.fine_step ? [`<span class="chip px-opt-sv">צעדי מיכל של ${n(fx(g.fine_step, 2) + " m³")}: ${v(g.fine_saving)}${g.gap_pct != null ? ` (${n("+" + fx(g.gap_pct, 1) + "%")})` : ""}</span>`] : []);
    $("opSens").innerHTML = `<div class="px-opt-cap">מה קובע את החיסכון ביום הזה <span class="muted">(בהנחות שלמטה: ${v(s.base)})</span></div>
      <div class="px-opt-chips">${chips.join(" ")}</div><p class="small px-opt-mech">${e(D.mechanism)}</p>`;
  }

  // ---------- 2. seven days and the year ----------
  function drawWeek() {
    const e = P().esc, n = P().num, w = D.week, a = D.annual;
    $("opWeekHint").textContent = `${w.days.length} ימים מלאים · עלות בפועל ${shek(w.measured_ils)}`;
    chart("opWeekChart", { type: "bar", data: { labels: w.days.map(d => `${P().dm(d.day)} ${d.day_type_he}`), datasets: [
      { label: "חיסכון ביום (₪)", data: w.days.map(d => d.saving_ils), backgroundColor: w.days.map(d => d.status === "saving" ? col("--green") : col("--muted")), borderRadius: 4 }] },
      options: { animation: false, maintainAspectRatio: false, plugins: { legend: { display: false },
        tooltip: { callbacks: { afterLabel: it => { const d = w.days[it.dataIndex]; return `${fx(d.saving_pct, 2)}% מעלות בפועל של ${shek(d.measured_ils)} · ${{ saving: "יש חיסכון", near_optimal: "קרוב לאופטימום", no_move: "בלי פסגה, אין מה להזיז" }[d.status] || ""}`; } } } },
        scales: { x: { ticks: { ...axisFont } }, y: { beginAtZero: true, ticks: { maxTicksLimit: 4, ...axisFont } } } } });
    $("opWeekNote").innerHTML = w.near_optimal_days ? `${n(fx(w.near_optimal_days))} מתוך ${n(fx(w.days.length))} הימים כבר קרובים לאופטימום (פחות מ-${n(fx(D.assumptions.near_optimal_pct, 0) + "%")}) או בלי שעות פסגה. בעונת המעבר הפסגה יקרה רק בכמה אגורות מהשפל, ולכן אין כמעט מה להרוויח בהזזה.` : "";
    // two ends of a range, joined by a Hebrew word: each number is isolated, so the low end is read first
    const fr = a.fracs.map(f => n(fx(100 * f) + "%")).join(" עד ");
    const pair = arr => arr == null ? "" : arr.map(x => n(shek(x))).join(" עד ");
    $("opYear").innerHTML = `<div class="px-opt-yh"><b>${n(shek(a.range_ils[0]))}-${n(shek(a.range_ils[1]))}</b><span class="px-opt-lbl">${e(a.label)}</span></div>
      <p class="small">בשנה, בספיקה מרבית של ${fr} מספיקת התכנון (${a.flows_m3h.map(x => n(fx(x) + " m³/h")).join(" עד ")} לקו). מכסה ${n(fx(a.covered_days))} מתוך ${n(fx(a.patterns.reduce((t, x) => t + x.days, 0)))} ימי השנה.${a.missing_he ? ` <b class="px-opt-miss">לא כלול: ${e(a.missing_he)}.</b>` : ""}</p>
      <div class="tbl-wrap"><table class="qt px-opt-yt"><thead><tr><th>סוג יום</th><th>ימים בשנה</th><th>בהיסטוריה</th><th>חיסכון ביום (${fr})</th><th>בשנה</th></tr></thead><tbody>${a.patterns.map(x =>
        `<tr class="${x.missing ? "px-opt-gap" : ""}"><td>${e(x.label_he)}</td><td class="mono">${n(fx(x.days))}</td><td class="mono">${n(fx(x.hist_days))}</td>${x.missing
          ? `<td colspan="2" class="muted">${e(x.missing)}: בלי מספר, לא בסכום</td>`
          : x.flat ? `<td colspan="2" class="muted">בלי שעות פסגה: ${n(shek(0))}</td>`
          : `<td class="mono">${pair(x.per_day)}</td><td class="mono">${pair(x.per_year)}</td>`}</tr>`).join("")}</tbody></table></div>
      <p class="small muted">${e(a.method)}</p>`;
  }

  // ---------- 3. assumptions and what the model ignores ----------
  function drawAssume() {
    const e = P().esc, n = P().num, a = D.assumptions, t = D.tariff;
    $("opAssume").innerHTML = [
      `מיכל מים מותפלים ${n(fx(a.tank_usable_m3) + " m³")}, מתחיל ומסיים ב-${n(fx(a.tank_start_m3) + " m³")}`,
      `ספיקה לקו ${n(fx(a.q_min_m3h) + "-" + fx(a.q_max_m3h) + " m³/h")} (${n(fx(100 * a.q_min_m3h / a.design_perm_m3h) + "%-" + fx(100 * a.q_max_frac) + "%")} מתכנון של ${n(fx(a.design_perm_m3h) + " m³/h")}). הספיקה המרבית קובעת את החיסכון`,
      `לפחות ${a.min_trains} קו בפעולה, עד ${a.max_switches} עצירות והפעלות ביום`,
      `רמת המיכל בצעדים של ${n(fx(a.tank_step_m3, a.tank_step_m3 % 1 ? 2 : 0) + " m³")}`].map(x => `<span class="chip px-opt-as">${x}</span>`).join(" ");
    $("opAssumeNote").textContent = a.note;
    $("opIgnore").innerHTML = D.ignores.map(x => `<li>${e(x)}</li>`).join("");
    $("opMethod").innerHTML = `${e(D.method)} <span class="muted">תעריף: ${e(t.source || "")}, ${e(t.level_he)}, עדכון ${e(t.updated || "")}. לא כלול: ${(t.not_included || []).map(e).join("; ")}.</span>`;
  }

  // ---------- 4. the trend forecast ----------
  const ST = { range: ["טווח תאריכים", "t-llm"], range_open: ["רק גבול תחתון", "t-llm"], line_at: ["קו המגמה כבר בסף", "t-llm"],
               no_trend: ["אין מגמה מובהקת", "t-plan"], away: ["מתרחק מהסף", "t-plan"], stalled: ["המגמה נעצרה", "t-plan"],
               above: ["מעל הסף (נמדד)", "t-det"], short: ["חסרה היסטוריה", "t-plan"], beyond: ["מעבר לאופק", "t-plan"] };
  function drawFc() {
    const e = P().esc, n = P().num, f = F;
    document.querySelectorAll("[data-op-tr]").forEach(b => b.classList.toggle("on", b.dataset.opTr === fT));
    document.querySelectorAll("[data-op-sig]").forEach(b => b.classList.toggle("on", b.dataset.opSig === fS));
    if (!f.series || !f.series.length) { $("opFcLead").innerHTML = `<p class="muted">${e(f.statement || "אין נתונים")}</p>`; $("opBtHead").innerHTML = ""; $("opBtBox").hidden = true; return; }
    $("opFcHint").textContent = `קו ${f.train} · ${f.series.length} ימים · חלון ${f.window_days} ימים · עד ${dmy(f.as_of)}`;
    const nxt = f.limits.find(x => x.v === f.next), s = ST[nxt.status] || ["-", "t-plan"], tr = f.trend, u = f.unit, dd = f.decimals;
    $("opFcLead").innerHTML = `<div class="px-opt-find fc"><div class="px-opt-fh">${svg(IC.pulse)}<b>${e(f.name)}: ${e(nxt.name)}, ${n(fx(nxt.v, dd) + " " + e(u))}</b><span class="ktag ${s[1]}">${s[0]}</span></div>
      <p class="px-opt-st">${e(nxt.statement)}</p>
      <p class="px-opt-lbl2">${e(f.label)}</p>
      <div class="px-opt-nums">
        <div><span>נמדד ב-24 השעות האחרונות</span><b>${n(fx(f.now_v, dd) + " " + e(u))}</b><i>${e(f.now_note)}${f.zone ? ` · אזור ${e(f.zone)}` : ""}</i></div>
        ${tr && tr.status === "ok" ? `<div><span>קו המגמה ביום האחרון</span><b>${n(fx(tr.level, dd) + " " + e(u))}</b><i>התאמה של קו ישר, לא מדידה</i></div>
        <div><span>שיפוע על ${n(fx(tr.n))} ימים</span><b>${n((tr.slope >= 0 ? "+" : "−") + fx(Math.abs(tr.slope), 3))}</b><i>${e(u)} ליום · טווח 95% ${n(fx(tr.lo, 3) + " .. " + fx(tr.hi, 3))} · ${tr.significant ? "מובהק" : "לא מובהק"}</i></div>
        <div><span>${n(fx(tr.recent_days))} הימים האחרונים</span><b>${n((tr.recent_slope >= 0 ? "+" : "−") + fx(Math.abs(tr.recent_slope), 3))}</b><i>${e(u)} ליום · ${tr.stalled ? "המגמה נעצרה" : "ממשיכים את הקו"}</i></div>` : ""}
      </div>
      <div class="px-opt-lims"><span class="small muted">כל הספים, ${e(f.limits_source)}:</span>${f.limits.map(l => `<em class="${l.status === "above" ? "up" : ""}">${e(l.name)} ${n(fx(l.v, dd) + " " + e(u))}: ${ST[l.status] ? ST[l.status][0] : "-"}${l.date_lo && l.status !== "line_at" ? " · " + datesOf(l) : ""}</em>`).join("")}</div></div>`;
    // chart: daily medians, the fitted line over the window, the projection with its range when a date is given
    const pts = f.series, last = new Date(f.as_of + "T00:00:00");
    const dated = DATED.includes(nxt.status) && tr && tr.status === "ok";
    const want = !dated ? 0 : nxt.days_hi != null ? Math.ceil(nxt.days_hi) + 3 : nxt.days_lo != null ? Math.ceil(nxt.days_lo) + 5 : 5;
    const ahead = Math.min(want, 60);
    const fut = Array.from({ length: ahead }, (_, i) => { const d = new Date(last); d.setDate(d.getDate() + i + 1); return d.toISOString().slice(0, 10); });
    const lb = pts.map(p => p.d).concat(fut);
    const fitAt = (x, sl) => tr.level + sl * x;   // x = days from the last day
    const xOf = iso => Math.round((new Date(iso + "T00:00:00") - last) / 864e5);
    const ds = [{ label: "חציון יומי", data: pts.map(p => p.v).concat(fut.map(() => null)), borderColor: col("--cyan"), backgroundColor: "transparent", borderWidth: 2, pointRadius: 0, tension: .2 }];
    if (tr && tr.status === "ok") {
      ds.push({ label: tr.stalled ? `קו על ${tr.n} ימים (לא ממשיכים אותו: המגמה נעצרה)` : `מגמה על ${tr.n} ימים`, data: lb.map(d => d >= tr.from && d <= f.as_of ? fitAt(xOf(d), tr.slope) : null), borderColor: col("--purple"), borderWidth: 2, pointRadius: 0, backgroundColor: "transparent" });
      if (dated && ahead) {
        const proj = sl => lb.map(d => d >= f.as_of ? fitAt(xOf(d), sl) : null);
        ds.push({ label: "המשך המגמה", data: proj(tr.slope), borderColor: col("--purple"), borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0, backgroundColor: "transparent" });
        ds.push({ label: "טווח 95%", data: proj(tr.hi), borderColor: "transparent", backgroundColor: "rgba(167,139,250,.18)", pointRadius: 0, fill: "+1" });
        ds.push({ label: "", data: proj(tr.lo), borderColor: "transparent", backgroundColor: "transparent", pointRadius: 0 });
      }
    }
    // the y axis fits the data; a limit is drawn only when it is near the data or the forecast reaches it
    const vals = []; ds.forEach(x => x.data.forEach(v => { if (v != null && Number.isFinite(v)) vals.push(v); }));
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const span = Math.max(hi - lo, 0.1 * Math.abs(hi) || 1);
    const near = l => (l.v >= lo - 0.25 * span && l.v <= hi + 0.25 * span) || (l.v === nxt.v && dated);
    const shown = f.limits.filter(near), off = f.limits.filter(l => !near(l));
    shown.forEach(l => { lo = Math.min(lo, l.v); hi = Math.max(hi, l.v); ds.push({ label: `${l.name} ${fx(l.v, dd)}`, data: lb.map(() => l.v), borderColor: l.status === "above" ? col("--amber") : col("--red"), borderDash: [3, 3], borderWidth: 1.2, pointRadius: 0, backgroundColor: "transparent" }); });
    const pad = 0.06 * Math.max(hi - lo, span);
    $("opFcOff").innerHTML = off.length ? `${off.map(l => `${e(l.name)} ${n(fx(l.v, dd) + " " + e(u))}`).join(" ו")}: ${off.length > 1 ? "רחוקים" : "רחוק"} מהנתונים, ולכן לא על הגרף.` : "";
    chart("opFcChart", { type: "line", data: { labels: lb.map(d => P().dm(d)), datasets: ds },
      options: { animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false }, plugins: { legend },
        scales: { x: { ticks: { maxTicksLimit: 8, ...axisFont } }, y: { min: +(lo - pad).toFixed(3), max: +(hi + pad).toFixed(3), ticks: { maxTicksLimit: 5, ...axisFont } } } } });
    drawBacktest();
  }

  // backtest: one row per limit, and the chart of the limit the forecast above is about
  const OUT = { hit: ["בתוך הטווח", "--green"], early: ["החצייה הקדימה", "--amber"], late: ["החצייה איחרה", "--amber"], false_alarm: ["אזעקת שווא", "--red"], open: ["עוד פתוח", "--muted"] };
  function drawBacktest() {
    const e = P().esc, n = P().num, f = F, dd = f.decimals;
    const dash = `<span class="muted">-</span>`;
    // hits, early, late and misses can only be scored against a crossing; without one they are "-", not 0
    const cols = [["סף", (l) => `${e(l.name)} ${n(fx(l.v, dd))}`, ""],
      ["החציון היומי הגיע לסף", (l, b) => b.crossed_on ? n(dmy(b.crossed_on)) : "לא הגיע", ""],
      ["תחזיות עם תאריך", (l, b) => n(fx(b.forecasts))],
      ["בתוך הטווח", (l, b, c) => b.crossed_on ? n(fx(c.hit)) : dash], ["הקדימה", (l, b, c) => b.crossed_on ? n(fx(c.early)) : dash],
      ["איחרה", (l, b, c) => b.crossed_on ? n(fx(c.late)) : dash], ["החמצות", (l, b, c) => b.crossed_on ? n(fx(c.missed)) : dash],
      ["אזעקות שווא", (l, b, c) => n(fx(c.false_alarm))], ["פתוחות (מועדן לא הגיע)", (l, b, c) => n(fx(c.open))],
      ["רוחב טווח בפגיעות (ימים)", (l, b) => b.mean_hit_width_days == null ? dash : n(fx(b.mean_hit_width_days, 1))],
      ["שגיאה בהחטאות (ימים)", (l, b) => b.mean_miss_err_days == null ? dash : n(fx(b.mean_miss_err_days, 1))]];
    const rows = f.limits.map(l => { const b = l.backtest, c = b.counts;
      return `<tr class="${l.v === f.next ? "px-opt-cur" : ""}">${cols.map(([h, fn, cls]) => `<td class="${cls == null ? "mono" : cls}" data-l="${e(h)}"><span>${fn(l, b, c)}</span></td>`).join("")}</tr>`
        + (b.note ? `<tr class="px-opt-note"><td colspan="11">${e(b.note)}. אזעקות שווא: ${n(fx(c.false_alarm))}${c.open ? `, ועוד ${n(fx(c.open))} תחזיות שמועדן עוד לא הגיע` : ""}.</td></tr>` : "")
        + (b.cross_note ? `<tr class="px-opt-note"><td colspan="11">${e(b.cross_note)}.</td></tr>` : ""); }).join("");
    $("opBtHead").innerHTML = `<div class="tbl-wrap"><table class="qt px-opt-btt"><thead><tr>${cols.map(([h]) => `<th>${e(h)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>
      <p class="small muted">בכל יום בהיסטוריה החיזוי רץ רק על הנתונים עד אותו יום, באותם כללים כמו היום, והתשובה שלו מושווית ליום שבו החציון היומי באמת חצה את הסף. החמצה: אמר שאין חצייה (אין מגמה, נעצרה) והסף נחצה תוך ${n(fx(14))} ימים. שגיאה בהחטאות: הממוצע רק על תחזיות שהחצייה יצאה מחוץ לטווח שלהן. ${e(f.window_note)}</p>`;
    const L = f.limits.find(x => x.v === f.next), b = L.backtest;
    const recs = b.records.filter(r => DATED.includes(r.status) || r.outcome === "missed");
    if (!recs.length) { $("opBtBox").hidden = true; $("opBtCap").textContent = `${L.name} ${fx(L.v, dd)} ${f.unit}: לא היו בהיסטוריה תחזיות עם תאריך, ולכן אין מה לצייר.`; return; }
    $("opBtBox").hidden = false;
    $("opBtCap").textContent = `בדיקה לאחור של ${L.name} ${fx(L.v, dd)} ${f.unit}: כל תחזית עם תאריך שניתנה, לפי התוצאה שלה`;
    const YMAX = 200;
    const bar = r => r.lo == null ? null : [Math.max(r.lo, 0.1), r.hi == null ? YMAX : Math.max(r.hi, Math.max(r.lo, 0.1) * 1.08)];
    const ds = Object.entries(OUT).filter(([k]) => recs.some(r => r.outcome === k)).map(([k, [lbl, c]]) => ({ type: "bar", label: `טווח החיזוי: ${lbl}`, grouped: false,
      data: recs.map(r => r.outcome === k ? bar(r) : null), backgroundColor: k === "open" ? "rgba(148,163,184,.35)" : col(c) + "66", borderColor: col(c), borderWidth: 1, borderSkipped: false, barPercentage: .7 }));
    if (b.crossed_on) ds.push({ type: "line", label: "מתי החציון היומי הגיע לסף", data: recs.map(r => r.actual), borderColor: col("--green"), backgroundColor: col("--green"), pointRadius: 4, showLine: false });
    if (recs.some(r => r.outcome === "missed"))
      ds.push({ type: "line", label: "החמצה: אמר שאין חצייה", data: recs.map(r => r.outcome === "missed" ? r.actual : null), borderColor: col("--red"), backgroundColor: col("--red"), pointStyle: "crossRot", pointRadius: 7, borderWidth: 2.5, showLine: false });
    chart("opBtChart", { type: "bar", data: { labels: recs.map(r => P().dm(r.as_of)), datasets: ds },
      options: { animation: false, maintainAspectRatio: false, plugins: { legend },
        scales: { x: { ticks: { ...axisFont }, title: { display: true, text: "היום שבו החיזוי רץ", font: { size: 10 } } },
          y: { type: "logarithmic", min: 0.1, max: YMAX, ticks: { ...axisFont, callback: v => [0.1, 1, 10, 100].includes(+v) ? v : "" }, title: { display: true, text: "ימים עד החצייה (לוגריתמי; עד ראש הציר: בלי גבול עליון)", font: { size: 10 } } } } } });
  }

  async function loadFc() {
    F = await P().api(`/api/optim/forecast?train=${fT}&signal=${fS}`);
    drawFc();
  }
  async function load() {
    const q = day ? `?day=${encodeURIComponent(day)}` : "";
    const [d] = await Promise.all([P().api("/api/optim" + q), loadFc()]);
    D = d;
    if (!D.available) {
      $("opKpis").innerHTML = ""; $("opFind").innerHTML = `<div class="err-box">${P().esc(D.missing)}</div>`;
      return;
    }
    day = D.day;
    $("opSyn").innerHTML = `<b>מודל עם הנחות לדוגמה, על מתקן מדומה.</b> הייצור בכל שעה והאנרגיה לקוב באים מה-Historian, והתעריף הוא הלוח הרשמי. המיכל, גבולות הספיקה ומגבלת העצירות הם הנחות שמוצגות למטה, כי לסימולטור אין אותם, והספיקה המרבית לקו היא זו שקובעת את החיסכון. ההצעה היא דפוס לבדיקה, לא אסטרטגיית בקרה, ושום דבר לא נשלח לבקר.`;
    drawKpis(); drawDay(); drawWeek(); drawAssume();
  }

  document.addEventListener("change", ev => {
    if (ev.target.id !== "opDay") return;
    day = ev.target.value; load().catch(err => P().toast("הטעינה נכשלה", err.message, "amber"));
  });
  document.addEventListener("click", async ev => {
    const qd = ev.target.closest("[data-op-day]"); if (qd) { day = qd.dataset.opDay; load().catch(err => P().toast("הטעינה נכשלה", err.message, "amber")); return; }
    const tb = ev.target.closest("[data-op-tr]"); if (tb && D) { fT = tb.dataset.opTr; loadFc().then(drawKpis).catch(err => P().toast("הטעינה נכשלה", err.message, "amber")); return; }
    const sb = ev.target.closest("[data-op-sig]"); if (sb && D) { fS = sb.dataset.opSig; loadFc().then(drawKpis).catch(err => P().toast("הטעינה נכשלה", err.message, "amber")); return; }
    const pb = ev.target.closest("[data-op-prop]"); if (!pb) return;
    pb.disabled = true;
    try {
      const r = await P().api("/api/optim/propose", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ day: pb.dataset.opProp }) });
      const e = P().esc, n = P().num, lbl = r.pattern ? r.pattern.label_he : "";
      await load(); if (Hub.bell) Hub.bell();
      outcome(r.duplicate ? `כבר יש בקשה פתוחה לדפוס ההפעלה ל${e(lbl)}` : "דפוס ההפעלה נשלח לאישור. זה מה שקרה", [
        { l: `${r.duplicate ? "קיימת" : "נוצרה"} בקשה ${r.id}`, note: r.title, state: "done" },
        { l: "נכנסה למרכז האישורים", note: `${(r.evidence || []).length} ראיות צורפו · סיכון ${r.risk}`, state: "done" },
        { l: "ממתינה למהנדס שלא הציע", note: "מי שהציע לא יכול לאשר. עד אז שום דבר לא משתנה", state: "now" },
        { l: "אחרי אישור: בדיקה מול המגבלות האמיתיות ופיילוט ידני בימים מהסוג הזה", note: "ה-Hub לא כותב לבקר ולא משנה ספיקה", state: "next" }],
        `<h4>מה מוצע</h4><p>${e(r.title)}. ביום לדוגמה ${n(dmy(r.day))}: ${n(shek(r.saving_ils))} (${n(fx(r.saving_pct, 1) + "%")}) לפי המודל, עם הנחות לדוגמה. הערכה שנתית (${e(r.annual_label)}): ${n(shek(r.annual_range_ils[0]))}-${n(shek(r.annual_range_ils[1]))}.</p>
         <h4>הבקשה</h4><p>${e(r.request)}</p><h4>ראיות שצורפו</h4><ul>${(r.evidence || []).map(x => `<li>${e(x)}</li>`).join("")}</ul>`,
        [{ href: "#/approvals", focus: r.id, label: "פתח את הבקשה במרכז האישורים" }]);
    } catch (err) { P().toast("הבקשה לא נשלחה", err.message, "amber"); pb.disabled = false; }
  });

  Hub.registerView({
    id: "optim", title: "חיזוי ואופטימיזציה",
    sub: "תוכנית ייצור מול התעריף לפי שעה, ומתי אות שמתדרדר יחצה את הסף",
    icon: IC.main, after: "ops", modes: ["m5"],
    tour: ["חיזוי ואופטימיזציה",
      "אותה כמות מים, בשעות אחרות: האלגוריתם מחפש את התוכנית הזולה ביותר מול התעריף הרשמי של כל שעה, בתוך גבולות ספיקה, מיכל ומגבלת עצירות. התוצאה היא האופטימום של הבעיה עם צעדי מיכל של 1 m³ (נבדק מול חיפוש ממצה), והחיסכון בא בעיקר מהרצת הקווים מעל ספיקת התכנון בשעות הזולות, עד ספיקה מרבית שהיא הנחה. לכן ההערכה השנתית היא טווח. בעונת המעבר כמעט אין מה להרוויח, ובקיץ יש. למטה: מתי רעידות המשאבה יחצו את סף גיליון הנתונים, ובדיקה לאחור של החיזוי.",
      "לבחור 'יום חול אחרון בקיץ', להראות את הפס של 24 השעות, את שורת הרגישות (105% מול 110% ספיקה מרבית) ואת הלחצן 'הצע דפוס הפעלה'. להגיד שהמיכל והספיקה המרבית הם הנחות, ושהחיזוי הוא מגמה ולא מודל תקלות: כשהמגמה נעצרת המסך אומר את זה ולא נותן תאריך."],
    html: `<div id="opKpis" class="kpi-row k4"></div>
      <p id="opSyn" class="px-opt-syn small"></p>
      <article class="card"><div class="card-h band"><h2>אותה כמות מים, בשעות זולות יותר</h2><span class="hint" id="opHint"></span></div>
        <div class="px-opt-ctl"><label class="small" for="opDay">יום לבדיקה</label><select id="opDay" class="px-opt-sel"></select><div class="px-opt-quick" id="opQuick"></div></div>
        <div class="px-opt-g2">
          <div><div class="px-opt-cap">ייצור לפי שעה: בפועל מול התוכנית, והמיכל <span class="muted">(רקע כתום: שעות פסגה בתעריף הרשמי)</span></div>
            <div class="chart-box px-opt-tall"><canvas id="opChart"></canvas></div>
            <div class="px-opt-strip" id="opStrip" aria-label="התוכנית לפי שעה"></div>
            <div class="px-opt-legend small"><span><i class="px-opt-h fill"></i>מעל הביקוש, ממלא את המיכל</span><span><i class="px-opt-h draw"></i>מתחת לביקוש, מהמיכל</span><span><i class="px-opt-h same"></i>כמו בפועל</span><span><i class="px-opt-h same pk"></i>שעת פסגה</span></div>
            <div class="px-opt-segs" id="opSeg"></div>
            <div class="px-opt-sens" id="opSens"></div></div>
          <div id="opFind"></div>
        </div>
      </article>
      <div class="px-opt-g2 px-opt-even">
        <article class="card"><div class="card-h band"><h2>7 הימים האחרונים</h2><span class="hint" id="opWeekHint"></span></div>
          <div class="px-opt-cap">חיסכון אפשרי בכל יום, ב-₪ <span class="muted">(ירוק: יש חיסכון. אפור: קרוב לאופטימום. ריק: בלי שעות פסגה)</span></div>
          <div class="chart-box px-opt-sm"><canvas id="opWeekChart"></canvas></div><p class="small muted" id="opWeekNote"></p></article>
        <article class="card"><div class="card-h band"><h2>הערכה שנתית</h2><span class="hint">הערכה, לא מדידה</span></div><div id="opYear"></div></article>
      </div>
      <article class="card"><div class="card-h band"><h2>הנחות, ומה המודל לא רואה</h2><span class="hint">כדי שאף אחד לא יקרא את זה כאסטרטגיית בקרה מוכנה</span></div>
        <div class="px-opt-g2 px-opt-even"><div><div class="px-opt-cap">הנחות לדוגמה</div><div class="px-opt-chips" id="opAssume"></div><p class="small muted" id="opAssumeNote"></p></div>
          <div><div class="px-opt-cap">המודל מתעלם מ:</div><ul class="px-opt-ign small" id="opIgnore"></ul></div></div>
        <p class="small" id="opMethod"></p>
      </article>
      <article class="card"><div class="card-h band"><h2>מתי אות שמתדרדר יחצה את הסף</h2><span class="hint" id="opFcHint"></span></div>
        <div class="px-opt-ctl"><div class="tabs sm" role="tablist" aria-label="קו"><button type="button" data-op-tr="A" class="on">משאבה P-101, קו A</button><button type="button" data-op-tr="B">משאבה P-102, קו B</button></div>
          <div class="tabs sm" role="tablist" aria-label="אות"><button type="button" data-op-sig="vib" class="on">רעידות</button><button type="button" data-op-sig="bearing">טמפרטורת מיסבים</button></div></div>
        <div class="px-opt-g2">
          <div><div class="px-opt-cap">חציון יומי, קו המגמה והמשכו עם טווח 95% כשיש תאריך, והספים <span class="muted">(DS-HPP-101, סינתטי)</span></div><div class="chart-box px-opt-tall"><canvas id="opFcChart"></canvas></div><p class="small muted" id="opFcOff"></p></div>
          <div id="opFcLead"></div>
        </div>
        <div class="px-opt-cap">בדיקה לאחור: מה החיזוי היה אומר בימים קודמים, ומה קרה, לכל סף</div>
        <div id="opBtHead"></div>
        <div class="px-opt-cap" id="opBtCap"></div>
        <div id="opBtBox"><div class="chart-box px-opt-sm"><canvas id="opBtChart"></canvas></div></div>
      </article>`,
    load,
  });
})();

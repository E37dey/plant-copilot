// plug-in screen: chem. Registers itself with Hub.registerView (see hub.js and docs/PLUGIN_SCREENS.md).
// Lab samples against the plant's sensors, chemical consumption with rule-based dosing, and membranes from
// cleaning to replacement. Every number comes from /api/chem (chem.py); the screen only draws it.
(() => {
  if (!window.Hub || !Hub.registerView) return;
  const P = () => window.PC;
  const $ = id => document.getElementById(id);
  const { svg, tile, outcome } = Hub.ui;
  const IC = {
    flask: "M9 3h6M10 3v6L4.5 18.5A1.7 1.7 0 006 21h12a1.7 1.7 0 001.5-2.5L14 9V3M7 15h10",
    lab: "M6 3h12M8 3v13a4 4 0 008 0V3M8 11h8",
    coin: "M12 3c4.4 0 8 1.3 8 3s-3.6 3-8 3-8-1.3-8-3 3.6-3 8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3",
    save: "M3 17l6-6 4 4 8-8M15 7h6v6",
    mem: "M4 6h16v12H4zM4 10h16M4 14h16M8 6v12M16 6v12",
  };
  let D = null, labT = "B", memT = "B";
  const charts = {};
  const fx = (v, d = 0) => v == null || Number.isNaN(+v) ? "-" : (+v).toLocaleString("he-IL", { minimumFractionDigits: d, maximumFractionDigits: d });
  const sgn = (v, d = 0) => v == null ? "-" : (v > 0 ? "+" : v < 0 ? "−" : "") + fx(Math.abs(v), d);
  const shek = (v, d = 0) => v == null ? "-" : (v < 0 ? "−" : "") + "₪" + fx(Math.abs(v), d);
  // diff_* = actual minus proposed, so a positive value is a saving. Shown as the change in use (minus = less) plus a word.
  const money = ils => ils == null ? "-" : ils > 0 ? `חיסכון ${P().num(shek(ils))}` : ils < 0 ? `תוספת ${P().num(shek(-ils))}` : "ללא שינוי";

  function chart(id, cfg) {
    if (charts[id]) { charts[id].data = cfg.data; charts[id].options = cfg.options; charts[id].update("none"); return; }
    charts[id] = new Chart($(id), cfg);
  }
  const axisFont = { font: { size: 10 } };
  const baseOpts = (extra = {}) => ({ animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
    plugins: { legend: { display: true, position: "bottom", labels: { boxWidth: 10, font: { size: 11 }, color: P().col("--muted") } } },
    scales: { x: { ticks: { maxTicksLimit: 6, ...axisFont } }, y: { ticks: { maxTicksLimit: 5, ...axisFont } } }, ...extra });

  // ---------- KPI tiles ----------
  function drawKpis() {
    const k = D.kpis, e = P().esc, ls = k.largest_saving;
    $("chKpis").innerHTML =
      tile(IC.lab, "דגימות מעבדה מעל הגבול", k.lab_over, `מתוך ${fx(k.lab_samples)} דגימות ב-${D.days} ימים · גבולות לדוגמה`, k.lab_over ? "warn" : "")
      + tile(IC.coin, "עלות כימיקלים לקוב", shek(k.chem_ils_per_m3, 3), "מינון ו-CIP, 30 ימים · מחירים לדוגמה")
      + tile(IC.save, "החיסכון הגדול במינון", ls ? shek(ls.ils_month) + " לחודש" : "-", ls ? `${e(ls.name)} · הערכה, לא נמדד` : "אין המלצה להורדת מינון")
      + tile(IC.mem, "דחיית מלחים, הקו החלש", k.worse_nsr != null ? fx(k.worse_nsr, 2) + "%" : "-", k.worse_train ? `קו ${e(k.worse_train)} · מתוקנת ל-25°C, 7 ימים` : "");
  }

  // ---------- 1. lab against the plant ----------
  function drawLab() {
    const e = P().esc, n = P().num, L = D.lab, T = L.trains[labT], lim = L.limits;
    document.querySelectorAll("[data-ch-lab]").forEach(b => b.classList.toggle("on", b.dataset.chLab === labT));
    $("chLabHint").textContent = `דגימה יומית ב-${String(L.grab_hour).padStart(2, "0")}:00 · ${L.days} ימים · ${T.n} דגימות${T.skipped ? `, ${T.skipped} בזמן CIP` : ""}`;
    const ok = T.samples.filter(s => s.perm_cond_lab != null), lb = ok.map(s => P().dm(s.ts.slice(0, 10)));
    const c = k => P().col(k);
    chart("chCondChart", { type: "line", data: { labels: lb, datasets: [
      { label: "חיישן 1", data: ok.map(s => s.sensor_1), borderColor: c("--cyan"), backgroundColor: "transparent", pointRadius: 0, borderWidth: 2, tension: .25 },
      { label: "חיישן 2", data: ok.map(s => s.sensor_2), borderColor: c("--amber"), backgroundColor: "transparent", pointRadius: 0, borderWidth: 2, tension: .25 },
      { label: "מעבדה", data: ok.map(s => s.perm_cond_lab), borderColor: c("--green"), backgroundColor: c("--green"), showLine: false, pointRadius: 3.5 }] },
      options: baseOpts() });
    const band = v => ok.map(() => v);
    chart("chGapChart", { type: "line", data: { labels: lb, datasets: [
      { label: "חיישן 1 מול מעבדה", data: ok.map(s => s.gap_1_pct), borderColor: c("--cyan"), backgroundColor: "transparent", pointRadius: 2, borderWidth: 2 },
      { label: "חיישן 2 מול מעבדה", data: ok.map(s => s.gap_2_pct), borderColor: c("--amber"), backgroundColor: "transparent", pointRadius: 2, borderWidth: 2 },
      { label: `סף ±${T.finding.limit_pct ?? 4}%`, data: band(T.finding.limit_pct ?? 4), borderColor: c("--muted"), borderDash: [5, 4], pointRadius: 0, borderWidth: 1 },
      { label: "", data: band(-(T.finding.limit_pct ?? 4)), borderColor: c("--muted"), borderDash: [5, 4], pointRadius: 0, borderWidth: 1 }] },
      options: baseOpts({ plugins: { legend: { display: true, position: "bottom", labels: { boxWidth: 10, font: { size: 11 }, color: c("--muted"), filter: i => !!i.text } } } }) });
    const sdiMax = lim.sdi15.max;
    chart("chSdiChart", { type: "line", data: { labels: lb, datasets: [
      { label: "SDI15", data: ok.map(s => s.sdi15), borderColor: c("--purple"), backgroundColor: "transparent", borderWidth: 2, yAxisID: "y",
        pointRadius: ok.map(s => s.over.includes("sdi15") ? 5 : 2), pointBackgroundColor: ok.map(s => s.over.includes("sdi15") ? c("--red") : c("--purple")) },
      { label: `גבול SDI ${sdiMax}`, data: ok.map(() => sdiMax), borderColor: c("--red"), borderDash: [5, 4], pointRadius: 0, borderWidth: 1, yAxisID: "y" },
      { label: "עכירות במעבדה (NTU)", data: ok.map(s => s.feed_turb_lab), borderColor: c("--cyan"), backgroundColor: "transparent", pointRadius: 0, borderWidth: 1.5, yAxisID: "y1" }] },
      options: baseOpts({ scales: { x: { ticks: { maxTicksLimit: 6, ...axisFont } }, y: { position: "left", ticks: { maxTicksLimit: 5, ...axisFont } },
        y1: { position: "right", grid: { drawOnChartArea: false }, ticks: { maxTicksLimit: 5, ...axisFont } } } }) });
    // the finding, shaped like the anomaly findings
    const f = T.finding, sev = f.kind === "lab_agrees" ? "ok" : f.severity === "high" ? "high" : "";
    $("chFinding").innerHTML = `<div class="px-che-find ${sev}"><div class="px-che-fh">${svg(IC.lab)}<b>${e(f.title)}</b></div>
      <p><span class="muted">ראיה:</span> ${e(f.evidence)}.</p>
      ${f.detector ? `<p class="small">${e(f.detector)}</p>` : ""}
      <p><span class="muted">פעולה מוצעת:</span> ${e(f.suggested_action)}</p>
      ${f.gap_us ? `<div class="px-che-gaps"><div><span>חיישן 1 מול מעבדה</span><b>${n(sgn(f.gap_us["1"]) + " µS/cm")}</b><i>${n(sgn(f.gap_pct["1"], 1) + "%")}</i></div>
        <div class="${f.drifted === "2" ? "bad" : ""}"><span>חיישן 2 מול מעבדה</span><b>${n(sgn(f.gap_us["2"]) + " µS/cm")}</b><i>${n(sgn(f.gap_pct["2"], 1) + "%")}</i></div></div>
        <p class="small muted">ממוצע ${f.samples} הדגימות האחרונות, באותה שעה של הדגימה.</p>` : ""}
      <p class="small px-che-basis">${e(L.basis_note)}</p></div>`;
    // the latest samples, flagged where a value is over its limit
    const P2 = [["perm_cond_lab", 0], ["sensor_1", 0], ["sensor_2", 0], ["sdi15", 1], ["feed_turb_lab", 2], ["boron_perm", 2], ["cl2_sbs_point", 2], ["cl2_membrane", 2]];
    const head = [["מוליכות מעבדה", "µS/cm"], ["חיישן 1", "µS/cm"], ["חיישן 2", "µS/cm"], ["SDI15", ""], ["עכירות", "NTU"], ["בורון", "mg/L"], ["כלור בנקודת SBS", "mg/L"], ["כלור לפני הממברנות", "mg/L"]];
    const cell = (s, k, d) => {
      if (k === "cl2_membrane" && s[k] < (lim.cl2_membrane.detection_limit || 0)) return `<td class="mono">${n("&lt;" + fx(lim.cl2_membrane.detection_limit, 2))}</td>`;
      const bad = (s.over || []).includes(k) || (k === "sensor_2" && Math.abs(s.gap_2_pct) > (f.limit_pct ?? 4)) || (k === "sensor_1" && Math.abs(s.gap_1_pct) > (f.limit_pct ?? 4));
      return `<td class="mono ${bad ? "bad" : ""}">${n(fx(s[k], d))}</td>`; };
    const last = T.samples.slice(-8).reverse();
    $("chLabTbl").innerHTML = `<table class="qt px-che-t"><thead><tr><th>דגימה</th>${head.map(([h, u]) => `<th>${h}${u ? `<div class="small muted">${u}</div>` : ""}</th>`).join("")}</tr></thead><tbody>${last.map(s =>
      s.skipped ? `<tr><td class="mono">${n(P().dm(s.ts.slice(0, 10)))}</td><td colspan="8" class="small muted">${e(s.skipped)}</td></tr>`
        : `<tr><td class="mono">${n(P().dm(s.ts.slice(0, 10)))}</td>${P2.map(([k, d]) => cell(s, k, d)).join("")}</tr>`).join("")}</tbody></table>`;
    $("chLimits").innerHTML = Object.values(lim).filter(p => p.max != null).map(p => `<span class="chip">${e(p.name)} ≤ ${n(fx(p.max, p.decimals) + (p.unit ? " " + e(p.unit) : ""))}</span>`).join(" ");
    const ie = L.intake_events[0];
    $("chLabNote").innerHTML = `${ie ? `<b>${e(ie.title)}:</b> ${e(ie.evidence)}. ה-SDI והעכירות במעבדה עולים בדגימה שאחריו, כי הם עוקבים אחרי העומס על המסננים ב-24 השעות שלפני הדגימה. ` : ""}${e(L.note)}`;
  }

  // ---------- 2. chemicals ----------
  function propBtn(c) {
    const e = P().esc, p = (D.proposals || {})[c.id];
    if (p && (p.status === "PENDING" || p.status === "RETURNED")) return `<a class="px-che-state wait" href="#/approvals" data-oc-go="${e(p.item)}">ממתינה לאישור · פתח את ${e(p.item)}</a>`;
    if (c.direction === "hold") return `<span class="px-che-state">אין שינוי מוצע: המומלץ בטווח ±5% מנקודת העבודה</span>`;
    if (p && p.status === "APPROVED") return `<span class="px-che-state on">אושרה (${e(p.item)}). העדכון ידני בחדר הבקרה</span>`;
    if (!D.can_propose) return `<button type="button" class="ghost" disabled title="מפעיל או מהנדס">הצע שינוי מינון</button><span class="small muted">הצעה: מפעיל או מהנדס</span>`;
    return `<button type="button" data-ch-prop="${e(c.id)}">${p && p.status === "REJECTED" ? "הצע שוב" : "הצע שינוי מינון"}</button>`;
  }
  function drawDosing() {
    const e = P().esc, n = P().num, z = D.dosing;
    $("chDoseHint").textContent = `${z.days} ימים · ${fx(z.perm_m3)} m³ תוצר · ${fx(z.run_hours)} שעות פעולה`;
    const DIR = { reduce: ["להוריד", "t-det"], increase: ["להעלות", "t-llm"], hold: ["להשאיר", "t-plan"] };
    $("chDose").innerHTML = z.chemicals.map(c => {
      const d = DIR[c.direction];
      return `<div class="px-che-chem"><div class="px-che-ch"><b>${e(c.name)}</b><span class="ktag ${d[1]}">${d[0]}</span></div>
        <p class="small muted">${e(c.rule_he)}.</p>
        <div class="px-che-nums">
          <div><span>בפועל (נקודת עבודה)</span><b>${n(fx(c.setpoint_mg_l, 2) + " mg/L")}</b><i>${n(fx(c.actual_kg_day, 1) + " kg/day")}</i></div>
          ${c.mode === "fixed"
            ? `<div><span>מוצע: נקודת עבודה קבועה</span><b>${n(fx(c.proposed_mg_l, 2) + " mg/L")}</b><i>הכלל בשעה הקשה בחלון</i></div>`
            : `<div><span>מוצע: לפי העקומה, בכל שעה</span><b>${n(fx(c.recommended_avg_mg_l, 2) + " mg/L")}</b><i>ממוצע · שיא ${n(fx(c.recommended_max_mg_l, 2))}</i></div>`}
          <div><span>שינוי בצריכה לחודש, אם יאושר</span><b>${n(sgn(c.diff_kg_month == null ? null : -c.diff_kg_month) + " kg")}</b><i>${money(c.diff_ils_month)} · הערכה</i></div>
          <div><span>עלות בפועל</span><b>${n(shek(c.actual_ils_month))}</b><i>${n(shek(c.ils_per_m3, 3) + "/m³")}</i></div>
        </div>
        ${c.hours_under_dosed ? `<p class="small px-che-warn">${n(fx(c.hours_under_dosed))} שעות שבהן הכלל ביקש יותר מנקודת העבודה. השיא: ${n(fx(c.recommended_max_mg_l, 2) + " mg/L")}.</p>` : ""}
        ${c.basis_cl2 ? `<p class="small">נקודת העבודה המוצעת מבוססת על הכלור החופשי הגבוה בחלון: ${n(fx(c.basis_cl2.mg_l, 2) + " mg/L")} בקו ${e(c.basis_cl2.train)}, בדגימה מ-${n(P().dm(c.basis_cl2.ts.slice(0, 10)))}. לפי הכלל זה ${n(fx(c.recommended_max_mg_l, 2) + " mg/L")}, מעוגל למעלה.</p>` : ""}
        ${c.mode === "fixed" && !c.basis_cl2 ? `<p class="small muted">לפי הכלל: ממוצע ${n(fx(c.recommended_avg_mg_l, 2) + " mg/L")}, שיא ${n(fx(c.recommended_max_mg_l, 2) + " mg/L")}.</p>` : ""}
        <p class="small"><b>הסיכון במינון חסר:</b> ${e(c.under_risk)}</p>
        <div class="px-che-act">${propBtn(c)}</div></div>`; }).join("");
    const cip = z.cip;
    $("chCip").innerHTML = `<b>כימיקלי ניקוי (CIP):</b> ${n(fx(cip.cleans))} ניקויים ב-${z.days} ימים (קו A ${n(cip.by_train.A)}, קו B ${n(cip.by_train.B)}), ${n(shek(cip.per_clean_ils))} לניקוי של קו:
      ${cip.items.map(x => `${e(x.name)} ${n(fx(x.kg_per_clean) + " kg")}`).join(" · ")}. סה"כ ${n(shek(cip.ils))}, ${n(shek(cip.ils_per_m3, 3) + "/m³")}.
      <div class="muted">סה"כ כימיקלים: ${n(shek(z.total_ils))} ב-${z.days} ימים, ${n(shek(z.ils_per_m3, 3) + "/m³")}.</div>`;
    $("chDoseNote").innerHTML = `${e(z.method)} ${e(z.note)}`;
  }

  // ---------- 3. membranes ----------
  function drawMem() {
    const e = P().esc, n = P().num, M = D.membranes, T = M.trains[memT], o = T.outlook, c = k => P().col(k);
    document.querySelectorAll("[data-ch-mem]").forEach(b => b.classList.toggle("on", b.dataset.chMem === memT));
    $("chMemHint").textContent = `קו ${memT} · ${T.series.length} ימים · ${T.cleanings_count} ניקויים`;
    const d0 = T.series.length ? new Date(T.series[0].d) : null;
    const trend = o.fit ? T.series.map(p => { const x = (new Date(p.d) - d0) / 864e5; return o.fit.y0 + (o.fit.y1 - o.fit.y0) * (x - o.fit.x0) / ((o.fit.x1 - o.fit.x0) || 1); }) : [];
    const cips = new Set(T.cleanings.map(x => x.ts.slice(0, 10)));
    chart("chNsrChart", { type: "line", data: { labels: T.series.map(p => P().dm(p.d)), datasets: [
      { label: "דחיית מלחים מתוקנת", data: T.series.map(p => p.v), borderColor: c("--cyan"), backgroundColor: "transparent", borderWidth: 2, tension: .2,
        pointRadius: T.series.map(p => cips.has(p.d) ? 5 : 0), pointBackgroundColor: c("--amber") },
      { label: "מגמה לינארית", data: trend, borderColor: c("--purple"), borderDash: [6, 4], pointRadius: 0, borderWidth: 1.5 },
      { label: `סף החלפה ${M.threshold_nsr_pct}%`, data: T.series.map(() => M.threshold_nsr_pct), borderColor: c("--red"), borderDash: [3, 3], pointRadius: 0, borderWidth: 1 }] },
      options: baseOpts({ scales: { x: { ticks: { maxTicksLimit: 6, ...axisFont } }, y: { ticks: { maxTicksLimit: 5, ...axisFont, callback: v => (+v).toFixed(2) + "%" } } } }) });
    const ST = { range: ["טווח, לא תאריך", "t-llm"], undetermined: ["לא ניתן לקבוע", "t-plan"], not_significant: ["אין מספיק היסטוריה", "t-plan"], not_enough_data: ["אין מספיק נתונים", "t-plan"], below_threshold: ["מתחת לסף", "t-llm"] };
    const s = ST[o.status] || ["-", "t-plan"];
    $("chOutlook").innerHTML = `<div class="px-che-out"><div class="px-che-ch"><b>תחזית החלפה</b><span class="ktag ${s[1]}">${s[0]}</span></div>
      <p>${e(o.statement)}</p>
      ${o.slope_per_year != null ? `<div class="px-che-nums">
        <div><span>שיפוע</span><b>${n(sgn(o.slope_per_year, 3))}</b><i>נקודות אחוז לשנה</i></div>
        <div><span>טווח 95%</span><b>${n("± " + fx(o.ci_per_year, 3))}</b><i>אחרי תיקון אוטוקורלציה</i></div>
        <div><span>איכות ההתאמה</span><b>${n("R² " + fx(o.r2, 2))}</b><i>${n(fx(o.n))} ימים, אפקטיבית ${n(fx(o.n_eff, 0))}</i></div>
        <div><span>עכשיו מול הסף</span><b>${n(fx(o.now, 2) + "%")}</b><i>סף ${n(fx(o.threshold, 2) + "%")}</i></div></div>` : ""}
      <p class="small muted">${e(M.history_note)} ${e(M.rule_he)}.</p></div>`;
    // data-l: the column name, shown beside each value when the phone layout turns rows into cards
    const H = ["ניקוי", "למה", "ספיקה מתוקנת שחזרה", "דחיית מלחים לפני ← אחרי", "אחרי הניקוי מול ההרצה"];
    $("chCipTbl").innerHTML = T.cleanings.length ? `<table class="qt px-che-ct"><thead><tr>${H.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${T.cleanings.map(x =>
      `<tr><td class="mono px-che-nw" data-l="${H[0]}">${n(e(P().dm(x.ts.slice(0, 10)) + "." + x.ts.slice(2, 4) + " " + x.ts.slice(11, 16)))}</td><td class="small px-che-why" data-l="${H[1]}">${e(x.note || "")}</td>${x.status === "ok"
        ? `<td class="mono ok px-che-nw" data-l="${H[2]}">${n(sgn(x.npf_recovered_pct, 1) + "%")}</td><td class="mono px-che-nw" data-l="${H[3]}">${n(fx(x.nsr_before, 3) + "%")} ← ${n(fx(x.nsr_after, 3) + "%")}</td><td class="mono" data-l="${H[4]}">${n(x.npf_after_vs_startup_pct == null ? "-" : sgn(x.npf_after_vs_startup_pct, 1) + "%")}</td>`
        : `<td colspan="3" class="small muted">${x.status === "in_progress" ? "הניקוי בתהליך או שעוד אין 12 שעות פעולה אחריו" : "אין מספיק נתונים לפני הניקוי"}</td>`}</tr>`).join("")}</tbody></table>
      <p class="small muted">ספיקה מתוקנת (NPF): ממוצע 24 שעות הפעולה שלפני הניקוי מול חציון 48 השעות שאחריו. "מול ההרצה": מה שהניקוי לא החזיר, בתוך שגיאת נרמול של כ-5%.</p>`
      : `<p class="small muted">לא היה ניקוי של קו ${e(memT)} בהיסטוריה.</p>`;
    const pv = M.provision;
    $("chProv").innerHTML = `<b>הפרשה להחלפת ממברנות:</b> ${n(shek(pv.ils_per_m3, 3) + "/m³")}, ${n(shek(pv.ils_per_year))} בשנה.
      ${n(fx(pv.elements))} אלמנטים × ${n(shek(pv.price_ils_per_element))} / ${n(fx(pv.life_years))} שנים / ${n(fx(pv.m3_per_year) + " m³")} בשנה. <span class="muted">${e(pv.note)}</span>`;
  }

  async function load() {
    D = await P().api("/api/chem?days=30");
    $("chSyn").innerHTML = `<b>נתונים מדומים ודוגמה.</b> דגימות המעבדה מחושבות בכל פתיחה מההיסטוריה של המתקן המדומה, ולא נשמרות. מוליכות המעבדה נבנית מהערך האמיתי של הסימולטור, שחיישן 1 נושא; במתקן אמיתי המעבדה היא מדידה בלתי תלויה. נקודות העבודה, עקומת המינון, הגבולות והמחירים לדוגמה. המלצות המינון הן כללים גלויים, וההפרשים הם הערכה. שום דבר לא נשלח למשאבת מינון.`;
    drawKpis(); drawLab(); drawDosing(); drawMem();
  }

  document.addEventListener("click", async ev => {
    const tl = ev.target.closest("[data-ch-lab]"); if (tl && D) { labT = tl.dataset.chLab; drawLab(); return; }
    const tm = ev.target.closest("[data-ch-mem]"); if (tm && D) { memT = tm.dataset.chMem; drawMem(); return; }
    const pb = ev.target.closest("[data-ch-prop]"); if (!pb) return;
    pb.disabled = true;
    try {
      const r = await P().api("/api/chem/propose", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ chemical: pb.dataset.chProp }) });
      const e = P().esc;
      await load(); if (Hub.bell) Hub.bell();
      outcome(r.duplicate ? "כבר יש בקשה פתוחה לכימיקל הזה" : "בקשת שינוי המינון נשלחה. זה מה שקרה", [
        { l: `${r.duplicate ? "קיימת" : "נוצרה"} בקשה ${r.id}`, note: r.title, state: "done" },
        { l: "נכנסה למרכז האישורים", note: `${(r.evidence || []).length} ראיות צורפו · סיכון ${r.risk}`, state: "done" },
        { l: "ממתינה למהנדס שלא הציע", note: "מי שהציע לא יכול לאשר. עד אז נקודת העבודה לא משתנה", state: "now" },
        { l: "אחרי אישור: מפעיל מעדכן את נקודת העבודה בחדר הבקרה", note: "ה-Hub לא שולח דבר למשאבת המינון", state: "next" }],
        `<h4>מה משתנה, אם יאושר</h4><p>${r.to_mg_l != null ? `נקודת עבודה ${P().num(fx(r.from_mg_l, 2) + " mg/L")} ← ${P().num(fx(r.to_mg_l, 2) + " mg/L")}` : "מינון לפי עקומת העכירות בכל שעה"},
          ${P().num(sgn(r.diff_kg_month == null ? null : -r.diff_kg_month) + " kg")} בחודש, ${money(r.diff_ils_month)} לחודש. הערכה, במחירים לדוגמה.</p><h4>הבקשה</h4><p>${e(r.request)}</p><h4>ראיות שצורפו</h4><ul>${(r.evidence || []).map(x => `<li>${e(x)}</li>`).join("")}</ul>`,
        [{ href: "#/approvals", focus: r.id, label: "פתח את הבקשה במרכז האישורים" }]);
    } catch (err) { P().toast("הבקשה לא נשלחה", err.message, "amber"); pb.disabled = false; }
  });

  Hub.registerView({
    id: "chem", title: "כימיקלים, מעבדה וממברנות",
    sub: "דגימות מעבדה מול החיישנים, צריכת כימיקלים והמלצת מינון לפי כלל, ומניקוי להחלפת ממברנות",
    icon: IC.flask, after: "maint", modes: ["m5"],
    tour: ["כימיקלים, מעבדה וממברנות",
      "כך נראית המעבדה כשהיא מחוברת לנתוני המתקן: כאן הדגימות מדומות ומחושבות מה-Historian. כשגלאי החריגות רואה ששני חיישני המוליכות חלוקים, המעבדה מכריעה איזה מהם סטה. אחר כך צריכת הכימיקלים בשקלים לקוב, המלצת מינון לפי כלל גלוי, וממברנות מניקוי להחלפה, עם 'אין מספיק היסטוריה' כשאין.",
      "להראות את קו B: חיישן 2 סטה והמעבדה צמודה לחיישן 1. ללחוץ 'הצע שינוי מינון' ב-SBS ולפתוח את הבקשה במרכז האישורים. להגיד שהמעבדה כאן מדומה, ושבמתקן אמיתי היא מקור בלתי תלוי."],
    html: `<div id="chKpis" class="kpi-row k4"></div>
      <p id="chSyn" class="px-che-syn small"></p>
      <article class="card"><div class="card-h band"><h2>מעבדה מול חיישני המתקן</h2><span class="hint" id="chLabHint"></span></div>
        <div class="tabs sm px-che-tabs" role="tablist" aria-label="קו"><button type="button" data-ch-lab="A">קו A</button><button type="button" data-ch-lab="B" class="on">קו B</button></div>
        <div class="px-che-g2">
          <div><div class="px-che-cap">מוליכות התוצר: שני החיישנים בשעת הדגימה, ודגימת המעבדה <span class="muted">(µS/cm)</span></div><div class="chart-box"><canvas id="chCondChart"></canvas></div></div>
          <div id="chFinding"></div>
        </div>
        <div class="px-che-g2">
          <div><div class="px-che-cap">הפער של כל חיישן מהמעבדה <span class="muted">(%)</span></div><div class="chart-box px-che-sm"><canvas id="chGapChart"></canvas></div></div>
          <div><div class="px-che-cap">SDI15 של מי ההזנה <span class="muted">(שמאל)</span> ועכירות במעבדה <span class="muted">(NTU, ימין)</span></div><div class="chart-box px-che-sm"><canvas id="chSdiChart"></canvas></div></div>
        </div>
        <div class="px-che-cap">הדגימות האחרונות <span class="muted">(אדום: מעל הגבול, או חיישן רחוק מהמעבדה)</span></div>
        <div class="tbl-wrap" id="chLabTbl"></div>
        <div class="chips px-che-lim" id="chLimits"></div>
        <p class="small muted" id="chLabNote"></p>
      </article>
      <article class="card"><div class="card-h band"><h2>כימיקלים: צריכה, עלות והמלצת מינון</h2><span class="hint" id="chDoseHint"></span></div>
        <div class="px-che-chems" id="chDose"></div>
        <div class="px-che-cip small" id="chCip"></div>
        <p class="small muted" id="chDoseNote"></p>
      </article>
      <article class="card"><div class="card-h band"><h2>ממברנות: מניקוי להחלפה</h2><span class="hint" id="chMemHint"></span></div>
        <div class="tabs sm px-che-tabs" role="tablist" aria-label="קו"><button type="button" data-ch-mem="A">קו A</button><button type="button" data-ch-mem="B" class="on">קו B</button></div>
        <div class="px-che-g2">
          <div><div class="px-che-cap">דחיית מלחים מתוקנת ל-25°C, ממוצע יומי <span class="muted">(%, נקודה כתומה: יום ניקוי)</span></div><div class="chart-box"><canvas id="chNsrChart"></canvas></div></div>
          <div id="chOutlook"></div>
        </div>
        <div class="px-che-cap">ניקויים והשפעתם</div>
        <div class="tbl-wrap" id="chCipTbl"></div>
        <p class="small px-che-prov" id="chProv"></p>
      </article>`,
    load,
  });
})();

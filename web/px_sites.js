// plug-in screen: sites. Registers itself with Hub.registerView (see hub.js and docs/PLUGIN_SCREENS.md).
// Several plants of different kinds side by side: the simulated desalination plant (site A, from the existing
// tools), a simulated wastewater plant (site B, a teaching model in wwtp.py) and a site that is not connected.
(() => {
  const P = () => window.PC;
  const $ = id => document.getElementById(id);
  const { svg, outcome } = Hub.ui;
  const IC = {
    site: "M2 21h20M4 21V10l5-3v14M9 21V5l6-3v19M15 21V9l5 3v9",
    find: "M12 9v4m0 4h.01M10.3 3.9L2 18h20L13.7 3.9a2 2 0 00-3.4 0z",
    money: "M3 17l6-6 4 4 8-8M15 7h6v6",
    data: "M4 5c0-1.1 3.6-2 8-2s8 .9 8 2v14c0 1.1-3.6 2-8 2s-8-.9-8-2zm0 0c0 1.1 3.6 2 8 2s8-.9 8-2M4 12c0 1.1 3.6 2 8 2s8-.9 8-2",
    bolt: "M13 2L4 14h7l-1 8 9-12h-7z",
    drop: "M12 3s6 6.5 6 11a6 6 0 01-12 0c0-4.5 6-11 6-11z",
    wind: "M3 8h11a3 3 0 10-3-3M3 12h15a3 3 0 11-3 3M3 16h7",
  };
  const ST = { live: "t-det", demo: "t-llm", planned: "t-plan" };
  const f = (v, d = 0) => v == null || Number.isNaN(+v) ? "-" : (+v).toLocaleString("he-IL", { maximumFractionDigits: d, minimumFractionDigits: 0 });
  // a number and its Latin unit, isolated left-to-right; Hebrew words always go outside it
  const nu = (v, u, d) => P().num(f(v, d) + (u === "%" ? "%" : u ? " " + u : ""));
  const when = ts => ts ? P().dm(ts.slice(0, 10)) + " " + ts.slice(11, 16) : "";
  // server sentences: escape, then isolate every number that carries a Latin unit, a sign or a range, so that
  // "3 mg/L" or "1.5-2.5 mg/L" keeps its order inside a right-to-left line. Times (03:00) and dates (19.11) are left alone.
  const NUM = "\\d[\\d,]*(?:\\.\\d+)?";
  const UNIT = "(?:mg/L|m³/h|m³/d|m³|kWh/m³|kWh/kg|kWh/Nm³|Nm³/h|kWh|kW|kg|%)";
  const TOK = new RegExp(`(?<![\\d:.,/])(?:₪\\s?)?${NUM}(?:\\s?%)?(?:\\s?[-–]\\s?${NUM})?(?:\\s?${UNIT})?(?![\\d:.])`, "g");
  const bx = s => P().esc(s == null ? "" : String(s)).replace(TOK, m => /[^\d.,]/.test(m) ? `<bdi dir="ltr" class="px-sit-n">${m}</bdi>` : m);
  // the same for plain text that the Hub escapes itself (the outcome dialog's step notes): Unicode isolates instead of <bdi>
  const bt = s => String(s == null ? "" : s).replace(TOK, m => /[^\d.,]/.test(m) ? `⁦${m}⁩` : m);
  // the Hub's tile wraps its whole value in one left-to-right block; here the value is built by hand instead
  const tile = (ic, l, v, note, tone = "") => `<div class="kpi kx ${tone}"><span class="ki">${svg(ic)}</span><div class="kl">${l}</div><div class="kv">${v}</div><div class="kn">${note}</div></div>`;
  const CHIP = { ok: "ok", near: "mid", warning: "mid", breach: "warn" };
  let stChart = null, stChart2 = null, stLast = null;

  const KDEF = [["volume_m3_per_day", "נפח ליום", "m³/d", 0], ["kwh_per_m3", "אנרגיה לקוב", "kWh/m³", 2],
                ["permit_pct", "מול ההיתר", "%", 0], ["open_findings", "ממצאים פתוחים", "", 0]];

  function card(s) {
    const e = P().esc;
    const head = `<div class="px-sit-ch"><span class="px-sit-id">אתר ${e(s.id)}</span><span class="ktag ${ST[s.data]}">${e(s.status_he)}</span></div>
      <h3>${e(s.name)}</h3><div class="small muted">${e(s.type_he)}</div>`;
    if (s.id === "C") {
      return `<div class="px-sit-card px-sit-off">${head}<p class="px-sit-none">אין נתונים, ולכן אין מספרים. כדי לחבר את האתר צריך:</p>
        <ol class="px-sit-needs">${s.needs.map(n => `<li><b>${e(n.what)}</b><span class="small muted">${e(n.how)}</span></li>`).join("")}</ol>
        <p class="small muted">${e(s.data_he)}</p></div>`;
    }
    if (!s.available) return `<div class="px-sit-card">${head}<p class="bad small">${e(s.error || "אין נתונים כרגע.")}</p><p class="small muted">${e(s.data_he)}</p></div>`;
    const k = s.kpis, src = s.id === "A" ? "מהכלים הקיימים של ה-Hub" : "ממודל ההדרכה";
    const links = (s.links || []).map(l => l.scroll ? `<button type="button" class="ghost px-sit-lk" data-st-go="${e(l.scroll)}">${e(l.label)}</button>`
      : `<a class="px-sit-lk" href="${e(l.href)}">${e(l.label)}</a>`).join("");
    const mini = KDEF.map(([key, l, u, d]) => {
      if (key !== "permit_pct" || !s.permit) return `<div><span>${l}</span><b>${nu(k[key], u, d)}</b></div>`;
      return `<div><span>${l}</span><b>${nu(k[key], u, d)} <span class="chip ${CHIP[s.permit.status] || ""}">${e(s.permit.status_he)}</span></b><i>${e(s.permit.stat_he)}</i></div>`;
    }).join("");
    return `<div class="px-sit-card">${head}
      <div class="px-sit-mini">${mini}</div>
      <p class="small px-sit-next">${bx(s.next || "")}</p>
      ${s.clock_note ? `<p class="small px-sit-warn">${e(s.clock_note)}</p>` : ""}
      <p class="small muted">${e(s.data_he)} · המספרים ${src}</p>
      <div class="px-sit-links">${links}</div></div>`;
  }

  function drawOverview(o) {
    const e = P().esc, by = {}; o.sites.forEach(s => (by[s.id] = s));
    const fa = by.A.kpis ? by.A.kpis.open_findings : null, fb = by.B.kpis ? by.B.kpis.open_findings : null;
    const sv = o.saving, c = o.counts;
    $("stKpis").innerHTML = tile(IC.site, "אתרים", nu(c.sites), e(`${c.with_data} עם נתונים מדומים · ${c.sites - c.with_data} לא מחובר`))
      + tile(IC.find, "ממצאים פתוחים", nu((fa || 0) + (fb || 0)), `אתר A: ${nu(fa)} · אתר B: ${nu(fb)} · ${nu(o.window_days)} ימים אחרונים`, (fa || 0) + (fb || 0) ? "warn" : "")
      + tile(IC.money, 'חיסכון אפשרי באתר B <span class="by-est">הערכה</span>', sv && sv.ils_per_year != null ? `${P().num("₪" + f(sv.ils_per_year))} בשנה` : "-",
        sv ? `${nu(sv.kwh_per_year, "kWh")} בשנה · DO בשעות ${e(sv.hours_label)} · תעריף רשמי` : "אין ממצא של אוורור יתר")
      + tile(IC.data, "זרמי נתונים", P().num(`${c.by_status.live + c.by_status.demo}/${c.streams}`),
        e(`${c.by_status.live} מחובר · ${c.by_status.demo} מדומה · ${c.by_status.planned} לא מחובר`));
    $("stAsOf").textContent = o.clock ? `${o.window_days} ימים אחרונים · שעון המתקן ${when(o.clock)} · נתון אחרון ${when(o.as_of)}`
      : `${o.window_days} ימים אחרונים · ${o.clock_note || ""}`;
    $("stCards").innerHTML = o.sites.map(card).join("");
    const cell = (v, r, side) => {
      if (v == null) return '<span class="muted">-</span>';
      const val = nu(v, r.key === "permit_pct" ? "%" : r.unit, r.key === "kwh_per_m3" ? 2 : 0);
      if (r.key !== "permit_pct") return val;
      const st = r[side + "_status"];
      return `<div>${val} ${st ? `<span class="chip ${CHIP[st] || ""}">${e(r[side + "_status_he"])}</span>` : ""}<div class="small muted">${e(r[side + "_stat"] || "")}</div></div>`;
    };
    const L = ['data-l="אתר A"', 'data-l="אתר B"', 'data-l="אתר C"', 'data-l="הערה"'];
    const lab = r => r.key === "permit_pct" ? `${e(r.label)} <span class="small muted">(אחוז מהגבול)</span>` : `${e(r.label)}${r.unit ? ` <span class="small muted">(${P().num(e(r.unit))})</span>` : ""}`;
    $("stCompare").innerHTML = `<table class="qt px-sit-cmp px-sit-stack"><thead><tr><th>מדד</th><th>אתר A · התפלה</th><th>אתר B · שפכים</th><th>אתר C</th><th>הערה</th></tr></thead><tbody>
      <tr><td>מקור הנתונים</td><td ${L[0]}><span class="ktag t-llm">מדומה</span></td><td ${L[1]}><span class="ktag t-llm">מדומה</span></td><td ${L[2]}><span class="ktag t-plan">לא מחובר</span></td><td ${L[3]} class="small muted">A מהכלים הקיימים, B ממודל ההדרכה</td></tr>
      ${o.compare.map(r => `<tr><td>${lab(r)}</td><td ${L[0]}>${cell(r.a, r, "a")}</td><td ${L[1]}>${cell(r.b, r, "b")}</td><td ${L[2]} class="muted">אין נתונים</td><td ${L[3]} class="small muted">${bx(r.note)}</td></tr>`).join("")}
      </tbody></table>`;
    $("stCmpNote").textContent = o.note;
    $("stInfra").innerHTML = `<table class="qt px-sit-inf px-sit-stack"><thead><tr><th>אתר</th><th>זרם</th><th>מה נשלח</th><th>איך</th><th>מצב</th></tr></thead><tbody>
      ${o.infrastructure.map(r => `<tr><td><b>${r.site === "*" ? "כל האתרים" : "אתר " + e(r.site)}</b></td><td data-l="זרם">${e(r.stream)}</td><td data-l="מה נשלח" class="small">${e(r.what)}</td><td data-l="איך" class="small">${e(r.how)}</td>
        <td data-l="מצב"><div><span class="ktag ${ST[r.status]}">${e(r.status_he)}</span><div class="small muted">${e(r.status_note)}</div></div></td></tr>`).join("")}</tbody></table>`;
    $("stSchema").innerHTML = `כל אתר נכנס לאותה רשומה: <b>${o.record_schema.map(e).join(" · ")}</b>. כך אותו קוד מנתח אתר חדש אחרי מיפוי התגיות, בלי לכתוב אותו מחדש.`;
  }

  function drawChart(d) {
    const s = d.series, col = P().col;
    const lim = d.permit_ref.nh4_n_mgl_max;
    const rainOn = s.map(r => r.rain_m3h > 0.1 * d.q_avg_m3h ? 1 : null);
    const shade = { type: "bar", label: "שעות גשם", data: rainOn, backgroundColor: "rgba(110,150,210,.18)", borderWidth: 0,
                    barPercentage: 1, categoryPercentage: 1, yAxisID: "rain", order: 10 };
    const labels = s.map(r => when(r.ts));
    const small = window.innerWidth < 700;
    const iso = t => `⁦${t}⁩`;   // canvas text has no <bdi>: Unicode isolates keep "10 mg/L" in order
    const base = extra => ({ animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      plugins: { legend: { position: "bottom", labels: { boxWidth: 14, font: { size: small ? 9 : 11 } } } },
      scales: Object.assign({ x: { ticks: { maxTicksLimit: small ? 4 : 8, maxRotation: 0, font: { size: 10 } } },
        rain: { display: false, min: 0, max: 1 } }, extra) });
    // panel 1: concentrations only (mg/L)
    const data1 = { labels, datasets: [
      { label: "DO (mg/L)", data: s.map(r => r.do_mgl), borderColor: col("--cyan"), backgroundColor: "transparent", borderWidth: 1.6, pointRadius: 0, tension: .2, yAxisID: "y", order: 1 },
      { label: "NH4-N ביציאה (mg/L)", data: s.map(r => r.nh4_out_mgl), borderColor: col("--red"), backgroundColor: "transparent", borderWidth: 1.8, pointRadius: 0, tension: .2, yAxisID: "y", order: 1 },
      { label: `גבול NH4-N (${iso(lim + " mg/L")}, לדוגמה)`, data: s.map(() => lim), borderColor: col("--red"), borderDash: [6, 4], borderWidth: 1, pointRadius: 0, yAxisID: "y", order: 2 },
      { label: `גבול עליון לטווח DO (${iso(d.do_band[1] + " mg/L")})`, data: s.map(() => d.do_band[1]), borderColor: col("--muted"), borderDash: [3, 4], borderWidth: 1, pointRadius: 0, yAxisID: "y", order: 2 },
      shade] };
    const opt1 = base({ y: { position: "left", min: 0, max: 12, title: { display: !small, text: "mg/L" }, ticks: { font: { size: 10 } } } });
    // panel 2: what drives it (blower power and inflow), each on its own axis
    const data2 = { labels, datasets: [
      { label: "הספק מפוחים (kW)", data: s.map(r => r.blower_kw), borderColor: col("--amber"), backgroundColor: "transparent", borderWidth: 1.4, pointRadius: 0, tension: .2, yAxisID: "kw", order: 1 },
      { label: "ספיקת כניסה (m³/h)", data: s.map(r => r.inflow_m3h), borderColor: col("--muted"), backgroundColor: "transparent", borderWidth: 1, pointRadius: 0, tension: .2, yAxisID: "q", order: 1 },
      Object.assign({}, shade)] };
    const opt2 = base({ kw: { position: "left", min: 0, max: 600, title: { display: !small, text: "kW" }, ticks: { font: { size: 10 } } },
      q: { position: "right", min: 0, max: 3000, title: { display: !small, text: "m³/h" }, grid: { drawOnChartArea: false }, ticks: { font: { size: 10 } } } });
    if (stChart) { stChart.data = data1; stChart.options = opt1; stChart.update("none"); } else stChart = new Chart($("stChart"), { type: "line", data: data1, options: opt1 });
    if (stChart2) { stChart2.data = data2; stChart2.options = opt2; stChart2.update("none"); } else stChart2 = new Chart($("stChart2"), { type: "line", data: data2, options: opt2 });
  }

  function drawWwtp(d) {
    const e = P().esc, k = d.kpis, nh4 = d.permit[0];
    const oaF = d.findings.find(x => x.kind === "night_overaeration");
    const rainF = d.findings.find(x => x.kind === "effluent_nh4_near_limit");
    $("stBHint").textContent = `${d.name} · ${d.window_days} ימים · נתון אחרון ${when(d.as_of)}${d.clock_note ? " · " + d.clock_note : ""}`;
    const ov = d.overaeration;
    $("stBKpis").innerHTML = tile(IC.bolt, "אנרגיה לקוב", nu(k.kwh_per_m3, "kWh/m³", 2), `אוורור: ${nu(k.aeration_share_pct, "%", 1)} מהאנרגיה · ${nu(k.treated_m3_per_day, "m³")} ליום`)
      + tile(IC.wind, "אנרגיית אוויר לק\"ג NH4-N", nu(k.aeration_kwh_per_kg_nh4, "kWh/kg", 1), `${nu(k.nh4_removed_kg_per_day, "kg")} NH4-N הוסרו ליום. כולל גם חמצון של COD`)
      + tile(IC.drop, "NH4-N ביציאה, שיא", nu(nh4.max, "mg/L", 1), `${nu(nh4.pct_of_limit, "%")} מהגבול של ${nu(nh4.limit, "mg/L")} (לדוגמה) · ${e(when(nh4.max_at))}`, nh4.status === "ok" ? "" : "warn")
      + tile(IC.find, "אוורור יתר", oaF ? `${nu(ov.hours)} שעות` : nu(0),
        oaF ? `בשעות ${e(ov.hours_label)}, ${nu(oaF.cost_estimate.nights)} לילות · DO מעל ${nu(ov.do_above_mgl, "mg/L", 1)} ועומס מתחת ל-${nu(ov.load_below_pct, "%")}` : "אין בחלון הזמן", oaF ? "warn" : "");
    drawChart(d);
    const seen = [];
    if (oaF) seen.push(`את ה-DO הגבוה בשעות ${e(ov.hours_label)} בכל לילה`);
    if (rainF && rainF.after_rain) seen.push(`את שיא האמוניה אחרי הגשם (${e(when(nh4.max_at))})`);
    $("stChartNote").innerHTML = `למעלה ריכוזים (mg/L), למטה מה שמניע אותם: הספק המפוחים (kW, ציר שמאלי) וספיקת הכניסה (m³/h, ציר ימני). שעה אחרי שעה. הרקע הכחול: שעות גשם. `
      + (seen.length ? `רואים ${seen.join(", ו")}. ` : "") + bx(d.rain_note) + " " + bx(d.model.note);
    // findings, shaped like the Hub's other findings
    const sev = { high: ["גבוהה", "warn"], medium: ["בינונית", "mid"], low: ["נמוכה", ""] };
    $("stFindings").innerHTML = d.findings.length ? d.findings.map(x => {
      const c = x.cost_estimate;
      return `<div class="px-sit-f"><div class="px-sit-fh"><b>${bx(x.title)}</b><span class="chip ${sev[x.severity][1]}">חומרה ${sev[x.severity][0]}</span><span class="ktag t-llm">אתר B · מדומה</span></div>
        <p class="small">${bx(x.evidence)}.</p>${x.why_not ? `<p class="small muted">${bx(x.why_not)}.</p>` : ""}<p class="small muted">${bx(x.impact)}.</p>
        ${c ? `<p class="small">חיסכון לפי המודל, אם משנים רק בשעות ${e(c.hours_label)}: ${nu(c.saved_kwh_window, "kWh")} ב-${nu(c.nights)} לילות בחלון${c.ils_window != null ? `, ${P().num("₪" + f(c.ils_window))}` : ""}. בשנה: ${nu(c.kwh_per_year, "kWh")}${c.ils_per_year != null ? `, ${P().num("₪" + f(c.ils_per_year))}` : ""} <span class="by-est">הערכה</span></p>` : ""}
        <p class="small"><b>מה לעשות:</b> ${bx(x.suggested_action)}</p></div>`; }).join("")
      : '<p class="muted small">אין ממצאים בחלון הזמן.</p>';
    $("stPermitHint").textContent = `${d.permit_ref.id}. ${d.permit_ref.note}`;
    const stx = { ok: "תקין", near: "קרוב לגבול", breach: "מעל הגבול" };
    $("stPermit").innerHTML = `<table class="qt px-sit-stack"><thead><tr><th>פרמטר</th><th>גבול</th><th>שיא שעתי</th><th>ממוצע</th><th>מרווח</th><th>שעות מעל</th><th>מצב</th></tr></thead><tbody>
      ${d.permit.map(p => `<tr><td>${e(p.label)}</td><td data-l="גבול">${nu(p.limit, "mg/L", 1)}</td><td data-l="שיא שעתי"><div>${nu(p.max, "mg/L", 1)} <span class="small muted">(${nu(p.pct_of_limit, "%")})</span><div class="small muted">${e(when(p.max_at))}</div></div></td>
        <td data-l="ממוצע">${nu(p.avg, "mg/L", 1)}</td><td data-l="מרווח">${nu(p.margin, "mg/L", 1)}</td><td data-l="שעות מעל">${nu(p.hours_over, "", 0)}</td><td data-l="מצב"><span class="chip ${CHIP[p.status]}">${stx[p.status]}</span></td></tr>`).join("")}</tbody></table>
      <p class="small muted">מכשירים מקוונים במודל. בפריסה בודקים מול דגימות המעבדה של אותן שעות.</p>`;
    drawReco(d);
    const m = d.model, ds = m.design;
    $("stHow").innerHTML = `<p class="small">נקודת התכן שנבחרה: ${nu(ds.flow_m3_per_day, "m³/d", 0)} (${nu(ds.flow_m3_per_h, "m³/h", 0)}), NH4-N בכניסה ${nu(ds.nh4_in_mgl, "mg/L", 0)}, COD ${nu(ds.cod_in_mgl, "mg/L", 0)}, אגן אוורור ${nu(ds.aeration_m3, "m³", 0)}, מפוחים ${P().num(f(ds.air_min_nm3h) + "-" + f(ds.air_max_nm3h) + " Nm³/h")}.</p>
      <ul class="px-sit-eq">${m.equations.map(x => `<li>${bx(x)}</li>`).join("")}</ul>
      <p class="small"><b>החיסכון:</b> מודל ההדרכה מריץ את אותו חלון פעם שנייה, עם השינוי המוצע ורק בשעות שלו, באותו מזג אוויר ובאותה כניסה. ההפרש בהספק המפוחים הוא החיסכון, וההפרש ב-NH4 ביציאה הוא הסיכון. בשקלים: ${bx(d.tariff.note)}</p>
      <p class="small"><b>הגשם:</b> ${bx(d.rain_note)}</p>
      <p class="small"><b>מה המודל לא יודע:</b></p><ul class="px-sit-eq muted">${m.limits.map(x => `<li>${bx(x)}</li>`).join("")}</ul>`;
  }

  function drawReco(d) {
    const e = P().esc, r = d.recommendation, box = $("stReco");
    if (!r) { box.innerHTML = `<div class="card-h band"><h2>המלצה לאדם</h2></div><p class="muted small">אין ממצא של אוורור יתר בחלון הזמן, ולכן אין מה להציע.</p>`; return; }
    const s = r.saving, rk = r.effluent_risk, p = d.proposal;
    const link = `href="#/approvals" data-oc-go="${p ? e(p.id) : ""}"`;
    let act;
    if (p && (p.status === "PENDING" || p.status === "RETURNED")) act = `<a class="px-sit-state" ${link}>${e(p.status_he)} · פתח את הבקשה ${e(p.id)}</a>`;
    else if (p && p.status === "APPROVED") act = `<a class="px-sit-state px-sit-done" ${link}>${e(p.status_he)}${p.decided_at ? " ב-" + e(when(p.decided_at)) : ""}${p.reviewer ? " על ידי " + e(p.reviewer) : ""} · פתח את הבקשה ${e(p.id)}</a>
        <span class="small muted">השינוי נעשה ידנית ב-SCADA. ה-Hub לא כותב לבקר, ולכן המודל כאן עדיין מראה את ההגדרה הישנה, ואין כפתור להציע אותו שוב.</span>`;
    else if (!d.can_propose) act = `<button type="button" disabled>הצע שינוי נקודת עבודה</button><span class="small muted">לתפקיד שלך יש קריאה בלבד. מפעיל או מהנדס מציעים.</span>`;
    else act = `<button type="button" id="stPropose" data-st-propose="1">הצע שינוי נקודת עבודה</button>${p ? `<span class="small muted">הבקשה הקודמת ${e(p.id)}: ${e(p.status_he)}${p.reviewer ? " על ידי " + e(p.reviewer) : ""}</span>` : ""}`;
    box.innerHTML = `<div class="card-h band"><h2>המלצה לאדם: ${bx(r.title)}</h2><span class="hint">אתר B · מדומה</span></div>
      <div class="px-sit-rg">
        <div><span class="small muted">השינוי</span><b>${bx(r.change.tag)}</b><span>${P().num((+r.change.from_mgl).toFixed(1) + " mg/L")} ← ${P().num((+r.change.to_mgl).toFixed(1) + " mg/L")} (${P().num((+r.change.delta_mgl).toFixed(1) + " mg/L")}), רק בשעות <span class="px-sit-n">${e(r.change.hours_label)}</span></span></div>
        <div><span class="small muted">חיסכון משוער <span class="by-est">הערכה</span></span><b>${nu(s.kwh_per_year, "kWh")} בשנה</b><span>${s.ils_per_year != null ? P().num("₪" + f(s.ils_per_year)) + " בשנה, לפי התעריף הרשמי" : "אין תעריף: בלי סכום"} · ${nu(s.kwh_per_night, "kWh")} ללילה</span></div>
        <div><span class="small muted">סיכון ליציאה, לפי המודל</span><b>NH4-N: ${nu(rk.night_nh4_max_now, "mg/L", 2)} ← ${nu(rk.night_nh4_max_after, "mg/L", 2)}</b><span>${nu(rk.after_pct_of_limit, "%", 1)} מהגבול · DO מינימלי ${nu(rk.night_do_min_after, "mg/L", 1)}</span></div>
      </div>
      ${r.why_not ? `<p class="small"><b>למה רק בשעות האלה:</b> ${bx(r.why_not)}.</p>` : ""}
      <p class="small"><b>לא לבצע אם:</b></p><ul class="px-sit-eq">${r.do_not_if.map(x => `<li>${bx(x)}</li>`).join("")}</ul>
      <p class="small muted">${bx(s.note)} ${bx(rk.note)} ${bx(s.tariff_note)}</p>
      <div class="px-sit-act">${act}</div>
      <p class="small px-sit-safe">שום דבר לא נשלח למערכת הבקרה. הלחיצה יוצרת בקשה במרכז האישורים. מי שהציע לא יכול לאשר, והכול נרשם ביומן הביקורת.</p>`;
  }

  async function load() {
    const [o, d] = await Promise.all([P().api("/api/sites"), P().api("/api/sites/wwtp")]);
    stLast = d;
    drawOverview(o);
    drawWwtp(d);
  }

  document.addEventListener("click", async ev => {
    const go = ev.target.closest("[data-st-go]");
    if (go) { const t = $(go.dataset.stGo); if (t) { t.scrollIntoView({ behavior: "smooth", block: "start" }); t.classList.add("px-sit-flash"); setTimeout(() => t.classList.remove("px-sit-flash"), 1600); } return; }
    if (ev.target.id !== "stPropose" || !stLast) return;
    const b = ev.target; b.disabled = true;
    try {
      const r = await P().api("/api/sites/wwtp/propose", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      await load().catch(() => {}); Hub.bell();
      outcome(r.duplicate ? "כבר יש בקשה פתוחה לשינוי הזה" : "הבקשה נשלחה. זה מה שקרה", [
        { l: `${r.duplicate ? "קיימת" : "נוצרה"} בקשה ${r.id}`, note: bt(r.title), state: "done" },
        { l: "נכנסה למרכז האישורים", note: `${(r.evidence || []).length} ראיות צורפו · סיכון ${r.risk}`, state: "done" },
        { l: "ממתינה למהנדס שלא הציע", note: "מי שהציע לא יכול לאשר. עד אז שום דבר לא משתנה", state: "now" },
        { l: "אחרי אישור: שינוי ידני ב-SCADA של האתר", note: bt(r.action), state: "next" }],
        `<h4>הבקשה</h4><p>${bx(r.request)}</p><h4>ראיות שצורפו</h4><ul>${(r.evidence || []).map(x => `<li>${bx(x)}</li>`).join("")}</ul>
         <p class="small muted">ה-Hub לא שולח שום פקודה למערכת הבקרה. האתר מדומה.</p>`,
        [{ href: "#/approvals", focus: r.id, label: "פתח את הבקשה במרכז האישורים" }]);
    } catch (err) { P().toast("הבקשה לא נשלחה", err.message, "amber"); b.disabled = false; }
  });

  Hub.registerView({
    id: "sites", title: "אתרים: התפלה וטיהור שפכים",
    sub: "כמה אתרים מסוגים שונים במבט אחד. אתר A ואתר B מדומים, אתר C לא מחובר",
    icon: IC.site, after: "exec", modes: ["m5"],
    tour: ["אתרים ותשתית נתונים", "חברה עם הרבה אתרים: מתקן התפלה ומט\"ש באותו מסך. באתר השפכים הקוד מוצא את השעות בלילה שבהן מאווררים יותר מהנדרש, מריץ את המודל שוב עם הערך המוצע כדי לחשב חיסכון וסיכון, ושולח הצעה לאדם. אתר שלישי לא מחובר, וכתוב בדיוק מה צריך כדי לחבר אותו.",
      "להגיד מיד ששני האתרים מדומים ושהמט\"ש הוא מודל הדרכה, לא ASM1, ושהגשם בו חוזר כל שבוע בכוונה. להראות בגרף את ה-DO בלילה ואת שעות הגשם המוצללות, ומה האמוניה עשתה אחריהן. ללחוץ על הצע שינוי נקודת עבודה ולפתוח את הבקשה במרכז האישורים. להשוות אנרגיה לקוב רק בזהירות: תהליכים שונים."],
    html: `<div id="stKpis" class="kpi-row k4"></div>
      <p class="px-sit-banner small"><span class="ktag t-llm">מדומה</span> שני אתרים מדומים ואתר אחד לא מחובר. אין כאן נתון של מתקן אמיתי, והשמות בדיוניים.</p>
      <article class="card"><div class="card-h band"><h2>שלושה אתרים במבט אחד</h2><span class="hint" id="stAsOf"></span></div>
        <div id="stCards" class="px-sit-cards"></div></article>
      <article class="card"><div class="card-h band"><h2>השוואה בין האתרים</h2><span class="hint">אותו חלון זמן. כל תא אומר איזה נתון הוא מציג</span></div>
        <div id="stCompare" class="tbl-wrap"></div><p class="small muted" id="stCmpNote"></p></article>
      <article class="card" id="stB"><div class="card-h band"><h2>אתר B: טיהור שפכים <span class="ktag t-llm">מדומה</span></h2><span class="hint" id="stBHint"></span></div>
        <div id="stBKpis" class="kpi-row k4"></div>
        <div class="px-sit-chart"><canvas id="stChart" aria-label="DO ו-NH4-N ביציאה, שעה אחרי שעה, עם שעות הגשם"></canvas></div>
        <div class="px-sit-chart px-sit-chart2"><canvas id="stChart2" aria-label="הספק המפוחים וספיקת הכניסה, שעה אחרי שעה, עם שעות הגשם"></canvas></div>
        <p class="small muted" id="stChartNote"></p></article>
      <section class="row px-sit-row">
        <article class="card"><div class="card-h band"><h2>ממצאים באתר B</h2><span class="hint">כללים בקוד. אדם מחליט</span></div><div id="stFindings"></div></article>
        <article class="card"><div class="card-h band"><h2>היציאה מול ההיתר</h2><span class="hint" id="stPermitHint"></span></div><div id="stPermit" class="tbl-wrap"></div></article>
      </section>
      <article class="card px-sit-reco" id="stReco"></article>
      <section class="row px-sit-row">
        <article class="card"><div class="card-h band"><h2>תשתית נתונים אחת</h2><span class="hint">מה כל אתר שולח, ואיך</span></div>
          <div id="stInfra" class="tbl-wrap"></div><p id="stSchema" class="small muted"></p></article>
        <article class="card"><div class="card-h band"><h2>איך זה מחושב</h2><span class="hint">מודל הדרכה, לא ASM1, לא מכויל</span></div><div id="stHow"></div></article>
      </section>`,
    load,
  });
})();

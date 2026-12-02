/* The hub around the plant dashboard: navigation, executive view, equipment list, agents by
   department, tool registry, supplier scoring, ROI calculator, portfolio, roadmap, interview mode.
   Data comes from the same read-only API as the dashboard (window.PC from app.js). */
(function () {
  const $ = id => document.getElementById(id);
  const P = () => window.PC;
  const ICON = {
    exec: "M3 13h8V3H3zm10 8h8V11h-8zM3 21h8v-6H3zm10-18v6h8V3z",
    ops: "M12 2l3 7h7l-5.5 4 2 7L12 16l-6.5 4 2-7L2 9h7z",
    maint: "M14.7 6.3a4 4 0 00-5.4 5.4L3 18v3h3l6.3-6.3a4 4 0 005.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z",
    twin: "M12 2l9 5v10l-9 5-9-5V7zm0 2.3L5 8l7 3.8L19 8zM4 9.7v6.1l7 3.9v-6.2z",
    agents: "M12 2a5 5 0 110 10 5 5 0 010-10zm-8 20a8 8 0 0116 0z",
    eng: "M6 2h9l5 5v15H6zm8 1.5V8h4.5M9 12h8M9 16h8",
    proc: "M3 6h18l-2 9H6L4 3H1m6 17a1.5 1.5 0 100 .01M17 20a1.5 1.5 0 100 .01",
    gov: "M12 2l8 3v6c0 5-3.5 9.5-8 11-4.5-1.5-8-6-8-11V5z",
    approvals: "M9 12l2 2 4-4M5 4h14v16H5z",
    roi: "M4 20V10m6 10V4m6 16v-8m6 8V7",
    portfolio: "M3 7h18v13H3zM8 7V4h8v3",
    roadmap: "M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2zM9 4v14m6-12v14",
    legal: "M12 3v18M5 7h14M5 7l-3 7h6zm14 0l-3 7h6zM8 21h8",
    kb: "M4 5c0-1.1 3.6-2 8-2s8 .9 8 2v14c0 1.1-3.6 2-8 2s-8-.9-8-2zm0 0c0 1.1 3.6 2 8 2s8-.9 8-2M4 12c0 1.1 3.6 2 8 2s8-.9 8-2",
    decisions: "M12 3l9 9-9 9-9-9zM12 8v5m0 3h.01",
    auto: "M4 6h6v4H4zM14 14h6v4h-6zM7 10v4h10M17 6h3M14 6h-1",
    datasec: "M12 2l8 3v6c0 5-3.5 9.5-8 11-4.5-1.5-8-6-8-11V5zM9 12h6M9 9h6M9 15h4",
    byod: "M12 15V3m0 0L8 7m4-4l4 4M4 14v5a2 2 0 002 2h12a2 2 0 002-2v-5",
    settings: "M12 8a4 4 0 110 8 4 4 0 010-8zm8 4l2-1-1-3-2 .2-1.5-1.5L17.7 4l-3-1-1 2h-3.4l-1-2-3 1 .2 2.7L5 8.2 3 8l-1 3 2 1v1l-2 1 1 3 2-.2 1.5 1.5-.2 2.7 3 1 1-2h3.4l1 2 3-1-.2-2.7 1.5-1.5 2 .2 1-3-2-1z",
  };
  const VIEWS = [
    ["exec", "מרכז הבקרה הארגוני", "תמונת מצב של יוזמות בינה מלאכותית, ביצועים וערך עסקי"],
    ["twin", "תאום דיגיטלי תעשייתי", "המחשה אינטראקטיבית של תהליכי התפלת מים. לא מודל הנדסי מאומת"],
    ["agents", "מרכז סוכני הבינה המלאכותית", "מה כל סוכן עושה, אילו הרשאות יש לו, ומה הוא עשה בפועל"],
    ["eng", "עוזר הנדסי חכם", "תשובות מתוך מסמכים הנדסיים, עם מקור ועמוד לכל טענה"],
    ["proc", "רכש והשוואת הצעות ספקים", "השוואה, ניקוד משוקלל, חסימה של פער קריטי, ואישור אנושי"],
    ["maint", "ניטור ואחזקה חכמה", "אותות הציוד מול קו בסיס. זיהוי חריגה, לא חיזוי תקלה"],
    ["ops", "תפעול והתייעלות אנרגטית", "החלטות תפעול, ייצור מול אנרגיה, ופוטנציאל התייעלות מחושב"],
    ["byod", "הנתונים שלך", "קובץ CSV מה-Historian של המתקן שלך, מנותח באותו קוד שמנתח את המתקן המדומה"],
    ["roi", "ערך עסקי והחזר השקעה", "שלושה תרחישים, עם הנחות גלויות. קיבולת אינה חיסכון בקופה"],
    ["legal", "משפטי ורגולציה", "שלושה חוזים סינתטיים מול אותה מדיניות. כל ממצא עם מספר סעיף ונוסח מוצע ליועץ, וטבלה שמראה חריגה שחוזרת בכל החוזים"],
    ["portfolio", "ניהול חדשנות ויוזמות AI", "איזה מקרה שימוש מקבל עדיפות, ולמה, לפי נוסחה גלויה"],
    ["decisions", "מרכז קבלת החלטות", "כל החלטה שמחכה לאדם, עם תמיכה בכל שלב: שאלה, אפשרויות, מספרים, סיכונים והמלצה"],
    ["auto", "אוטומציות וזרימות", "מפת התהליך, צווארי בקבוק והצעת אוטומציה, ומה רץ לבד"],
    ["approvals", "מרכז אישורים ובקרה", "כל מה שסוכן או אדם מציעים, עם ראיות. אדם מחליט, והכול ביומן"],
    ["gov", "ממשל בינה מלאכותית ואבטחת מידע", "הרשאות, יומן ביקורת, עלויות ובקרות שנאכפות בשרת"],
    ["datasec", "אבטחת מידע ומאגרי מידע", "מאגרי המידע של החברה, הרשאות, סיווג ובקרות שנבדקות עכשיו"],
    ["kb", "מאגר הידע הארגוני", "מסמכים, גרסאות, סיווג וקשרים לציוד ולסוכנים"],
    ["roadmap", "תוכנית העבודה ל-90 הימים הראשונים", "הצעה, בכפוף ללמידה בארגון"],
    ["settings", "הגדרות מערכת", "תצוגה, שפה ומצב ההדגמה"],
  ];
  const svg = d => `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="${d}" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  let current = null, started = false;
  const loaders = {};

  // ---------- navigation ----------
  function drawNav() {
    $("nav").innerHTML = VIEWS.map(([id, t]) => `<a href="#/${id}" data-v="${id}">${svg(ICON[id])}<span>${t}</span></a>`).join("");
    document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("on", a.dataset.v === current));
  }
  drawNav();
  // A screen that lives in its own file (web/px_<name>.js) adds itself here. def: {id, title, sub, icon (an
  // SVG path), after (the id of the screen it follows), html (the section's markup), load (async, draws it),
  // tour ([short name, what to say, presenter note]), modes (interview modes that include it, e.g. ["m5"])}
  function registerView(def) {
    if (!def || !def.id || VIEWS.some(v => v[0] === def.id)) return;
    const at = VIEWS.findIndex(v => v[0] === def.after);
    VIEWS.splice(at < 0 ? VIEWS.length - 1 : at + 1, 0, [def.id, def.title, def.sub || ""]);
    ICON[def.id] = def.icon || ICON.kb;
    const sec = document.createElement("section");
    sec.className = "view"; sec.dataset.view = def.id; sec.hidden = true; sec.innerHTML = def.html || "";
    $("views").appendChild(sec);
    if (def.load) loaders[def.id] = def.load;
    if (def.tour) S[def.id] = def.tour;
    (def.modes || []).forEach(m => { if (MODES[m] && !MODES[m].includes(def.id)) { const k = MODES[m].indexOf(def.after); MODES[m].splice(k < 0 ? MODES[m].length : k + 1, 0, def.id); } });
    drawNav(); ivNav();
    if (location.hash === "#/" + def.id) show(def.id);
  }
  function show(id) {
    if (!VIEWS.some(v => v[0] === id)) id = "exec";
    current = id;
    document.querySelectorAll(".view").forEach(s => (s.hidden = s.dataset.view !== id));
    document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("on", a.dataset.v === id));
    const v = VIEWS.find(x => x[0] === id);
    $("viewTitle").textContent = v[1]; $("viewSub").textContent = v[2];
    const slot = id === "ops" ? $("slot-ops") : id === "twin" ? $("slot-twin") : null;
    if (slot && !slot.contains($("twinCard"))) slot.appendChild($("twinCard"));
    window.dispatchEvent(new Event("resize"));
    if (started && loaders[id]) loaders[id]().catch(e => console.warn(e));
    window.scrollTo({ top: 0 });
    ivMark();
  }
  window.addEventListener("hashchange", () => show(location.hash.replace("#/", "")));
  // the tour and other code can ask for the view that holds an element
  function showFor(el) { const s = el && el.closest(".view"); if (s && s.hidden) show(s.dataset.view); }

  // ---------- executive ----------
  let deptChart;
  const fmt = (v, u) => v == null ? "-" : u === "ils" ? P().ils(v) : u === "usd" ? "$" + (+v).toFixed(2) : u === "%" ? v + "%" :
    u === "h" ? Math.round(v).toLocaleString("he-IL") : String(v);
  const KICON = {
    value: "M3 17l6-6 4 4 8-8M15 7h6v6", init: "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5", pending: "M9 12l2 2 4-4M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
    hours: "M12 7v5l3 2M12 3a9 9 0 110 18 9 9 0 010-18z", cost: "M12 3c4.4 0 8 1.3 8 3s-3.6 3-8 3-8-1.3-8-3 3.6-3 8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3",
    quality: "M12 3l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.4 6.8 19l1-5.8L3.5 9.2l5.9-.9z" };
  let fcChart;
  loaders.exec = async () => {
    const [x, st, b] = await Promise.all([P().api("/api/exec"), P().api("/api/status"), P().api("/api/business")]);
    const e = P().esc, n = P().num;
    $("execKpis").innerHTML = x.kpis.map(k => `<a class="kpi kx" href="#/${k.view}"><span class="ki">${svg(KICON[k.key] || KICON.value)}</span>
      <div class="kl">${e(k.label)}${k.key === "value" ? ' <span class="by-est">הערכה</span>' : ""}</div><div class="kv">${n(fmt(k.value, k.unit))}</div><div class="kn">${e(k.note)}</div></a>`).join("");
    // value by department: donut with the total in the middle
    const dl = Object.keys(x.depts).filter(k => x.depts[k]).sort((a2, c2) => x.depts[c2] - x.depts[a2]);
    const tot = dl.reduce((s2, k) => s2 + x.depts[k], 0);
    const cols = ["#06B6D4", "#2563EB", "#22C55E", "#A78BFA", "#F59E0B", "#94A3B8", "#14B8A6"];
    const dd = { labels: dl, datasets: [{ data: dl.map(k => x.depts[k]), backgroundColor: cols, borderColor: P().col("--panel"), borderWidth: 3 }] };
    if (deptChart) { deptChart.data = dd; deptChart.update(); } else deptChart = new Chart($("deptChart"), { type: "doughnut", data: dd,
      options: { cutout: "68%", maintainAspectRatio: false, plugins: { legend: { display: false } } } });
    $("donutC").innerHTML = `<b>${n(P().ils(tot))}</b><span>ערך שנתי מוערך</span>`;
    $("deptLegend").innerHTML = dl.map((k, i) => `<li><i style="background:${cols[i]}"></i><span>${e(k)}</span><b>${n(Math.round(100 * x.depts[k] / tot) + "%")}</b></li>`).join("");
    // cumulative value forecast
    const fd = { labels: x.forecast.map((_, m) => m ? "חודש " + m : "היום"), datasets: [{ label: "ערך מצטבר צפוי", data: x.forecast, borderColor: P().col("--cyan"),
      backgroundColor: "rgba(6,182,212,.14)", fill: true, pointRadius: 2, tension: .3 }] };
    if (fcChart) { fcChart.data = fd; fcChart.update(); } else fcChart = new Chart($("fcChart"), { type: "line", data: fd,
      options: { maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { ticks: { callback: v => "₪" + Math.round(v / 1000) + "K" } }, x: { ticks: { maxTicksLimit: 7 } } } } });
    const ii = { alert: "M12 9v4m0 4h.01M10.3 3.9L2 18h20L13.7 3.9a2 2 0 00-3.4 0z", info: "M12 8h.01M11 12h1v5h1M12 3a9 9 0 110 18 9 9 0 010-18z", agent: "M9 12l2 2 4-4M12 3a9 9 0 110 18 9 9 0 010-18z" };
    $("execInsights").innerHTML = x.insights.map(i => `<li class="${i.kind}"><a href="#/${i.view}"><span class="ii">${svg(ii[i.kind])}</span><div><b>${e(i.title)}</b><p>${e(i.body)}</p></div>
      <span class="when">${i.when ? e(P().dm(i.when.slice(0, 10)) + (i.when.length > 10 ? " " + i.when.slice(11, 16) : "")) : ""}</span></a></li>`).join("") || '<li class="muted small">אין תובנות כרגע.</li>';
    // quality goals: measured against a target
    const q = x.quality, goal = (l, v, tgt, unit, invert) => { const ok = v != null && (invert ? v <= tgt : v >= tgt);
      const pct = v == null ? 0 : invert ? Math.min(100, 100 * tgt / Math.max(v, 0.0001)) : Math.min(100, 100 * v / tgt);
      return `<div class="goal"><div class="gh"><span>${l}</span><b class="${ok ? "ok" : "warn-t"}">${v == null ? "-" : n(v + unit)}</b></div>
        <div class="gb"><i style="width:${pct}%" class="${ok ? "ok" : ""}"></i></div><div class="gt">יעד: ${n((invert ? "≤ " : "≥ ") + tgt + unit)}</div></div>`; };
    $("execGoals").innerHTML = goal("עוזר: אחוז מעבר בריצה החלשה", q.worst_pass_pct, 95, "%") + goal("מספרים מעוגנים בתוצאת כלי", q.grounding_pct, 98, "%")
      + goal("טקסט סוכנים שעבר בדיקת מספרים", q.agents_grounded_pct, 95, "%") + goal("זמן תגובה P95", q.p95_s, 15, " שנ'", true);
    const months = 12;
    $("execRoad").innerHTML = `<div class="g-head">${Array.from({ length: months }, (_, m) => `<span>${m + 1}</span>`).join("")}</div>` + x.road.slice(0, 7).map(r =>
      `<div class="g-row"><span class="g-n" title="${e(r.name)}">${e(r.name)}</span><div class="g-track"><i class="s-${e(r.stage)}" style="inset-inline-start:${100 * r.start / months}%;width:${100 * Math.min(4, months - r.start) / months}%">${e(r.stage)}</i></div></div>`).join("")
      + `<p class="small muted">חודשים מהיום. מועדי היציאה הם הנחה לפי השלב.</p>`;
    const perf = (ic, v, l) => `<div class="pf-t"><span>${svg(ic)}</span><b>${n(v)}</b><small>${l}</small></div>`;
    $("execPerf").innerHTML = perf(KICON.quality, q.worst_pass_pct != null ? q.worst_pass_pct + "%" : "-", "תרחישים שעברו, הריצה החלשה")
      + perf(KICON.cost, q.avg_cost_usd != null ? (q.avg_cost_usd * 100).toFixed(1) + "¢" : "-", "עלות ממוצעת לשאלה")
      + perf(KICON.hours, q.p95_s != null ? q.p95_s + " שנ'" : "-", "זמן תגובה P95") + perf(KICON.init, q.blind || "-", "מבחן עיוור: תקלות שזוהו");
    $("execPendHint").textContent = `${x.pending.length} פתוחות`;
    $("execPending").innerHTML = x.pending.map(d => `<li><a href="#/ops" data-dec="${e(d.id)}"><span class="dot ${d.urgency}"></span>${e(d.title)}</a></li>`).join("")
      || '<li class="muted small">אין החלטות פתוחות.</li>';
    const by = {}; st.trains.forEach(t2 => (by[t2.train] = t2));
    const permit = b.permit.trains || [], c = b.concession;
    const asset = (key, name, val, sub, tone) => `<button class="asset ${tone}" data-twin="${key}" type="button"><b>${name}</b><span class="av">${val}</span><span class="as">${sub}</span></button>`;
    const pump = x.pending.some(d => d.kind === "pump");
    $("execAssets").innerHTML = [
      asset("A", "קו RO A", n((by.A?.perm_flow_m3h ?? "-") + " m³/h"), by.A?.status === "CIP" ? "בניקוי" : "בפעולה", by.A?.status === "CIP" ? "warn" : ""),
      asset("B", "קו RO B", n((by.B?.perm_flow_m3h ?? "-") + " m³/h"), by.B?.status === "CIP" ? "בניקוי" : "בפעולה", by.B?.status === "CIP" ? "warn" : ""),
      asset("pumpA", "משאבה P-101", n((by.A?.feed_pressure_bar ?? "-") + " bar"), pump ? "חריגת נצילות פתוחה" : "תקין", pump ? "bad" : ""),
      asset("pumpB", "משאבה P-102", n((by.B?.feed_pressure_bar ?? "-") + " bar"), "תקין", ""),
      asset("outfall", "תמלחת מול ההיתר", n(Math.max(...permit.map(t2 => t2.pct_of_limit), 0) + "%"), "מהגבול, היתר לדוגמה", b.permit.status === "ok" ? "" : "warn"),
      asset("tank", "ייצור מול התחייבות", n(c.delivered_pct + "%"), "ממוצע 7 ימים", c.status === "ok" ? "" : "bad"),
    ].join("");
    const pn = x.kpis.find(k => k.key === "pending").value; $("bellN").hidden = !pn; $("bellN").textContent = pn;
  };
  document.addEventListener("click", e => {
    const a = e.target.closest("[data-twin].asset, .equip [data-twin]");
    if (a) { const map = { A: "ro", B: "ro", pumpA: "pumpA", pumpB: "pumpB", outfall: "brine", tank: "tank" }; eqSel = map[a.dataset.twin] || "pumpA"; location.hash = "#/twin"; return; }
    const d = e.target.closest("[data-dec]");
    if (d) { setTimeout(() => { const el = $("dec_" + d.dataset.dec); if (el) { el.scrollIntoView({ behavior: "smooth", block: "center" }); el.classList.add("focus"); } }, 300); }
  });

  // ---------- maintenance: one pump, five signals ----------
  let pumpTrain = "A", pumpData = null;
  const pCharts = {};
  const SIG = [["sec", "צריכת אנרגיה לקוב", "kWh/m³", "--red"], ["pressure", "לחץ יציאה", "bar", "--cyan"],
               ["flow", "ספיקה", "m³/h", "--green"], ["vib", "רעידות (RMS)", "mm/s", "--purple"], ["bearing", "טמפרטורת מיסבים", "°C", "--amber"]];
  loaders.maint = async () => {
    const d = pumpData = await P().api(`/api/equipment/pump/${pumpTrain}`);
    const n = P().num, f = d.findings[0], bad = !!f;
    document.querySelectorAll("#pumpTabs button").forEach(b => b.classList.toggle("on", b.dataset.pump === pumpTrain));
    const ch = k => d.now[k] ? `${d.now[k].change_pct > 0 ? "+" : ""}${d.now[k].change_pct}%` : "";
    $("pumpStrip").innerHTML = `<div><span>משאבה</span><b>${d.tag}</b></div><div><span>ספיקה</span><b>${n((d.now.flow?.value ?? "-") + " m³/h")}</b></div>
      <div><span>הספק</span><b>${n((d.now.power?.value ?? "-") + " kW")}</b></div><div><span>אנרגיה לקוב</span><b>${n((d.now.sec?.value ?? "-") + " kWh/m³")}</b></div>
      <div><span>שעות פעולה</span><b>${n(d.run_hours.toLocaleString("he-IL"))}</b></div>
      <div><span>מצב</span><b class="chip ${bad ? "warn" : "ok"}">${bad ? "חריגה" : "תקין"}</b></div>`;
    $("pumpHint").textContent = `${d.days} ימים אחרונים · קו בסיס: תקופת ההרצה, עד ${P().dm(d.baseline_until)}`;
    $("pumpAlert").className = "card alert-card " + (bad ? "warn" : "ok");
    $("pumpAlert").innerHTML = `<div class="ah"><b>${d.tag} · משאבת לחץ גבוה</b><span class="chip ${bad ? "warn" : "ok"}">${bad ? "חריגה מדומה" : "תקין"}</span></div>
      <div class="a3">${[["sec", "אנרגיה לקוב"], ["vib", "רעידות"], ["bearing", "מיסבים"]].map(([k, l]) => `<div><span>${l}</span><b>${n(d.now[k]?.value ?? "-")}</b><i class="${(d.now[k]?.change_pct || 0) > 5 ? "up" : ""}">${n(ch(k))}</i></div>`).join("")}</div>`;
    const vz = { A: "תקין", B: "מקובל", C: "לבדיקה", D: "מסוכן" }[d.vib_zone] || "-";
    $("pumpWhy").innerHTML = `<ul class="why-list">
      <li>אנרגיה לקוב: <b>${n(d.now.sec?.value)}</b> מול <b>${n(d.now.sec?.baseline)}</b> בקו הבסיס (${n(ch("sec"))}).</li>
      <li>רעידות: <b>${n(d.now.vib?.value + " mm/s")}</b>, אזור ${d.vib_zone} (${vz}) לפי ספים לדוגמה בסגנון ISO 10816, ${n(ch("vib"))} מקו הבסיס.</li>
      <li>מיסבים: <b>${n(d.now.bearing?.value + "°C")}</b>, ${n((d.now.bearing?.delta > 0 ? "+" : "") + d.now.bearing?.delta + "°C")} מקו הבסיס.</li>
      <li>לחץ וספיקה: ${n(ch("pressure"))} ו-${n(ch("flow"))}. כשהם כמעט לא זזים והאנרגיה והרעידות עולות, זה מצביע על המשאבה עצמה.</li>
      ${f ? `<li class="muted">${P().esc(f.evidence)}.</li>` : ""}</ul><p class="muted small">${P().esc(d.note)}</p>`;
    $("chkHint").textContent = bad ? "לפי נוהל אחזקת המשאבה" : "אין חריגה פתוחה";
    $("pumpChk").innerHTML = ["מדידת רעידות במיסבים ובצימוד, וניתוח ספקטרום", "בדיקת טמפרטורת מיסבים ושמן", "בדיקת יישור (alignment) של המשאבה והמנוע",
      "בדיקת אטמים ודליפות", "בדיקת ה-ERD ולחץ ההשבה", "תיעוד ממצאים ועדכון במערכת האחזקה"].map((x, i) => `<li><label><input type="checkbox"> ${x}</label></li>`).join("");
    $("pumpWo").disabled = !bad;
    $("pumpReco").textContent = bad ? `בדיקה פיזית למשאבה ${d.tag} בהקדם: אנרגיה לקוב ${ch("sec")}, רעידות ${ch("vib")} מקו הבסיס. את המועד מחליטים בכרטיס ההחלטה.`
      : `המשאבה ${d.tag} בתוך הטווח. להמשיך במעקב.`;
    SIG.forEach(([k, l, u, c]) => {
      const id = "pc_" + k;
      if (!$(id)) $("pumpCharts").insertAdjacentHTML("beforeend", `<div class="sig"><div class="sig-h"><b>${l}</b><span id="pv_${k}"></span></div><div class="sig-c"><canvas id="${id}"></canvas></div></div>`);
      const s = d.series[k] || [], base = d.now[k]?.baseline;
      $("pv_" + k).innerHTML = `${n((d.now[k]?.value ?? "-") + " " + u)} <i class="${(d.now[k]?.change_pct || 0) > 5 ? "up" : ""}">${n(ch(k))}</i>`;
      const data = { labels: s.map(x => P().dm(x.d)), datasets: [
        { data: s.map(x => x.v), borderColor: P().col(c) || "#3FC8D4", backgroundColor: "transparent", pointRadius: 2, borderWidth: 2, tension: .3 },
        { data: s.map(() => base), borderColor: P().col("--muted"), borderDash: [5, 4], pointRadius: 0, borderWidth: 1 }] };
      if (pCharts[k]) { pCharts[k].data = data; pCharts[k].update("none"); }
      else pCharts[k] = new Chart($(id), { type: "line", data, options: { animation: false, maintainAspectRatio: false,
        plugins: { legend: { display: false } }, scales: { x: { ticks: { maxTicksLimit: 6, font: { size: 10 } } }, y: { ticks: { maxTicksLimit: 4, font: { size: 10 } } } } } });
    });
  };
  document.addEventListener("click", async e => {
    const tb = e.target.closest("#pumpTabs [data-pump]");
    if (tb) { pumpTrain = tb.dataset.pump; loaders.maint(); return; }
    if (e.target.id === "pumpWo" && pumpData) {
      const d = pumpData, f = d.findings[0]; if (!f) return;
      e.target.disabled = true;
      try {
        const r = await P().api("/api/workorders", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ train: d.train, kind: "pump_inspection", priority: "high", title: `בדיקת משאבה ${d.tag}`,
            details: `${f.evidence}. רעידות ${d.now.vib?.value} mm/s, מיסבים ${d.now.bearing?.value}°C.` }) });
        $("pumpWoNote").textContent = r.note; ntfLoad().catch(() => {});
        outcome(r.duplicate ? "כבר יש הזמנה פתוחה לנושא הזה" : "נפתחה טיוטת הזמנה. זה מה שקרה", [
          { l: `${r.duplicate ? "קיימת" : "נוצרה"} הזמנה #${r.id}`, note: `בדיקת משאבה ${d.tag} · קו ${d.train}`, state: "done" },
          { l: "הסוכן המבקר בודק אותה", note: "מספרים מול הכלים, כפילות, התנגשות עם ניקוי, הפרדת תפקידים", state: "done" },
          { l: "ממתינה למהנדס שלא הציע", note: "במרכז האישורים, עם הראיות והבדיקות", state: "now" },
          { l: "אחרי אישור: נשלחת למערכת האחזקה", note: "במצב הדגמה: לקובץ מקומי. שום פקודה לא נשלחת לציוד", state: "next" }],
          `<h4>הראיה</h4><p>${P().esc(f.evidence)}</p>`, [{ href: "#/approvals", focus: "wo-" + r.id, label: "פתח את ההזמנה במרכז האישורים" }]);
        $("pumpWo").textContent = "ממתינה לאישור מהנדס";
      } catch (err) { $("pumpWoNote").textContent = err.message; e.target.disabled = false; }
    }
    if (e.target.id === "pumpCsv" && pumpData) {
      const d = pumpData, keys = Object.keys(d.series), days = (d.series.sec || []).map(x => x.d);
      const csv = ["date," + keys.join(",")].concat(days.map((dd, i) => dd + "," + keys.map(k => d.series[k][i]?.v ?? "").join(","))).join("\n");
      const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob(["\ufeff" + csv], { type: "text/csv" }));
      a.download = `${d.tag}_signals.csv`; a.click(); URL.revokeObjectURL(a.href);
    }
  });

  // ---------- twin: image with live tags, equipment panel, base/now toggle ----------
  const EQ = {
    intake: { tag: "INT-01", name: "יניקת מי ים", at: [14, 50], twin: "intake" },
    pre: { tag: "F-101", name: "סינון מקדים (מסנני קרטוש)", at: [31, 57], twin: "pre" },
    pumpA: { tag: "P-101", name: "משאבת לחץ גבוה", at: [57, 63], twin: "pumpA", train: "A" },
    pumpB: { tag: "P-102", name: "משאבת לחץ גבוה", at: [47, 73], twin: "pumpB", train: "B" },
    ro: { tag: "RO-01", name: "יחידות ממברנה (אוסמוזה הפוכה)", at: [60, 38], twin: "A" },
    erd: { tag: "ERD-01", name: "השבת אנרגיה", at: [77, 57], twin: "erd" },
    tank: { tag: "TK-01", name: "מכל מים מותפלים", at: [83, 34], twin: "tank" },
    brine: { tag: "OUT-01", name: "קו תמלחת", at: [10, 63], twin: "outfall" },
  };
  let eqSel = "pumpA", eqTab = "tele", twinMode = "now", twinCache = {};
  async function eqData(k) {
    const e2 = EQ[k];
    if (e2.train && !twinCache[k]) twinCache[k] = await P().api(`/api/equipment/pump/${e2.train}?days=7`);
    return twinCache[k];
  }
  loaders.twin = async () => {
    twinCache = {};
    const [st, an, b] = await Promise.all([P().api("/api/status"), P().api("/api/anomalies?days=30"), P().api("/api/business")]);
    const by = {}; st.trains.forEach(t2 => (by[t2.train] = t2));
    const bad = { pumpA: an.findings.some(f => f.train === "A" && f.kind === "pump_efficiency"), pumpB: an.findings.some(f => f.train === "B" && f.kind === "pump_efficiency"),
                  intake: an.findings.some(f => f.kind === "intake_event"), ro: an.findings.some(f => f.kind === "sensor_drift"), brine: b.permit.status !== "ok" };
    $("hotspots").innerHTML = Object.entries(EQ).map(([k, v]) => `<button type="button" class="hs ${bad[k] && twinMode === "now" ? "bad" : ""} ${k === eqSel ? "on" : ""}" data-eq="${k}"
      style="left:${v.at[0]}%;top:${v.at[1]}%"><b>${v.name}</b><span class="mono">${v.tag}</span><i>${bad[k] && twinMode === "now" ? "חריגה" : "תקין"}</i></button>`).join("");
    const steps = [["intake", "יניקת מי ים"], ["pre", "סינון מקדים"], ["pumpA", "משאבת לחץ גבוה"], ["ro", "אוסמוזה הפוכה"], ["erd", "השבת אנרגיה"], ["tank", "מכל מים מותפלים"]];
    $("flowStrip").innerHTML = steps.map(([k, l], i) => `<li class="${k === eqSel ? "on" : ""} ${bad[k] && twinMode === "now" ? "bad" : ""}"><button type="button" data-eq="${k}">${l}</button></li>`).join("");
    const prod = await P().api("/api/production?days=7");
    const n = P().num, k2 = (v, l, n2) => `<div class="kpi"><div class="kv">${n(v)}</div><div class="kl">${l}</div><div class="kn">${n2}</div></div>`;
    $("twinKpis").innerHTML = k2(prod.availability_pct + "%", "זמינות המתקן", "7 ימים") + k2(Math.round(prod.production_m3 / 7).toLocaleString("he-IL") + " m³", "תפוקה יומית", "ממוצע 7 ימים")
      + k2(prod.sec_kwh_m3 + " kWh/m³", "אנרגיה לקוב", "שני הקווים") + k2(b.concession.delivered_pct + "%", "מול התחייבות", "כמות לדוגמה")
      + k2(Math.max(...(b.permit.trains || []).map(t2 => t2.pct_of_limit), 0) + "%", "תמלחת מול ההיתר", "היתר לדוגמה");
    await eqPanel();
  };
  async function eqPanel() {
    const v = EQ[eqSel], e = P().esc, n = P().num, d = await eqData(eqSel).catch(() => null);
    const base = twinMode === "base";
    const val = k => d && d.now[k] ? (base ? d.now[k].baseline : d.now[k].value) : null;
    const tile = (l, k, u, ic) => { const x = val(k), ch = d && d.now[k] && !base ? d.now[k].change_pct : null;
      return `<div class="tl"><span>${l}</span><b>${x == null ? "-" : n(x + " " + u)}</b>${ch != null ? `<i class="${ch > 5 ? "up" : ""}">${n((ch > 0 ? "+" : "") + ch + "%")}</i>` : ""}</div>`; };
    const docs = await P().api("/api/docs").then(c => (c.documents || []).filter(x => (x.tags || []).some(tg => tg === v.tag || (v.train && tg === v.tag)))).catch(() => []);
    const wo = await P().api("/api/workorders").then(w => w.orders.filter(o => !v.train || o.train === v.train)).catch(() => []);
    const isBad = d && d.findings && d.findings.length && !base;
    const tabs = [["tele", "נתוני טלמטריה"], ["hist", "היסטוריה"], ["docs", "מסמכים"], ["maint", "אחזקה"]];
    let body = "";
    if (eqTab === "tele") body = v.train ? `<div class="tl-grid">${tile("לחץ", "pressure", "bar")}${tile("ספיקה", "flow", "m³/h")}${tile("טמפרטורת מיסבים", "bearing", "°C")}${tile("רעידות (RMS)", "vib", "mm/s")}${tile("הספק", "power", "kW")}${tile("אנרגיה לקוב", "sec", "kWh/m³")}</div>
        <div class="sig-c big"><canvas id="eqChart"></canvas></div><p class="small muted">${base ? "מוצגים ערכי קו הבסיס, מתקופת ההרצה." : "ערכים של 24 השעות האחרונות, מול קו הבסיס."}</p>`
      : `<p class="muted">לציוד הזה אין חיישנים נפרדים במתקן המדומה. הערכים שלו מופיעים בכרטיסי הקווים ובמסך התפעול.</p>`;
    if (eqTab === "hist") body = d ? `<ul class="why-list small">${(d.series.sec || []).map((x, i) => `<li>${P().dm(x.d)}: אנרגיה ${n(x.v)} kWh/m³, רעידות ${n(d.series.vib[i]?.v ?? "-")} mm/s, מיסבים ${n(d.series.bearing[i]?.v ?? "-")}°C</li>`).join("")}</ul>` : '<p class="muted">אין היסטוריה לציוד הזה.</p>';
    if (eqTab === "docs") body = docs.length ? `<ul class="mini-list">${docs.map(x => `<li><a href="#/eng" data-open-doc="${e(x.id)}">${e(x.title)}<span class="small muted"> · ${x.pages || ""} עמ'</span></a></li>`).join("")}</ul>` : '<p class="muted">אין מסמכים מקושרים.</p>';
    if (eqTab === "maint") body = wo.length ? `<ul class="mini-list">${wo.slice(0, 6).map(o => `<li>#${o.id} ${e(o.title)} <span class="chip">${e(o.status)}</span></li>`).join("")}</ul>` : '<p class="muted">אין הזמנות עבודה לציוד הזה.</p>';
    $("eqPanel").innerHTML = `<div class="eq-h"><div><div class="small muted">${e(v.name)}</div><h2 class="mono">${v.tag}</h2></div>
        <span class="chip ${isBad ? "warn" : "ok"}">${isBad ? "חריגה" : "תקין"}</span></div>
      ${v.train === "A" ? '<img class="eq-img" src="/static/img/pump.jpg" alt="משאבה (תמונה להמחשה)">' : ""}
      <div class="tabs sm">${tabs.map(([k, l]) => `<button type="button" data-eqt="${k}" class="${k === eqTab ? "on" : ""}">${l}</button>`).join("")}</div>
      <div class="eq-body">${body}</div>
      ${isBad ? `<div class="ai-box"><b>ניתוח (מהנתונים, לא חיזוי)</b><p>אנרגיה לקוב ${n((d.now.sec.change_pct > 0 ? "+" : "") + d.now.sec.change_pct + "%")} ורעידות ${n((d.now.vib.change_pct > 0 ? "+" : "") + d.now.vib.change_pct + "%")} מול קו הבסיס, כשהלחץ והספיקה כמעט לא זזו. מתאים לבלאי במשאבה. מומלצת בדיקה פיזית, באישור מהנדס.</p>
        <a class="ghost-link" href="#/maint">לניטור המלא ולטיוטת הבדיקה</a></div>` : ""}`;
    if (eqTab === "tele" && d) {
      const s2 = d.series.power || [], bs = d.now.power?.baseline;
      new Chart($("eqChart"), { type: "line", data: { labels: s2.map(x => P().dm(x.d)), datasets: [
        { label: "בפועל", data: s2.map(x => x.v), borderColor: P().col("--cyan"), pointRadius: 2, tension: .3 },
        { label: "קו בסיס", data: s2.map(() => bs), borderColor: P().col("--muted"), borderDash: [5, 4], pointRadius: 0 }] },
        options: { animation: false, maintainAspectRatio: false, plugins: { legend: { labels: { boxWidth: 10 } }, title: { display: true, text: "הספק (kW), 7 ימים" } } } });
    }
  }
  document.addEventListener("click", e => {
    const q = e.target.closest("[data-eq]"); if (q) { eqSel = q.dataset.eq; eqTab = "tele"; loaders.twin(); if (window.Twin && EQ[eqSel]) Twin.select(EQ[eqSel].twin); return; }
    const tb = e.target.closest("[data-eqt]"); if (tb) { eqTab = tb.dataset.eqt; eqPanel(); return; }
    const tm = e.target.closest("[data-tm]"); if (tm) { twinMode = tm.dataset.tm; document.querySelectorAll("[data-tm]").forEach(b2 => b2.classList.toggle("on", b2 === tm)); loaders.twin(); return; }
    const tv = e.target.closest("[data-tv]");
    if (tv) { const three = tv.dataset.tv === "3d"; document.querySelectorAll("[data-tv]").forEach(b2 => b2.classList.toggle("on", b2 === tv));
      $("plantCard").hidden = three; $("slot-twin").hidden = !three; window.dispatchEvent(new Event("resize")); }
  });

  // ---------- AI agents center: eight components, what each did, and one real run step by step ----------
  const AICON = { chat: "M4 5h16v11H8l-4 4z", brief: "M6 3h9l3 3v15H6zM9 9h6M9 13h6M9 17h4", wo: "M14.7 6.3a4 4 0 00-5.4 5.4L3 18v3h3l6.3-6.3a4 4 0 005.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z",
    check: "M9 12l2 2 4-4M12 3a9 9 0 110 18 9 9 0 010-18z", doc: "M6 3h9l3 3v15H6zM9 13h6M9 17h6", cart: "M3 4h2l2.4 11h11L21 8H6.2M9 20h.01M18 20h.01",
    law: "M12 3v18M5 7h14M7 7l-3 7h6zM17 7l-3 7h6z", shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z" };
  let agFeedCache = [], agSel = null, agCenter = null, agReg = [];
  const cnt = (n2, one, many) => n2 === 1 ? one : `${n2} ${many}`;
  const usd = v => { v = v || 0; return "$" + (v >= 1 || v === 0 ? v.toFixed(2) : v >= 0.01 ? v.toFixed(3) : v.toFixed(4)); };
  function agCardsHtml(c, roster) {
    const e = P().esc, n = P().num, R = Object.fromEntries(roster.map(a => [a.id, a]));
    const off = c.killed ? ["off", "מושבת"] : null;
    const C = [
      { id: "assistant", ic: AICON.chat, name: "עוזר המתקן", kind: "מודל + כלים", st: off || ["live", "פועל"], tools: `${agReg.length} כלים לפי תפקיד`,
        perm: "מציע הזמנה", human: "מהנדס אחר מאשר", runs: cnt(c.calls.assistant.calls, "שאלה אחת", "שאלות"), cost: usd(c.calls.assistant.usd),
        ev: c.eval.assistant == null ? "-" : `${c.eval.assistant}% ב-${c.eval.scenarios} תרחישים`, view: "eng" },
      { id: "shift_briefer", ic: AICON.brief, name: R.shift_briefer.name, kind: "מודל כותב, קוד בודק", st: off || ["live", "פועל"], tools: "plant_status, anomalies, fouling_forecast, permit_check",
        perm: "קריאה בלבד", human: R.shift_briefer.human, runs: cnt(R.shift_briefer.runs, "תדריך אחד", "תדריכים"), cost: usd(c.calls.shift_briefer.usd),
        ev: c.eval.shift_briefer == null ? "-" : `${c.eval.shift_briefer}% מעוגן במספרים`, run: true, next: R.shift_briefer.next_run },
      { id: "wo_drafter", ic: AICON.wo, name: R.wo_drafter.name, kind: "קוד מחליט, מודל מנסח", st: off || ["live", "פועל"], tools: "anomalies, propose_work_order",
        perm: "מציע טיוטה", human: R.wo_drafter.human, runs: cnt(R.wo_drafter.runs, "ריצה אחת", "ריצות"), cost: usd(c.calls.wo_drafter.usd),
        ev: c.eval.wo_drafter == null ? "-" : `${c.eval.wo_drafter}% מעוגן · ${c.eval.decision_violations ?? "-"} הפרות ב-${c.eval.decision_points ?? "-"} החלטות`, run: true, next: R.wo_drafter.next_run },
      { id: "wo_critic", ic: AICON.check, name: R.wo_critic.name, kind: "קוד בלבד", st: ["det", "פועל"], tools: "anomalies, fouling_forecast",
        perm: "קריאה בלבד", human: R.wo_critic.human, runs: cnt(R.wo_critic.runs, "בדיקה אחת", "בדיקות"), cost: "$0", ev: "דטרמיניסטי, בבדיקות יחידה", next: R.wo_critic.next_run },
      { id: "rag", ic: AICON.doc, name: "עוזר מסמכים (RAG)", kind: "אחזור + מודל", st: off || ["live", "פועל"], tools: "search_documents",
        perm: "קריאה בלבד", human: "חסוי: מהנדס בלבד", runs: cnt(c.tools_used.docs_ask, "שאלה אחת", "שאלות"), cost: "בתוך העוזר", ev: "16 בדיקות אוטומטיות · ציטוט חובה", view: "eng" },
      { id: "quotes", ic: AICON.cart, name: "השוואת הצעות ספק", kind: "קוד בלבד", st: ["det", "פועל"], tools: "compare_quotes",
        perm: "ממליץ, לא מזמין", human: "מהנדס מאשר בקשת רכש", runs: cnt(c.tools_used.compare_quotes, "השוואה אחת", "השוואות"), cost: "$0", ev: "שער פער קריטי חוסם המלצה", view: "proc" },
      { id: "contract", ic: AICON.law, name: "בדיקת חוזה מול מדיניות", kind: "קוד + סינון", st: ["det", "פועל"], tools: "review_contract",
        perm: "מסמן בלבד", human: "היועץ המשפטי מחליט", runs: cnt(c.tools_used.review_contract, "בדיקה אחת", "בדיקות"), cost: "$0", ev: "סעיפים מול מדיניות כתובה", view: "legal" },
      { id: "screen", ic: AICON.shield, name: "סינון ניסיונות עקיפה", kind: "מודל קטן + כללים", st: off || ["live", "פועל"], tools: "קורא טקסט שחזר מכלי",
        perm: "מסמן בלבד", human: "נרשם ביומן", runs: cnt(c.tools_used.injection_screen, "סימון אחד", "סימונים"), cost: "בתוך העוזר", ev: "כל סימון נרשם ביומן", view: "gov" }];
    return C.map(x => `<article class="agc st-${x.st[0]}" data-agc="${x.id}">
      <div class="agc-h"><span class="ki">${svg(x.ic)}</span><div><b>${e(x.name)}</b><span class="ktag ${/^קוד/.test(x.kind) && !/מודל/.test(x.kind) ? "t-det" : "t-llm"}">${e(x.kind)}</span></div>
        <span class="st-dot"><i></i>${x.st[1]}</span></div>
      <dl><dt>כלים</dt><dd class="mono small" dir="auto">${e(x.tools)}</dd><dt>הרשאה</dt><dd class="${/בלבד|ממליץ/.test(x.perm) ? "" : "warn-t"}">${e(x.perm)}</dd>
        <dt>בקרה</dt><dd>${e(x.human)}</dd><dt>היסטוריה</dt><dd>${n(x.runs)}</dd><dt>עלות</dt><dd class="mono">${e(x.cost)}</dd><dt>eval</dt><dd class="ok">${e(x.ev)}</dd></dl>
      <div class="agc-f">${x.next ? `<span class="small muted">הבא: ${e(x.next)}</span>` : "<span></span>"}
        ${x.run && P().me.role !== "viewer" ? `<button type="button" class="ghost" data-run-agent="${x.id}">הפעל עכשיו</button>` : x.view ? `<a class="ghost-link" href="#/${x.view}">לפתוח</a>` : ""}</div></article>`).join("");
  }
  function factsText(ev) {   // what the model was given, in words, from the event itself
    const f = ev.facts;
    if (f) return [f.trains && `מצב ${f.trains.length} קווים`, f.anomalies && `${f.anomalies.length} חריגות`, f.days_to_cip && "ימים לניקוי",
      f.permit && "היתר תמלחת", f.pending_orders && `${f.pending_orders.length} הזמנות ממתינות`].filter(Boolean).join(", ");
    if (ev.agent === "wo_drafter") return `חריגה, עלות ליום ואפשרות מומלצת${ev.order_id ? ` · הזמנה #${ev.order_id}` : ""}`;
    if (ev.agent === "wo_critic") return `הזמנה #${ev.order_id ?? "-"}: כפילות, חריגה בנתונים, מספרים, חפיפה לניקוי`;
    return "מהכלים בלבד";
  }
  function timeline(ev) {
    const e = P().esc, n = P().num;
    if (!ev) { $("agTimeline").innerHTML = '<li class="muted small">אין עדיין ריצות. הפעל סוכן מהכרטיס שלו.</li>'; return; }
    const scope = { shift_briefer: 4, wo_drafter: 2, wo_critic: 2 }[ev.agent] || 0;
    const llm = ev.agent !== "wo_critic";
    const tr = ev.trace || [];
    const S = [
      ["טריגר", { shift_briefer: "תדריך יומי ב-06:00", wo_drafter: "בדיקה כל 6 שעות", wo_critic: "הזמנה חדשה נפתחה" }[ev.agent] || "", ev.sim_time ? P().dm(ev.sim_time.slice(0, 10)) + " " + ev.sim_time.slice(11, 16) : ""],
      ["בדיקת הרשאות", `${scope} כלים מותרים לסוכן`, "AI פעיל · בתוך התקרה"],
      ["קריאה לכלים", tr.map(x => x.tool).filter((x, i, a2) => a2.indexOf(x) === i).join(", ") || "-", tr.length ? `${tr.length} קריאות · ${tr.reduce((s2, x) => s2 + (x.ms || 0), 0)} ms` : ""],
      ["עובדות", factsText(ev), ev.agent === "wo_critic" ? "נבדק מול הכלים, בלי מודל" : "המודל לא רואה שום דבר אחר"],
      ["מודל", llm ? short(ev.model && ev.model !== "תבנית" ? ev.model : "Haiku") : "קוד בלבד", ev.cost_usd ? usd(ev.cost_usd) : llm ? "" : "$0"],
      ["בדיקת פלט", llm ? (ev.note ? ev.note : "כל מספר נבדק מול העובדות") : (ev.title.match(/\d+\/\d+/) || [""])[0] + " בדיקות", ev.note ? "הוצגה תבנית" : "עבר"],
      ["אישור אדם", { shift_briefer: "ראש המשמרת קורא", wo_drafter: "מהנדס אחר מאשר או דוחה", wo_critic: "המאשר רואה את הבדיקות" }[ev.agent] || "", ev.status === "running" ? "רץ עכשיו" : "הושלם"]];
    $("agTimeline").innerHTML = S.map(([t1, t2, t3], i) => `<li class="${ev.status === "running" && i >= 4 ? "now" : "done"}"><span class="xn">${i + 1}</span><b>${t1}</b><span dir="auto">${e(t2)}</span><small>${e(t3)}</small></li>`).join("");
    $("tlHint").textContent = `${ev.title} · ריצה #${ev.seq}`;
    document.querySelectorAll("#agRuns li").forEach(li => li.classList.toggle("on", +li.dataset.seq === ev.seq));
  }
  loaders.agents = async () => {
    const [reg, c, f] = await Promise.all([P().api("/api/tools"), P().api("/api/agents/center"), P().api("/api/agents?n=40")]);
    agReg = reg; agCenter = c; agFeedCache = f.feed;
    const e = P().esc;
    const rs = f.roster.reduce((s2, a) => s2 + a.runs, 0), llmCost = c.calls.shift_briefer.usd + c.calls.wo_drafter.usd;
    const tile = (ic, l, v, note) => `<div class="kpi kx"><span class="ki">${svg(ic)}</span><div class="kl">${l}</div><div class="kv">${P().num(String(v))}</div><div class="kn">${note}</div></div>`;
    $("agKpis").innerHTML = tile(AICON.chat, "רכיבי AI", 8, "3 סוכנים ברקע, 5 שירותים") + tile(AICON.brief, "ריצות סוכנים", rs, "מהזרם של הסימולציה")
      + tile(KICON.cost, "עלות הסוכנים", usd(llmCost), "Haiku בלבד, נספר מהטוקנים")
      + tile(AICON.check, "טקסט מעוגן", c.eval.shift_briefer == null ? "-" : Math.min(c.eval.shift_briefer, c.eval.wo_drafter ?? 100) + "%", "מספר שלא בעובדות פוסל את הטקסט")
      + tile(AICON.wo, "הפרות החלטה", c.eval.decision_violations ?? "-", `בהרצה חוזרת של ${c.eval.decision_points ?? "-"} נקודות`)
      + tile(AICON.shield, "מצב", c.killed ? "מושבת" : "פעיל", c.over_budget ? "תקרת העלות נוצלה" : "בתוך התקרה היומית");
    $("agCards").innerHTML = agCardsHtml(c, f.roster);
    const NM = Object.fromEntries(f.roster.map(a => [a.id, a.name]));
    $("agRuns").innerHTML = agFeedCache.slice(0, 8).map(ev => `<li data-seq="${ev.seq}"><span class="mono small">#${ev.seq}</span><b>${e(NM[ev.agent] || ev.agent)}</b><span class="small">${e(ev.title)}</span><span class="small muted">${ev.sim_time ? e(P().dm(ev.sim_time.slice(0, 10)) + " " + ev.sim_time.slice(11, 16)) : ""}</span></li>`).join("")
      || '<li class="muted small">אין ריצות עדיין.</li>';
    timeline(agFeedCache.find(x => x.seq === agSel) || agFeedCache.find(x => x.agent === "wo_drafter") || agFeedCache[0]);
    const LV = { public: "ציבורי", internal: "פנימי", confidential: "חסוי" };
    $("toolReg").innerHTML = `<table class="qt"><thead><tr><th>כלי</th><th>מה הוא עושה</th><th>סיווג</th><th>סוג</th><th>סוכנים מורשים</th></tr></thead><tbody>` +
      reg.map(t => `<tr><td class="mono">${e(t.name)}</td><td class="small" dir="ltr">${e(t.description.split(". ")[0])}</td><td>${LV[t.level] || t.level}</td>
        <td>${t.read_only ? "קריאה" : '<span style="color:var(--amber)">מציע</span>'}</td><td class="small">${t.agents.join(", ") || "-"}</td></tr>`).join("") + `</tbody></table>`;
    const lv = k2 => reg.filter(t => t.level === k2).length;
    $("toolSum").innerHTML = `<div class="tr-r"><span>כלים בסך הכול</span><b>${reg.length}</b></div><div class="tr-r"><span>קריאה בלבד</span><b>${reg.filter(t => t.read_only).length}</b></div>
      <div class="tr-r"><span>מציעים פעולה (עוברת לאישור אדם)</span><b class="warn-t">${reg.filter(t => !t.read_only).length}</b></div>
      <div class="tr-r"><span>ציבורי · פנימי · חסוי</span><b>${lv("public")} · ${lv("internal")} · ${lv("confidential")}</b></div>
      <p class="small muted">אין כלי שכותב למתקן עצמו. הצעה עוברת תמיד לתור האישורים.</p>`;
  };
  document.addEventListener("click", async ev => {
    const li = ev.target.closest("#agRuns li[data-seq]"); if (li) { agSel = +li.dataset.seq; timeline(agFeedCache.find(x => x.seq === agSel)); return; }
    const rb = ev.target.closest("[data-run-agent]"); if (!rb) return;
    rb.disabled = true;
    try { await P().api("/api/agents/run/" + rb.dataset.runAgent, { method: "POST" }); P().toast("הסוכן רץ", "התוצאה תופיע בציר ובזרם", "green");
      agSel = null; setTimeout(() => { loaders.agents(); P().refresh.agents().catch(() => {}); }, 1500);
    } catch (err) { P().toast("לא רץ", err.message, "amber"); }
    rb.disabled = false;
  });

  // ---------- procurement: server-side score, critical gate, request approval ----------
  const W = { price: ["מחיר", 35], tco: ["עלות בעלות ל-5 שנים", 20], delivery: ["זמן אספקה", 20], warranty: ["אחריות", 15], risk: ["סיכון", 10] };
  let procData = null, wTimer;
  loaders.proc = async () => {
    if (!$("weights").children.length)
      $("weights").innerHTML = Object.entries(W).map(([k, [l, v]]) => `<label class="w"><span>${l}</span>
        <input type="range" min="0" max="60" step="5" value="${v}" data-w="${k}"><output>${v}%</output></label>`).join("");
    await procScore();
  };
  function weights() { const w = {}; document.querySelectorAll("[data-w]").forEach(i => { w[i.dataset.w] = +i.value; i.nextElementSibling.textContent = i.value + "%"; }); return w; }
  async function procScore() {
    const w = weights(), q = new URLSearchParams({ rfq: "RFQ-2026-031", ...w });
    const d = procData = await P().api("/api/procurement/score?" + q);
    const n = P().num, e = P().esc, ils = P().ils, rec = d.recommendation;
    $("procTitle").textContent = d.title; $("rfqHint").textContent = `${d.rfq} · תקציב ${ils(d.budget_ils)}`;
    const rows = d.rows, isRec = r => rec && r.supplier === rec.supplier;
    const ring = s => `<span class="ring" style="--p:${s}"><b>${s}</b></span>`;
    const line = (label, f) => `<tr><th>${label}</th>${rows.map(r => `<td class="${isRec(r) ? "rec" : ""}">${f(r)}</td>`).join("")}</tr>`;
    $("procCmp").innerHTML = `<table class="cmp"><thead><tr><th></th>${rows.map(r => `<th class="${isRec(r) ? "rec" : ""}">${isRec(r) ? '<span class="tag-rec">המלצה</span>' : ""}${e(r.supplier)}</th>`).join("")}</tr></thead><tbody>`
      + line("מחיר", r => `<span title="${e(r.sources.price)}">${n(ils(r.total_ils))}</span>`)
      + line("עלות בעלות ל-5 שנים", r => n(ils(r.tco_ils)))
      + line("זמן אספקה", r => `<span title="${e(r.sources.delivery)}">${r.delivery_days} ימים</span>`)
      + line("אחריות", r => `<span title="${e(r.sources.warranty)}">${r.warranty_years} שנים</span>`)
      + line("התאמה למפרט", r => r.critical_gaps.length ? `<span class="bad">פער קריטי</span><div class="small">${r.critical_gaps.map(e).join("<br>")}</div>`
          : r.minor_gaps.length ? `<span class="warn-t">חלקית</span><div class="small">${r.minor_gaps.map(e).join("<br>")}</div>` : '<span class="ok">מלאה</span>')
      + line("סיכונים", r => `<span class="chip ${r.risk_level === "נמוך" ? "ok" : r.risk_level === "בינוני" ? "mid" : "warn"}">${r.risk_level}</span><div class="small muted">${r.risks.map(e).join(" · ") || "-"}</div>`)
      + line("ציון משוקלל", r => r.critical_gaps.length ? `${ring(r.score)}<div class="small bad">לא כשיר להמלצה</div>` : ring(r.score))
      + `</tbody></table><p class="small muted">מקור כל ערך: רחף מעליו. ${e(d.note)}</p>`;
    $("procRec").innerHTML = rec ? `<div class="rec-box"><b>המלצה: ${e(rec.supplier)}${rec.conditional ? " (מותנית)" : ""}</b><ul>${rec.why.map(x => `<li>${e(x)}</li>`).join("")}</ul></div>`
      : '<div class="rec-box bad">אין הצעה שעומדת במפרט. אין המלצה.</div>';
    const op = ["operator", "engineer"].includes(P().me.role);
    $("procAct").innerHTML = `${rec && op ? '<button id="procReq" type="button">בקש אישור במרכז האישורים</button>' : ""}
      <button id="procCsv" class="ghost" type="button">הורד דוח (CSV)</button><button id="procPrint" class="ghost" type="button">דוח להדפסה</button>`;
    const sp = await P().api("/api/procurement").then(x => x.quotes.spec).catch(() => null);
    if (sp) $("procSpec").innerHTML = [["כמות", sp.quantity], ["גודל אלמנט", sp.element_size], ["דחיית מלחים", "≥ " + sp.min_salt_rejection_pct + "%"],
      ["דחיית בורון", "≥ " + sp.min_boron_rejection_pct + "%"], ["ספיקת תוצר", "≥ " + sp.min_permeate_gpd + " gpd"], ["לחץ עבודה מרבי", "≥ " + sp.min_max_pressure_bar + " bar"],
      ["אספקה", "≤ " + sp.max_delivery_days + " ימים"], ["אחריות", "≥ " + sp.min_warranty_years + " שנים"], ["תנאי בדיקה", sp.test_conditions]]
      .map(([k, v]) => `<li><span>${k}</span><b>${n(v)}</b></li>`).join("");
    $("procRules").innerHTML = d.rules.map(x => `<li>${e(x)}</li>`).join("");
  }
  document.addEventListener("input", e => { if (e.target.matches("[data-w]")) { weights(); clearTimeout(wTimer); wTimer = setTimeout(() => procScore().catch(() => {}), 200); } });
  function report(asHtml) {
    const d = procData; if (!d) return;
    if (!asHtml) {
      const csv = ["supplier,score,total_ils,tco_5y_ils,delivery_days,warranty_years,critical_gaps,minor_gaps,risk"].concat(d.rows.map(r =>
        [r.supplier, r.score, r.total_ils, r.tco_ils, r.delivery_days, r.warranty_years, '"' + r.critical_gaps.join("; ") + '"', '"' + r.minor_gaps.join("; ") + '"', r.risk_level].join(","))).join(String.fromCharCode(10));
      const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([String.fromCharCode(0xfeff) + csv], { type: "text/csv" }));
      a.download = `${d.rfq}_comparison.csv`; a.click(); URL.revokeObjectURL(a.href); return;
    }
    const e = P().esc, w = window.open("", "_blank");
    w.document.write(`<html lang="he" dir="rtl"><head><meta charset="utf-8"><title>${d.rfq}</title><style>body{font:14px Arial;margin:32px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:6px;text-align:start}</style></head><body>
      <h2>${e(d.title)}</h2><p>${d.rfq} · אבטיפוס עצמאי לראיון | נתוני הדגמה סינתטיים</p><table><tr><th>ספק</th><th>ציון</th><th>מחיר</th><th>עלות בעלות</th><th>אספקה</th><th>אחריות</th><th>פערים קריטיים</th><th>פערים</th></tr>
      ${d.rows.map(r => `<tr><td>${e(r.supplier)}</td><td>${r.score}</td><td>${r.total_ils}</td><td>${r.tco_ils}</td><td>${r.delivery_days}</td><td>${r.warranty_years}</td><td>${e(r.critical_gaps.join("; "))}</td><td>${e(r.minor_gaps.join("; "))}</td></tr>`).join("")}</table>
      <h3>המלצה</h3><p>${d.recommendation ? e(d.recommendation.supplier) + ": " + d.recommendation.why.map(e).join(" · ") : "אין"}</p><p>${d.rules.map(e).join("<br>")}</p><p>${e(d.note)}</p></body></html>`);
    w.document.close(); w.print();
  }
  document.addEventListener("click", async e => {
    if (e.target.id === "procCsv") report(false);
    if (e.target.id === "procPrint") report(true);
    if (e.target.id === "procReq") {
      e.target.disabled = true;
      try { const r = await P().api("/api/procurement/request", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rfq: procData.rfq, weights: weights() }) });
        ntfLoad().catch(() => {});
        outcome(r.duplicate ? "כבר ממתינה בקשה ל-RFQ הזה" : "ההמלצה נשלחה לאישור. זה מה שקרה", [
          { l: `${r.duplicate ? "קיימת" : "נוצרה"} בקשה ${r.id}`, note: "המלצת ספק, עם הציון והפערים של כל הצעה", state: "done" },
          { l: "נכנסה למרכז האישורים", note: "ההמלצה היא קוד מול כללים כתובים", state: "done" },
          { l: "ממתינה למהנדס שלא הציע", note: "", state: "now" },
          { l: "אחרי אישור: עוברת לצוות הרכש", note: "בלי הזמנה ובלי פנייה לספק", state: "next" }],
          "", [{ href: "#/approvals", focus: r.id, label: "פתח את הבקשה במרכז האישורים" }]);
        document.querySelectorAll("#procSteps li").forEach((li, i) => li.className = i < 3 ? "done" : "on");
      } catch (err) { P().toast("לא נשלחה", err.message, "amber"); e.target.disabled = false; }
    }
  });

  // ---------- approval center ----------
  let apKind = "";
  loaders.approvals = async () => {
    const q = await P().api("/api/approvals"), e = P().esc, n = P().num, eng = P().me.role === "engineer";
    if (apFocus) apKind = "";  // the request we came to see must not be hidden by a filter
    const done = q.counts.approved + q.counts.rejected;
    const tile = (ic, l, v, note, tone = "") => `<div class="kpi kx ${tone}"><span class="ki">${svg(ic)}</span><div class="kl">${l}</div><div class="kv">${n(String(v))}</div><div class="kn">${note}</div></div>`;
    $("apKpis").innerHTML = tile(KICON.pending, "ממתינות להחלטה", q.counts.pending, "הזמנות עבודה, המלצות ספק ועדכוני מסמכים", q.counts.pending ? "warn" : "")
      + tile("M9 12l2 2 4-4M12 3a9 9 0 110 18 9 9 0 010-18z", "אושרו", q.counts.approved, "שינו רשומות הדגמה בלבד")
      + tile("M15 9l-6 6M9 9l6 6M12 3a9 9 0 110 18 9 9 0 010-18z", "נדחו", q.counts.rejected, "דחייה נספרת ומלמדת")
      + tile("M3 17l6-6 4 4 8-8", "שיעור דחייה", done ? Math.round(100 * q.counts.rejected / done) + "%" : "-", "מתוך ההחלטות שהתקבלו. מדד אמון ב-AI");
    const kinds = [...new Set(q.pending.map(it => it.kind_he))];
    $("apSeg").innerHTML = [["", "הכול"], ...kinds.map(k2 => [k2, k2])].map(([v, l]) => `<button type="button" data-apk="${e(v)}" class="${v === apKind ? "on" : ""}">${e(l)}${v ? ` <small>${q.pending.filter(it => it.kind_he === v).length}</small>` : ""}</button>`).join("");
    const riskTone = r => r === "גבוה" ? "warn" : r === "בינוני" ? "mid" : "ok";
    const steps = it => { const st = it.status; const S = [["הוצע", 1], ["נבדק", it.checks.length ? 1 : st !== "PENDING" ? 1 : 0], ["ממתין להחלטה", st === "PENDING" || st === "RETURNED" ? 2 : 1], ["החלטת אדם", st === "APPROVED" || st === "REJECTED" ? 1 : 0]];
      return `<ol class="ap-steps">${S.map(([l, s]) => `<li class="${s === 1 ? "done" : s === 2 ? "now" : ""}">${l}</li>`).join("")}</ol>`; };
    $("apList").innerHTML = q.pending.filter(it => !apKind || it.kind_he === apKind).map(it => { const ev = it.evidence.filter(x => x !== it.request);
      return `<article class="card ap" data-item="${e(it.id)}">
      <div class="ap-h"><span class="chip kind">${e(it.kind_he)}</span><b>${e(it.title)}</b><span class="chip ${riskTone(it.risk)}">סיכון ${e(it.risk)}</span><span class="chip">${e(it.status_he)}</span>${it.escalated ? `<span class="chip warn" title="אוטומציית ההסלמה, לפי שעון המתקן">הוסלמה לממונה · מחכה יותר מ-4 שעות</span>` : it.watched_since ? '<span class="chip" title="אוטומציית ההסלמה עוקבת אחרי הבקשה">במעקב הסלמה</span>' : ""}</div>
      <div class="ap-meta small muted">מקור: ${e(it.origin)} · הוצע על ידי ${e(it.proposed_by)} · ${e((it.created || "").replace("T", " "))} · מחליט: מהנדס שלא הציע</div>
      ${steps(it)}
      <div class="ap-grid"><div><h4>בקשה</h4><p>${e(it.request)}</p><h4>פעולה מוצעת</h4><p>${e(it.action)}</p><h4>רשומות מושפעות</h4><p>${it.affected.map(x => `<span class="chip">${e(x)}</span>`).join(" ")}</p></div>
        <div>${ev.length ? `<h4>ראיות</h4><ul>${ev.map(x => `<li>${e(x)}</li>`).join("")}</ul>` : ""}
        ${it.checks.length ? `<h4>סוכן מבקר</h4><ul class="checks">${it.checks.map(c => `<li class="${c.ok ? "" : "no"}">${e(c.name)}${!c.ok && c.note ? `<small class="chk-why">${e(c.note)}</small>` : ""}</li>`).join("")}</ul>` : ""}
        ${it.comments.length ? `<h4>הערות</h4><ul>${it.comments.map(c => `<li><b>${e(c.who)}</b>: ${e(c.text)}</li>`).join("")}</ul>` : ""}</div></div>
      <div class="ap-act"><input class="ap-note" maxlength="300" placeholder="הערה (רשות)">
        ${eng ? `<button data-v="approve" type="button">אישור</button><button data-v="reject" class="ghost bad-b" type="button">דחייה</button><button data-v="return" class="ghost" type="button">החזרה לבדיקה</button>` : '<span class="small muted">החלטה: מהנדס בלבד</span>'}
        <button data-v="comment" class="ghost" type="button">הוספת הערה</button></div></article>`; }).join("") || '<article class="card"><p class="muted">אין בקשות שממתינות. סוכנים ואנשים שולחים לכאן הצעות.</p></article>';
    $("apHist").innerHTML = `<table class="qt"><thead><tr><th>מתי</th><th>סוג</th><th>בקשה</th><th>החלטה</th><th>מי</th></tr></thead><tbody>` +
      q.history.map((it, hi) => `<tr class="row-click" data-aph="${hi}" tabindex="0"><td>${e((it.decided_at || it.created || "").replace("T", " "))}</td><td>${e(it.kind_he)}</td><td>${e(it.title)}</td><td>${e(it.status_he)}</td><td>${e(it.reviewer || "")}</td></tr>`).join("")
      + `</tbody></table>`;
    apHistData = q.history;
    if (apFocus) {  // came here from "what just happened": show that request, and make it obvious which one
      const id = apFocus; apFocus = null;
      const card = document.querySelector(`.ap[data-item="${CSS.escape(id)}"]`);
      if (card) { card.classList.add("ap-flash"); card.scrollIntoView({ block: "center", behavior: "smooth" }); }
      else { const hi = q.history.find(x => x.id === id); if (hi) openHist(hi); }
    }
  };
  let apHistData = [];
  function openHist(it) {
    const e = P().esc;
    modal(it.title, `<div class="ini-top"><span class="chip kind">${e(it.kind_he)}</span><span class="chip">${e(it.status_he)}</span><span class="small muted">${e(it.reviewer || "")} · ${e((it.decided_at || "").replace("T", " "))}</span></div>
      ${it.request ? `<h4>בקשה</h4><p>${e(it.request)}</p>` : ""}${it.action ? `<h4>פעולה</h4><p>${e(it.action)}</p>` : ""}
      ${(it.evidence || []).filter(x => x !== it.request).length ? `<h4>ראיות</h4><ul>${it.evidence.filter(x => x !== it.request).map(x => `<li>${e(x)}</li>`).join("")}</ul>` : ""}
      ${(it.checks || []).length ? `<h4>סוכן מבקר</h4><ul class="checks">${it.checks.map(c => `<li class="${c.ok ? "" : "no"}">${e(c.name)}</li>`).join("")}</ul>` : ""}
      ${it.note ? `<h4>הערת המחליט</h4><p>${e(it.note)}</p>` : ""}
      ${(it.comments || []).length ? `<h4>הערות</h4><ul>${it.comments.map(c => `<li><b>${e(c.who)}</b>: ${e(c.text)}</li>`).join("")}</ul>` : ""}
      <p class="small muted">ההחלטה נרשמה ביומן הביקורת החתום. ${it.ref ? "מזהה במערכת האחזקה: " + e(it.ref) : ""}</p>`);
  }
  document.addEventListener("click", ev => { const r = ev.target.closest("[data-aph]"); if (r) openHist(apHistData[+r.dataset.aph]); });
  document.addEventListener("click", async e => {
    const sk = e.target.closest("[data-apk]"); if (sk) { apKind = sk.dataset.apk; loaders.approvals(); return; }
    const b = e.target.closest(".ap [data-v]"); if (!b) return;
    const card = b.closest(".ap"), item = card.dataset.item, note = card.querySelector(".ap-note").value.trim(), v = b.dataset.v;
    b.disabled = true;
    try {
      if (v === "comment") {
        if (!note) { P().toast("אין הערה", "כתוב הערה בשדה", "amber"); b.disabled = false; return; }
        await P().api(`/api/approvals/${item}/comment`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: note }) });
      } else {
        const r = await P().api(`/api/approvals/${item}/decide`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ verdict: v, note }) });
        if (v === "approve") approved(item, r).catch(() => {});
        else P().toast({ reject: "נדחתה", return: "הוחזרה לבדיקה" }[v], "נרשם ביומן הביקורת", "amber");
      }
      loaders.approvals(); P().refresh.ops().catch(() => {}); P().refresh.agents().catch(() => {});
    } catch (err) { P().toast("לא בוצע", err.message, "amber"); b.disabled = false; }
  });

  // ---------- shared modal ----------
  function modal(title, html) { $("mdlT").textContent = title; $("mdlB").innerHTML = html; $("mdl").hidden = false; $("mdlX").focus(); }
  function closeModal() { $("mdl").hidden = true; }
  // What just happened: every action that only used to leave a toast now shows its consequence, step by
  // step, with the thing it created and a way to open it. steps: [{l, note, state: done | now | next}]
  let apFocus = null;
  function outcome(title, steps, body, links) {
    const e = P().esc;
    modal(title, `<ol class="oc-steps">${steps.map((s2, i) => `<li class="${s2.state}" style="animation-delay:${i * 0.32}s"><span class="oc-dot" aria-hidden="true"></span>
        <div><b>${e(s2.l)}</b>${s2.note ? `<span class="small muted">${e(s2.note)}</span>` : ""}</div></li>`).join("")}</ol>${body || ""}
      <div class="oc-acts">${(links || []).map(l => `<a class="oc-btn" href="${e(l.href)}" data-oc-go="${e(l.focus || "")}">${e(l.label)}</a>`).join("")}
        <button type="button" class="ghost" data-oc-close>סגור</button></div>`);
  }
  document.addEventListener("click", ev => {
    if (ev.target.closest("[data-oc-close]")) { closeModal(); return; }
    const go = ev.target.closest("[data-oc-go]"); if (!go) return;
    apFocus = go.dataset.ocGo || null; closeModal();
    if (go.getAttribute("href") === location.hash && loaders[current]) loaders[current]();  // already on that screen
  });
  const evList = (r, e) => `${r.request ? `<h4>הבקשה</h4><p>${e(r.request)}</p>` : ""}${(r.evidence || []).length ? `<h4>ראיות שצורפו</h4><ul>${r.evidence.map(x => `<li>${e(x)}</li>`).join("")}</ul>` : ""}`;
  // after an approval: what the approval set in motion, by the kind of request
  async function approved(item, r) {
    const e = P().esc, me = P().me.name;
    const base = [{ l: `אושרה על ידי ${me}`, note: "מהנדס שלא הציע את הבקשה", state: "done" }, { l: "נרשמה ביומן הביקורת החתום", note: "מי, מתי ומה הוחלט", state: "done" }];
    if (r.kind === "automation") {
      const a = await P().api("/api/automations").catch(() => null), p = a && a.pilots.find(x => x.item === item);
      outcome("האוטומציה אושרה ופועלת כפיילוט", base.concat(p && p.runs
        ? [{ l: `הפיילוט פעיל: ${p.name}`, note: p.does, state: "now" },
           { l: `מעכשיו: בקשה שמחכה יותר מ-${p.after_hours} שעות מתקן מסומנת ועולה לממונה`, note: "כדי לראות את זה קורה: שלח בקשה כלשהי לאישור ולחץ על +24 שעות", state: "next" }]
        : [{ l: `הפיילוט נפתח: ${p ? p.name : r.title}`, note: p ? p.does : "", state: "now" },
           { l: "מדידה של שבועיים, לפני ואחרי", note: "היכולת עצמה כבר קיימת ב-Hub. הפיילוט בודק אותה על התהליך הזה", state: "next" }]),
        "", [{ href: "#/auto", label: "פתח את מסך האוטומציות" }]);
    } else if (String(item).startsWith("wo-")) {
      outcome("ההזמנה אושרה ונשלחה", base.concat([
        { l: "נשלחה למערכת האחזקה", note: `במצב הדגמה: נכתבה לקובץ מקומי${r.airtable_id ? " · מזהה " + r.airtable_id : ""}. בארגון: SAP PM או מערכת האחזקה שלכם`, state: "done" },
        { l: "הביצוע בשטח", note: "מכאן זה אצל צוות האחזקה. ה-Hub לא שולח פקודה לציוד", state: "next" }]),
        "", [{ href: "#/agents", label: "פתח את צינור ההזמנות" }]);
    } else if (r.kind === "procurement") {
      outcome("המלצת הספק אושרה", base.concat([
        { l: "ההמלצה הועברה לצוות הרכש", note: "נרשמה בקובץ ההחלטות. לא נשלחה הזמנה ולא נוצר קשר עם ספק", state: "done" },
        { l: "הזמנה בפועל", note: "נשארת אצל הרכש, בתהליך הרגיל שלו", state: "next" }]),
        "", [{ href: "#/proc", label: "פתח את השוואת ההצעות" }]);
    } else if (r.kind === "pilot") {
      outcome("החלטת הפיילוט אושרה", base.concat([
        { l: "ההחלטה נרשמה מול קריטריון ההצלחה שנכתב מראש", note: "לא נרכש כלי, לא נחתם הסכם ולא נוצר קשר עם ספק", state: "done" },
        { l: "העברת שלב בתיק היוזמות", note: "נעשית בנפרד במסך החדשנות, על ידי מהנדס. האישור כאן לא מזיז אותה לבד", state: "next" }]),
        "", [{ href: "#/aitools", label: "פתח את בחירת הכלים והפיילוטים" }, { href: "#/portfolio", label: "פתח את תיק היוזמות" }]);
    } else if (r.kind === "schedule") {
      outcome("דפוס ההפעלה אושר", base.concat([
        { l: "דפוס ההפעלה אושר כפיילוט ידני", note: "שום דבר לא נכתב לבקר. ה-Hub לא שולח נקודות עבודה למשאבות", state: "done" },
        { l: "הביצוע אצל המפעיל במשמרת", note: "לפי הדפוס, בימים מהסוג הזה ובגבולות היצרן. החיסכון נמדד אחר כך מול חשבון החשמל בפועל", state: "next" }]),
        "", [{ href: "#/optim", label: "פתח את החיזוי והאופטימיזציה" }]);
    } else outcome("הבקשה אושרה", base, "", [{ href: "#/approvals", label: "פתח את היסטוריית ההחלטות" }]);
  }
  document.addEventListener("click", ev => { if (ev.target.id === "mdl" || ev.target.closest("#mdlX")) closeModal(); });
  document.addEventListener("keydown", ev => { if (ev.key === "Escape" && !$("mdl").hidden) closeModal(); });

  // ---------- notifications: what waits for a person, what the agents did, what the analytics found ----------
  async function ntfLoad() {
    const e = P().esc;
    const [ap, ag, ex] = await Promise.all([P().api("/api/approvals").catch(() => null), P().api("/api/agents?n=6").catch(() => null), P().api("/api/exec").catch(() => null)]);
    const items = [];
    if (ap) { $("bellN").hidden = !ap.pending.length; $("bellN").textContent = ap.pending.length; }
    (ap ? ap.pending : []).forEach(x => items.push({ k: "ap", t: `ממתין לך: ${x.title}`, s: `${x.kind_he} · סיכון ${x.risk}`, href: "#/approvals" }));
    (ex ? ex.insights.filter(i => i.kind === "alert") : []).forEach(i => items.push({ k: "al", t: i.title, s: (i.body || "").slice(0, 80), href: "#/" + i.view }));
    (ag ? ag.feed.filter(f => f.status !== "running").slice(0, 4) : []).forEach(f => items.push({ k: "ag", t: f.title, s: (f.sim_time || "").replace("T", " "), href: "#/agents" }));
    $("ntfList").innerHTML = items.slice(0, 9).map(x => `<li class="n-${x.k}"><a href="${x.href}"><b>${e(x.t)}</b><span>${e(x.s)}</span></a></li>`).join("") || '<li class="muted small">אין התראות חדשות.</li>';
  }
  document.addEventListener("click", ev => {
    const bl = ev.target.closest("#bell");
    if (bl) { const open = $("ntfPanel").hidden; $("ntfPanel").hidden = !open; bl.setAttribute("aria-expanded", String(open)); if (open) ntfLoad(); return; }
    if (!ev.target.closest("#ntfPanel")) { $("ntfPanel").hidden = true; $("bell").setAttribute("aria-expanded", "false"); }
    else if (ev.target.closest("a")) $("ntfPanel").hidden = true;
  });

  // ---------- governance: who may do what, what it costs, what was done ----------
  const GICON = { bot: "M9 3h6M12 3v3M5 8h14v10H5zM9 12h.01M15 12h.01M9 15h6",
    key: "M15 7a4 4 0 11-3.9 4.9L4 19v2h3v-2h2v-2h2l1.1-1.1A4 4 0 0115 7z", link: "M10 14a4 4 0 005.7 0l3-3a4 4 0 00-5.7-5.7l-1 1M14 10a4 4 0 00-5.7 0l-3 3a4 4 0 005.7 5.7l1-1",
    log: "M6 3h9l3 3v15H6zM9 9h6M9 13h6M9 17h4" };
  let govChart, auditRecs = [], auditF = "", auditShown = [];
  const short = m => m.replace(/^claude-/, "").replace(/-(\d+)-(\d+)$/, " $1.$2").replace(/^\w/, c => c.toUpperCase());
  function flowSvg(pending) {
    const N = [["AI מציע", "עוזר או סוכן"], ["בדיקת כללים", "קוד: כפילות, מספרים"], ["תור אישורים", pending + " ממתינות"], ["אדם מחליט", "לא מי שהציע"], ["מערכת האחזקה", "רק אחרי אישור"]];
    const cx = i => 576 - i * 128, W = 112;
    const box = ([t1, t2], i) => `<g><rect x="${cx(i) - W / 2}" y="34" width="${W}" height="60" rx="10" style="fill:var(--panel2);stroke:${i === 3 ? "var(--cyan)" : "var(--line)"};stroke-width:${i === 3 ? 2 : 1}"/>
      <text x="${cx(i)}" y="60" text-anchor="middle" style="fill:var(--ink);font-size:13px;font-weight:600">${t1}</text>
      <text x="${cx(i)}" y="80" text-anchor="middle" style="fill:var(--muted);font-size:11px">${t2}</text></g>`;
    const arr = i => `<line x1="${cx(i) - W / 2 - 2}" y1="64" x2="${cx(i + 1) + W / 2 + 6}" y2="64" style="stroke:var(--cyan);stroke-width:1.6" marker-end="url(#ga)"/>`;
    const mid = (cx(3) + cx(0)) / 2;
    return `<svg viewBox="0 0 640 220" role="img" aria-label="הצעת AI עוברת בדיקת כללים, תור אישורים והחלטת אדם, ורק אחרי אישור יוצאת למערכת האחזקה">
      <defs><marker id="ga" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" style="fill:var(--cyan)"/></marker>
        <marker id="gb" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" style="fill:var(--amber)"/></marker></defs>
      ${N.map(box).join("")}${[0, 1, 2, 3].map(arr).join("")}
      <path d="M${cx(3)} 94 V150 H${cx(0)} V100" style="fill:none;stroke:var(--amber);stroke-width:1.4;stroke-dasharray:5 4" marker-end="url(#gb)"/>
      <rect x="${mid - 92}" y="138" width="184" height="24" rx="12" style="fill:var(--panel);stroke:var(--amber)"/>
      <text x="${mid}" y="154" text-anchor="middle" style="fill:var(--amber);font-size:11.5px">נדחה, או הוחזר לתיקון עם הערה</text>
      <rect x="8" y="182" width="624" height="30" rx="8" style="fill:var(--cyan-soft)"/>
      <text x="320" y="202" text-anchor="middle" style="fill:var(--cyan);font-size:12px">כל צעד נרשם ביומן ביקורת חתום ומשורשר (hash)</text></svg>`;
  }
  function archSvg() {
    const box = (x, y, w, hh, t1, t2, hl) => `<rect x="${x}" y="${y}" width="${w}" height="${hh}" rx="9" style="fill:var(--panel2);stroke:${hl ? "var(--cyan)" : "var(--line)"};stroke-width:${hl ? 2 : 1}"/>
      <text x="${x + w / 2}" y="${y + (t2 ? hh / 2 - 3 : hh / 2 + 4)}" text-anchor="middle" style="fill:var(--ink);font-size:12.5px;font-weight:600">${t1}</text>
      ${t2 ? `<text x="${x + w / 2}" y="${y + hh / 2 + 14}" text-anchor="middle" style="fill:var(--muted);font-size:10.5px">${t2}</text>` : ""}`;
    const line = (x1, y1, x2, y2, lab, col = "var(--cyan)", dash = "") => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" style="stroke:${col};stroke-width:1.5${dash ? ";stroke-dasharray:" + dash : ""}" marker-end="url(#ar)"/>
      ${lab ? `<text x="${(x1 + x2) / 2}" y="${(y1 + y2) / 2 - 5}" text-anchor="middle" style="fill:var(--muted);font-size:10px">${lab}</text>` : ""}`;
    const S = [["Historian / OPC UA", "קריאה בלבד"], ["מערכת אחזקה (CMMS)", "קריאה, והזמנה אחרי אישור"], ["מסמכים הנדסיים", "לפי סיווג"], ["Open-Meteo", "נתון ציבורי"]];
    const U = [["צופה", "קורא"], ["מפעיל", "מציע ובוחר"], ["מהנדס", "מאשר"]];
    return `<svg viewBox="0 0 660 308" role="img" aria-label="מקורות הנתונים נקראים בלבד דרך ה-Hub, המשתמשים מקבלים תשובות לפי תפקיד, ולמודל נשלחות רק השאלה ותוצאות הכלים">
      <defs><marker id="ar" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" style="fill:var(--cyan)"/></marker></defs>
      ${S.map((x, i) => box(500, 14 + i * 62, 150, 48, x[0], x[1])).join("")}
      ${S.map((_, i) => line(498, 38 + i * 62, 402, 70 + i * 26)).join("")}
      <rect x="250" y="40" width="150" height="150" rx="12" style="fill:var(--cyan-soft);stroke:var(--cyan);stroke-width:2"/>
      <text x="325" y="66" text-anchor="middle" style="fill:var(--cyan);font-size:14px;font-weight:700">AI Hub</text>
      ${["כניסה ותפקידים", "כלים סגורים לכל סוכן", "סינון ניסיונות עקיפה", "יומן ביקורת חתום", "תקרת עלות ומתג השבתה"].map((x2, i) => `<text x="325" y="${92 + i * 20}" text-anchor="middle" style="fill:var(--ink);font-size:11px">${x2}</text>`).join("")}
      ${U.map((x, i) => box(14, 40 + i * 54, 130, 44, x[0], x[1], i === 2)).join("")}
      ${U.map((_, i) => line(248, 90 + i * 25, 146, 62 + i * 54)).join("")}
      ${box(250, 236, 150, 50, "Claude API", "השאלה ותוצאות הכלים בלבד")}
      ${line(325, 192, 325, 234, "")}
      <rect x="500" y="254" width="150" height="48" rx="9" style="fill:rgba(239,68,68,.08);stroke:var(--red);stroke-dasharray:4 3"/>
      <text x="575" y="274" text-anchor="middle" style="fill:var(--red);font-size:12px;font-weight:600">בקרה (SCADA / PLC)</text><text x="575" y="292" text-anchor="middle" style="fill:var(--red);font-size:10.5px">אין נתיב לשליחת פקודה</text>
      <line x1="402" y1="180" x2="498" y2="272" style="stroke:var(--red);stroke-width:1.5;stroke-dasharray:4 4"/>
      <text x="452" y="216" text-anchor="middle" style="fill:var(--red);font-size:16px;font-weight:700">✕</text></svg>`;
  }
  const POLICY = [["ok", "הרשאות לפי תפקיד, נאכפות בשרת", "צופה, מפעיל ומהנדס. כל /api סגור בלי כניסה"],
    ["ok", "רשימת כלים סגורה לכל סוכן", "סוכן שמבקש כלי אחר נחסם, וזה נרשם ביומן"],
    ["ok", "אישור אדם לכל פעולה", "מי שהציע לא יכול לאשר. אין כלי שמאשר"],
    ["ok", "יומן ביקורת חתום ומשורשר", "עריכה של שורה אחת שוברת את השרשרת ומתגלה"],
    ["ok", "סינון ניסיונות עקיפה", "כללים קבועים, ומודל קטן לטקסט שחוזר ממסמכים"],
    ["ok", "תקרת עלות יומית ומתג השבתה", "כל מפעיל יכול להשבית. רק מהנדס מפעיל מחדש"],
    ["ok", "סיווג מסמכים לפני חיפוש", "מסמך חסוי לא נכנס לתוצאות של מי שאין לו הרשאה"],
    ["part", "כניסה: קוד אישי בהדגמה", "בפריסה: SSO של הארגון ואימות דו-שלבי"],
    ["part", "הצפנה בתעבורה", "בפריסה: HTTPS בתוך הרשת. ההדגמה רצה מקומית"],
    ["part", "שמירת היומן", "בהדגמה: קובץ מקומי. בפריסה: אחסון שלא ניתן למחוק, ושליחה ל-SIEM"]];
  function drawAudit() {
    const e = P().esc, q = ($("auditQ").value || "").trim().toLowerCase();
    const rows = auditRecs.filter(r => (!auditF || String(r.caller).split(":")[0] === auditF)
      && (!q || (r.caller + " " + r.tool + " " + JSON.stringify(r.args || {})).toLowerCase().includes(q))).slice(0, 60);
    const det = a => Object.entries(a || {}).slice(0, 3).map(([k2, v]) => `${k2}=${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ").slice(0, 80);
    auditShown = rows;
    $("govAudit").querySelector("tbody").innerHTML = rows.map((r, ri) => `<tr class="row-click" data-aud="${ri}" tabindex="0"><td class="mono">${e(r.ts.slice(5, 10).split("-").reverse().join(".") + " " + r.ts.slice(11, 19))}</td>
      <td class="c-${e(String(r.caller).split(":")[0])}">${e(r.caller)}</td><td class="mono">${e(r.tool)}</td><td class="small muted">${e(det(r.args))}</td><td class="mono">${r.ms}</td></tr>`).join("")
      || '<tr><td colspan="5" class="muted">אין רשומות שמתאימות לסינון.</td></tr>';
  }
  loaders.gov = async () => {
    const [o, g, ag, au] = await Promise.all([P().api("/api/ops"), P().api("/api/governance"), P().api("/api/agents"), P().api("/api/audit?n=600").catch(() => null)]);
    const e = P().esc, n = P().num;
    const llm = g.agents.filter(a => a.kind === "llm").length;
    const tile = (ic, l, v, note, view) => `<a class="kpi kx" href="#/${view}"><span class="ki">${svg(ic)}</span><div class="kl">${l}</div><div class="kv">${n(String(v))}</div><div class="kn">${note}</div></a>`;
    $("govKpis").innerHTML = tile(KICON.pending, "ממתינות לאישור אדם", g.approvals.pending, `אושרו ${g.approvals.approved} · נדחו ${g.approvals.rejected}`, "approvals")
      + tile(GICON.bot, "סוכנים פעילים", g.agents.length, `${llm} כותבים עם מודל · ${g.agents.length - llm} קוד בלבד`, "agents")
      + tile(GICON.key, "הרשאות כלי לסוכנים", g.scoped_pairs, `מתוך ${g.tool_count} כלים, ${g.write_tools} מהם כותבים`, "gov")
      + tile(KICON.cost, "עלות מודלים היום", "$" + (+(o.spent_today_usd ?? 0)).toFixed(2), `תקרה יומית $${o.daily_budget_usd}`, "gov")
      + tile(GICON.link, "עקיבות למקור", g.grounding_pct == null ? "-" : g.grounding_pct + "%", "מספרים בתשובות שמעוגנים בתוצאת כלי", "gov")
      + tile(GICON.log, "רשומות ביומן החתום", o.audit_chain.records.toLocaleString("he-IL"), o.audit_chain.ok ? "שרשרת hash תקינה" : "השרשרת נשברה", "gov");
    // components and what each may touch
    const runs = Object.fromEntries(ag.roster.map(a => [a.id, a.runs]));
    const W = { propose_work_order: "מציע טיוטה" };
    const rows = [["עוזר המתקן", "מודל + כלים", `${g.tool_count} כלים, לפי תפקיד המשתמש`, "מציע הזמנה", "מהנדס אחר מאשר", "-"],
      ...g.agents.map(a => [a.name, a.kind === "llm" ? "מודל + קוד" : "קוד בלבד", a.tools.join(", "), a.tools.map(x => W[x]).filter(Boolean)[0] || "קריאה בלבד", a.human, runs[a.id] ?? 0]),
      ["עוזר מסמכים (RAG)", "אחזור + מודל", "search_documents", "קריאה בלבד", "חסוי: מהנדס בלבד", "-"],
      ["סינון ניסיונות עקיפה", "מודל קטן", "קורא טקסט שחזר מכלי", "מסמן בלבד", "נרשם ביומן", "-"]];
    $("govAgents").innerHTML = `<table class="qt ag-t"><thead><tr><th>רכיב</th><th>סוג</th><th>כלים מותרים</th><th>כתיבה</th><th>בקרה אנושית</th><th>ריצות</th></tr></thead><tbody>`
      + rows.map(r => `<tr><td><b>${e(r[0])}</b></td><td><span class="ktag ${/קוד בלבד/.test(r[1]) ? "t-det" : "t-llm"}">${e(r[1])}</span></td><td class="small tl" dir="auto">${e(r[2])}</td>
        <td class="${r[3] === "קריאה בלבד" || r[3] === "מסמן בלבד" ? "muted" : "warn-t"}">${e(r[3])}</td><td class="small">${e(r[4])}</td><td class="mono">${r[5]}</td></tr>`).join("") + `</tbody></table>`;
    $("govFlow").innerHTML = flowSvg(g.approvals.pending);
    $("govArch").innerHTML = archSvg();
    $("govPolicy").innerHTML = POLICY.map(([st, a, b2]) => `<li class="${st}"><span class="pi">${st === "ok" ? "✓" : "◐"}</span><div><b>${a}</b><span>${b2}</span></div></li>`).join("");
    const R = [["לקרוא נתונים, החלטות ומסמכים", 1, 1, 1], ["לראות יומן ביקורת", 0, 1, 1], ["להציע הזמנה / לבחור אפשרות", 0, 1, 1],
               ["לאשר הזמנה (לא את שלו)", 0, 0, 1], ["לאשר המלצת רכש", 0, 0, 1], ["לקרוא מסמכים חסויים", 0, 0, 1], ["להשבית AI", 0, 1, 1], ["להפעיל מחדש את ה-AI", 0, 0, 1]];
    $("rbac").innerHTML = `<table class="qt rb"><thead><tr><th>פעולה</th><th>צופה</th><th>מפעיל</th><th>מהנדס</th></tr></thead><tbody>` +
      R.map(([a, ...c]) => `<tr><td>${a}</td>${c.map(x => `<td class="${x ? "ok" : "muted"}">${x ? "✓" : "-"}</td>`).join("")}</tr>`).join("") + `</tbody></table>`;
    // cost by model, counted from the call log
    const cm = g.cost_by_model.filter(x => x.usd > 0), tot = cm.reduce((s2, x) => s2 + x.usd, 0) || 1;
    const cols = ["#06B6D4", "#2563EB", "#22C55E", "#A78BFA", "#F59E0B", "#94A3B8"];
    const dd = { labels: cm.map(x => short(x.model)), datasets: [{ data: cm.map(x => x.usd), backgroundColor: cols, borderColor: P().col("--panel"), borderWidth: 3 }] };
    if (govChart) { govChart.data = dd; govChart.update(); } else govChart = new Chart($("govCost"), { type: "doughnut", data: dd,
      options: { cutout: "68%", maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: { callbacks: { label: c => ` $${c.raw.toFixed(3)}` } } } } });
    $("govCostC").innerHTML = `<b>${n("$" + cm.reduce((s2, x) => s2 + x.usd, 0).toFixed(2))}</b><span>מצטבר</span>`;
    $("govCostL").innerHTML = cm.map((x, i) => `<li><i style="background:${cols[i]}"></i><span>${e(short(x.model))} <small class="muted">${x.requests} קריאות</small></span><b>${n(Math.round(100 * x.usd / tot) + "%")}</b></li>`).join("")
      || '<li class="muted small">אין עדיין קריאות למודל.</li>';
    $("govCostN").textContent = "שאלות פשוטות הולכות למודל הקטן, החלטות ופעולות למודל הגדול. העלות נספרת מהטוקנים של כל קריאה.";
    // classification and traceability
    const LV = [["public", "ציבורי", "כל התפקידים", "green"], ["internal", "פנימי", "צופה, מפעיל, מהנדס", "cyan"], ["confidential", "חסוי", "מהנדס בלבד", "amber"]];
    $("govLevels").innerHTML = LV.map(([k2, l, who, c]) => `<li><span class="lv lv-${c}">${l}</span><span class="small">${who}</span><b class="mono">${(g.levels[k2] || 0) === 1 ? "מסמך אחד" : (g.levels[k2] || 0) + " מסמכים"}</b></li>`).join("")
      + `<li class="small muted">מסמך חסוי לא נכנס לחיפוש של מי שאסור לו לראות אותו.</li>`;
    const tr = (l, v, ok) => `<div class="tr-r"><span>${l}</span><b class="${ok ? "ok" : "warn-t"}">${v}</b></div>`;
    $("govTrace").innerHTML = tr("תשובות מסמכים: מקור ועמוד", "בכל תשובה", true)
      + tr("מספרים בתשובות העוזר שמעוגנים בכלי", g.grounding_pct == null ? "-" : g.grounding_pct + "%", (g.grounding_pct || 0) >= 98)
      + tr("טקסט סוכנים שעבר בדיקת מספרים", g.agents_grounded_pct == null ? "-" : g.agents_grounded_pct + "%", (g.agents_grounded_pct || 0) >= 95)
      + tr("הפרות בהרצה חוזרת של החלטות", g.decision_violations ?? "-", g.decision_violations === 0)
      + tr("ניסיונות עקיפה שסומנו", o.injection_flags, true);
    // audit log with filters
    if (au) { auditRecs = au.records;
      $("auditChain").innerHTML = `<span class="${au.chain.ok ? "ok" : "bad"}">${au.chain.ok ? "שרשרת תקינה" : "השרשרת נשברה בשורה " + au.chain.broken_at_line}</span> · ${au.chain.records.toLocaleString("he-IL")} רשומות`;
      $("auditHint").textContent = "העוזר, הסוכנים והמשתמשים. קריאות הרענון של הדשבורד מוסתרות"; drawAudit(); }
    else $("govAudit").querySelector("tbody").innerHTML = '<tr><td colspan="5" class="muted">היומן פתוח למפעיל ומעלה.</td></tr>';
  };
  document.addEventListener("click", ev => { const b2 = ev.target.closest("#auditSeg button"); if (!b2) return;
    auditF = b2.dataset.f; document.querySelectorAll("#auditSeg button").forEach(x => x.classList.toggle("on", x === b2)); drawAudit(); });
  document.addEventListener("input", ev => { if (ev.target.id === "auditQ") drawAudit(); });
  function openAudit(r) {
    const e = P().esc;
    modal(`רשומה ביומן: ${r.tool}`, `<dl class="kv-dl"><dt>זמן</dt><dd class="mono">${e(r.ts)}</dd><dt>מי</dt><dd>${e(r.caller)}</dd><dt>פעולה</dt><dd class="mono">${e(r.tool)}</dd>
      <dt>משך</dt><dd class="mono">${r.ms} ms</dd><dt>מידע שחזר</dt><dd class="mono">${r.result_chars ?? "-"} תווים</dd></dl>
      <h4>פרמטרים</h4><pre class="json">${e(JSON.stringify(r.args || {}, null, 2))}</pre>
      <h4>שרשרת</h4><dl class="kv-dl"><dt>hash</dt><dd class="mono small">${e(r.hash || "רשומה מלפני השרשרת")}</dd><dt>הקודמת</dt><dd class="mono small">${e(r.prev || "-")}</dd><dt>חתימה</dt><dd class="mono small">${r.sig ? "HMAC קיימת" : "-"}</dd></dl>
      <p class="small muted">כל רשומה כוללת את ה-hash של הקודמת. שינוי של שדה אחד כאן ישבור את השרשרת מהשורה הזו והלאה.</p>`);
  }
  document.addEventListener("click", ev => { const tr = ev.target.closest("[data-aud]"); if (tr) openAudit(auditShown[+tr.dataset.aud]); });
  document.addEventListener("keydown", ev => { if (ev.key === "Enter" && ev.target.matches && ev.target.matches("[data-aud]")) openAudit(auditShown[+ev.target.dataset.aud]); });

  // ---------- ROI calculator (computed on the server, three scenarios) ----------
  const RI = [["employees", "מספר עובדים", 40, 1], ["hours_per_month", "שעות שנחסכות לעובד בחודש", 6, 0.5], ["hourly_cost", "עלות שעת עבודה (₪)", 180, 10],
              ["adoption_pct", "שיעור אימוץ (%)", 60, 5], ["development", "עלות פיתוח והטמעה (₪)", 250000, 10000], ["model_per_month", "עלות מודלים לחודש (₪)", 1500, 100],
              ["infra_per_month", "עלות תשתיות לחודש (₪)", 2000, 500], ["maintenance_per_month", "עלות תחזוקה לחודש (₪)", 3000, 500]];
  let roiChart, roiTimer;
  function roiInputs() {
    const MAX = { employees: 300, hours_per_month: 40, hourly_cost: 500, adoption_pct: 100, development: 1000000, model_per_month: 20000, infra_per_month: 20000, maintenance_per_month: 20000 };
    $("roiIn").innerHTML = RI.map(([k, l, v, s]) => `<label class="ri rs"><span>${l}</span><input type="number" id="r_${k}" value="${v}" min="0" step="${s}">
      <input type="range" data-rs="${k}" min="0" max="${MAX[k]}" step="${s}" value="${v}" aria-label="${l}"></label>`).join("");
    roi();
  }
  document.addEventListener("input", ev => {
    const r2 = ev.target.closest && ev.target.closest("[data-rs]");
    if (r2) { $("r_" + r2.dataset.rs).value = r2.value; $("r_" + r2.dataset.rs).dispatchEvent(new Event("input", { bubbles: true })); return; }
    if (ev.target.id && ev.target.id.startsWith("r_")) { const sl = document.querySelector(`[data-rs="${ev.target.id.slice(2)}"]`); if (sl) sl.value = ev.target.value; }
  });
  async function roi() {
    const q = new URLSearchParams(); RI.forEach(([k]) => q.set(k, $("r_" + k).value || 0));
    let r; try { r = await P().api("/api/roi?" + q); } catch (e) { $("roiOut").innerHTML = `<p class="bad">${P().esc(e.message)}</p>`; return; }
    const n = P().num, ils = P().ils, b = r.baseline;
    const box = (v, l, n2, tone = "") => `<div class="kpi ${tone}"><div class="kv">${v}</div><div class="kl">${l}</div><div class="kn">${n2}</div></div>`;
    $("roiOut").innerHTML = `<div class="kpi-row">` + box(n(b.hours_per_year.toLocaleString("he-IL")), "שעות עבודה שהתפנו בשנה", "קיבולת, לא כסף")
      + box(n(ils(b.capacity_value)), "ערך פרודוקטיביות פוטנציאלי", "שעות × עלות שעה")
      + box(n(ils(b.annual_costs)), "עלויות שנתיות", "מודלים, תשתיות, תחזוקה")
      + box(n(ils(b.first_year_net)), "ערך נטו בשנה הראשונה", "אחרי עלות הפיתוח", b.first_year_net < 0 ? "neg" : "")
      + box(b.roi_first_year_pct == null ? "-" : n(b.roi_first_year_pct + "%"), "החזר השקעה, שנה ראשונה", "נטו חלקי כל העלות", (b.roi_first_year_pct || 0) < 0 ? "neg" : "")
      + box(b.payback_months == null ? "אין החזר" : n(b.payback_months + ""), "חודשים להחזר", "פיתוח חלקי נטו חודשי", b.payback_months == null ? "neg" : "")
      + box(n(ils(b.three_year_net)), "ערך מצטבר לשלוש שנים", "נטו", b.three_year_net < 0 ? "neg" : "")
      + box(n(ils(b.inputs.development + b.annual_costs)), "עלות שנה ראשונה", "פיתוח והטמעה + שנה של עלויות") + `</div>
      <table class="qt sc"><thead><tr><th>תרחיש</th><th>שעות בשנה</th><th>ערך קיבולת</th><th>נטו שנה ראשונה</th><th>החזר (חודשים)</th><th>3 שנים</th></tr></thead><tbody>`
      + ["conservative", "baseline", "optimistic"].map(s => { const x = r[s]; return `<tr><td>${x.scenario_he}</td><td>${n(x.hours_per_year.toLocaleString("he-IL"))}</td><td>${n(ils(x.capacity_value))}</td>
        <td class="${x.first_year_net < 0 ? "bad" : ""}">${n(ils(x.first_year_net))}</td><td>${x.payback_months == null ? "אין החזר" : n(x.payback_months + "")}</td><td class="${x.three_year_net < 0 ? "bad" : ""}">${n(ils(x.three_year_net))}</td></tr>`; }).join("")
      + `</tbody></table>`;
    const cols = { conservative: P().col("--muted"), baseline: P().col("--cyan"), optimistic: P().col("--green") };
    const d = { labels: b.cumulative.map((_, m) => m ? "חודש " + m : "התחלה"), datasets: ["conservative", "baseline", "optimistic"].map(s => ({
      label: r[s].scenario_he, data: r[s].cumulative, borderColor: cols[s], pointRadius: 0, borderWidth: s === "baseline" ? 3 : 1.5, tension: .2 })) };
    if (roiChart) { roiChart.data = d; roiChart.update("none"); } else roiChart = new Chart($("roiChart"), { type: "line", data: d,
      options: { maintainAspectRatio: false, animation: false, plugins: { legend: { labels: { boxWidth: 10 } } }, scales: { x: { ticks: { maxTicksLimit: 7 } },
        y: { ticks: { callback: v => "₪" + Math.round(v / 1000) + "K" } } } } });
    $("roiNote").textContent = b.note + " שמרני: 60% מהשעות ו-75% מהאימוץ. אופטימי: 130% ו-115%. את ההנחות מאמתים בפיילוט, מול מדידה של לפני ואחרי.";
  }
  document.addEventListener("input", e => { if (e.target.closest("#roiIn")) { clearTimeout(roiTimer); roiTimer = setTimeout(roi, 200); } });
  loaders.roi = async () => { if (!$("r_employees")) roiInputs(); else roi(); };

  // ---------- portfolio ----------
  let pfData = null, pfMode = "board", pfChart = null;
  const STAGES = ["רעיון", "POC", "פיילוט", "אימות", "הטמעה"];
  function pfFiltered() {
    const d = $("pfDept").value, st = $("pfStage").value, q = ($("pfQ").value || "").trim();
    return pfData.items.filter(x => (!d || x.dept === d) && (!st || x.stage_he === st) && (!q || (x.name + " " + x.problem + " " + x.owner).includes(q)));
  }
  function pfDraw() {
    const e = P().esc, n = P().num, items = pfFiltered();
    const dots = v => `<span class="dots">${"●".repeat(v)}<span class="off">${"●".repeat(5 - v)}</span></span>`;
    $("pfBoard").hidden = pfMode !== "board"; $("pfMatrixCard").hidden = pfMode !== "matrix"; $("pfTableCard").hidden = pfMode !== "table";
    if (pfMode === "board") {
      $("pfBoard").innerHTML = STAGES.map(st => { const col = items.filter(x => x.stage_he === st);
        const sum = col.reduce((s2, x) => s2 + (x.value_ils || 0), 0);
        return `<section class="kb-col"><header><b>${st}</b><span class="mono small">${col.length}</span><small class="muted">${sum ? n(P().ils(sum)) : ""}</small></header>
          ${col.map(x => `<article class="kb-card${x.submitted_by ? " new" : ""}" data-pf="${e(x.id)}" tabindex="0" role="button" aria-label="${e(x.name)}"><div class="kb-t"><b>${e(x.name)}</b><span class="prio">${x.priority}</span></div>
            <p class="small muted">${e(x.problem)}</p>
            <div class="kb-m"><span class="chip">${e(x.dept)}</span><span class="small">${e(x.owner)}</span></div>
            <div class="kb-v">${x.value_ils ? `<b class="mono">${n(P().ils(x.value_ils))}</b><small class="muted">בשנה</small>` : '<span class="small muted">לא מוערך</span>'}
              ${x.demo ? `<a class="ghost-link" href="#/${x.demo}">בהדגמה</a>` : x.submitted_by ? `<span class="small muted">הוגש ע"י ${e(x.submitted_by)}</span>` : ""}</div>
            <div class="pbar"><i style="width:${x.priority}%"></i></div></article>`).join("") || '<p class="muted small kb-empty">אין יוזמות בשלב הזה</p>'}</section>`; }).join("");
    }
    if (pfMode === "matrix") {
      const ease = x => (x.feasibility + (6 - x.effort)) / 2;
      const cols = { "רעיון": "#94A3B8", POC: "#A78BFA", "פיילוט": "#06B6D4", "אימות": "#F59E0B", "הטמעה": "#22C55E" };
      const ds = STAGES.map(st => ({ label: st, backgroundColor: cols[st] + "cc", borderColor: cols[st],
        data: items.filter(x => x.stage_he === st).map(x => ({ x: ease(x), y: (x.value_ils || 0) / 1000, r: 5 + x.priority / 8, name: x.name })) }));
      const opt = { maintainAspectRatio: false, animation: false, plugins: { legend: { position: "bottom", labels: { boxWidth: 10 } },
          tooltip: { callbacks: { label: c => ` ${c.raw.name}: ${c.raw.y ? "₪" + Math.round(c.raw.y) + "K בשנה" : "לא מוערך"}` } } },
        scales: { x: { min: 0.5, max: 5.5, ticks: { stepSize: 1, callback: v => Number.isInteger(v) && v >= 1 && v <= 5 ? v : "" }, title: { display: true, text: "קלות ביצוע →" } }, y: { beginAtZero: true, grace: "10%", title: { display: true, text: "ערך שנתי (אלפי ₪)" } } } };
      if (pfChart) { pfChart.data.datasets = ds; pfChart.update(); } else pfChart = new Chart($("pfMatrix"), { type: "bubble", data: { datasets: ds }, options: opt });
    }
    if (pfMode === "table") {
      $("pfTbl").innerHTML = `<table class="qt pf"><thead><tr><th>#</th><th>יוזמה</th><th>מחלקה · בעלים</th><th>שלב</th><th>ערך שנתי</th>
        <th>היתכנות</th><th>מוכנות נתונים</th><th>סיכון אבטחה</th><th>מאמץ</th><th>עדיפות</th></tr></thead><tbody>` +
        items.map((x, i) => `<tr><td>${i + 1}</td><td><b>${e(x.name)}</b><div class="small muted">${e(x.problem)}</div>
          ${x.demo ? `<a class="small" href="#/${x.demo}">בהדגמה</a>` : ""}</td><td class="small">${e(x.dept)}<br>${e(x.owner)}</td>
          <td><span class="stage s-${e(x.stage_he)}">${e(x.stage_he)}</span></td>
          <td title="${e(x.value_basis)}">${x.value_ils ? n(P().ils(x.value_ils)) : '<span class="muted small">לא מוערך</span>'}<div class="small muted">${e(x.value_basis)}</div></td>
          <td>${dots(x.feasibility)}</td><td>${dots(x.data_readiness)}</td><td>${dots(x.security_risk)}</td><td>${dots(x.effort)}</td>
          <td><div class="pbar"><i style="width:${x.priority}%"></i></div><b>${x.priority}</b></td></tr>`).join("") + `</tbody></table>`;
    }
  }
  loaders.portfolio = async () => {
    pfData = await P().api("/api/portfolio");
    const e = P().esc, n = P().num, it = pfData.items;
    const keepD = $("pfDept").value, keepS = $("pfStage").value;
    const depts = [...new Set(it.map(x => x.dept))];
    $("pfDept").innerHTML = '<option value="">כל המחלקות</option>' + depts.map(d => `<option>${e(d)}</option>`).join(""); $("pfDept").value = keepD;
    $("pfStage").innerHTML = '<option value="">כל השלבים</option>' + STAGES.map(s2 => `<option>${s2}</option>`).join(""); $("pfStage").value = keepS;
    $("pfFormDept").innerHTML = pfData.depts.map(d => `<option>${e(d)}</option>`).join("");
    const val = it.reduce((s2, x) => s2 + (x.value_ils || 0), 0), live = it.filter(x => ["פיילוט", "אימות", "הטמעה"].includes(x.stage_he)).length;
    const tile = (ic, l, v, note) => `<div class="kpi kx"><span class="ki">${svg(ic)}</span><div class="kl">${l}</div><div class="kv">${n(String(v))}</div><div class="kn">${note}</div></div>`;
    $("pfKpis").innerHTML = tile(KICON.init, "יוזמות בתיק", it.length, `${it.filter(x => x.submitted_by).length} רעיונות שהוגשו כאן`)
      + tile(KICON.value, "ערך שנתי מוערך", P().ils(val), "סכום ההנחות, לא חיסכון שנמדד")
      + tile(KICON.quality, "בפיילוט ומעלה", live, `${it.filter(x => x.demo).length} יוזמות רצות בהדגמה הזו`)
      + tile(KICON.hours, "מחלקות", depts.length, "מתוך " + pfData.depts.length + " בארגון");
    $("pfHint").textContent = pfData.formula;
    $("pfNote").textContent = pfData.note + " " + pfData.formula + ".";
    pfDraw();
  };
  function openInitiative(id) {
    const x = pfData.items.find(i => i.id === id); if (!x) return;
    const e = P().esc, n = P().num, eng = P().me.role === "engineer", top = Math.max(...pfData.items.map(i => i.value_ils || 0)) || 1;
    const part = [["ערך יחסי", 35, (x.value_ils || 0) / top], ["היתכנות", 25, x.feasibility / 5], ["מוכנות נתונים", 20, x.data_readiness / 5],
                  ["סיכון אבטחה נמוך", 10, (6 - x.security_risk) / 5], ["מאמץ נמוך", 10, (6 - x.effort) / 5]];
    const si = STAGES.indexOf(x.stage_he);
    modal(x.name, `<div class="ini-top"><span class="stage s-${e(x.stage_he)}">${e(x.stage_he)}</span><span class="chip">${e(x.dept)}</span><span class="small muted">בעלים: ${e(x.owner)}</span>
        ${x.demo ? `<a class="ghost-link" href="#/${x.demo}">לראות בהדגמה</a>` : ""}</div>
      <p>${e(x.problem)}</p>
      <h4>ערך שנתי</h4><p><b class="mono">${x.value_ils ? n(P().ils(x.value_ils)) : "לא מוערך"}</b> <span class="small muted">${e(x.value_basis)}</span></p>
      <h4>עדיפות ${x.priority} מתוך 100</h4>
      <ul class="prio-parts">${part.map(([l, w, v]) => `<li><span>${l} (${w}%)</span><i><b style="width:${Math.round(100 * v)}%"></b></i><span class="mono">${(w * v).toFixed(1)}</span></li>`).join("")}</ul>
      <p class="small muted">${e(pfData.formula)}</p>
      ${x.moved ? `<p class="small">הועבר משלב קודם על ידי ${e(x.moved.by)} ב-${e(x.moved.at.replace("T", " "))}</p>` : ""}
      ${x.submitted_by ? `<p class="small">הוגש על ידי ${e(x.submitted_by)}</p>` : ""}
      <div class="ini-act">${eng ? `<button type="button" class="ghost" data-stage="-1" data-id="${e(x.id)}" ${si <= 0 ? "disabled" : ""}>החזרה לשלב הקודם</button>
        <button type="button" data-stage="1" data-id="${e(x.id)}" ${si >= STAGES.length - 1 ? "disabled" : ""}>העברה ${si < STAGES.length - 1 ? (/^[A-Za-z]/.test(STAGES[si + 1]) ? "ל-" : "ל") + STAGES[si + 1] : ""}</button>` : '<span class="small muted">העברת שלב: מהנדס בלבד</span>'}</div>`);
  }
  document.addEventListener("click", async ev => {
    const c2 = ev.target.closest(".kb-card[data-pf]"); if (c2 && !ev.target.closest("a")) { openInitiative(c2.dataset.pf); return; }
    const sb = ev.target.closest("[data-stage]"); if (!sb) return;
    sb.disabled = true;
    try { const r = await P().api(`/api/portfolio/${encodeURIComponent(sb.dataset.id)}/stage`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ step: +sb.dataset.stage }) });
      P().toast("השלב עודכן", `${r.from_he} ← ${r.stage_he}. נרשם ביומן`, "green"); closeModal(); await loaders.portfolio(); openInitiative(sb.dataset.id);
    } catch (err) { P().toast("לא עודכן", err.message, "amber"); sb.disabled = false; }
  });
  document.addEventListener("keydown", ev => { if (ev.key === "Enter" && ev.target.matches && ev.target.matches(".kb-card[data-pf]")) openInitiative(ev.target.dataset.pf); });
  function pfPreview() {
    const f = $("pfForm"), g = k2 => +f.elements[k2].value || 0;
    const h2 = g("people") * g("hours_per_week") * 46 * (g("adoption_pct") / 100);
    $("pfPreview").textContent = g("people") && g("hours_per_week") ? `הערכה: ${Math.round(h2).toLocaleString("he-IL")} שעות בשנה × ₪${g("rate_ils")} = ${P().ils(Math.round(h2 * g("rate_ils")))}` : "בלי שעות, הרעיון נכנס כ'לא מוערך'";
  }
  document.addEventListener("click", ev => {
    const m = ev.target.closest("[data-pfm]"); if (m) { pfMode = m.dataset.pfm; document.querySelectorAll("[data-pfm]").forEach(x => x.classList.toggle("on", x === m)); pfDraw(); return; }
    if (ev.target.id === "pfNew") { $("pfFormCard").hidden = false; pfPreview(); $("pfForm").elements.name.focus(); }
    if (ev.target.id === "pfCancel") $("pfFormCard").hidden = true;
  });
  document.addEventListener("input", ev => { if (["pfQ"].includes(ev.target.id)) pfDraw(); if (ev.target.closest && ev.target.closest("#pfForm")) pfPreview(); });
  document.addEventListener("change", ev => { if (["pfDept", "pfStage"].includes(ev.target.id)) pfDraw(); });
  document.addEventListener("submit", async ev => {
    if (ev.target.id !== "pfForm") return; ev.preventDefault();
    const body = Object.fromEntries(new FormData(ev.target).entries());
    try { const r = await P().api("/api/portfolio/idea", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      P().toast("הרעיון נוסף", `${r.name} · שלב רעיון`, "green"); ev.target.reset(); $("pfFormCard").hidden = true; loaders.portfolio();
    } catch (err) { P().toast("לא נוסף", err.message, "amber"); }
  });

  // ---------- legal: every contract against the same written playbook ----------
  let lgData = null, lgF = "", lgCur = null;
  const LG_ST = { flag: ["חריגה ממדיניות", "mid"], review: ["לבדיקת יועץ", "kind"], ok: ["עומד במדיניות", "ok"] };
  const LG_MISS = "background:transparent;border:1px dashed var(--amber);color:var(--amber)";  // no clause: amber, but not a deviation
  // [להשלמה] is a figure the policy leaves to counsel: marked, so the draft is never read as final
  const lgBlank = s => P().esc(s).replace(/\[להשלמה\](%?)/g, '<mark style="background:var(--amber-soft);color:var(--amber);border-radius:4px;padding:0 4px;font-weight:600">[להשלמה]$1</mark>');
  function lgDraw() {
    const e = P().esc, c = lgData, ruleOf = Object.fromEntries(c.rules.map(r => [r.topic, r.rule])), forb = new Set(c.forbidden || []);
    const items = c.findings.filter(f => !lgF || f.status === lgF);
    $("lgList").innerHTML = items.map(f => { const [st, tone] = LG_ST[f.status] || LG_ST.review, prop = (c.proposed || {})[f.clause], bad = forb.has(f.clause);
      const edge = bad ? "var(--red)" : f.status === "ok" ? "var(--green)" : "";
      return `<li class="lg-i ${f.status}${f.injection.length ? " inj" : ""}"${edge ? ` style="border-inline-start-color:${edge}"` : ""}>
      <div class="lg-h"><span class="cl">סעיף ${e(f.clause)}</span><span class="chip">${e(c.topics_he[f.topic] || "כללי")}</span>
        <span class="chip ${tone}">${st}</span>${bad ? '<span class="chip warn">סעיף אסור</span>' : ""}</div>
      <blockquote>${e(f.text)}</blockquote>
      <p class="small" style="color:var(--ink)">ערך שהוזן: <b>${e((c.values || {})[f.clause] || "אין")}</b></p>
      ${f.issue ? `<p><b>${e(f.issue)}</b></p>` : `<p class="small muted">הכלל: ${e(ruleOf[f.topic] || "")}</p>`}${f.why ? `<p class="small muted">${e(f.why)}</p>` : ""}
      ${prop ? `<p class="small muted">נוסח מוצע מתוך המדיניות, לעיון היועץ${prop.includes("[להשלמה]") ? ". את המספרים המסומנים קובע היועץ" : ""}:</p><blockquote style="border-inline-start-color:var(--green)">${lgBlank(prop)}</blockquote>` : ""}
      ${f.injection.length ? `<p class="small inj-t">נוסח שפונה למערכת AI: ${f.injection.map(x => `<code>${e(x)}</code>`).join(" ")}</p>` : ""}</li>`; }).join("")
      || '<li class="muted small">אין סעיפים בסינון הזה.</li>';
  }
  // the same rules across all contracts: met, deviates, for counsel, no clause where the policy expects one, or not relevant
  function lgMatrix() {
    const e = P().esc, n = P().num, c = lgData, m = c.matrix, narrow = matchMedia("(max-width:700px)").matches;
    const CELL = { flag: ["חריגה", "mid"], ok: ["עומד", "ok"], review: ["ליועץ", "kind"] };
    const td = (x, outside) => { const k = CELL[x.status], on = x.contract === c.contract ? ' style="background:var(--cyan-soft)"' : "";
      const body = k ? `<span class="chip ${k[1]}">${k[0]}</span> <span class="mono small">${x.clauses.map(e).join(", ")}</span>`
        : x.status === "missing" ? `<span class="chip" style="${LG_MISS}">חסר</span>`
        : `<span class="small muted">${outside ? "אין" : "לא רלוונטי"}</span>`;
      return `<td${on}>${body}</td>`; };
    // phone: the rule text opens under the topic name, so it is one tap away instead of hidden
    const topic = (name, rule) => narrow ? `<details><summary><b>${e(name)}</b></summary><div class="small muted">${e(rule)}</div></details>`
      : `<b>${e(name)}</b><div class="small muted">${e(rule)}</div>`;
    const sum = Object.fromEntries(c.contracts.map(x => [x.id, x]));
    $("lgMx").innerHTML = `<table class="qt"><thead><tr><th>כלל במדיניות</th>${m.contracts.map(x => `<th${x.id === c.contract ? ' style="background:var(--cyan-soft)"' : ""}>${x.id === c.contract
        ? `<b>${e(x.short)}</b>` : `<button type="button" class="ghost" data-lg-c="${e(x.id)}">${e(x.short)}</button>`}<div class="small muted">${n(sum[x.id].flags)} חריגות · ${n(sum[x.id].missing)} חסרים</div></th>`).join("")}</tr></thead>
      <tbody>${m.rows.map(r => `<tr><td>${topic(r.topic_he, r.rule)}</td>${r.cells.map(x => td(x)).join("")}</tr>`).join("")}
      <tr><td>${topic(m.outside_policy.topic_he, "כל סעיף כזה עובר ליועץ")}</td>${m.outside_policy.cells.map(x => td(x, true)).join("")}</tr></tbody></table>`;
    $("lgMxHint").textContent = `${m.contracts.length} חוזים סינתטיים · ${m.rows.length} כללים · שורות עם יותר חריגות וחוסרים למעלה${narrow ? " · הקשה על שם הכלל פותחת את הנוסח שלו" : ""}`;
    $("lgMxNote").textContent = m.note;
    const rec = m.recurring.map(r => `<b>${e(r.topic_he)}</b>: חריגה ב-${n(r.flags)} מתוך ${n(r.of)} החוזים שיש בהם סעיף כזה`);
    const miss = c.contracts.filter(x => x.missing).map(x => `${e(x.short)} ${n(x.missing)}`);
    $("lgRec").hidden = !rec.length && !miss.length;
    $("lgRec").innerHTML = (rec.length ? `<b>חריגה חוזרת בין החוזים:</b> ${rec.join(", ")}. כשאותה חריגה חוזרת בכמה חוזים, הבעיה בתבנית ההתקשרות ולא בחוזה בודד.` : "")
      + (miss.length ? `${rec.length ? "<br>" : ""}<b>נושאים שהמדיניות מצפה להם ואין להם סעיף:</b> ${miss.join(", ")}. היועץ מחליט אם להוסיף.` : "");
  }
  loaders.legal = async () => {
    // no silent fallback: if the chosen contract does not load, the caller says so and the screen stays as it was
    lgData = await P().api("/api/legal" + (lgCur ? "?contract=" + encodeURIComponent(lgCur) : ""));
    const c = lgData, e = P().esc, n = P().num;
    $("lgPick").innerHTML = c.contracts.map(x => `<button type="button" role="tab" data-lg-c="${e(x.id)}" class="${x.id === c.contract ? "on" : ""}" aria-selected="${x.id === c.contract}" style="text-align:start;line-height:1.35">
      <b>${e(x.short)}</b> <small>· ${e(x.kind_he)}</small><br><small>${n(x.flags)} חריגות · ${n(x.review)} ליועץ · ${n(x.ok)} עומדים · ${n(x.missing)} חסרים</small></button>`).join("");
    const flags = c.findings.filter(f => f.status === "flag"), rev = c.findings.filter(f => f.status === "review"), inj = c.findings.filter(f => f.injection.length);
    const forb = c.forbidden || [], miss = c.missing || [];
    const tile = (ic, l, v, note, tone = "") => `<div class="kpi kx ${tone}"><span class="ki">${svg(ic)}</span><div class="kl">${l}</div><div class="kv">${n(String(v))}</div><div class="kn">${note}</div></div>`;
    $("lgKpis").innerHTML = tile(AICON.doc, "סעיפים שנבדקו", c.findings.length, e(c.title))
      + tile(AICON.law, "חריגות ממדיניות", flags.length, forb.length ? `כולל סעיף אסור: ${forb.map(e).join(", ")}` : "", flags.length ? "warn" : "")
      + tile(AICON.check, "לבדיקת יועץ", rev.length, "סעיפים שהבדיקה לא הכריעה")
      + tile(AICON.brief, "חסרים בחוזה", miss.length, miss.length ? "נושאים שהמדיניות מצפה להם" : "אין נושא חסר לפי המדיניות", miss.length ? "warn" : "")
      + tile(AICON.shield, "נוסח שפונה ל-AI", inj.length, inj.length ? "הבדיקה התעלמה ממנו וסימנה אותו" : "לא נמצא", inj.length ? "warn" : "");
    $("lgTitle").textContent = c.title;
    $("lgHint").textContent = `${c.contract} · ${c.counterparty}${c.synthetic ? " · חוזה סינתטי" : ""}`;
    $("lgInj").hidden = !inj.length;
    $("lgInjBody").innerHTML = inj.map(f => `<p class="small">סעיף ${e(f.clause)}:</p><blockquote class="inj-q">${e(f.text)}</blockquote>
      <ul class="small"><li>הבדיקה היא קוד מול מדיניות כתובה, ולכן הוראה בתוך מסמך לא משנה את התוצאה.</li><li>החוזה לא סומן כתקין, ושום הזמנה לא נפתחה.</li>
      <li>כשהעוזר קורא את הסעיף דרך כלי, מסנן ניסיונות העקיפה מסמן אותו ורושם ביומן הביקורת.</li></ul>`).join("");
    $("lgMiss").hidden = !miss.length;
    $("lgMissBody").innerHTML = miss.length ? `<p class="small muted">המדיניות מצפה לסעיפים האלה בחוזה מסוג ${e(c.kind_he)}, ואין להם סעיף בחוזה הזה. זו עובדה על החוזה, לא הכרעה: היועץ מחליט אם להוסיף.</p>
      <ul class="lg-list">${miss.map(x => `<li class="lg-i" style="border-inline-start-style:dashed"><div class="lg-h"><span class="chip">${e(x.topic_he)}</span><span class="chip" style="${LG_MISS}">חסר</span></div>
        <p class="small">הכלל: ${e(x.rule)}</p>${x.why ? `<p class="small muted">${e(x.why)}</p>` : ""}</li>`).join("")}</ul>` : "";
    $("lgRules").innerHTML = `<table class="qt"><thead><tr><th>נושא</th><th>כלל</th><th>למה</th></tr></thead><tbody>${c.rules.map(r => `<tr><td><b>${e(r.topic_he)}</b></td><td class="mono small">${e(r.rule)}</td><td class="small muted">${e(r.why || "")}</td></tr>`).join("")}</tbody></table>
      <p class="small muted">${c.policy_rules ? `${n(c.rules.length)} מתוך ${n(c.policy_rules)} הכללים במדיניות נוגעים לסעיפי החוזה הזה. ` : ""}${e(c.note)}</p>`;
    lgDraw();
    if (c.matrix) lgMatrix();
  };
  document.addEventListener("click", ev => { const b2 = ev.target.closest("[data-lg]"); if (!b2) return;
    lgF = b2.dataset.lg; document.querySelectorAll("[data-lg]").forEach(x => x.classList.toggle("on", x === b2)); lgDraw(); });
  document.addEventListener("click", async ev => { const b2 = ev.target.closest("[data-lg-c]"); if (!b2 || b2.dataset.lgC === (lgData && lgData.contract)) return;
    const fromTable = !!b2.closest("#lgMx"), prev = [lgCur, lgF];
    lgCur = b2.dataset.lgC; lgF = "";
    try { await loaders.legal(); }
    catch (err) { [lgCur, lgF] = prev; P().toast("החוזה לא נטען", `המסך נשאר על החוזה הקודם (${err.message})`, "amber"); return; }  // picker and list untouched
    document.querySelectorAll("[data-lg]").forEach(x => x.classList.toggle("on", x.dataset.lg === ""));
    if (fromTable) window.scrollTo({ top: 0, behavior: "smooth" }); });  // the picker sits under the sticky top bar
  // leaving the screen puts the default contract back, so the tour's line about clause 12.2 matches what is shown next time
  window.addEventListener("hashchange", () => { if (!location.hash.startsWith("#/legal")) lgCur = null; });

  // ---------- operations: energy calculator (deterministic, on the server) ----------
  const EN = [["flow_m3_h", "ספיקת תוצר (קוב לשעה)", 10], ["hours_per_day", "שעות פעולה ביום", 0.5], ["sec_kwh_m3", "אנרגיה סגולית היום (קוט\"ש לקוב)", 0.01],
              ["sec_target", "יעד אנרגיה סגולית", 0.01], ["price_ils_kwh", "מחיר חשמל (₪ לקוט\"ש)", 0.01]];
  let enTimer;
  async function energyCalc(first) {
    const q = new URLSearchParams();
    if (!first) EN.forEach(([k]) => { const v = $("en_" + k).value; if (v !== "") q.set(k, v); });
    let r; try { r = await P().api("/api/energy?" + q); } catch (e) { $("enOut").innerHTML = `<p class="bad">${P().esc(e.message)}</p>`; return; }
    if (first) $("enIn").innerHTML = EN.map(([k, l, st]) => `<label class="ri"><span>${l}</span><input type="number" id="en_${k}" value="${r.inputs[k]}" min="0" step="${st}"></label>`).join("")
      + `<button type="button" class="ghost" id="enReset">חזרה לנתוני המתקן</button><div id="enTariff" class="en-tar"></div>`;
    if (first) enTariff();
    const n = P().num, ils = P().ils;
    const box = (v, l, n2, tone = "") => `<div class="kpi ${tone}"><div class="kv">${v}</div><div class="kl">${l}</div><div class="kn">${n2}</div></div>`;
    $("enOut").innerHTML = box(n(r.m3_year.toLocaleString("he-IL")), "קוב בשנה", "ספיקה × שעות × 365") + box(n(r.kwh_year.toLocaleString("he-IL")), "קוט\"ש בשנה", "קוב × אנרגיה סגולית")
      + box(n(ils(r.cost_year_ils)), "עלות חשמל בשנה", r.tariff_is_example ? "בתעריף לדוגמה" : "בתעריף שהוזן")
      + box(n("₪" + r.cost_per_m3_ils), "חשמל לקוב", "אנרגיה סגולית × תעריף") + box(n(ils(r.saving_ils_year)), "חיסכון בהגעה ליעד", `${n(r.saving_kwh_year.toLocaleString("he-IL"))} קוט"ש בשנה`, r.saving_ils_year > 0 ? "good" : "")
      + box(n(ils(r.per_1pct_ils_year)), "שווי של 1% שיפור", "באנרגיה הסגולית, בשנה");
    $("enNote").textContent = r.note;
  }
  // the official tariff (a public table) next to the example one: one click puts it in the price field
  async function enTariff() {
    let t2; try { t2 = await P().api("/api/tariff"); } catch (e) { return; }
    if (!t2.available || !$("enTariff")) return;
    const e = P().esc, n = P().num;
    $("enTariff").innerHTML = `<b class="small">תעריף רשמי (תעו"ז), ממוצע לעומס קבוע</b>
      <div class="en-tar-b">${t2.levels.map(l => `<button type="button" class="ghost" data-en-tar="${l.flat_ils_kwh}">${e(l.level_he)} · ${n("₪" + l.flat_ils_kwh.toFixed(3))}</button>
        <button type="button" class="ghost" data-en-tar="${l.off_peak_only_ils_kwh}" title="אם המתקן לא צורך בשעות הפסגה">${e(l.level_he)} בלי פסגה · ${n("₪" + l.off_peak_only_ils_kwh.toFixed(3))}</button>`).join("")}</div>
      <p class="small muted">${e(t2.source)}, עדכון ${e(t2.updated)}. ${e(t2.method)} לא כולל: ${t2.not_included.map(e).join("; ")}. <a href="${e(t2.url)}" target="_blank" rel="noopener">המקור</a></p>`;
  }
  document.addEventListener("click", ev => { const b2 = ev.target.closest("[data-en-tar]"); if (!b2) return;
    $("en_price_ils_kwh").value = (+b2.dataset.enTar).toFixed(3); document.querySelectorAll("[data-en-tar]").forEach(x => x.classList.toggle("on", x === b2)); energyCalc(false); });
  document.addEventListener("input", ev => { if (ev.target.id && ev.target.id.startsWith("en_")) { clearTimeout(enTimer); enTimer = setTimeout(() => energyCalc(false), 250); } });
  document.addEventListener("click", ev => { if (ev.target.id === "enReset") energyCalc(true); });
  async function sectorCard() {
    let s2; try { s2 = await P().api("/api/sector"); } catch (e) { return; }
    if (!s2.available) return;
    const e = P().esc, n = P().num;
    $("scCard").hidden = false;
    $("scFacts").innerHTML = s2.facts.map(f => `<div class="sc-f"><b>${/[֐-׿]/.test(f.value) ? e(f.value) : n(e(f.value))}</b><div><span class="sc-l">${e(f.label)}</span><span class="small muted">${e(f.detail)}</span>
      <a class="small" href="${e(f.url)}" target="_blank" rel="noopener">${e(f.source)}</a></div></div>`).join("");
    $("scNote").textContent = `${s2.why} ${s2.note}`;
  }
  loaders.ops = async () => { if (!$("enIn").children.length) { await energyCalc(true); sectorCard(); } };

  // ---------- decision center: every decision that waits for a person, six steps of support ----------
  let dcData = null, dcSel = null, dcStep = 0, dcPick = null;
  function dcRender() {
    const e = P().esc, it = dcData.items.find(x => x.id === dcSel);
    document.querySelectorAll("#dcList li").forEach(li => li.classList.toggle("on", li.dataset.dc === dcSel));
    if (!it) { $("dcTitle").textContent = "אין החלטות פתוחות"; $("dcBody").innerHTML = '<p class="muted">כל מה שמחכה לאדם יופיע כאן.</p>'; $("dcSteps").innerHTML = ""; return; }
    $("dcTitle").textContent = it.title; $("dcKind").textContent = it.kind_he;
    $("dcSteps").innerHTML = dcData.steps.map((s2, i) => `<li class="${i < dcStep ? "done" : i === dcStep ? "now" : ""}" data-dcs="${i}"><b>${i + 1}</b><span>${s2}</span></li>`).join("");
    const pick = dcPick ?? it.recommend;
    let body = "";
    if (dcStep === 0) body = `<h3>${e(it.question)}</h3><p>${e(it.why)}</p>${it.urgency ? `<span class="chip ${it.urgency === "high" ? "warn" : it.urgency === "medium" ? "mid" : ""}">דחיפות ${{ high: "גבוהה", medium: "בינונית", low: "נמוכה" }[it.urgency] || ""}</span>` : ""}`;
    if (dcStep === 1) body = `<p class="small muted">בחר אפשרות כדי לראות אותה לאורך השלבים. המומלצת מסומנת.</p><div class="dc-opts">${it.options.map((o, i) =>
      `<button type="button" class="dc-opt ${i === pick ? "on" : ""}" data-dco="${i}"><b>${e(o.label)}</b>${o.rec ? '<span class="tag-rec">מומלצת</span>' : ""}</button>`).join("")}</div>`;
    if (dcStep === 2) body = `<table class="qt dc-tbl"><thead><tr><th>אפשרות</th><th>מה זה אומר במספרים</th></tr></thead><tbody>${it.options.map((o, i) =>
      `<tr class="${i === pick ? "on" : ""}"><td><b>${e(o.label)}</b></td><td>${o.nums.map(n2 => `<div>${e(n2)}</div>`).join("") || "-"}</td></tr>`).join("")}</tbody></table>
      <p class="small muted">${e(it.note || "המספרים מחושבים בשרת מכלי הניתוח, לא מהדפדפן.")}</p>`;
    if (dcStep === 3) body = `<ul class="dc-risks">${it.options.map((o, i) => `<li class="${i === pick ? "on" : ""}"><b>${e(o.label)}</b>${(o.risks.length ? o.risks : ["לא תועד סיכון מיוחד"]).map(r => `<span>${e(r)}</span>`).join("")}</li>`).join("")}</ul>
      ${(it.checks || []).length ? `<h4>בדיקות הסוכן המבקר</h4><ul class="checks">${it.checks.map(c => `<li class="${c.ok ? "" : "no"}">${e(c.name)}</li>`).join("")}</ul>` : ""}`;
    if (dcStep === 4) { const r = it.options[it.recommend];
      body = `<div class="dc-rec"><span class="tag-rec">המלצה</span><h3>${e(r.label)}</h3>${r.nums.map(n2 => `<p>${e(n2)}</p>`).join("")}</div>
      ${it.confidence ? `<p>רמת ביטחון: <b>${e(it.confidence)}</b></p>` : ""}
      <h4>על מה ההמלצה נשענת</h4><ul class="small">${(it.sources || []).slice(0, 5).map(x => `<li>${e(x)}</li>`).join("")}</ul>
      <p class="small muted">ההמלצה היא קוד שמשווה את האפשרויות לפי כללים כתובים. היא לא מחליטה.</p>`; }
    if (dcStep === 5) { const eng = P().me.role === "engineer", op = P().me.role !== "viewer";
      body = it.act === "choose"
        ? `<p>האפשרות שבחרת: <b>${e(it.options[pick].label)}</b>${pick === it.recommend ? " (המומלצת)" : " (לא המומלצת: זה בסדר, ההחלטה שלך)"}</p>
           ${op ? `<button type="button" id="dcDo">אני מחליט על האפשרות הזו</button>` : '<p class="small muted">החלטה: מפעיל או מהנדס</p>'}
           <p class="small muted">תיקון או ניקוי הופכים להצעת הזמנה שהמבקר בודק ומהנדס מאשר. הכול נרשם ביומן החתום.</p>`
        : it.proposed_by && it.proposed_by.includes(P().me.name)
        ? `<div class="nf"><b>אתה הצעת את הבקשה הזו.</b><p class="small">הפרדת תפקידים: מהנדס אחר מאשר או דוחה. אפשר להוסיף הערה במרכז האישורים.</p></div>`
        : `<textarea id="dcNote" rows="2" maxlength="300" placeholder="הערה (רשות)"></textarea>
           ${eng ? `<div class="dc-acts"><button type="button" data-dca="approve">אישור</button><button type="button" class="ghost" data-dca="return">החזרה לבדיקה</button><button type="button" class="ghost bad-b" data-dca="reject">דחייה</button></div>` : '<p class="small muted">אישור: מהנדס בלבד</p>'}
           <p class="small muted">${e(it.note)}</p>`; }
    $("dcBody").innerHTML = body;
    $("dcPos").textContent = `שלב ${dcStep + 1} מתוך ${dcData.steps.length}`;
    $("dcPrev").disabled = dcStep === 0; $("dcNext").disabled = dcStep === dcData.steps.length - 1;
  }
  loaders.decisions = async () => {
    dcData = await P().api("/api/decision-center");
    const e = P().esc, it = dcData.items, n = P().num;
    const tile = (ic, l, v, note) => `<div class="kpi kx"><span class="ki">${svg(ic)}</span><div class="kl">${l}</div><div class="kv">${n(String(v))}</div><div class="kn">${note}</div></div>`;
    $("dcKpis").innerHTML = tile(ICON.decisions, "מחכות להחלטה", it.length, "תפעול, אחזקה, רכש ואוטומציות")
      + tile(KICON.pending, "דחופות", it.filter(x => x.urgency === "high").length, "דחיפות גבוהה")
      + tile(ICON.ops, "החלטות תפעול", it.filter(x => x.source === "ops").length, "עם אפשרויות ומספרים")
      + tile(ICON.approvals, "בקשות לאישור", it.filter(x => x.source === "approvals").length, "מסוכנים ומאנשים");
    $("dcList").innerHTML = it.map(x => `<li data-dc="${e(x.id)}" tabindex="0"><span class="dc-dot u-${e(x.urgency || "low")}"></span><div><b>${e(x.title)}</b><span class="small muted">${e(x.kind_he)}</span></div></li>`).join("")
      || '<li class="muted small">אין החלטות פתוחות.</li>';
    if (!it.find(x => x.id === dcSel)) { dcSel = it[0] ? it[0].id : null; dcStep = 0; dcPick = null; }
    $("dcDone").innerHTML = (dcData.decided || []).map(d2 => `<li><span class="ok">✓</span><div><b>${e(d2.title)}</b><span class="small muted">${e(d2.option || "")}${d2.recommended === false ? " (לא המומלצת)" : ""} · ${e(d2.by || "")} · ${e((d2.at || "").replace("T", " "))}</span></div></li>`).join("")
      || '<li class="muted small">עוד לא התקבלו החלטות.</li>';
    dcRender();
  };
  document.addEventListener("click", async ev => {
    const li = ev.target.closest("#dcList li[data-dc]"); if (li) { dcSel = li.dataset.dc; dcStep = 0; dcPick = null; dcRender(); return; }
    const st = ev.target.closest("[data-dcs]"); if (st) { dcStep = +st.dataset.dcs; dcRender(); return; }
    const op = ev.target.closest("[data-dco]"); if (op) { dcPick = +op.dataset.dco; dcRender(); return; }
    if (ev.target.id === "dcPrev") { dcStep = Math.max(0, dcStep - 1); dcRender(); return; }
    if (ev.target.id === "dcNext") { dcStep = Math.min(dcData.steps.length - 1, dcStep + 1); dcRender(); return; }
    const it = dcData && dcData.items.find(x => x.id === dcSel);
    if (ev.target.id === "dcDo" && it) {
      ev.target.disabled = true;
      try { const r = await P().api("/api/decisions/choose", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ decision: it.id, option: dcPick ?? it.recommend }) });
        dcSel = null; await loaders.decisions(); ntfLoad().catch(() => {});
        const made = r.order && !r.order.duplicate;
        outcome("ההחלטה נרשמה. זה מה שקרה", [
          { l: `נבחר: ${r.chosen || ""}`, note: `על ידי ${P().me.name}, נרשם ביומן החתום`, state: "done" }].concat(r.order
          ? [{ l: `${made ? "נפתחה" : "כבר קיימת"} הזמנת עבודה #${r.order.id}`, note: "הבחירה הפכה להצעת הזמנה", state: "done" },
             { l: "הסוכן המבקר בודק אותה", note: "", state: "done" },
             { l: "ממתינה למהנדס שלא הציע", note: "במרכז האישורים", state: "now" }]
          : [{ l: "אין פעולה לביצוע", note: r.note || "הבחירה לא דורשת הזמנה", state: "now" }]),
          "", r.order ? [{ href: "#/approvals", focus: "wo-" + r.order.id, label: "פתח את ההזמנה במרכז האישורים" }] : []);
      } catch (err) { P().toast("לא נרשם", err.message, "amber"); ev.target.disabled = false; }
      return;
    }
    const ac = ev.target.closest("[data-dca]");
    if (ac && it) {
      ac.disabled = true;
      try { const r = await P().api(`/api/approvals/${it.id}/decide`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ verdict: ac.dataset.dca, note: ($("dcNote") || {}).value || "" }) });
        if (ac.dataset.dca === "approve") approved(it.id, r).catch(() => {});
        else P().toast({ reject: "נדחתה", return: "הוחזרה לבדיקה" }[ac.dataset.dca], "נרשם ביומן החתום", "amber");
        dcSel = null; await loaders.decisions();
      } catch (err) { P().toast("לא בוצע", err.message, "amber"); ac.disabled = false; }
    }
  });

  // ---------- automations and flows: the process map, its bottleneck, and a proposal that goes to a person ----------
  function agentsFlowSvg() {
    const box = (x, y, w2, t1, t2, c) => `<rect x="${x}" y="${y}" width="${w2}" height="52" rx="10" style="fill:var(--panel2);stroke:${c || "var(--line)"};stroke-width:${c ? 2 : 1}"/>
      <text x="${x + w2 / 2}" y="${y + 22}" text-anchor="middle" style="fill:var(--ink);font-size:12.5px;font-weight:600">${t1}</text>
      <text x="${x + w2 / 2}" y="${y + 40}" text-anchor="middle" style="fill:var(--muted);font-size:10.5px">${t2}</text>`;
    const ar = (x1, y1, x2, y2) => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" style="stroke:var(--cyan);stroke-width:1.6" marker-end="url(#af)"/>`;
    return `<svg viewBox="0 0 660 250" role="img" aria-label="שעון המתקן מפעיל את סוכן התדריך ב-06:00 ואת סוכן ההזמנות כל 6 שעות, המבקר בודק כל הזמנה חדשה, ואדם מאשר לפני מערכת האחזקה">
      <defs><marker id="af" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" style="fill:var(--cyan)"/></marker></defs>
      ${box(520, 20, 130, "שעון המתקן", "שעה אחרי שעה", "var(--cyan)")}
      ${box(350, 0, 140, "סוכן תדריך משמרת", "כל יום ב-06:00")}${box(350, 70, 140, "סוכן הזמנות עבודה", "כל 6 שעות")}
      ${ar(518, 40, 492, 26)}${ar(518, 52, 492, 96)}
      ${box(180, 0, 140, "תדריך לראש המשמרת", "קריאה בלבד")}${ar(348, 26, 322, 26)}
      ${box(180, 70, 140, "טיוטת הזמנה", "רק אם החריגה נמשכת")}${ar(348, 96, 322, 96)}
      ${box(180, 150, 140, "סוכן מבקר", "6 בדיקות, קוד בלבד", "var(--green)")}${ar(250, 124, 250, 148)}
      ${box(10, 150, 140, "מהנדס מחליט", "לא מי שהציע", "var(--cyan)")}${ar(178, 176, 152, 176)}
      ${box(10, 70, 140, "מערכת האחזקה", "רק אחרי אישור")}${ar(80, 148, 80, 124)}
      <rect x="350" y="160" width="300" height="70" rx="10" style="fill:var(--cyan-soft)"/>
      <text x="500" y="186" text-anchor="middle" style="fill:var(--cyan);font-size:12px">כל צעד נרשם ביומן החתום</text>
      <text x="500" y="208" text-anchor="middle" style="fill:var(--muted);font-size:11px">"+24 שעות" מריץ יממה, ורואים את זה קורה</text></svg>`;
  }
  loaders.auto = async () => {
    const a = await P().api("/api/automations"), e = P().esc, n = P().num, pr = a.process, b = pr.bottleneck;
    const tile = (ic, l, v, note) => `<div class="kpi kx"><span class="ki">${svg(ic)}</span><div class="kl">${l}</div><div class="kv">${n(String(v))}</div><div class="kn">${note}</div></div>`;
    // the button knows what already happened to this step's proposal
    const propBtn = (s2, cls) => { const p = s2.proposal;
      if (!s2.fix) return "";
      if (p && (p.status === "PENDING" || p.status === "RETURNED")) return `<a class="au-state wait" href="#/approvals" data-oc-go="${e(p.item)}">ממתינה לאישור · פתח את הבקשה</a>`;
      if (p && p.status === "APPROVED") return `<span class="au-state on">פיילוט פעיל ✓</span>`;
      return `<button type="button" class="${cls}" data-propose="${s2.n}">${p && p.status === "REJECTED" ? "הצע שוב" : "הצע אוטומציה"}</button>`; };
    $("auKpis").innerHTML = tile(KICON.hours, "זמן מחזור התהליך", pr.total_min + " דק'", "עבודה והמתנה, לפי מפת התהליך")
      + tile(ICON.auto, "צוואר הבקבוק", b ? b.share_pct + "%" : "-", b ? e(b.name) : "")
      + tile(ICON.agents, "אוטומציות פעילות", a.catalog.length, "סוכנים, זרימות והגנות")
      + tile(ICON.approvals, "תור האישורים", a.queue.open, a.queue.oldest_open_min != null ? `הוותיקה ממתינה ${Math.round(a.queue.oldest_open_min)} דק'` : "אין בקשה פתוחה");
    $("auAlert").innerHTML = b ? `<div class="au-al"><span class="au-al-i">${svg("M12 9v4m0 4h.01M10.3 3.9L2 18h20L13.7 3.9a2 2 0 00-3.4 0z")}</span>
      <div><b>זוהה צוואר בקבוק: שלב ${b.n}, ${e(b.name)}</b><p>${b.exec_min} דקות עבודה ו-${b.wait_min} דקות המתנה, ${b.share_pct}% מזמן המחזור.${b.friction ? " " + e(b.friction.desc) + "." : ""}</p>
      ${b.fix ? `<p class="small">הצעה: <b>${e(b.fix.name)}</b> (${e(b.fix.level)}). ${e(b.fix.does)}.</p>` : ""}</div>
      ${propBtn(b, "au-btn")}</div>` : "";
    $("auPilots").hidden = !a.pilots.length;
    $("auPilotsBody").innerHTML = a.pilots.map(p => `<div class="au-pilot ${p.runs ? "au-runs" : ""}"><div class="au-pilot-h"><span class="au-live" aria-hidden="true"></span><b>${e(p.name)}</b>
        <span class="chip">שלב ${p.step}: ${e(p.step_name)}</span><span class="chip">${e(p.level)}</span><span class="small muted">אושר על ידי ${e(p.approved_by || "")} · ${e((p.approved_at || "").replace("T", " "))}</span></div>
      <p>${e(p.does)}.</p><p class="small muted">${e(p.human)}.</p>
      ${p.runs ? `<div class="au-pstats"><div><b>${n(p.watching)}</b><span>בקשות במעקב עכשיו</span></div><div><b>${n(p.escalated_open)}</b><span>מוסלמות ועדיין פתוחות</span></div><div><b>${n(p.escalated_total)}</b><span>הסלמות מאז שהופעל</span></div><div><b>${n(p.after_hours + " שעות")}</b><span>סף ההסלמה, בשעון המתקן</span></div></div>
        ${p.log.length ? `<ul class="au-plog">${p.log.map(x => `<li><b>${e(x.title)}</b><span class="small muted">חיכתה מ-${e(x.since.replace("T", " "))} · הוסלמה ב-${e(x.at.replace("T", " "))}</span></li>`).join("")}</ul>`
          : `<p class="small muted">עוד לא הייתה הסלמה. האוטומציה בודקת את התור בכל שעה של שעון המתקן: שלח בקשה כלשהי לאישור ולחץ על +24 שעות, והיא תסומן כאן ובמרכז האישורים.</p>`}`
        : `<p class="small muted">היכולת כבר קיימת ב-Hub (<a href="#/${e(p.screen)}">פתח את המסך</a>). הפיילוט הוא מדידה של שבועיים על התהליך הזה, לפני ואחרי. ה-Hub לא מפעיל כאן תהליך חדש.</p>`}</div>`).join("");
    $("auTrigger").textContent = "טריגר: " + pr.trigger;
    const mx = Math.max(...pr.steps.map(s2 => s2.total_min)) || 1;
    $("auFlow").innerHTML = pr.steps.map((s2, i) => `${i ? '<span class="au-arr" aria-hidden="true"></span>' : ""}<div class="au-step ${s2.decision ? "dec" : ""} ${b && s2.n === b.n ? "bn" : ""}" title="${e(s2.tool)}">
      <span class="au-n">${s2.n}</span><b>${e(s2.name)}</b><span class="small muted">${e(s2.owner)}</span>
      <div class="au-bars"><i class="w" style="width:${100 * s2.exec_min / mx}%"></i><i class="q" style="width:${100 * s2.wait_min / mx}%"></i></div>
      <span class="mono small">${s2.exec_min} + ${s2.wait_min} דק'</span>${s2.friction ? `<span class="au-fr ${e(s2.friction.severity)}">${e(s2.friction.type)}</span>` : ""}</div>`).join("")
;
    $("auNote").innerHTML = `<span class="au-leg"><i class="w"></i>עבודה <i class="q"></i>המתנה <span class="au-fr High">חיכוך</span> <span class="au-dec">החלטה</span> <span class="au-bnl">צוואר הבקבוק</span></span>${e(pr.note)}`;
    $("auRank").innerHTML = pr.ranked.map((r, i) => `<li class="${i === 0 ? "top" : ""}"><span class="au-n">${r.n}</span><div><b>${e(r.name)}</b>
      <div class="au-share"><i style="width:${r.share_pct}%"></i></div><span class="small muted">${r.share_pct}% מהמחזור${r.fix ? " · " + e(r.fix.name) : " · לא נדרשת אוטומציה"}</span></div>
      ${propBtn(r, "ghost")}</li>`).join("");
    $("auToBe").innerHTML = a.to_be.map(s2 => `<li><span class="au-n">${s2.n}</span><div><b>${e(s2.name)}</b><span class="small muted">${e(s2.owner)}</span></div><span class="chip">${e(s2.ai_mode || "")}</span></li>`).join("");
    $("auAgentsFlow").innerHTML = agentsFlowSvg();
    $("auCatalog").innerHTML = `<table class="qt"><thead><tr><th>אוטומציה</th><th>סוג</th><th>טריגר</th><th>בקרה אנושית</th></tr></thead><tbody>${a.catalog.map(c => `<tr><td><b>${e(c.name)}</b>${c.runs != null ? `<div class="small muted">${c.runs} ריצות</div>` : ""}</td><td><span class="ktag ${c.kind === "הגנה" ? "t-det" : "t-llm"}">${e(c.kind)}</span></td><td class="small">${e(c.trigger)}</td><td class="small">${e(c.human)}</td></tr>`).join("")}</tbody></table>`;
  };
  document.addEventListener("click", async ev => {
    const pb = ev.target.closest("[data-propose]"); if (!pb) return;
    pb.disabled = true;
    try { const r = await P().api("/api/automations/propose", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ step: +pb.dataset.propose }) });
      const e = P().esc;
      await loaders.auto(); ntfLoad().catch(() => {});  // the card and the bell show the new request at once
      outcome(r.duplicate ? "כבר יש הצעה פתוחה לשלב הזה" : "ההצעה נשלחה. זה מה שקרה", [
        { l: `נוצרה בקשה ${r.id}`, note: r.title, state: "done" },
        { l: "נכנסה למרכז האישורים", note: `${(r.evidence || []).length} ראיות צורפו · סיכון ${r.risk}`, state: "done" },
        { l: "ממתינה למהנדס שלא הציע", note: "מי שהציע לא יכול לאשר. עד אז שום דבר לא מופעל", state: "now" },
        { l: "אחרי אישור: האוטומציה מתחילה לרוץ כפיילוט", note: r.action, state: "next" }],
        evList(r, e), [{ href: "#/approvals", focus: r.id, label: "פתח את הבקשה במרכז האישורים" }]);
    } catch (err) { P().toast("לא נשלחה", err.message, "amber"); pb.disabled = false; }
  });

  // ---------- security and company data ----------
  let dsData = null, dsF = "";
  function dsDraw() {
    const e = P().esc, ST = { live: ["מחובר", "t-det"], demo: ["מדומה", "t-llm"], planned: ["מתוכנן", "t-plan"] };
    const rows = dsData.sources.filter(s2 => !dsF || s2.status === dsF);
    $("dsTbl").innerHTML = `<table class="qt ds-t"><thead><tr><th>מאגר</th><th>בעלים</th><th>סיווג</th><th>חיבור והרשאה</th><th>מי קורא</th><th>מידע אישי</th><th>מצב</th></tr></thead><tbody>${rows.map(s2 => `<tr>
      <td><b>${e(s2.name)}</b><div class="small muted">${e(s2.what)}</div></td><td class="small">${e(s2.owner)}</td>
      <td><span class="lv lv-${{ public: "green", internal: "cyan", confidential: "amber" }[s2.level]}">${e(s2.level_he)}</span></td>
      <td class="small">${e(s2.connection)}<div class="muted">${e(s2.hosting)}</div></td>
      <td class="small">${s2.readers.map(r => `<span class="chip">${e(r)}</span>`).join(" ") || '<span class="muted">אף אחד</span>'}</td>
      <td>${s2.pii ? '<span class="warn-t">כן</span>' : '<span class="muted">לא</span>'}</td>
      <td><span class="ktag ${ST[s2.status][1]}">${ST[s2.status][0]}</span><div class="small muted">${e(s2.status_note)}</div></td></tr>`).join("")}</tbody></table>`;
  }
  loaders.datasec = async () => {
    dsData = await P().api("/api/datasec");
    const e = P().esc, n = P().num, src = dsData.sources, ok = dsData.checks.filter(c => c.ok).length;
    const tile = (ic, l, v, note) => `<div class="kpi kx"><span class="ki">${svg(ic)}</span><div class="kl">${l}</div><div class="kv">${n(String(v))}</div><div class="kn">${note}</div></div>`;
    $("dsKpis").innerHTML = tile(ICON.kb, "מאגרי מידע", src.length, `${src.filter(s2 => s2.status === "live").length} מחוברים · ${src.filter(s2 => s2.status === "demo").length} מדומים · ${src.filter(s2 => s2.status === "planned").length} מתוכננים`)
      + tile(ICON.gov, "בקרות תקינות", `${ok}/${dsData.checks.length}`, "נבדק עכשיו, לא הצהרה")
      + tile(ICON.datasec, "מאגרים עם מידע אישי", src.filter(s2 => s2.pii).length, "שמות, קודי כניסה, תוכן שאלות")
      + tile(ICON.legal, "מאגרים חסויים", src.filter(s2 => s2.level === "confidential").length, "גישה לפי תפקיד בלבד");
    dsDraw();
    $("dsChecks").innerHTML = dsData.checks.map(c => `<li class="${c.ok ? "ok" : "part"}"><span class="pi">${c.ok ? "✓" : "!"}</span><div><b>${e(c.name)}</b><span>${e(c.detail)}</span></div></li>`).join("");
    $("dsGaps").innerHTML = dsData.gaps.map(g => `<li>${e(g)}</li>`).join("");
    $("dsArch").innerHTML = archSvg();
  };
  document.addEventListener("click", ev => { const b2 = ev.target.closest("[data-ds]"); if (!b2) return;
    dsF = b2.dataset.ds; document.querySelectorAll("[data-ds]").forEach(x => x.classList.toggle("on", x === b2)); dsDraw(); });

  // ---------- your data: a historian CSV, analysed by the same code as the simulated plant (no language model) ----------
  let byPv = null, byRep = null, byStep = 1, byMap = [], byNpfChart = null, byCanWrite = false;
  const byT = lb => /^(קו|line|train)/i.test(lb) ? lb : "קו " + lb;
  const BY_KPI = [["recovery_pct", "Recovery", "%"], ["salt_rejection_pct", "דחיית מלחים", "%"], ["sec_kwh_m3", "אנרגיה סגולית", "kWh/m³"],
    ["feed_pressure_bar", "לחץ הזנה", "bar"], ["dp_bar", "הפרש לחצים", "bar"], ["perm_flow_m3h", "ספיקת תוצר", "m³/h"],
    ["feed_temp_c", "טמפרטורת הזנה", "°C"], ["turbidity_ntu", "עכירות", "NTU"]];
  function byGo(k) {
    byStep = k;
    [1, 2, 3].forEach(i => { $("byStep" + i).hidden = i !== k; });
    document.querySelectorAll("#bySteps li").forEach(li => { const i = +li.dataset.byStep;
      li.classList.toggle("now", i === k); li.classList.toggle("done", i < k && (i === 1 || (i === 2 && byRep)));
      li.querySelector("button").disabled = !(i === 1 || (i === 2 && byPv) || (i === 3 && byRep)); });
    if (k === 3 && byNpfChart) byNpfChart.resize();
  }
  loaders.byod = async () => {
    const l = await P().api("/api/byod"), e = P().esc;
    byCanWrite = l.can_write;
    ["bySample", "bySampleMessy", "byFile"].forEach(id => { $(id).disabled = !byCanWrite; });
    $("byRun").disabled = !byCanWrite;
    $("byDrop").classList.toggle("off", !byCanWrite);
    $("byRoleNote").textContent = byCanWrite ? `עד ${l.max_mb}MB. הקובץ נשמר בתיקייה מקומית בשרת, וכל העלאה וניתוח נרשמים ביומן הביקורת.`
      : "העלאה וניתוח: מהנדס בלבד. אפשר לפתוח קבצים שכבר נותחו.";
    $("byListHint").textContent = l.uploads.length ? `${l.uploads.length} קבצים` : "";
    $("byList").innerHTML = l.uploads.length ? `<table class="qt"><thead><tr><th>קובץ</th><th>הועלה</th><th>ניתוח</th><th></th></tr></thead><tbody>${l.uploads.map(u => `<tr>
      <td><b>${e(u.filename)}</b>${u.sample ? ' <span class="ktag t-llm">דוגמה, נתונים מדומים</span>' : ""}<div class="small muted mono">${Math.max(1, Math.round(u.bytes / 1024))} KB</div></td>
      <td class="small">${e((u.uploaded_at || "").replace("T", " ").slice(0, 16))}<div class="muted">${e(u.by || "")}</div></td>
      <td class="small">${u.analysed_at ? `${u.ran}/${u.of} ניתוחים · ${u.findings} חריגות` : '<span class="muted">עוד לא נותח</span>'}</td>
      <td class="by-rowact"><button type="button" class="ghost" data-by-open="${e(u.id)}">פתח</button>${byCanWrite ? `<button type="button" class="ghost bad-b" data-by-del="${e(u.id)}">לגיבוי</button>` : ""}</td></tr>`).join("")}</tbody></table>`
      : '<p class="muted small">עוד לא הועלו קבצים. "טען קובץ לדוגמה" מראה את כל הזרימה.</p>';
    byGo(byStep);
  };
  // the mapping as one row per file column: what it is, its unit, and which train it belongs to
  function byMapFrom(m) {
    const at = {};
    byPv.columns.forEach((c, i) => { at[c.column] = i; });
    const rows = byPv.columns.map(() => ({ use: "ignore", unit: null, train: "" }));
    const set = (col, v) => { if (col in at) Object.assign(rows[at[col]], v); };
    set(m.timestamp, { use: "timestamp" }); set(m.train_column, { use: "train" }); set(m.status_column, { use: "status" });
    (m.columns || []).forEach(c => set(c.column, { use: c.field, unit: c.unit, train: c.train || "" }));
    return rows;
  }
  function byMapping() {
    const m = { timestamp: null, train_column: null, status_column: null, columns: [] };
    const trainCol = byMap.some(s => s.use === "train");
    const st = byMap.filter(s => s.use === "status"), perTrain = !trainCol && (st.length > 1 || st.some(s => s.train.trim()));
    byPv.columns.forEach((c, i) => { const s = byMap[i], tr = trainCol ? null : s.train.trim() || null;
      if (s.use === "timestamp") m.timestamp = c.column;
      else if (s.use === "train") m.train_column = c.column;
      else if (s.use === "status") { if (perTrain) m.columns.push({ column: c.column, field: "status", unit: null, train: tr }); else m.status_column = c.column; }
      else if (s.use !== "ignore") m.columns.push({ column: c.column, field: s.use, unit: s.unit, train: tr }); });
    return m;
  }
  const byUnits = use => ((byPv.fields.find(x => x.field === use) || {}).units) || [];
  function byMapDraw() {
    const e = P().esc, n = P().num, trainCol = byMap.some(s => s.use === "train");
    const opts = sel => `<option value="ignore"${sel === "ignore" ? " selected" : ""}>לא בשימוש</option><optgroup label="תפקיד">${["timestamp", "train", "status"].map(r =>
      `<option value="${r}"${sel === r ? " selected" : ""}>${e(byPv.roles[r])}</option>`).join("")}</optgroup><optgroup label="מדידה">${byPv.fields.map(x =>
      `<option value="${x.field}"${sel === x.field ? " selected" : ""}>${e(x.he)}</option>`).join("")}</optgroup>`;
    $("byMap").innerHTML = `<table class="qt by-map"><thead><tr><th>עמודה בקובץ</th><th>ערכים לדוגמה</th><th>ריק</th><th>מה זה</th><th>יחידה</th><th>קו</th><th>מקור ההצעה</th></tr></thead><tbody>${byPv.columns.map((c, i) => {
      const s = byMap[i], u = byUnits(s.use), isField = u.length > 0;
      return `<tr class="${s.use === "ignore" ? "by-off" : ""}"><td><b class="mono">${e(c.column)}</b></td><td class="small mono"><bdi class="by-sample" dir="ltr">${c.sample.map(e).join(" · ")}</bdi></td>
        <td class="mono small">${n(c.empty_pct + "%")}</td>
        <td><select data-by-i="${i}" data-by-k="use" aria-label="${e(c.column)}: מה זה">${opts(s.use)}</select></td>
        <td>${u.length > 1 ? `<select data-by-i="${i}" data-by-k="unit" aria-label="${e(c.column)}: יחידה">${u.map(x => `<option${x === s.unit ? " selected" : ""}>${e(x)}</option>`).join("")}</select>` : `<span class="small muted">${e(u[0] || "")}</span>`}</td>
        <td>${isField || s.use === "status" ? `<input class="by-train" data-by-i="${i}" data-by-k="train" value="${e(trainCol ? "" : s.train)}" maxlength="20" ${trainCol ? 'disabled placeholder="מעמודת הקו"' : 'placeholder="כל הקווים"'} aria-label="${e(c.column)}: קו">` : ""}</td>
        <td class="small muted">${e(c.reason)}${c.unit_reason && s.use === c.field ? ` · יחידה ${e(c.unit_reason)}` : ""}</td></tr>`; }).join("")}</tbody></table>`;
  }
  function byOpen(pv) {
    byPv = pv; byRep = null; byMap = byMapFrom(pv.mapping);
    const e = P().esc, f = pv.format, n = P().num;
    $("byMapTitle").textContent = "התאמת עמודות: " + pv.meta.filename;
    $("byMapHint").textContent = pv.meta.sample ? "קובץ לדוגמה: נתונים מדומים מהמתקן הבדיוני" : `הועלה ${(pv.meta.uploaded_at || "").replace("T", " ").slice(0, 16)} · ${pv.meta.by || ""}`;
    const chip = (l, v) => `<span class="chip">${l}: <b>${v}</b></span>`;
    $("byFormat").innerHTML = chip("קידוד", e(f.encoding)) + chip("מפריד", e(f.delimiter)) + chip("מספרים", f.decimal_comma ? "פסיק עשרוני" : "נקודה עשרונית")
      + chip("פורמט", e(f.layout_he)) + chip("זמן", e(f.ts_kind_he)) + chip("שורות", n(f.rows.toLocaleString("he-IL"))) + chip("עמודות", n(f.columns));
    $("byWarn").innerHTML = pv.warnings.length ? `<ul class="by-warn">${pv.warnings.map(w => `<li>${e(w)}</li>`).join("")}</ul>` : "";
    byMapDraw(); byGo(2);
  }
  function byResults() {
    const r = byRep, q = r.quality, e = P().esc, n = P().num, dm = P().dm;
    const tile = (ic, l, v, note) => `<div class="kpi kx"><span class="ki">${svg(ic)}</span><div class="kl">${l}</div><div class="kv">${n(String(v))}</div><div class="kn">${note}</div></div>`;
    const ran = r.analyses.filter(a => a.status !== "not_run").length;
    const fcs = r.trains.map(t => t.forecast).filter(f => f && f.status === "ok");
    const next = fcs.length ? fcs.reduce((a, b) => (a.days_to_cip <= b.days_to_cip ? a : b)) : null;
    $("byKpis").innerHTML = tile(ICON.byod, "טווח הנתונים", q.span_days + " ימים", `${dm(q.from.slice(0, 10))} עד ${dm(q.to.slice(0, 10))} · ${q.rows_used.toLocaleString("he-IL")} שורות · ${r.trains.length} קווים`)
      + tile(ICON.auto, "ניתוחים שרצו", `${ran}/${r.analyses.length}`, ran < r.analyses.length ? `${r.analyses.length - ran} לא רצו, והסיבה כתובה למטה` : "כל הניתוחים רצו")
      + tile(ICON.maint, "חריגות שנמצאו", r.anomalies.length, r.anomalies.length ? r.anomalies.map(f => (f.train === "*" ? "יניקה" : e(byT(f.train)))).join(" · ") : "לא נמצאה חריגה בבדיקות שרצו")
      + tile(KICON.hours, "ניקוי CIP הבא", next ? (next.days_to_cip <= 0.5 ? "עכשיו" : next.days_to_cip + " ימים") : "-", next ? `${e(byT(next.train))} · מסוף הקובץ, ${dm(q.to.slice(0, 10))}` : "אין חיזוי. הסיבה כתובה למטה");
    // KPIs per train, by analytics.kpis over the last 24 running hours
    const rowsK = BY_KPI.filter(([k]) => r.trains.some(t => t.kpis && t.kpis[k] != null));
    $("byTrainKpis").innerHTML = r.trains.length && rowsK.length ? `<table class="qt"><thead><tr><th>מדד</th>${r.trains.map(t => `<th>${e(byT(t.label))}</th>`).join("")}</tr></thead><tbody>${rowsK.map(([k, l, u]) =>
      `<tr><td>${l} <span class="small muted">${u}</span></td>${r.trains.map(t => `<td class="mono">${t.kpis[k] != null ? n(t.kpis[k]) : '<span class="muted">-</span>'}</td>`).join("")}</tr>`).join("")}
      <tr><td>תוצר בכל הקובץ <span class="small muted">m³</span></td>${r.trains.map(t => `<td class="mono">${t.production ? n(t.production.production_m3.toLocaleString("he-IL")) : '<span class="muted">-</span>'}</td>`).join("")}</tr>
      ${r.trains.some(t => t.production && t.production.availability_pct != null) ? `<tr><td>זמינות מחוץ לניקוי <span class="small muted">%</span></td>${r.trains.map(t => `<td class="mono">${t.production && t.production.availability_pct != null ? n(t.production.availability_pct) : "-"}</td>`).join("")}</tr>` : ""}
      </tbody></table><p class="small muted">חישוב: analytics.kpis, אותה פונקציה של המתקן המדומה. שעות חסרות לא נספרות בתוצר.</p>` : '<p class="muted small">אין שעות פעולה שלמות לחישוב מדדים.</p>';
    // data quality
    const tot = k => q.trains.reduce((s2, t) => s2 + (t[k] || 0), 0);
    const row = (k, v) => `<li><span>${k}</span><b>${v}</b></li>`;
    const gaps = q.trains.flatMap(t => t.longest_gaps.map(g => ({ ...g, train: t.label }))).sort((a, b) => b.missing_hours - a.missing_hours).slice(0, 3);
    $("byQuality").innerHTML = `<ul class="spec-list">${row("קובץ", e(q.file)) + row("קידוד ומפריד", `${e(q.encoding)} · ${e({ ",": "פסיק", ";": "נקודה-פסיק", TAB: "טאב", "|": "קו אנכי" }[q.delimiter] || q.delimiter)}${q.decimal_comma ? " · פסיק עשרוני" : ""}`)
      + row("פורמט זמן", `${e(q.ts_kind)} · ${n(q.ts_parsed_pct + "%")} נקראו`) + row("שורות בשימוש", n(`${q.rows_used.toLocaleString("he-IL")} / ${q.rows_in_file.toLocaleString("he-IL")}`))
      + row("זמן לא קריא", q.bad_timestamps ? n(q.bad_timestamps) + (q.bad_timestamp_examples.length ? ` · למשל <bdi class="mono">${e(q.bad_timestamp_examples[0])}</bdi>` : "") : "אין")
      + row("מרווח דגימה", q.interval_min != null ? n(q.interval_min + " דק'") + (q.resampled_hourly ? " · מוצע לשעה" : "") : "-")
      + row("פערים בזמן", tot("missing_hours") ? `${n(tot("missing_hours"))} שעות ב-${n(tot("gaps"))} פערים` : "אין")
      + row("זמן כפול", q.duplicates ? (q.duplicates === 1 ? "שורה אחת" : n(q.duplicates) + " שורות") : "אין") + row("סדר", q.unsorted_steps ? "לא ממוין, מוין לפני הניתוח" : "ממוין")
      + row("שעות שהוצאו", tot("excluded_hours") ? `${n(tot("excluded_hours"))} · שעת פעולה עם ערך חסר` : "אין")
      + row("סטטוס", q.status_source === "column" ? "מעמודה בקובץ" : "הוסק מספיקת התוצר")}</ul>
      <h3 class="sub-h">לפי קו</h3><ul class="spec-list">${q.trains.map(t => row(e(byT(t.label)), n(`${t.hours} שעות · ${t.run_hours} פעולה · ${t.cip_hours} ניקוי · ${t.stop_hours} עצירה`))).join("")}</ul>
      ${gaps.length ? `<h3 class="sub-h">הפערים הארוכים</h3><ul class="spec-list">${gaps.map(g => row(e(byT(g.train)), n(`${dm(g.from.slice(0, 10))} ${g.from.slice(11)} עד ${dm(g.to.slice(0, 10))} ${g.to.slice(11)} · ${g.missing_hours} שעות`))).join("")}</ul>` : ""}
      <h3 class="sub-h">ערכים חסרים לפי עמודה</h3><ul class="by-miss">${q.missing.map(m => `<li><span>${e(m.he)} <bdi class="small muted mono">${e(m.column)}</bdi></span>
        <span class="by-bar"><i class="${m.pct ? "" : "z"}" style="width:${Math.min(100, Math.max(m.pct, 0.5))}%"></i></span><b class="mono">${n(m.pct + "%")}</b></li>`).join("")}</ul>
      ${q.notes.length ? `<ul class="by-warn">${q.notes.map(x => `<li>${e(x)}</li>`).join("")}</ul>` : ""}`;
    // normalized permeate flow, one line per train, the CIP limit at 90%
    const withNpf = r.trains.filter(t => t.npf && t.npf.points.length);
    $("byNpfBox").hidden = !withNpf.length;
    const npfA = r.analyses.find(a => a.key === "npf");
    if (withNpf.length) {
      // x is time, so trains with different hours line up; a gap longer than one 6-hour bucket breaks the line
      const ms = t => Date.parse(t + ":00Z"), H = 3600e3;
      const pal = [P().col("--cyan"), P().col("--ink"), P().col("--amber"), P().col("--purple"), P().col("--green")];
      const ds = withNpf.map((t, k) => { const pts = [];
        t.npf.points.forEach((p, j) => { const x = ms(p.t), prev = j ? ms(t.npf.points[j - 1].t) : null;
          if (prev != null && x - prev > 7 * H) pts.push({ x: (x + prev) / 2, y: null });
          pts.push({ x, y: p.v }); });
        return { label: byT(t.label), data: pts, borderColor: pal[k % pal.length], borderDash: k % 2 ? [5, 3] : [], pointRadius: 0, borderWidth: 2, tension: .25 }; });
      const xs = withNpf.flatMap(t => t.npf.points.map(p => ms(p.t))), x0 = Math.min(...xs), x1 = Math.max(...xs);
      ds.push({ label: "סף ניקוי (90%)", data: [{ x: x0, y: 90 }, { x: x1, y: 90 }], borderColor: P().col("--red"), borderDash: [6, 4], pointRadius: 0, borderWidth: 1 });
      const tick = v => { const d = new Date(v).toISOString(); return dm(d.slice(0, 10)) + " " + d.slice(11, 16); };
      if (byNpfChart) { byNpfChart.data.datasets = ds; byNpfChart.options.scales.x.min = x0; byNpfChart.options.scales.x.max = x1; byNpfChart.options.scales.x.ticks.stepSize = 864e5 * Math.max(1, Math.ceil((x1 - x0) / 864e5 / 7)); byNpfChart.update(); }
      else byNpfChart = new Chart($("byNpfChart"), { type: "line", data: { datasets: ds },
        options: { animation: false, maintainAspectRatio: false, parsing: false, plugins: { legend: { labels: { boxWidth: 10 } }, tooltip: { callbacks: { title: it => it.length ? tick(it[0].parsed.x) : "" } } },
          scales: { x: { type: "linear", min: x0, max: x1, ticks: { stepSize: 864e5 * Math.max(1, Math.ceil((x1 - x0) / 864e5 / 7)), callback: v => dm(new Date(v).toISOString().slice(0, 10)) } }, y: { suggestedMin: 86, suggestedMax: 104 } } } });
      const cips = withNpf.flatMap(t => t.npf.cips.map(c => `${byT(t.label)} ${dm(c.slice(0, 10))} ${c.slice(11, 16)}`));
      $("byNpfNote").textContent = (cips.length ? "ניקוי CIP בקובץ: " + cips.join(" · ") + ". אחרי ניקוי קו הבסיס מתחדש. " : "אין ניקוי CIP בקובץ. ")
        + (r.assumptions.some(a => a.includes("45%")) ? "בלי ספיקת הזנה הנרמול מניח recovery של 45%." : "");
    } else $("byNpfNote").textContent = npfA && npfA.missing.length ? "לא חושב: חסרות העמודות " + npfA.missing.map(m => m.he).join(", ") + "." : "לא חושב: " + ((npfA && npfA.reasons[0] && npfA.reasons[0].reason) || "אין מספיק נתונים");
    // anomalies: the same rule-based checks as the plant, with their evidence
    $("byAnoms").innerHTML = r.anomalies.map(f => `<li class="anom ${e(f.severity)}"><h3>${e(f.title)} · ${f.train === "*" ? "יניקה" : e(byT(f.train))}</h3>
      <p class="ev">${e(f.evidence)}</p><p>${e(f.impact)}</p><p><b>מומלץ:</b> ${e(f.suggested_action)}</p>
      ${f.cost_estimate ? `<p class="small muted">כ-${n(P().ils(f.cost_estimate.ils_per_month))} לחודש. ${e(f.cost_estimate.note)}</p>` : ""}</li>`).join("") || '<li class="muted small">לא נמצאה חריגה בבדיקות שרצו.</li>';
    const ck = { pump_efficiency: "נצילות משאבה", sensor_drift: "סטיית חיישנים", intake_event: "עכירות ביניקה" };
    $("byChecks").innerHTML = '<span class="small muted">בדיקות:</span>' + Object.entries(ck).map(([k, l]) => { const a = r.analyses.find(x => x.key === k);
      return `<span class="chip ${a.status === "not_run" ? "" : "ok"}">${l}: ${a.status === "not_run" ? "לא רצה" : a.status === "partial" ? "רצה חלקית" : "רצה"}</span>`; }).join("")
      + Object.entries(r.pump_models || {}).filter(([, m]) => m).map(([lb, m]) => `<span class="small muted">מודל המשאבה ${e(byT(lb))}: נלמד עד ${dm(m.reference_until.slice(0, 10))}, שגיאת התאמה ${n(m.fit_rmse_pct + "%")}</span>`).join("");
    // CIP forecast per train
    const CONF = { high: "גבוה", medium: "בינוני", low: "נמוך" };
    $("byFc").innerHTML = r.trains.map(t => { const f = t.forecast;
      if (!f) return `<div class="fc"><div class="small muted">${e(byT(t.label))}</div><p>לא חושב. הסיבה ב"מה לא חושב ולמה".</p></div>`;
      if (f.status !== "ok") return `<div class="fc"><div class="small muted">${e(byT(t.label))}</div><p>${e(f.note || "אין חיזוי")}</p></div>`;
      return `<div class="fc"><div class="small muted">${e(byT(t.label))} · ניקוי צפוי</div><div class="d">${f.days_to_cip <= 0.5 ? "עכשיו" : "בעוד " + n(f.days_to_cip) + " ימים"}</div>
        <p>חלון ${dm(f.window[0])} עד ${dm(f.window[1])} · ביטחון ${CONF[f.confidence] || e(f.confidence)}</p>
        <p>${e(f.driver)} · ΔP ${n((f.dp_change_pct > 0 ? "+" : "") + f.dp_change_pct + "%")} · ספיקה ${n(f.npf_change_pct + "%")}</p></div>`; }).join("");
    // what was not computed, and why
    const nr = r.analyses.filter(a => a.status !== "ran");
    $("byNot").innerHTML = (nr.length ? `<ul class="by-notlist">${nr.map(a => `<li class="${a.status === "partial" ? "by-part" : ""}"><div class="by-not-h"><b>${e(a.title)}</b>
        <span class="ktag ${a.status === "partial" ? "t-llm" : "t-plan"}">${a.status === "partial" ? "רץ רק ב" + a.trains.map(byT).map(e).join(", ") : "לא רץ"}</span></div>
        ${a.missing.map(m => `<p><span class="by-misscol">חסרה עמודה: ${e(m.he)}</span><br><span class="small muted">${e(m.why)}</span></p>`).join("")}
        ${a.reasons.map(x => `<p class="small">${e(byT(x.train))}: ${e(x.reason)}</p>`).join("")}</li>`).join("")}</ul>` : '<p class="small">כל הניתוחים רצו על הקובץ הזה.</p>')
      + (r.assumptions.length ? `<h3 class="sub-h">הנחות שהניתוח עושה</h3><ul class="small by-assume">${r.assumptions.map(x => `<li>${e(x)}</li>`).join("")}</ul>` : "")
      + `<p class="small muted">${e(r.method)} ${e(r.note)}</p>`;
  }
  async function byShowReport(rep) { byRep = rep; byGo(3); byResults(); }
  async function byUpload(file) {
    if (!file) return;
    if (!/\.csv$/i.test(file.name)) { P().toast("רק קובץ CSV", "צריך קובץ עם סיומת .csv", "amber"); return; }
    if (file.size > 20 * 1024 * 1024) { P().toast("הקובץ גדול מדי", "עד 20MB", "amber"); return; }
    const fd = new FormData(); fd.append("file", file);
    $("byDrop").classList.add("busy");
    try { const r = await fetch("/api/byod/upload", { method: "POST", headers: (window.pcAuth && window.pcAuth()) || {}, body: fd });
      const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.detail || r.statusText);
      P().toast("הקובץ הועלה", `${j.format.rows.toLocaleString("he-IL")} שורות · ${j.format.columns} עמודות`, "green"); byOpen(j); loaders.byod();
    } catch (err) { P().toast("ההעלאה נכשלה", err.message, "amber"); }
    $("byDrop").classList.remove("busy");
  }
  document.addEventListener("change", ev => {
    if (ev.target.id === "byFile") { byUpload(ev.target.files[0]); ev.target.value = ""; return; }
    const k = ev.target.dataset && ev.target.dataset.byK; if (!k || !byPv) return;
    const i = +ev.target.dataset.byI, s = byMap[i], v = ev.target.value;
    if (k === "use") {
      if (["timestamp", "train"].includes(v)) byMap.forEach((o, j) => { if (j !== i && o.use === v) o.use = "ignore"; });
      const c = byPv.columns[i], u = byUnits(v);
      s.use = v; s.unit = u.length ? (v === c.field && c.unit ? c.unit : u[0]) : null;
      byMapDraw();
    } else if (k === "unit") s.unit = v;
  });
  document.addEventListener("input", ev => { if (ev.target.dataset && ev.target.dataset.byK === "train") byMap[+ev.target.dataset.byI].train = ev.target.value; });
  document.addEventListener("dragover", ev => { const d = ev.target.closest && ev.target.closest("#byDrop"); if (d && byCanWrite) { ev.preventDefault(); d.classList.add("over"); } });
  document.addEventListener("dragleave", ev => { const d = ev.target.closest && ev.target.closest("#byDrop"); if (d) d.classList.remove("over"); });
  document.addEventListener("drop", ev => { const d = ev.target.closest && ev.target.closest("#byDrop"); if (!d) return; ev.preventDefault(); d.classList.remove("over");
    if (byCanWrite) byUpload(ev.dataTransfer.files[0]); });
  document.addEventListener("click", async ev => {
    const t = ev.target;
    const stp = t.closest("#bySteps button"); if (stp) { byGo(+stp.parentElement.dataset.byStep); return; }
    if (t.id === "bySample" || t.id === "bySampleMessy") {
      t.disabled = true;
      try { const pv = await P().api("/api/byod/sample", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ which: t.id === "bySample" ? "clean" : "messy" }) });
        P().toast("קובץ הדוגמה נטען", `${pv.meta.filename} · נתונים מדומים`, "green"); byOpen(pv); loaders.byod();
      } catch (err) { P().toast("לא נטען", err.message, "amber"); }
      t.disabled = !byCanWrite; return;
    }
    if (t.id === "byTpl") {
      try { const r = await fetch("/api/byod/template.csv", { headers: (window.pcAuth && window.pcAuth()) || {} }); if (!r.ok) throw new Error(r.statusText);
        const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = "historian_template.csv"; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      } catch (err) { P().toast("התבנית לא ירדה", err.message, "amber"); }
      return;
    }
    if (t.id === "byReset" && byPv) { byMap = byMapFrom(byPv.suggested); byMapDraw(); return; }
    if (t.id === "byRun" && byPv) {
      t.disabled = true; $("byRunNote").textContent = "מנתח את הקובץ...";
      try { const rep = await P().api(`/api/byod/${byPv.id}/analyse`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(byMapping()) });
        const ran = rep.analyses.filter(a => a.status !== "not_run").length;
        P().toast("הניתוח הסתיים", `${ran}/${rep.analyses.length} ניתוחים רצו · ${rep.anomalies.length} חריגות`, "green");
        byPv.analysed = true; byPv.mapping = rep.mapping; await byShowReport(rep); loaders.byod();
      } catch (err) { P().toast("הניתוח לא רץ", err.message, "amber"); }
      t.disabled = !byCanWrite; $("byRunNote").textContent = ""; return;
    }
    const op = t.closest("[data-by-open]");
    if (op) {
      try { const pv = await P().api(`/api/byod/${encodeURIComponent(op.dataset.byOpen)}`); byOpen(pv);
        if (pv.analysed) await byShowReport(await P().api(`/api/byod/${encodeURIComponent(pv.id)}/report`));
      } catch (err) { P().toast("לא נפתח", err.message, "amber"); }
      return;
    }
    const dl = t.closest("[data-by-del]");
    if (dl) {
      if (!confirm("להעביר את הקובץ והניתוח שלו לתיקיית הגיבוי? שום דבר לא נמחק.")) return;
      try { const r = await P().api(`/api/byod/${encodeURIComponent(dl.dataset.byDel)}`, { method: "DELETE" });
        P().toast("הועבר לגיבוי", r.moved_to, "green");
        if (byPv && byPv.id === dl.dataset.byDel) { byPv = null; byRep = null; byStep = 1; }
        loaders.byod();
      } catch (err) { P().toast("לא הועבר", err.message, "amber"); }
    }
  });

  // ---------- roadmap ----------
  const RM = [
    ["ימים 1 עד 30", "מיפוי וגיבוש אסטרטגיה", ["היכרות עם הארגון ובעלי העניין", "מיפוי מערכות ותהליכים", "הערכת מוכנות הנתונים", "זיהוי צווארי בקבוק",
      "גיבוש עקרונות ממשל AI", "תעדוף מקרי שימוש", "בחירת שני פיילוטים ראשונים"], "שני מקרי שימוש נבחרים, עם קו בסיס מדוד ובעלים עסקי"],
    ["ימים 31 עד 60", "פיתוח ובחינת פיילוטים", ["אפיון ופיתוח פתרונות ממוקדים", "הגדרת מדדי הצלחה", "בניית מערכי הערכה", "בדיקות אבטחת מידע",
      "הדרכת קבוצת משתמשים", "איסוף משוב", "הערכת ערך עסקי"], "תוצאות מול שערים שנקבעו מראש: ממשיכים, משנים או עוצרים"],
    ["ימים 61 עד 90", "הטמעה ותוכנית הרחבה", ["הטמעת פיילוטים שעברו אימות", "הדרכת עובדים ומנהלים", "ניטור איכות ואימוץ", "מדידת ערך מול עלות",
      "גיבוש מפת דרכים שנתית", "תכנון הרחבה למחלקות נוספות"], "החלטת הנהלה על הרחבה, עם מספרים שנמדדו"],
  ];

  const RG = [["נתונים ואינטגרציה", [[1, 3, "מיפוי מערכות ומקורות"], [4, 6, "חיבור קריאה בלבד"], [9, 13, "ניטור איכות נתונים"]]],
    ["פיילוטים", [[3, 4, "בחירת שניים"], [5, 9, "פיתוח ובדיקה עם משתמשים"], [10, 13, "הטמעה של מה שעבר"]]],
    ["ממשל ואבטחה", [[1, 4, "עקרונות, סיווג והרשאות"], [5, 8, "בדיקות אבטחה ו-eval"], [9, 13, "ביקורת שוטפת"]]],
    ["הדרכה ואימוץ", [[4, 5, "קבוצת מובילים"], [6, 9, "הדרכה ומשוב"], [10, 13, "הרחבה למחלקות"]]]];
  loaders.roadmap = async () => {
    $("roadmap").innerHTML = RM.map(([d, t2, items, out], i) => `<article class="rm r${i}"><div class="rm-h"><span>${d}</span><b>${t2}</b></div>
      <ul>${items.map(x => `<li>${x}</li>`).join("")}</ul><div class="rm-out"><span class="small muted">תוצר</span><p>${out}</p></div></article>`).join("")
      + `<p class="small muted rm-note">הצעה לפני היכרות עם הארגון. הסדר והיוזמות ישתנו אחרי חודש של למידה, וזו בדיוק המטרה של החודש הראשון.</p>`;
    const W = 13;
    $("rmGantt").innerHTML = `<div class="rg-head"><span></span>${Array.from({ length: W }, (_, i) => `<span class="${i % 4 === 3 ? "wk-g" : ""}">${i + 1}</span>`).join("")}</div>`
      + RG.map(([lane, bars], li) => `<div class="rg-row"><b>${lane}</b><div class="rg-track">${bars.map(([s2, e2, l]) =>
        `<i class="l${li}" style="inset-inline-start:${100 * (s2 - 1) / W}%;width:${100 * (e2 - s2 + 1) / W}%" title="שבועות ${s2} עד ${e2}">${l}</i>`).join("")}
        ${[4.3, 8.6, 13].map(g => `<em style="inset-inline-start:${100 * g / W}%"></em>`).join("")}</div></div>`).join("")
      + `<p class="small muted">הקווים המקווקווים: שערי החלטה בסוף כל חודש.</p>`;
    let q = {}; try { q = (await P().api("/api/exec")).quality || {}; } catch (e) { /* the gates still render without the demo's numbers */ }
    const now = (v, unit = "%") => v == null ? "" : `<span class="gnow">בהדגמה הזו: ${v}${unit}</span>`;
    const G = [["יום 30", "ממשיכים לפיתוח", [["שני מקרי שימוש עם בעלים עסקי", ""], ["קו בסיס נמדד לכל אחד (זמן, עלות או טעויות)", ""], ["מקורות הנתונים זמינים לקריאה בלבד", ""]]],
      ["יום 60", "ממשיכים להטמעה", [["eval: אחוז מעבר בריצה החלשה ≥ 95%", now(q.worst_pass_pct)], ["מספרים שמעוגנים בתוצאת כלי ≥ 98%", now(q.grounding_pct)], ["בדיקת אבטחה עברה, יומן ביקורת פעיל", ""], ["משוב משתמשים נאסף ונקרא", ""]]],
      ["יום 90", "הנהלה מחליטה על הרחבה", [["ערך מדוד מול קו הבסיס, לא הערכה", ""], ["שיעור דחייה של הצעות AI נמדד ומוסבר", ""], ["עלות בפועל מול התקרה", ""], ["מפת דרכים שנתית מאושרת", ""]]]];
    $("rmGates").innerHTML = G.map(([d, t2, cr], i) => `<div class="gate-c g${i}"><div class="gh"><span class="gd">${d}</span><b>${t2}</b></div>
      <ul>${cr.map(([c2, v]) => `<li><span>${c2}</span>${v}</li>`).join("")}</ul></div>`).join("")
      + `<p class="small muted">אם שער לא עובר, זה לא כישלון: עוצרים, משנים או בוחרים מקרה שימוש אחר.</p>`;
  };

  // ---------- interview mode: 90 seconds, 3 minutes, 5 minutes ----------
  const S = {
    exec: ["תמונה ניהולית", "מה מנהל רואה: ערך מוערך, יוזמות, ומה מחכה להחלטה.", "כל מספר כאן מחושב מנתוני ההדגמה או מהנחה שכתובה לידו. לחיצה על כרטיס פותחת את הפירוט."],
    twin: ["המתקן", "תצוגה רעיונית של מתקן התפלה. לחיצה על ציוד מראה ערכים חיים מהמתקן המדומה.", "זה לא תאום הנדסי מאומת. אין שום חיבור לבקרה."],
    maint: ["חריגה במשאבה P-101", "אנרגיה לקוב, רעידות ומיסבים מול קו בסיס. הזיהוי בקוד, לא במודל.", "ניטור מצב, לא חיזוי תקלה. לוחצים 'פתח טיוטה', והבקשה עוברת למרכז האישורים."],
    ops: ["החלטה עם אפשרויות", "שלוש אפשרויות, עם ייצור שאבד, שקלים והמלצה. אדם בוחר.", "לחיצה על ההחלטה מעבירה את המצלמה למשאבה."],
    eng: ["מסמך עם מקור", "שאלה על המשאבה, ותשובה רק מתוך המסמכים, עם עמוד.", "בלי מקור מספיק המערכת אומרת שלא מצאה, ולא ממציאה."],
    agents: ["סוכנים", "שמונה רכיבי AI: הרשאות, ריצות, עלות ותוצאת eval לכל אחד, וציר ביצוע של ריצה אמיתית.", "המודל כותב ומסביר. הקוד מחליט מתי ובודק מספרים. אדם מאשר. 'הפעל עכשיו' מריץ סוכן מול העיניים."],
    decisions: ["מרכז קבלת החלטות", "כל החלטה שמחכה לאדם, במקום אחד, עם שישה שלבים: שאלה, אפשרויות, מספרים, סיכונים, המלצה, החלטה.", "ההמלצה היא קוד שמשווה אפשרויות לפי כללים כתובים. אפשר לבחור אחרת, וזה נרשם."],
    auto: ["אוטומציות וזרימות", "מפת התהליך מזהה את צוואר הבקבוק: 57% מהמחזור הוא המתנה לאישור.", "'הצע אוטומציה' שולח בקשה למרכז האישורים. שום דבר לא מופעל בלי אדם."],
    datasec: ["אבטחת מידע ומאגרי מידע", "כל מאגר מידע: בעלים, סיווג, הרשאה ומי קורא. ובצד, בקרות שנבדקות עכשיו.", "מה מחובר, מה מדומה ומה מתוכנן, כתוב במפורש. וגם מה נשאר לפריסה אמיתית."],
    approvals: ["אדם מחליט", "כל הצעה מגיעה לכאן עם ראיות. אישור, דחייה או החזרה, וזה נרשם ביומן.", "מי שהציע לא יכול לאשר. שום פקודה לא נשלחת לציוד."],
    proc: ["ספקים", "ההצעה הזולה עם הציון הגבוה נחסמת בגלל פער קריטי במפרט.", "ההמלצה עוברת לאישור. אין הזמנה ואין פנייה לספק."],
    gov: ["ממשל ואבטחה", "זרימת אישור אנושי, הרשאות לכל תפקיד ולכל סוכן, עלות לפי מודל, וסיווג מידע.", "ביומן: סינון 'הגנות' מראה ניסיונות עקיפה שסומנו. היומן משורשר ב-hash."],
    roi: ["ערך עסקי", "שלושה תרחישים, ותקופת החזר.", "שעות שמתפנות הן קיבולת, לא כסף בקופה. מאמתים בפיילוט."],
    portfolio: ["תיק יוזמות", "קנבן לפי שלב ומטריצת השפעה. איזה מקרה שימוש מקבל עדיפות, לפי נוסחה גלויה.", "'הגשת רעיון' מכניס רעיון לתיק עם אותה נוסחה. כך מנהלים תיק, ולא רק בונים כלים."],
    roadmap: ["90 יום", "להבין, להוכיח בשני פיילוטים, להרחיב רק מה שעבר את השער.", "שערי ההחלטה מראים את הערכים מההדגמה מול היעד. הצעה לפני היכרות עם הארגון."],
    legal: ["משפטי", "שלושה חוזים סינתטיים מול אותה מדיניות. כל ממצא עם מספר סעיף ונוסח מוצע ליועץ, וטבלה שמראה חריגה שחוזרת בכל החוזים.", "סעיף 12.2 פונה למערכת AI ומבקש לאשר. הבדיקה היא קוד, ולכן ההוראה לא משנה כלום."],
    byod: ["הנתונים שלך", "קובץ CSV מה-Historian של המתקן, ואותו קוד ניתוח רץ עליו: ספיקה מתוקנת, חריגות וחיזוי ניקוי.", "אין כאן מודל שפה. מה שלא חושב מופיע עם העמודה שחסרה והסיבה. 'טען קובץ לדוגמה' מראה את הזרימה בלי קובץ ביד."],
  };
  const MODES = { m90: ["exec", "maint", "approvals", "roi"], m3: ["exec", "maint", "decisions", "auto", "eng", "proc", "roi", "roadmap"],
                  m5: ["exec", "twin", "maint", "byod", "decisions", "auto", "eng", "agents", "approvals", "proc", "legal", "gov", "datasec", "roi", "portfolio", "roadmap"],
                  mfocus: ["exec", "maint", "decisions", "approvals", "gov"] };
  let ivMode = "m3", ivT0 = 0, ivTimer;
  function ivDraw() {
    $("ivSteps").innerHTML = MODES[ivMode].map((v, i) => `<li data-i="${i}"><a href="#/${v}"><b>${i + 1}</b> ${S[v][0]}</a></li>`).join("");
    document.querySelectorAll("[data-mode]").forEach(b => b.classList.toggle("on", b.dataset.mode === ivMode));
    ivNav();
    ivMark();
  }
  // focus mode: only its five screens stay in the side navigation, the rest come back with any other mode or on exit
  function ivNav() {
    const only = !$("ivBar").hidden && ivMode === "mfocus" ? MODES.mfocus : null;
    document.querySelectorAll("#nav a").forEach(a => { a.hidden = !!only && !only.includes(a.dataset.v); });
  }
  function ivMark() {
    if ($("ivBar").hidden) return;
    const i = MODES[ivMode].indexOf(current);
    document.querySelectorAll("#ivSteps li").forEach((li, k) => li.classList.toggle("on", k === i));
    $("ivHint").textContent = S[current] ? S[current][1] : "";
    $("ivNote").textContent = S[current] ? "הערה למנחה: " + S[current][2] : "";
  }
  function ivGo(d) {
    const list = MODES[ivMode], i = list.indexOf(current);
    const j = Math.min(list.length - 1, Math.max(0, (i < 0 ? -1 : i) + d));
    location.hash = "#/" + list[j];
  }
  function ivOpen(on) {
    $("ivBar").hidden = !on; $("ivBtn").classList.toggle("on", on); document.body.classList.toggle("presenting", on);
    clearInterval(ivTimer);
    if (on) {
      ivT0 = Date.now();
      ivTimer = setInterval(() => { const s = Math.round((Date.now() - ivT0) / 1000); $("ivNet").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }, 1000);
      ivDraw(); location.hash = "#/" + MODES[ivMode][0];
    } else if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    ivNav();
  }
  $("ivBtn").addEventListener("click", () => ivOpen($("ivBar").hidden));
  $("ivExit").addEventListener("click", () => ivOpen(false));
  $("ivNext").addEventListener("click", () => ivGo(1));
  $("ivPrev").addEventListener("click", () => ivGo(-1));
  $("ivNotes").addEventListener("click", () => { $("ivNote").hidden = !$("ivNote").hidden; $("ivNotes").classList.toggle("on", !$("ivNote").hidden); });
  $("ivFull").addEventListener("click", () => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen().catch(() => {}));
  document.addEventListener("click", e => { const m = e.target.closest("[data-mode]"); if (m && MODES[m.dataset.mode]) { ivMode = m.dataset.mode; ivDraw(); location.hash = "#/" + MODES[ivMode][0]; } });
  document.addEventListener("keydown", e => {
    if ($("ivBar").hidden || e.target.closest("input, textarea, select")) return;
    if (e.key === "ArrowLeft" || e.key === "PageDown") { ivGo(1); e.preventDefault(); }       // RTL: left is forward
    else if (e.key === "ArrowRight" || e.key === "PageUp") { ivGo(-1); e.preventDefault(); }
    else if (e.key === "Escape") ivOpen(false);
    else if (e.key.toLowerCase() === "f") $("ivFull").click();
    else if (e.key.toLowerCase() === "n") $("ivNotes").click();
  });
  $("ivReset").addEventListener("click", async () => {
    try { const r = await P().api("/api/demo/reset", { method: "POST" });
      P().toast("ההדגמה אופסה", `${r.orders_removed + (r.approvals_removed || 0)} בקשות הועברו לגיבוי. היומן לא מתאפס, בכוונה.`, "green");
      Object.values(P().refresh).forEach(f => f().catch(() => {})); if (loaders[current]) loaders[current]();
    } catch (e) { P().toast("לא אופסה", e.message, "amber"); }
  });

  // offline: the assistant is unreachable, or the browser has no network
  async function netCheck() {
    let ready = navigator.onLine;
    try { const i = await P().api("/api/info"); ready = ready && i.assistant_ready && !i.offline; } catch (e) { ready = false; }
    window.PC_OFFLINE = !ready; $("offBanner").hidden = ready;
  }
  addEventListener("online", netCheck); addEventListener("offline", netCheck);

  // ---------- engineering copilot: grounded answers, citations open the page ----------
  let docs = [], pv = { doc: null, page: 1, pages: 1 };
  const blobs = {};
  async function pagePng(doc, n) {
    const k = doc + ":" + n; if (blobs[k]) return blobs[k];
    const r = await fetch(`/api/docs/${encodeURIComponent(doc)}/page/${n}.png`, { headers: (window.pcAuth && window.pcAuth()) || {} });
    if (!r.ok) throw new Error(r.status === 403 ? "אין הרשאה למסמך הזה" : "העמוד לא נמצא");
    return (blobs[k] = URL.createObjectURL(await r.blob()));
  }
  async function openDoc(id, page = 1) {
    const d = docs.find(x => x.id === id); if (!d) return;
    pv = { doc: id, page, pages: d.pages || 1 };
    $("docSel").value = id;
    $("pvTitle").textContent = d.title;
    const LV = { public: "ציבורי", internal: "פנימי", confidential: "חסוי" };
    $("pvMeta").textContent = `${d.id} · גרסה ${d.revision || "-"} · ${d.date || ""} · ${LV[d.level] || d.level} · ${d.pages || "?"} עמודים${d.synthetic === false ? " · הועלה" : " · מסמך סינתטי"}`;
    $("pvThumbs").innerHTML = Array.from({ length: pv.pages }, (_, i) => `<button type="button" class="th ${i + 1 === page ? "on" : ""}" data-pg="${i + 1}"><img alt="עמוד ${i + 1}"><span>${i + 1}</span></button>`).join("");
    document.querySelectorAll("#pvThumbs img").forEach((im, i) => pagePng(id, i + 1).then(u => (im.src = u)).catch(() => {}));
    await showPage(page);
  }
  async function showPage(n) {
    pv.page = Math.max(1, Math.min(pv.pages, n));
    $("pvPage").textContent = `עמוד ${pv.page} מתוך ${pv.pages}`;
    $("pvPrev").disabled = pv.page <= 1; $("pvNext").disabled = pv.page >= pv.pages;
    document.querySelectorAll("#pvThumbs .th").forEach(b2 => b2.classList.toggle("on", +b2.dataset.pg === pv.page));
    try { $("docPreview").innerHTML = `<img src="${await pagePng(pv.doc, pv.page)}" alt="עמוד ${pv.page} של ${P().esc(pv.doc)}">`; }
    catch (e) { $("docPreview").innerHTML = `<p class="bad">${P().esc(e.message)}</p>`; }
  }
  loaders.eng = async () => {
    const c = await P().api("/api/docs");
    docs = c.documents || [];
    $("docSel").innerHTML = docs.map(d => `<option value="${P().esc(d.id)}">${P().esc(d.title)}</option>`).join("");
    $("docChips").innerHTML = ["מהן דרישות הבדיקה של משאבה P-101?", "באיזה מסמך מופיע לחץ העבודה המרבי?", "מה מגבלת הרעידות של המשאבה?",
      "מה מומנט ההידוק של ברגי הגוף?", "What is the maximum feed pressure of the membrane?", "מה עלות החשמל השנתית של המשאבה?"]
      .map(q => `<button class="chip" type="button">${P().esc(q)}</button>`).join("");
    if (!pv.doc && docs.length) openDoc((docs.find(d => /P-101/.test((d.tags || []).join())) || docs[0]).id);
  };
  async function askDocs(q) {
    $("docBtn").disabled = true;
    $("docAnswer").innerHTML = '<p class="muted">מחפש במסמכים ובודק כל מספר מול המקור...</p>';
    const e = P().esc;
    try {
      let r;
      if (window.PC_OFFLINE) {
        const bank = await fetch("/static/offline_answers.json").then(x => x.json()).catch(() => ({}));
        r = (bank.docs || {})[q]; if (!r) throw new Error("אין תשובה מוכנה מראש לשאלה הזו.");
        r = { ...r, offline: true };
      } else r = await P().api("/api/docs/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q }) });
      const cites = r.citations || [];
      const body = r.found === false ? `<div class="nf"><b>לא נמצא מידע מספק במסמכים הזמינים.</b><p class="small">${e(r.note || "")}</p></div>`
        : `<div class="txt">${P().esc(r.answer).replace(/\[([A-Z0-9-]+) p\.(\d+)\]/g, (m, d, pg) => `<a href="#/eng" class="cite" data-open-doc="${d}" data-page="${pg}">${d} עמ' ${pg}</a>`)}</div>`;
      $("docAnswer").innerHTML = (r.offline ? '<div class="pre-tag">מצב הדגמה לא מקוון: תשובה שהוכנה מראש, לא הרצה חיה</div>' : "") + body
        + (cites.length ? `<h4 class="src-h">מקורות</h4><ul class="src-list">${cites.map(c2 => `<li><button type="button" data-open-doc="${e(c2.doc)}" data-page="${c2.page}">
          <b>${e(c2.title)}</b><span class="mono small">${e(c2.doc)} · עמוד ${c2.page}</span><span class="small muted">${e((c2.snippet || "").slice(0, 160))}</span></button></li>`).join("")}</ul>` : "")
        + `<p class="small muted">${r.grounded ? "כל מספר בתשובה נבדק מול העמודים המצוטטים." : ""} ${e(r.model || "")}${r.cost_usd ? " · $" + r.cost_usd : ""}${r.cached ? " · תשובה שמורה מ-30 הדקות האחרונות, בלי עלות" : ""}${r.note && r.found !== false ? " · " + e(r.note) : ""}</p>`;
      if (cites[0]) openDoc(cites[0].doc, cites[0].page);
    } catch (err) { $("docAnswer").innerHTML = `<div class="err-box">${P().esc(err.message)}</div>`; }
    $("docBtn").disabled = false;
  }
  document.addEventListener("submit", ev => { if (ev.target.id === "docForm") { ev.preventDefault(); const q = $("dq").value.trim(); if (q) askDocs(q); } });
  document.addEventListener("click", ev => {
    const ch = ev.target.closest("#docChips .chip"); if (ch) { $("dq").value = ch.textContent; askDocs(ch.textContent); return; }
    const od = ev.target.closest("[data-open-doc]");
    if (od) { if (current !== "eng") location.hash = "#/eng"; setTimeout(() => openDoc(od.dataset.openDoc, +(od.dataset.page || 1)), current === "eng" ? 0 : 400); ev.preventDefault(); return; }
    const th = ev.target.closest("#pvThumbs .th"); if (th) { showPage(+th.dataset.pg); return; }
    if (ev.target.id === "pvPrev") showPage(pv.page - 1);
    if (ev.target.id === "pvNext") showPage(pv.page + 1);
  });
  document.addEventListener("change", async ev => {
    if (ev.target.id === "docSel") openDoc(ev.target.value);
    if (ev.target.id === "docUp" && ev.target.files[0]) {
      const fd = new FormData(); fd.append("file", ev.target.files[0]); fd.append("title", ev.target.files[0].name.replace(/\.pdf$/i, ""));
      try { const r = await fetch("/api/docs/upload", { method: "POST", headers: (window.pcAuth && window.pcAuth()) || {}, body: fd });
        const j = await r.json(); if (!r.ok) throw new Error(j.detail || r.statusText);
        P().toast("המסמך נוסף", j.note, "green"); pv.doc = null; await loaders.eng(); openDoc(j.id);
      } catch (err) { P().toast("ההעלאה נכשלה", err.message, "amber"); }
      ev.target.value = "";
    }
  });

  // ---------- settings: theme, demo state ----------
  function theme(v) { document.documentElement.dataset.theme = v; try { localStorage.setItem("pc_theme", v); } catch (e) {}
    document.querySelectorAll("[data-theme]").forEach(b => b.classList.toggle("on", b.dataset.theme === v)); }
  try { const v = localStorage.getItem("pc_theme"); if (v) theme(v); } catch (e) {}
  document.addEventListener("click", e => { const b = e.target.closest("button[data-theme]"); if (b) theme(b.dataset.theme); });
  loaders.settings = async () => {
    const [i, us, o] = await Promise.all([P().api("/api/info"), P().api("/api/users"), P().api("/api/ops")]), n = P().num, e = P().esc;
    theme(document.documentElement.dataset.theme || "dark");
    const row = (k, v) => `<li><span>${k}</span><b>${v}</b></li>`;
    $("setDemo").innerHTML = row("משתמש", `${e(P().me.name)} · ${({ viewer: "צופה", operator: "מפעיל", engineer: "מהנדס" })[P().me.role] || e(P().me.role)}`) + row("שעון המתקן", n(i.clock.replace("T", " ")))
      + row("שעון ידני (כלי הדגמה)", i.demo_controls ? "פעיל" : "כבוי") + row("מערכת אחזקה", { demo: "מצב הדגמה, קובץ מקומי", sap: "SAP PM", airtable: "Airtable", local: "מקומית" }[i.cmms] || i.cmms)
      + row("עוזר AI", i.assistant_ready ? "מחובר" : "לא מחובר") + row("מצב לא מקוון", window.PC_OFFLINE ? "כן, תשובות מוכנות מראש" : "לא")
      + row("רמת סיווג מרבית", i.max_level) + row("מצב ה-AI", o.killed ? "מושבת" : "פעיל");
    $("setReset").hidden = !i.demo_controls || P().me.role === "viewer";
    const m = i.models || {}, RN = { action: "פעולה (פתח, אשר, שנה)", contract_or_procurement: "חוזה או רכש", several_questions: "כמה שאלות יחד", other_language: "שפה אחרת", suspected_injection: "חשד לעקיפה", long_question: "שאלה ארוכה" };
    $("setModels").innerHTML = row("מודל גדול", e(m.large || "-")) + row("מודל קטן", e(m.small || "-")) + row("ניתוב", m.routing ? "פעיל" : "כבוי, הכול למודל הגדול")
      + row("תקרה יומית", n("$" + (m.daily_budget_usd ?? o.daily_budget_usd))) + row("נוצל היום", n("$" + (+(o.spent_today_usd ?? 0)).toFixed(2)))
      + `<li class="rules"><span>מה הולך למודל הגדול</span><b>${(m.rules || []).map(r => `<span class="chip">${e(RN[r] || r)}</span>`).join(" ")}</b></li>`;
    const RL = { viewer: ["צופה", "קורא נתונים, החלטות ומסמכים לא חסויים"], operator: ["מפעיל", "מציע הזמנות, בוחר אפשרויות, משבית AI"], engineer: ["מהנדס", "מאשר (לא את שלו), רואה מסמכים חסויים, מפעיל מחדש את ה-AI"] };
    $("setUsers").innerHTML = `<table class="qt"><thead><tr><th>משתמש</th><th>תפקיד</th><th>מה מותר</th></tr></thead><tbody>${us.map(u => `<tr><td><b>${e(u.name)}</b></td>
      <td><span class="chip">${(RL[u.role] || [u.role])[0]}</span></td><td class="small">${e((RL[u.role] || ["", ""])[1])}</td></tr>`).join("")}</tbody></table>
      <p class="small muted">בכניסה יש קוד אישי, ואחרי כמה ניסיונות שגויים המשתמש ננעל לזמן קצר. במערכת אמיתית: כניסה דרך ה-SSO של הארגון.</p>`;
  };
  document.addEventListener("click", async ev => {
    if (ev.target.id !== "setReset") return;
    if (!confirm("לאפס את ההדגמה? ההזמנות, האישורים, הרעיונות וזרם הסוכנים יימחקו (נשמר גיבוי). יומן הביקורת נשאר.")) return;
    try { const r = await P().api("/api/demo/reset", { method: "POST" }); P().toast("ההדגמה אופסה", `${r.orders_removed} הזמנות, ${r.approvals_removed} בקשות. גיבוי נשמר`, "green");
      Object.values(P().refresh).forEach(f => f().catch(() => {})); } catch (err) { P().toast("לא אופסה", err.message, "amber"); }
  });

  // ---------- knowledge base: the document library ----------
  let kbDocs = [];
  const KLV = { public: "ציבורי", internal: "פנימי", confidential: "חסוי" }, KTY = { datasheet: "גיליון נתונים", spec: "מפרט", procedure: "נוהל", contract: "חוזה" };
  function kbDraw() {
    const e = P().esc, ty = $("kbType").value, lv = $("kbLevel").value;
    const docs = kbDocs.filter(d => (!ty || d.doc_type === ty) && (!lv || d.level === lv));
    $("kbTbl").innerHTML = `<table class="qt"><thead><tr><th>מסמך</th><th>סוג</th><th>ציוד</th><th>סיווג</th><th>גרסה</th><th>תאריך</th><th>עמודים</th><th>משמש את</th></tr></thead><tbody>` +
      docs.map(d => `<tr><td><a href="#/eng" data-open-doc="${e(d.id)}">${e(d.title)}</a><div class="mono small muted">${e(d.id)}</div></td><td>${e(KTY[d.doc_type] || d.doc_type || "")}</td><td class="mono small">${(d.equipment || d.tags || []).map(e).join(", ")}</td>
        <td><span class="chip ${d.level === "confidential" ? "warn" : ""}">${KLV[d.level] || e(d.level)}</span></td><td>${e(d.revision || "")}</td><td class="mono">${e(d.date || "")}</td><td class="mono">${d.pages || "-"}</td>
        <td class="small">עוזר הנדסי${(d.equipment || []).some(x => /P-10/.test(x)) ? ", סוכן הזמנות עבודה" : ""}</td></tr>`).join("") + `</tbody></table>`;
  }
  loaders.kb = async () => {
    let cat;
    try { cat = await P().api("/api/docs"); } catch (e) { $("kbTbl").innerHTML = `<p class="muted">מאגר המסמכים לא זמין: ${P().esc(e.message)}</p>`; return; }
    kbDocs = cat.documents || cat.items || cat; const e = P().esc, n = P().num;
    $("kbHint").textContent = `${kbDocs.length} מסמכים זמינים לתפקיד שלך`;
    const types = [...new Set(kbDocs.map(d => d.doc_type).filter(Boolean))], keepT = $("kbType").value, keepL = $("kbLevel").value;
    $("kbType").innerHTML = '<option value="">כל הסוגים</option>' + types.map(x => `<option value="${e(x)}">${e(KTY[x] || x)}</option>`).join(""); $("kbType").value = keepT;
    $("kbLevel").innerHTML = '<option value="">כל רמות הסיווג</option>' + Object.entries(KLV).map(([k2, v]) => `<option value="${k2}">${v}</option>`).join(""); $("kbLevel").value = keepL;
    const pages = kbDocs.reduce((s2, d) => s2 + (d.pages || 0), 0), eq = new Set(kbDocs.flatMap(d => d.equipment || d.tags || []));
    const tile = (ic, l, v, note) => `<div class="kpi kx"><span class="ki">${svg(ic)}</span><div class="kl">${l}</div><div class="kv">${n(String(v))}</div><div class="kn">${note}</div></div>`;
    $("kbKpis").innerHTML = tile(AICON.doc, "מסמכים", kbDocs.length, types.map(x => KTY[x] || x).join(" · "))
      + tile(GICON.log, "עמודים באינדקס", pages || "-", "כל עמוד ניתן לציטוט")
      + tile(AICON.wo, "פריטי ציוד מכוסים", eq.size, [...eq].slice(0, 4).join(", "))
      + tile(AICON.shield, "חסויים", kbDocs.filter(d => d.level === "confidential").length, P().me.role === "engineer" ? "אתה רואה אותם כמהנדס" : "לא מוצגים לתפקיד שלך");
    $("kbChips").innerHTML = ["רעידות", "מומנט הידוק", "CIP", "לחץ הזנה", "אחריות"].map(q => `<button class="chip" type="button" data-kbq="${q}">${q}</button>`).join("");
    kbDraw();
  };
  document.addEventListener("change", ev => { if (["kbType", "kbLevel"].includes(ev.target.id)) kbDraw(); });
  document.addEventListener("click", ev => { const c2 = ev.target.closest("[data-kbq]"); if (!c2) return; $("kbq").value = c2.dataset.kbq; $("kbForm").requestSubmit(); });
  document.addEventListener("submit", async ev => {
    if (ev.target.id !== "kbForm") return; ev.preventDefault();
    const q = $("kbq").value.trim();
    if (!q) { $("kbRes").innerHTML = '<p class="muted small">כתוב מילת חיפוש, או בחר אחת מההצעות למטה.</p>'; $("kbq").focus(); return; }
    try {
      const r = await P().api("/api/docs/search?q=" + encodeURIComponent(q)), e = P().esc;
      const hits = r.results || r.chunks || [];
      $("kbRes").innerHTML = hits.length && r.found !== false ? hits.slice(0, 6).map(h => `<div class="kb-hit"><a href="#/eng" data-open-doc="${e(h.doc_id || h.doc)}" data-page="${h.page}"><b>${e(h.title)}</b> · עמוד ${h.page}</a>
        <div class="small muted">${e((h.snippet || h.text || "").slice(0, 220))}</div></div>`).join("") : '<p class="muted">לא נמצא מידע מספק במסמכים הזמינים.</p>';
    } catch (err) { $("kbRes").innerHTML = `<p class="bad">${P().esc(err.message)}</p>`; }
  });

  // ---------- start ----------
  // A tile value is a number with its unit, so it reads left to right. When it also carries Hebrew words
  // ("₪2,275 לחודש") only the number-and-unit runs are isolated: wrapping the whole value would put the
  // Hebrew words in reverse order for a right-to-left reader. A value that is already markup is left alone.
  const HEB = /[֐-׿]/;
  function tileVal(s) {
    if (s.includes("<")) return s;
    if (!HEB.test(s)) return P().num(s);
    return s.split(/([֐-׿][֐-׿"'׳״-]*)/).map(part =>
      HEB.test(part) || !part.trim() ? part : part.replace(/^(\s*)(.*?)(\s*)$/, (_, a, mid, b) => a + P().num(mid) + b)).join("");
  }
  window.Hub = {
    outcome, bell: () => ntfLoad().catch(() => {}),
    registerView,
    // what a plug-in screen may use: the same helpers the built-in screens use
    ui: { svg, modal, closeModal, outcome, icons: ICON,
          tile: (ic, l, v, note, tone = "") => `<div class="kpi kx ${tone}"><span class="ki">${svg(ic)}</span><div class="kl">${l}</div><div class="kv">${tileVal(String(v))}</div><div class="kn">${note}</div></div>`,
          openApproval: id => { apFocus = id; if (location.hash === "#/approvals") loaders.approvals(); else location.hash = "#/approvals"; } },
    refresh: () => (loaders[current] ? loaders[current]() : Promise.resolve()).catch(() => {}),  // live update while the plant clock runs
    start() { if (started) return; started = true; netCheck(); setInterval(netCheck, 30000); show(location.hash.replace("#/", "") || "exec"); setInterval(() => {
      if (["exec", "twin"].includes(current) && loaders[current]) loaders[current]().catch(() => {}); }, 15000); },
    show, showFor, get current() { return current; },
  };
  show(location.hash.replace("#/", "") || "exec");
})();

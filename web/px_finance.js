// plug-in screen: finance. Registers itself with Hub.registerView (see hub.js and docs/PLUGIN_SCREENS.md).
// Budget against actual by month and by cost line, energy variance in three effects, forecast to year end,
// and a monthly report draft that goes to the approvals center. Every number comes from /api/finance.
(() => {
  if (!window.Hub) return;
  const $ = id => document.getElementById(id);
  const P = () => window.PC;
  const { svg, tile, outcome, openApproval } = Hub.ui;
  const IC = {
    money: "M12 3v18M17 7.5C17 5.6 14.8 4 12 4S7 5.6 7 7.5 9.2 11 12 11.5s5 1.9 5 4-2.2 3.5-5 3.5-5-1.6-5-3.5",
    delta: "M12 4l9 16H3z",
    fc: "M3 17l6-6 4 4 8-8M15 7h6v6",
    drv: "M4 20V10m6 10V4m6 16v-8m6 8V7",
    wrench: "M14.7 6.3a4 4 0 00-5.4 5.4L3 18v3h3l6.3-6.3a4 4 0 005.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z",
  };
  const KEY = "px-fin-period";
  const stored = () => { try { return localStorage.getItem(KEY) || "all"; } catch (_) { return "all"; } };
  const store = v => { try { localStorage.setItem(KEY, v); } catch (_) { /* private window: the choice is not kept */ } };
  let data = null, sel = stored(), monthChart = null, fcChart = null, wfChart = null;

  // server text mixes Hebrew with numbers and units ("765,354 m³ (+0.4%)", "0.3954 ₪/kWh"): each number with its
  // unit is isolated left-to-right, or the browser reorders it inside the right-to-left sentence
  // a sign right after a Hebrew letter is the prefix hyphen ("ב-11.11", "כ-731"), not a minus
  const U = "(?:\\s?(?:kWh\\/m³|₪\\/kWh|m³|kWh|%))?", N = "(?:(?<![\\u0590-\\u05FF])[+\\-])?₪?\\d(?:[\\d,.:]*\\d)?" + U;  // ":" keeps a time (17:00) in one piece
  const LTR = new RegExp(`(\\(${N}\\)|${N})`, "g");
  const bd = s => P().esc(s).replace(LTR, '<bdi dir="ltr">$1</bdi>');
  const sg = v => (v > 0 ? "+" : v < 0 ? "-" : "") + P().ils(Math.abs(v));
  const pc = v => v == null ? "-" : (v > 0 ? "+" : "") + v.toFixed(1) + "%";
  const tone = v => v > 0 ? "bad" : v < 0 ? "ok" : "";
  // less water is not a saving: a negative volume effect gets no colour
  const etone = (k, v) => k === "volume" && v < 0 ? "px-fin-neu" : tone(v);
  const vs = v => v > 0 ? "מעל התקציב" : v < 0 ? "מתחת לתקציב" : "לפי התקציב";
  const kfmt = v => "₪" + Math.round(v / 1000).toLocaleString("he-IL") + "K";
  const money = ctx => `${ctx.dataset.label}: ${P().ils(ctx.raw)}`;
  const dmy = iso => iso.slice(8, 10) + "." + iso.slice(5, 7);
  const loc = (v, u) => P().num(v.toLocaleString("he-IL") + " " + u), fx = (v, d2, u) => P().num(v.toFixed(d2) + " " + u);

  function kpis() {
    const n = P().num, e = P().esc, all = data.periods[0], t = all.total, f = data.forecast, d = data.driver;
    const dnote = d.key === "energy_price" ? ` · נובע מהנחת התקציב: תעריף נמוך ב-${Math.abs(data.tariff.budget_adj_pct)}% מהלוח (לדוגמה)`
      : d.key === "energy_volume" ? (d.ils < 0 ? " · פחות ייצור, לא חיסכון" : " · יותר ייצור מהתכנון: עלות של מים נוספים, לא בזבוז") : "";
    $("fnKpis").innerHTML =
      tile(IC.money, "ביצוע בתקופה", P().ils(t.actual), `${bd(data.window.label)} · ${data.window.days} ימים`)
      + tile(IC.delta, "סטייה מהתקציב", `${sg(t.variance)} (${pc(t.variance_pct)})`, `${vs(t.variance)}: ${n(P().ils(t.budget))} בתקציב לאותה תקופה`, t.variance > 0 ? "neg" : "")
      + (f ? tile(IC.fc, `תחזית ${n(f.from_label)} עד 31.12 <span class="by-est">הערכה</span>`, P().ils(f.total.point),
          `מתחילת החלון, לא מינואר · טווח ${n(P().ils(f.total.low))} עד ${n(P().ils(f.total.high))} · תקציב ${n(P().ils(f.total.budget))}`, f.total.variance > 0 ? "neg" : "")
        : tile(IC.fc, "תחזית עד 31.12", "-", `אין מספיק נתונים: ${data.forecast_reason ? "פחות מ-3 שבועות מלאים" : "השנה נגמרה"}`))
      + tile(IC.drv, "הגורם הגדול", sg(d.ils), `${e(d.name)} · מכל הסעיפים והרכיבים בתקופה${e(dnote)}`, d.ils > 0 ? "neg" : "");
  }

  function sources() {
    const e = P().esc, n = P().num, tf = data.tariff, rc = data.reconciliation, w = data.window;
    const kd = Math.abs(rc.kwh_diff_pct || 0);
    $("fnSrc").innerHTML = `<div class="px-fin-src-h"><b>התקופה בניתוח: ${bd(w.label)}</b>
        <span class="small muted">החלון שההיסטוריון של המתקן המדומה מגיש (${w.days} ימים, עד 90).${w.before ? ` השנה מ-${bd(w.before)} מחוץ לחלון, ולכן לא בניתוח.` : ""}</span></div>
      <ul class="px-fin-legend">
        <li><span class="ktag t-det">מחושב מהמתקן</span><span>אנרגיה: ייצור × אנרגיה סגולית לכל שעת ריצה (kpi_trend לפי שעה) × תעו"ז רשמי של אותה שעה, ${e(tf.level_he)}. בממוצע ${fx(tf.rate_actual, 4, "₪/kWh")} בתקופה</span></li>
        <li><span class="ktag px-fin-mix">חלקית מחושב</span><span>ממברנות: מספר ניקויי ה-CIP מיומן האירועים של המתקן. המחיר לניקוי וההפרשה להחלפה לדוגמה</span></li>
        <li><span class="ktag t-llm">סינתטי</span><span>התקציב כולו, וביצוע הכימיקלים, האחזקה, כוח האדם ואחר: ספר חשבונות לדוגמה. תקציב האנרגיה הניח תעריף נמוך ב-${n(Math.abs(tf.budget_adj_pct) + "%")} מהלוח: הנחה לדוגמה, לא שינוי תעריף אמיתי ולא תעריף עבר</span></li>
      </ul>
      <p class="small muted">איך התעריף מוחל: ${e(tf.how)} המקור: ${e(tf.source || "")}${tf.updated ? `, עודכן ${e(tf.updated)}` : ""}.</p>
      <p class="small muted">בדיקת התאמה לאותו חלון מול הסכומים בהיסטוריון: ייצור ${rc.m3_diff === 0 ? "זהה" : `שונה ב-${n(rc.m3_diff + " m³")}`} (${loc(rc.computed_m3, "m³")}),
        אנרגיה בשעות ריצה ${kd < 0.05 ? "זהה" : `שונה ב-${n(kd + "%")}`} (${loc(rc.computed_kwh, "kWh")}). עוד ${loc(rc.cip_kwh, "kWh")} נצרכו בשעות CIP ואינם בחישוב.</p>`;
  }

  function segs() {
    const e = P().esc;
    $("fnSeg").innerHTML = data.periods.map(p => `<button type="button" data-fn-p="${e(p.key)}" class="${p.key === sel ? "on" : ""}"
      title="${e(p.label)}">${e(p.month_he || p.label)}${p.partial ? "*" : ""}</button>`).join("");
  }

  function table() {
    const e = P().esc, n = P().num, p = data.periods.find(x => x.key === sel) || data.periods[0];
    const SRC = { computed: "t-det", mixed: "px-fin-mix", synthetic: "t-llm" };
    // the source tag sits next to the line's name, so it stays in view on a phone (where each line is a card)
    const row = ln => `<tr><td><b>${e(ln.name)}</b> <span class="ktag ${SRC[ln.source]}">${e(ln.source_he)}</span><div class="small muted px-fin-what">${e(ln.what || "")}</div></td>
      <td class="px-fin-n" data-l="תקציב">${n(P().ils(ln.budget))}</td><td class="px-fin-n" data-l="ביצוע">${n(P().ils(ln.actual))}</td>
      <td class="px-fin-n ${tone(ln.variance)}" data-l="סטייה ₪">${n(sg(ln.variance))}</td><td class="px-fin-n ${tone(ln.variance)}" data-l="סטייה %">${n(pc(ln.variance_pct))}</td>
      <td class="small">${bd(ln.basis)}${(ln.why || []).length ? `<ul class="px-fin-why">${ln.why.map(w => `<li>${bd(w)}</li>`).join("")}</ul>` : ""}</td></tr>`;
    $("fnTbl").innerHTML = `<table class="qt px-fin-t"><thead><tr><th>סעיף ומקור</th><th>תקציב</th><th>ביצוע</th><th>סטייה ₪</th><th>סטייה %</th><th>בסיס החישוב, ומה מסביר</th></tr></thead>
      <tbody>${p.lines.map(row).join("")}</tbody><tfoot><tr><td><b>סה"כ</b><div class="small muted">${e(p.label)} · ${p.days} ימים</div></td>
      <td class="px-fin-n" data-l="תקציב">${n(P().ils(p.total.budget))}</td><td class="px-fin-n" data-l="ביצוע">${n(P().ils(p.total.actual))}</td>
      <td class="px-fin-n ${tone(p.total.variance)}" data-l="סטייה ₪"><b>${n(sg(p.total.variance))}</b></td><td class="px-fin-n ${tone(p.total.variance)}" data-l="סטייה %">${n(pc(p.total.variance_pct))}</td>
      <td class="small muted">${p.partial ? "חודש חלקי: התקציב והביצוע הסינתטי לפי השעות שבחלון." : "סטייה = ביצוע פחות תקציב. חיובי = מעל התקציב."}</td></tr></tfoot></table>`;
    $("fnTblHint").textContent = `${p.label}: חיובי = מעל התקציב, שלילי = מתחת לו`;
    drivers(p);
  }

  function drivers(p) {
    const e = P().esc, n = P().num, en = p.energy, c = P().col;
    const steps = [["volume", "כמות"], ["efficiency", "נצילות"], ["price", "מחיר"]];
    // each effect as a bar from zero, then their sum: the axis starts at zero, so a bar's height is its size
    const vals = [...steps.map(([k]) => en[k]), en.variance];
    const col = (k, v) => k === "volume" && v < 0 ? c("--muted") : v > 0 ? c("--red") : c("--green");
    const cols = [...steps.map(([k]) => col(k, en[k])), c("--blue")];
    const d = { labels: ["כמות", "נצילות", "מחיר", "סה\"כ סטייה"], datasets: [{ label: "השפעה על עלות האנרגיה", data: vals, backgroundColor: cols, borderRadius: 4, maxBarThickness: 46 }] };
    const opt = { maintainAspectRatio: false, animation: false, plugins: { legend: { display: false }, tooltip: { callbacks: { label: money } } },
      scales: { y: { beginAtZero: true, ticks: { callback: v => (v > 0 ? "+" : v < 0 ? "-" : "") + kfmt(Math.abs(v)) } } } };
    if (wfChart) { wfChart.data = d; wfChart.options = opt; wfChart.update("none"); } else wfChart = new Chart($("fnWfChart"), { type: "bar", data: d, options: opt });
    const adj = Math.abs(en.budget_adj_pct);
    const why = {
      volume: `${loc(en.v_actual, "m³")} מול ${loc(en.v_plan, "m³")} בתכנון, כפול ${fx(en.sec_plan, 2, "kWh/m³")} בתכנון ומחיר התקציב של כל שעה${en.volume < 0 ? ". פחות ייצור, לא חיסכון" : ""}`,
      efficiency: `${fx(en.sec_actual, 3, "kWh/m³")} מול ${fx(en.sec_plan, 2, "kWh/m³")} בתכנון, כפול הכמות בפועל ומחיר התקציב של כל שעה`,
      price: `תעו"ז רשמי לפי שעה, בממוצע ${fx(en.rate_actual, 4, "₪/kWh")} (${n(Math.round(en.kwh_peak_pct || 0) + "%")} מהצריכה בפסגה), מול ${fx(en.rate_budget, 4, "₪/kWh")} בתקציב. ההפרש הוא הנחת התקציב: הלוח פחות ${n(adj + "%")}, לדוגמה` };
    const pu = p.pump;
    $("fnDrv").innerHTML = `<ul class="px-fin-drv">${steps.map(([k, l]) => `<li><span class="px-fin-dl">${l}</span><b class="px-fin-amt ${etone(k, en[k])}">${n(sg(en[k]))}</b><span class="small muted">${why[k]}</span>
        ${k === "efficiency" && pu ? `<div class="px-fin-pump"><span class="px-fin-pi">${svg(IC.wrench)}</span><div><b>ממצא אחזקה שמסביר חלק מזה: משאבה בקו ${e(pu.train)}</b>
          <span class="small">צורכת יותר מהמודל שלה מאז ${n(dmy(pu.since))}, בעלייה עד כ-${n(pu.pct_now.toFixed(1) + "%")}. בתקופה: ${loc(pu.kwh, "kWh")} עודפים ב-${pu.days} ימים,
          כ-${n(P().ils(pu.ils))} בתעו"ז לפי שעה${pu.share_of_efficiency_pct != null ? ` (במחיר התקציב כ-${n(Math.round(pu.share_of_efficiency_pct) + "%")} מאפקט הנצילות)` : ""}.
          <span class="by-est">הערכה</span> לפי מודל המשאבה של ניתוח החריגות, יום אחרי יום.</span>
          <span class="small muted">במסך ניטור ואחזקה הסכום אחר: שם האנרגיה העודפת מוכפלת בתעריף לדוגמה ${fx(pu.example_tariff, 2, "₪/kWh")} לכל השעות, וכאן בתעו"ז הרשמי של כל שעה.</span>
          <a href="#/maint" class="px-fin-link">פתח בניטור ואחזקה</a></div></div>` : ""}</li>`).join("")}</ul>
      <p class="small muted">כמות + נצילות + מחיר = ${n(sg(en.variance))}, בדיוק הסטייה של האנרגיה (${n(P().ils(en.actual))} מול ${n(P().ils(en.budget))} בתקציב). השיטה, שעה אחרי שעה: כמות לפי התכנון, נצילות לפי הכמות בפועל, מחיר לפי הצריכה בפועל. אפור: פחות ייצור, שהוא לא חיסכון.</p>`;
    $("fnWfHint").innerHTML = bd(`${p.label} · ${P().ils(en.budget)} בתקציב, ${P().ils(en.actual)} בפועל`);
  }

  function monthChartDraw() {
    const c = P().col, ch = data.chart;
    const d = { labels: ch.map(x => x.label), datasets: [
      { label: "תקציב", data: ch.map(x => (x.budget || 0) + (x.budget_rest || 0)), backgroundColor: c("--line"), stack: "b", borderRadius: 3, maxBarThickness: 34 },
      { label: "בפועל", data: ch.map(x => x.actual), backgroundColor: c("--cyan"), stack: "a", borderRadius: 3, maxBarThickness: 34 },
      { label: "תחזית", data: ch.map(x => x.forecast), backgroundColor: "rgba(245,158,11,.55)", stack: "a", borderRadius: 3, maxBarThickness: 34 }] };
    const opt = { maintainAspectRatio: false, animation: false, plugins: { legend: { labels: { boxWidth: 10 } }, tooltip: { callbacks: { label: money } } },
      scales: { x: { stacked: true, ticks: { maxRotation: 0, autoSkip: false, callback: function (v) { return this.getLabelForValue(v).split(" (")[0]; } } },
        y: { stacked: true, beginAtZero: true, ticks: { callback: kfmt } } } };
    if (monthChart) { monthChart.data = d; monthChart.update("none"); } else monthChart = new Chart($("fnMonthChart"), { type: "bar", data: d, options: opt });
    const part = ch.filter(x => x.partial).map(x => x.label);
    $("fnMonthNote").textContent = `סכום כל הסעיפים לחודש.${part.length ? ` חודש חלקי (${part.join(", ")}): התקציב לפי השעות שבחלון, ובחודש הנוכחי גם יתרת החודש.` : ""}`
      + (data.forecast ? ` תחזית: קצב ${data.forecast.run_rate_days} הימים האחרונים, כל שעה בתעריף שלה. ההנחות בכרטיס התחזית.` : " אין תחזית: ראה כרטיס התחזית.");
  }

  function fcChartDraw() {
    const c = P().col, cu = data.cumulative, f = data.forecast;
    const d = { labels: cu.map(x => x.label), datasets: [
      { label: "טווח נמוך", data: cu.map(x => x.low), borderColor: "transparent", pointRadius: 0, fill: false },
      { label: "טווח", data: cu.map(x => x.high), borderColor: "transparent", backgroundColor: "rgba(245,158,11,.16)", pointRadius: 0, fill: "-1" },
      { label: "תקציב מצטבר", data: cu.map(x => x.budget), borderColor: c("--muted"), borderDash: [5, 4], pointRadius: 2, borderWidth: 1.5 },
      { label: "בפועל", data: cu.map(x => x.actual), borderColor: c("--cyan"), backgroundColor: c("--cyan"), pointRadius: 3, borderWidth: 2.5 },
      { label: "תחזית", data: cu.map(x => x.forecast), borderColor: c("--amber"), borderDash: [6, 4], pointRadius: 3, borderWidth: 2 }] };
    const opt = { maintainAspectRatio: false, animation: false, spanGaps: false,
      plugins: { legend: { labels: { boxWidth: 10, filter: it => it.text !== "טווח נמוך" } }, tooltip: { callbacks: { label: ctx => ctx.raw == null ? null : money(ctx) } } },
      scales: { x: { ticks: { maxRotation: 0 } }, y: { ticks: { callback: kfmt } } } };
    if (fcChart) { fcChart.data = d; fcChart.update("none"); } else fcChart = new Chart($("fnFcChart"), { type: "line", data: d, options: opt });
    const e = P().esc, n = P().num;
    $("fnFcBox").innerHTML = f ? `<div class="px-fin-fc">
        <div><span class="small muted">סך העלות עד 31.12</span><b>${n(P().ils(f.total.point))}</b><span class="small">טווח ${n(P().ils(f.total.low))} עד ${n(P().ils(f.total.high))}</span>
          <span class="small ${tone(f.total.variance)}">${n(sg(f.total.variance))} מול תקציב ${n(P().ils(f.total.budget))}</span></div>
        <div><span class="small muted">מזה אנרגיה</span><b>${n(P().ils(f.energy.point))}</b><span class="small">טווח ${n(P().ils(f.energy.low))} עד ${n(P().ils(f.energy.high))}</span>
          <span class="small ${tone(f.energy.variance)}">${n(sg(f.energy.variance))} מול תקציב ${n(P().ils(f.energy.budget))}</span></div></div>
      <h4 class="px-fin-h4">ההנחות</h4><ul class="px-fin-assume">${f.assumptions.map(a => `<li>${bd(a)}</li>`).join("")}</ul>
      <p class="small muted">התחזית והתקציב שמולה הם לתקופה ${n(f.from_label)} עד 31.12, לא לשנה מינואר: לפני ${n(f.from_label)} אין נתונים בחלון.</p>`
      : `<p class="muted small">${bd(data.forecast_reason || "אין תחזית: לא נשארו שעות עד סוף השנה.")}</p>`;
  }

  function reportDraw() {
    const e = P().esc, n = P().num, r = data.report, rq = data.request;
    $("fnReport").innerHTML = `<h3 class="px-fin-rt">${bd(r.title)}</h3>${r.sentences.map(s => `<p>${bd(s)}</p>`).join("")}`;
    $("fnRepHint").textContent = "נבנה בקוד מהמספרים שבמסך. בלי מודל שפה";
    const b = $("fnSend"), st = $("fnSendState");
    const asOf = iso => iso ? `${dmy(iso)} ${iso.slice(11, 16)}` : "";
    const open = (id, l) => `<button type="button" class="ghost" data-fn-open="${e(id)}">${l} ${e(id)}</button>`;
    b.hidden = false; b.disabled = !data.can_send; st.innerHTML = "";
    const who = data.can_send ? "" : '<span class="small muted">שליחה לאישור: מפעיל או מהנדס. צפייה והורדה פתוחות לכולם.</span>';
    if (!rq) { st.innerHTML = who; return; }
    const live = rq.status === "PENDING" || rq.status === "RETURNED";
    if (rq.same && live) {  // these very numbers are already waiting
      b.hidden = true;
      st.innerHTML = open(rq.id, `${rq.status === "RETURNED" ? "הוחזרה לבדיקה" : "ממתינה לאישור"} · פתח את הבקשה`);
    } else if (rq.same && rq.status === "APPROVED") {
      b.hidden = true;
      st.innerHTML = `<span class="ktag t-det">הדוח אושר${rq.reviewer ? " על ידי " + e(rq.reviewer) : ""}</span> ${open(rq.id, "פתח את ההחלטה")}`;
    } else if (rq.status === "APPROVED") {
      st.innerHTML = `<span class="small">דוח החודש לפי המספרים של ${n(asOf(rq.as_of))} אושר${rq.reviewer ? " על ידי " + e(rq.reviewer) : ""}. המספרים השתנו מאז, ואפשר לשלוח את הגרסה המעודכנת.</span> ${open(rq.id, "פתח את ההחלטה")} ${who}`;
    } else if (live) {
      st.innerHTML = `<span class="small">בקשה לפי המספרים של ${n(asOf(rq.as_of))} עדיין ${rq.status === "RETURNED" ? "הוחזרה לבדיקה" : "ממתינה"}. המספרים השתנו מאז: אפשר לשלוח גרסה מעודכנת, והמאשר יראה את שתיהן.</span> ${open(rq.id, "פתח את הבקשה")} ${who}`;
    } else if (rq.status === "REJECTED") {
      st.innerHTML = `<span class="small warn-t">הבקשה הקודמת (${e(rq.id)}) נדחתה. אפשר לשלוח שוב.</span> ${who}`;
    } else st.innerHTML = who;
  }

  async function load() {
    let d;
    const fail = html => {  // nothing to show: no numbers, no draft, no send button
      data = null; $("fnKpis").innerHTML = html;
      ["fnSrc", "fnTbl", "fnDrv", "fnFcBox", "fnReport", "fnSendState", "fnMonthNote", "fnSeg"].forEach(id => { if ($(id)) $(id).innerHTML = ""; });
      const b = $("fnSend"); if (b) { b.hidden = true; b.disabled = true; }
    };
    try { d = await P().api("/api/finance"); } catch (err) { fail(`<p class="bad">לא נטען: ${P().esc(err.message)}</p>`); return; }
    if (!d.available) { fail(`<div class="card px-fin-miss"><b>אי אפשר לחשב את המסך</b><p>${P().esc(d.missing || "")}</p></div>`); return; }
    data = d;
    if (!data.periods.some(p => p.key === sel)) sel = "all";
    kpis(); sources(); segs(); table(); monthChartDraw(); fcChartDraw(); reportDraw();
  }

  document.addEventListener("click", ev => {
    const b = ev.target.closest("[data-fn-p]"); if (!b || !data) return;
    sel = b.dataset.fnP; store(sel);
    document.querySelectorAll("[data-fn-p]").forEach(x => x.classList.toggle("on", x === b));
    table();
  });
  document.addEventListener("click", ev => { const b = ev.target.closest("[data-fn-open]"); if (b) openApproval(b.dataset.fnOpen); });
  document.addEventListener("click", async ev => {
    if (!ev.target.closest("#fnCsv") || !data) return;
    const st = $("fnCsvState");
    try {
      const r = await fetch(`/api/finance/variance.csv?period=${encodeURIComponent(sel)}`, { headers: (window.pcAuth && window.pcAuth()) || {} });
      if (!r.ok) throw new Error(r.statusText);
      const blob = await r.blob(), name = `variance_${data.year}_${sel}.csv`;
      const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      const p = data.periods.find(x => x.key === sel);
      st.textContent = `ירד: ${name} · ${p.lines.length + 1} שורות, ${p.label}. נרשם ביומן הביקורת`;
    } catch (err) { st.textContent = "ההורדה נכשלה: " + err.message; }
  });
  document.addEventListener("click", async ev => {
    const b = ev.target.closest("#fnSend"); if (!b || !data) return;
    b.disabled = true;
    try {
      const r = await P().api("/api/finance/report", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const e = P().esc;
      await load(); Hub.bell();
      const body = `<h4>הטיוטה שנשלחה</h4><div class="px-fin-sent">${(r.request || "").split("\n").filter(Boolean).map(s => `<p>${bd(s)}</p>`).join("")}</div>
        <h4>ראיות שצורפו</h4><ul>${(r.evidence || []).map(x => `<li>${bd(x)}</li>`).join("")}</ul>`;
      outcome(r.duplicate ? "כבר יש בקשה פתוחה לדוח הזה" : "הדוח נשלח לאישור. זה מה שקרה", r.duplicate ? [
        { l: "לא נוצרה בקשה חדשה", note: "לאותם מספרים יש בקשה פתוחה אחת. כך ההנהלה לא מקבלת אותו דוח פעמיים", state: "done" },
        { l: `הבקשה הקיימת: ${r.id}`, note: "ממתינה למהנדס שלא שלח אותה", state: "now" }] : [
        { l: `נוצרה בקשה ${r.id}`, note: r.title, state: "done" },
        { l: "נכנסה למרכז האישורים", note: `${(r.evidence || []).length} ראיות צורפו · סיכון ${r.risk}`, state: "done" },
        { l: "נרשמה ביומן הביקורת", note: `נשלחה על ידי ${P().me.name}`, state: "done" },
        { l: "ממתינה למהנדס שלא שלח אותה", note: "מי ששלח לא יכול לאשר. עד אז שום דבר לא מועבר", state: "now" },
        { l: "אחרי אישור: הטיוטה עוברת להנהלה כמסמך פנימי", note: r.action, state: "next" }],
        body, [{ href: "#/approvals", focus: r.id, label: "פתח את הבקשה במרכז האישורים" }]);
    } catch (err) { P().toast("לא נשלח", err.message, "amber"); b.disabled = false; }
  });

  Hub.registerView({
    id: "finance", title: "כספים: תקציב מול ביצוע",
    sub: "עלות התפעול מול התקציב, ניתוח סטיות ותחזית לסוף השנה. האנרגיה מחושבת מהמתקן, שאר הסעיפים לדוגמה",
    icon: IC.money, after: "roi", modes: ["m5"],
    tour: ["כספים", "תקציב מול ביצוע: האנרגיה מחושבת מההיסטוריון של המתקן, כל שעה בתעו\"ז הרשמי שלה, והסטייה מתפרקת לכמות, נצילות ומחיר. חלק מהנצילות מוסבר בממצא המשאבה מהאחזקה. משם תחזית לסוף השנה וטיוטת דוח שעוברת לאישור.",
      "להצביע על הכרטיס 'אנרגיה: מה הזיז את העלות' ועל הקישור לאחזקה. להגיד במפורש: התקציב ושאר הסעיפים סינתטיים, ואפקט המחיר הוא הנחת התקציב לדוגמה. האנרגיה מחושבת."],
    html: `<div id="fnKpis" class="kpi-row k4"></div>
      <article class="card px-fin-srcc"><div id="fnSrc" class="px-fin-src"></div></article>
      <section class="row px-fin-row">
        <article class="card"><div class="card-h band"><h2>תקציב מול ביצוע לפי חודש</h2><span class="hint">כל הסעיפים, ₪</span></div>
          <div class="chart-box"><canvas id="fnMonthChart"></canvas></div><p id="fnMonthNote" class="small muted"></p></article>
        <article class="card"><div class="card-h band"><h2>תחזית עד סוף השנה</h2><span class="hint">מצטבר, ₪. בפועל, קצב וטווח</span></div>
          <div class="chart-box"><canvas id="fnFcChart"></canvas></div><div id="fnFcBox"></div></article>
      </section>
      <article class="card"><div class="card-h band"><h2>ניתוח סטיות לפי סעיף</h2><span class="hint" id="fnTblHint"></span></div>
        <div class="px-fin-bar"><div class="seg px-fin-seg" id="fnSeg" role="group" aria-label="תקופה"></div>
          <div class="px-fin-csv"><button type="button" class="ghost" id="fnCsv">הורד CSV</button><span id="fnCsvState" class="small muted" aria-live="polite"></span></div></div>
        <div id="fnTbl" class="tbl-wrap"></div><p class="small muted">* חודש חלקי. התקופה שנבחרה כאן חלה גם על פירוק האנרגיה למטה.</p></article>
      <section class="row px-fin-row">
        <article class="card"><div class="card-h band"><h2>אנרגיה: מה הזיז את העלות</h2><span class="hint" id="fnWfHint"></span></div>
          <div class="chart-box"><canvas id="fnWfChart"></canvas></div><div id="fnDrv"></div></article>
        <article class="card"><div class="card-h band"><h2>טיוטת הדוח החודשי</h2><span class="hint" id="fnRepHint"></span></div>
          <div id="fnReport" class="px-fin-report"></div>
          <div class="px-fin-acts"><button type="button" id="fnSend">שלח לאישור הנהלה</button><span id="fnSendState"></span></div>
          <p class="small muted">הדוח לא נשלח החוצה. הוא נכנס למרכז האישורים, ומהנדס שלא שלח אותו מחליט.</p></article>
      </section>`,
    load,
  });
})();

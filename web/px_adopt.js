// plug-in screen: adopt. Registers itself with Hub.registerView (see hub.js and docs/PLUGIN_SCREENS.md).
// Adoption counted from the system's own records (audit log, model-call log, approvals and work orders), and a
// value ledger: what the portfolio estimates against what the data measured. Every number comes from /api/adopt
// (adopt.py); the screen only draws it. Read only: no button here creates anything.
// Privacy: below engineer the API sends totals, groups of 3 or more and the viewer's own row, nothing about
// another person; the screen draws what it gets and says so.
(() => {
  if (!window.Hub || !Hub.registerView) return;
  const P = () => window.PC;
  const $ = id => document.getElementById(id);
  const { svg, tile } = Hub.ui;
  const IC = {
    people: "M16 19v-1a4 4 0 00-4-4H6a4 4 0 00-4 4v1M9 10a3 3 0 100-6 3 3 0 000 6zM22 19v-1a4 4 0 00-3-3.9M16 4.1a3 3 0 010 5.8",
    cal: "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4",
    off: "M12 3a9 9 0 110 18 9 9 0 010-18zM5.6 5.6l12.8 12.8",
    ruler: "M3 17l6-6 4 4 8-8M15 7h6v6",
    step: "M5 12h14M13 6l6 6-6 6",
    lock: "M6 11h12v9H6zM9 11V8a3 3 0 016 0v3",
  };
  const TYPES = ["sign_in", "question", "proposal", "decision", "upload", "action"];
  const TYPE_HE = { sign_in: "כניסות", question: "שאלות", proposal: "הצעות", decision: "החלטות", upload: "העלאות", action: "פעולות אחרות" };
  const TYPE_ONE = { sign_in: "כניסה אחת", question: "שאלה אחת", proposal: "הצעה אחת", decision: "החלטה אחת", upload: "העלאה אחת", action: "פעולה אחרת אחת" };
  const ST = { measured: ["נמדד", "ok"], too_soon: ["טרם חלף מספיק זמן", "mid"], estimate: ["מוערך בלבד", "px-ado-est"],
    not_measurable: ["לא ניתן למדידה בסימולציה", "px-ado-nm"], no_before: ["אין חלון לפני", ""] };
  const LRM = "‎";  // a left-to-right mark first, so the RTL canvas draws "-24", not "24-"
  let D = null, people = null, role = "", cipI = null;
  const charts = {};
  const fx = (v, d = 0) => v == null || Number.isNaN(+v) ? "-" : (+v).toLocaleString("he-IL", { minimumFractionDigits: d, maximumFractionDigits: d });
  const sgn = (v, d = 0) => v == null ? "-" : (v > 0 ? "+" : v < 0 ? "−" : "") + fx(Math.abs(v), d);
  const shek = v => v == null ? "-" : (v < 0 ? "−" : "") + "₪" + fx(Math.abs(v));
  const dmy = iso => iso ? `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(0, 4)}` : "-";
  const dmyt = iso => iso ? dmy(iso) + (iso.length > 10 ? " " + iso.slice(11, 16) : "") : "-";
  const chip = s => { const [t, c] = ST[s] || [s, ""]; return `<span class="chip ${c}">${P().esc(t)}</span>`; };

  function chart(id, cfg) {
    if (charts[id]) { charts[id].data = cfg.data; charts[id].options = cfg.options; charts[id].update("none"); return; }
    charts[id] = new Chart($(id), cfg);
  }
  const axisFont = { font: { size: 10 } };
  const baseOpts = (extra = {}) => ({ animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
    plugins: { legend: { display: true, position: "bottom", labels: { boxWidth: 10, font: { size: 11 }, color: P().col("--muted"), filter: i => !!i.text } } },
    scales: { x: { ticks: { maxTicksLimit: 8, ...axisFont } }, y: { beginAtZero: true, ticks: { maxTicksLimit: 5, precision: 0, ...axisFont } } }, ...extra });

  // ---------- KPI tiles ----------
  function drawKpis() {
    const a = D.adoption, L = D.value.ledger, e = P().esc, n = P().num;
    const nv = a.never_count;
    const who = a.can_see_names ? (nv ? a.never_signed_in.map(p => e(p.name)).join(", ") : "כולם נכנסו לפחות פעם אחת")
      : (nv ? "השמות מוצגים למהנדס בלבד" : "כולם נכנסו לפחות פעם אחת");
    $("adKpis").innerHTML =
      tile(IC.people, "פעלו ב-7 הימים האחרונים", `${a.active_7}/${a.registered}`, "משתמשים רשומים עם רשומה אחת לפחות · שעון קיר", a.active_7 ? "" : "warn")
      + tile(IC.cal, "פעלו ב-30 הימים האחרונים", `${a.active_30}/${a.registered}`, `${n(fx(a.events))} רשומות של אנשים ביומנים, מכל הזמן`)
      + tile(IC.off, "לא נכנסו אף פעם", nv, who, nv ? "warn" : "")
      + tile(IC.ruler, "מהערך הנטען, כמה נמדד", L.measured_pct == null ? "-" : L.measured_pct + "%",
        `${n(shek(L.measured_ils_year))} מתוך ${n(shek(L.claimed_ils_year))} לשנה <span class="by-est">השאר הערכה</span>`, L.measured_pct ? "" : "warn");
  }

  // ---------- privacy, read errors, the finding and what to do ----------
  function drawFind() {
    const e = P().esc, n = P().num, a = D.adoption, V = D.value, L = V.ledger, C = V.cip, pv = a.privacy;
    $("adPriv").innerHTML = `<div class="px-ado-ph">${svg(IC.lock)}<b>${e(pv.purpose)}</b></div>
      <p>${e(pv.who_sees)} ${a.can_see_names ? "אתה מהנדס, ולכן אתה רואה שמות." : "אתה רואה כאן סכומים ואת השורה שלך."}</p>
      <p class="px-ado-anon">${e(pv.anonymity)}</p>`;
    const errs = [...new Set([...(a.read_errors || []), ...(V.read_errors || [])])];
    $("adErr").innerHTML = errs.map(x => `<p>${e(x)}</p>`).join("");
    $("adErr").hidden = !errs.length;
    $("adReal").innerHTML = `<b>רשומות אמיתיות, מספרים קטנים.</b> ${e(a.note)}`;
    const steps = a.next_steps;
    const stepsHtml = steps.length ? `<ol class="px-ado-steps">${steps.map(s => `<li class="${s.me ? "px-ado-mine" : ""}"><div class="px-ado-sh"><b>${e(s.name)}</b><span class="chip">${e(s.role_he)}</span></div>
        <div class="small muted">${e(s.why)}</div><div class="px-ado-do">${svg(IC.step)}<span>${e(s.step)}</span></div></li>`).join("")}</ol>`
      : `<p class="small muted">${a.can_see_names ? "כל הרשומים פעלו ב-30 הימים האחרונים והגישו או החליטו, ולכן הכללים לא מציעים הדרכה כרגע."
        : "לפי הכללים אין לך צעד הדרכה פתוח. הרשימה לפי אדם מוצגת למהנדס בלבד."}</p>`;
    const cipLine = C.measured
      ? `מה שכן נמדד: ${n(fx(C.measured))} ניקויי ממברנות בהיסטוריה המדומה. בממוצע ספיקה מתוקנת ${n(sgn(C.avg_npf_pct, 1) + "%")}, כמו במסך הכימיקלים.${C.avg_ils_window != null
        ? ` הפרש אנרגיה בחלון המדידה (48 שעות): ${n(shek(C.avg_ils_window))} לניקוי בממוצע, בתעריף הרשמי, מול ${n(shek(C.chem_ils_per_clean))} כימיקלים לניקוי (מחירים לדוגמה) וכ-${n(fx(C.avg_hours_offline))} שעות בלי ייצור. ${e(C.why)}` : ""} זה תפעול, לא יוזמת AI, ולכן לא נכנס לסכום הנטען.`
      : "עוד אין ניקוי ממברנות עם 48 שעות פעולה אחריו, ולכן גם הוא לא נמדד.";
    const nv = a.never_count;
    $("adFind").innerHTML = `<div class="px-ado-fcol">
        <div class="px-ado-fh">${svg(IC.people)}<b>אימוץ</b></div>
        <p class="px-ado-lead">${n(fx(a.active_7))} מתוך ${n(fx(a.registered))} המשתמשים הרשומים פעלו ב-7 הימים האחרונים, ${n(fx(a.active_30))} ב-30 הימים.
          ${nv === 1 ? "אחד לא נכנס אף פעם." : nv ? `${n(fx(nv))} לא נכנסו אף פעם.` : ""}</p>
        <div class="px-ado-cap">${a.can_see_names ? "ההדרכה הבאה, לפי כללים כתובים" : "הצעד הבא שלך, לפי כללים כתובים"}</div>${stepsHtml}
      </div>
      <div class="px-ado-fcol">
        <div class="px-ado-fh">${svg(IC.ruler)}<b>ערך</b></div>
        <p class="px-ado-lead">מתוך ${n(shek(L.claimed_ils_year))} לשנה שתיק היוזמות מעריך, ${n(shek(L.measured_ils_year))} נמדדו (${n(fx(L.measured_pct) + "%")}). כל השאר הערכה.</p>
        <p class="small">${cipLine}</p>
        <div class="chips px-ado-cnt"><span class="chip ok">${n(fx(L.counts.measured))} נמדד</span><span class="chip mid">${n(fx(L.counts.too_soon))} טרם חלף מספיק זמן</span><span class="chip px-ado-est">${n(fx(L.counts.estimate))} מוערך בלבד</span><span class="chip px-ado-nm">${n(fx(L.counts.not_measurable))} לא ניתן למדידה בסימולציה</span></div>
        <p class="small px-ado-next"><b>כדי שהאחוז יעלה:</b> לכל יוזמה מדד תוצאה, נתוני בסיס מלפני ההטמעה ותאריך התחלה. מה חסר לכל שורה כתוב בספר הערך למטה.</p>
      </div>`;
  }

  // ---------- adoption: people, roles, features, trend ----------
  function drawPeople() {
    const e = P().esc, n = P().num, a = D.adoption, eng = a.can_see_names;
    $("adRoleTabs").hidden = !eng;
    $("adPeopleCap").textContent = eng ? "לפי אדם" : "השורה שלך";
    document.querySelectorAll("[data-ad-role]").forEach(b => b.classList.toggle("on", b.dataset.adRole === role));
    const H = ["אדם", "תפקיד", "מחלקה (דוגמה)", ...TYPES.map(t => TYPE_HE[t]), "פעילות אחרונה"];
    const rows = people || [];
    $("adPeople").innerHTML = rows.length ? `<table class="qt px-ado-pt"><thead><tr>${H.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map(p =>
      `<tr class="${p.never_signed_in ? "px-ado-never" : ""}"><td class="px-ado-who" data-l="${H[0]}"><b>${e(p.name)}</b>${p.me || p.id === a.me ? ' <span class="chip kind">אתה</span>' : ""}${p.never_signed_in ? ' <span class="chip mid">אין כניסה</span>' : ""}</td>
        <td data-l="${H[1]}">${e(p.role_he)}</td><td data-l="${H[2]}">${e(p.dept || "-")}</td>
        ${TYPES.map((t, i) => `<td class="mono ${p.counts_30[t] ? "" : "muted"}" data-l="${H[3 + i]}">${n(fx(p.counts_30[t]))}</td>`).join("")}
        <td class="mono px-ado-nw" data-l="${H[9]}">${n(e(dmyt(p.last)))}</td></tr>`).join("")}</tbody></table>`
      : `<p class="small muted">${eng ? "אין משתמשים בתפקיד הזה." : "אין לך שורה ביומנים."}</p>`;
    $("adPeopleNote").textContent = eng
      ? `ספירה של 30 הימים האחרונים לפי שעון קיר, עד ${dmyt(a.now)}. "פעילות אחרונה" מכל הזמן.`
      : `ספירה של 30 הימים האחרונים לפי שעון קיר, עד ${dmy(a.now)}. שורות של אנשים אחרים מוצגות למהנדס בלבד.`;
    const cnt = (v, t) => v === 1 ? TYPE_ONE[t] : `${n(fx(v))} ${TYPE_HE[t]}`;
    const grp = (g, label) => `<div class="px-ado-grp"><b>${e(label)}</b><span>${n(fx(g.active_30) + "/" + fx(g.users))} פעלו ב-30 יום${g.never ? ` · ${g.never === 1 ? "אחד לא נכנס" : n(fx(g.never)) + " לא נכנסו"}` : ""}</span>
      <i>${TYPES.filter(t => g.counts_30[t]).map(t => cnt(g.counts_30[t], t)).join(" · ") || "אין רשומות ב-30 יום"}</i></div>`;
    const small = h => h ? `<div class="px-ado-grp px-ado-hid"><b>קבוצות קטנות מ-3 אנשים: לא מוצג</b></div>` : "";
    $("adRoles").innerHTML = a.by_role.map(g => grp(g, g.label)).join("") + small(a.by_role_hidden);
    $("adDepts").innerHTML = a.by_dept.map(g => grp(g, g.label)).join("") + small(a.by_dept_hidden);
    $("adDeptNote").textContent = a.dept_note || "";
  }

  function drawFeatures() {
    const e = P().esc, n = P().num, a = D.adoption, used = a.features_used, mx = Math.max(1, ...used.map(f => f.count_30));
    $("adUsed").innerHTML = used.length ? used.map(f => `<div class="px-ado-fb"><span class="px-ado-fl">${e(f.label)}</span>
        <span class="px-ado-ft"><i style="width:${Math.round(100 * f.count_30 / mx)}%"></i></span><b class="mono">${n(fx(f.count_30))}</b>
        <span class="small muted px-ado-nw">${f.users_30 === 1 ? "אדם אחד" : n(fx(f.users_30)) + " אנשים"}</span></div>`).join("")
      : `<p class="small muted">אף יכולת לא שימשה ב-30 הימים האחרונים. בארגון יופיע כאן כמה פעמים השתמשו בכל יכולת וכמה אנשים.</p>`;
    $("adUnused").innerHTML = a.features_unused.length ? a.features_unused.map(f => `<span class="chip">${e(f.label)}</span>`).join("") : `<span class="small muted">כל היכולות שימשו.</span>`;
    const T = a.trend, c = k => P().col(k);
    chart("adTrendChart", { type: "bar", data: { labels: T.map(t => P().dm(t.d)), datasets: [
      { label: "משתמשים פעילים", data: T.map(t => t.active), backgroundColor: c("--cyan"), borderRadius: 3, yAxisID: "y", order: 2 },
      { type: "line", label: "פעולות (בלי כניסות)", data: T.map(t => t.actions), borderColor: c("--amber"), backgroundColor: c("--amber"), pointRadius: 2, borderWidth: 2, tension: .25, yAxisID: "y1", order: 1 }] },
      options: baseOpts({ scales: { x: { ticks: { maxTicksLimit: 8, ...axisFont } }, y: { beginAtZero: true, position: "left", suggestedMax: a.registered, ticks: { precision: 0, ...axisFont } },
        y1: { beginAtZero: true, grace: "10%", position: "right", grid: { drawOnChartArea: false }, ticks: { precision: 0, maxTicksLimit: 5, ...axisFont } } } }) });
    $("adTrendNote").textContent = a.span.first
      ? `היומנים מכסים ${a.span.days} ימים, מ-${dmy(a.span.first)} עד ${dmy(a.span.last)}. נקודה לכל יום, שעון קיר.`
      : "עוד אין רשומות. בארגון יופיעו כאן משתמשים פעילים ופעולות לכל יום.";
  }

  // ---------- value ledger ----------
  function drawLedger() {
    const e = P().esc, n = P().num, V = D.value, L = V.ledger;
    const order = { measured: 0, too_soon: 1, estimate: 2, not_measurable: 3 };
    const rows = [...L.rows].sort((x, y) => (order[x.status] ?? 4) - (order[y.status] ?? 4));
    const H = ["יוזמה או שינוי", "הערכה לשנה", "מה נמדד", "שימוש בפועל", "סטטוס", "מה צריך כדי למדוד"];
    $("adLedger").innerHTML = `<table class="qt px-ado-lt"><thead><tr>${H.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map(r =>
      `<tr class="px-ado-${e(r.status)}"><td data-l="${H[0]}"><b>${e(r.name)}</b><div class="small muted">${e(r.kind === "initiative" ? "תיק היוזמות · " + r.stage_he : r.kind === "approved" ? `${r.kind_he} · אושרה ${dmy(r.decided_day)}` : "היסטוריית המתקן המדומה")}</div></td>
        <td class="mono px-ado-nw" data-l="${H[1]}">${r.estimate_ils_year != null ? `${n(shek(r.estimate_ils_year))} <span class="by-est">הערכה</span>` : "-"}<div class="small muted px-ado-wrap">${e(r.estimate_basis || "")}</div></td>
        <td class="small" data-l="${H[2]}">${e(r.measured)}</td><td class="small" data-l="${H[3]}">${e(r.use)}</td>
        <td data-l="${H[4]}">${chip(r.status)}</td><td class="small" data-l="${H[5]}">${e(r.needed || "-")}</td></tr>`).join("")}</tbody></table>`;
    $("adLedgerNote").innerHTML = `<p><b>אישור לא משנה את הנתונים.</b> ${e(V.simulator_note)}</p>
      ${L.not_estimated.length ? `<p class="muted">לא בספר: ${L.not_estimated.map(x => e(x)).join(", ")}, כי אין לה הערכה בתיק.</p>` : ""}
      <p class="muted">הערכות הערך הן של תיק היוזמות (אותה פונקציה, אותן הנחות). סכום ההערכות ${n(shek(L.claimed_ils_year))} לשנה.</p>`;
  }

  // ---------- CIP before and after ----------
  function drawCip() {
    const e = P().esc, n = P().num, C = D.value.cip, cl = C.cleans;
    if (!cl.length) { $("adCipBody").innerHTML = `<p class="small muted">אין ניקויים בהיסטוריה, ולכן אין מה למדוד לפני ואחרי.</p>`; $("adCipTabs").innerHTML = ""; $("adCipTbl").innerHTML = ""; return; }
    if (cipI == null || !cl[cipI]) { const m = cl.map((c, i) => [c, i]).filter(([c]) => c.status === "measured"); cipI = m.length ? m[m.length - 1][1] : cl.length - 1; }
    $("adCipTabs").innerHTML = cl.map((c, i) => `<button type="button" data-ad-cip="${i}" class="${i === cipI ? "on" : ""}">קו ${e(c.train)} · ${n(e(dmy(c.ts)))}</button>`).join("");
    const c = cl[cipI], col = k => P().col(k);
    if (charts.adCipChart) { charts.adCipChart.destroy(); delete charts.adCipChart; }  // its canvas is redrawn below
    let body, draw = null;
    if (c.status === "measured") {
      const S = c.series, pt = w => S.filter(p => p.w === w).map(p => ({ x: p.h, y: p.v }));
      const x0 = S[0].h, x1 = S[S.length - 1].h;
      const hr = v => LRM + (v > 0 ? "+" : "") + fx(v);
      draw = () => chart("adCipChart", { type: "line", data: { datasets: [
        { label: "לפני הניקוי", data: pt("before"), borderColor: col("--muted"), backgroundColor: "transparent", pointRadius: 0, borderWidth: 2 },
        { label: "אחרי החזרה לשירות", data: pt("after"), borderColor: col("--green"), backgroundColor: "transparent", pointRadius: 0, borderWidth: 2 },
        { label: "ממוצע לפני = 100", data: [{ x: x0, y: 100 }, { x: x1, y: 100 }], borderColor: col("--muted"), borderDash: [5, 4], pointRadius: 0, borderWidth: 1 }] },
        options: baseOpts({ interaction: { mode: "nearest", axis: "x", intersect: false },
          plugins: { legend: { display: true, position: "bottom", labels: { boxWidth: 10, font: { size: 11 }, color: col("--muted") } },
            tooltip: { callbacks: { title: it => it.length ? "שעה " + hr(it[0].parsed.x) : "" } } },
          scales: { x: { type: "linear", min: x0, max: x1, title: { display: true, text: "שעות מתחילת הניקוי (שעון המתקן)", font: { size: 10 }, color: col("--muted") },
            ticks: { stepSize: 12, includeBounds: false, callback: v => hr(v), ...axisFont } },
          y: { ticks: { maxTicksLimit: 5, ...axisFont } } } }) });
      const fl = c.flags.length ? `<ul class="px-ado-flags">${c.flags.map(f => `<li>${e(f)}</li>`).join("")}</ul>`
        : `<p class="small">שום גורם אחר לא זז מעבר לסף (טמפרטורה ${n("0.5°C")}, עומס ${n("2%")}, מליחות ${n("1%")}, עכירות ${n("50%")}).</p>`;
      body = `<div class="px-ado-g2"><div><div class="px-ado-cap">ספיקה מתוקנת (NPF) כאחוז מהממוצע שלפני <span class="muted">(הפער באמצע: הקו מושבת לניקוי)</span></div><div class="chart-box"><canvas id="adCipChart"></canvas></div></div>
        <div class="px-ado-nums">
          <div><span>ספיקה מתוקנת, כמו במסך הכימיקלים</span><b>${n(sgn(c.npf_pct, 1) + "%")}</b><i>${n(fx(c.npf_before, 3))} ← ${n(fx(c.npf_after, 3))} · פיזור לפני ${n(fx(c.npf_sd_before_pct, 1) + "%")}</i></div>
          <div><span>אנרגיה סגולית</span><b>${n(sgn(c.sec_pct, 1) + "%")}</b><i>${n(fx(c.sec_before, 3))} ← ${n(fx(c.sec_after, 3) + " kWh/m³")}</i></div>
          <div><span>הפרש אנרגיה בחלון המדידה (48 שעות)</span><b>${n(fx(c.kwh_window) + " kWh")}</b><i>${c.ils_window != null ? n(shek(c.ils_window)) + " בתעריף הרשמי, שעה בשעה" : "תעריף לא זמין"} · ${n(fx(c.m3_window) + " m³")}</i></div>
          <div><span>עלות הניקוי</span><b>${n(shek(c.chem_ils))}</b><i>כימיקלים לפי מסך הכימיקלים, מחירים לדוגמה · ${n(fx(c.hours_offline))} שעות בלי ייצור</i></div>
          <div><span>מה עוד זז, לפני ← אחרי</span><b>${n(fx(c.temp_before, 1))} ← ${n(fx(c.temp_after, 1) + "°C")}</b><i>עומס ${n(sgn(c.load_pct, 1) + "%")} · מליחות ${n(sgn(c.salinity_pct, 1) + "%")} · עכירות ${n(fx(c.turb_before, 2))} ← ${n(fx(c.turb_after, 2) + " NTU")}</i></div>
        </div></div>
        <p class="px-ado-why">${e(C.why)}</p>
        ${fl}
        <p class="small muted">חלון לפני: ${n(e(dmyt(c.window_before[0])))} עד ${n(e(dmyt(c.window_before[1])))}, ${n(fx(c.n_before))} שעות פעולה. חלון אחרי: ${n(e(dmyt(c.window_after[0])))} עד ${n(e(dmyt(c.window_after[1])))}, ${n(fx(c.n_after))} שעות. שעון המתקן.</p>`;
    } else {
      body = `<p class="px-ado-wait">${chip(c.status)} ${c.status === "too_soon"
        ? `עברו ${n(fx(c.n_after))} שעות פעולה מאז שהקו חזר לשירות, מתוך ${n("48")}. חסרות ${n(fx(c.hours_left))} שעות, ועד אז אין מספר כאן${c.chem_screen_pct != null ? ` (מסך הכימיקלים כבר מציג ${n(sgn(c.chem_screen_pct, 1) + "%")} מחלון חלקי)` : ""}.`
        : `יש רק ${n(fx(c.n_before))} שעות פעולה לפני הניקוי, ולכן אין בסיס להשוואה.`}</p>`;
    }
    $("adCipBody").innerHTML = body;
    if (draw) draw();
    const H = ["ניקוי", "סטטוס", "ספיקה מתוקנת", "אנרגיה סגולית", "הפרש אנרגיה ב-48 שעות", "מה עוד זז"];
    $("adCipTbl").innerHTML = `<table class="qt px-ado-ct"><thead><tr>${H.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${cl.map(x =>
      `<tr><td class="mono px-ado-nw" data-l="${H[0]}">קו ${e(x.train)} · ${n(e(dmyt(x.ts)))}</td><td data-l="${H[1]}">${chip(x.status)}</td>${x.status === "measured"
        ? `<td class="mono ok" data-l="${H[2]}">${n(sgn(x.npf_pct, 1) + "%")}</td><td class="mono" data-l="${H[3]}">${n(sgn(x.sec_pct, 1) + "%")}</td>
           <td class="mono" data-l="${H[4]}">${n(fx(x.kwh_window) + " kWh")}${x.ils_window != null ? " · " + n(shek(x.ils_window)) : ""}</td><td class="small" data-l="${H[5]}">${x.flags.length ? e(x.flags.join("; ")) : "לא מעבר לסף"}</td>`
        : `<td colspan="4" class="small muted" data-l="">${x.status === "too_soon" ? `חסרות ${n(fx(x.hours_left))} שעות פעולה` : "אין חלון לפני"}</td>`}</tr>`).join("")}</tbody></table>`;
    $("adCipNote").innerHTML = `<p>${e(C.method)}</p><p>${e(C.tariff || "התעריף הרשמי לא זמין, ולכן אין סכום בשקלים.")}</p><p><b>גבולות:</b> ${e(D.value.limits)}</p>`;
  }

  // ---------- sources ----------
  function drawSources() {
    const e = P().esc, n = P().num, a = D.adoption, sk = a.skipped, R = a.agent_runs;
    const H = ["מקור", "רשומות", "ציר הזמן", "טווח", "משמש ל"];
    $("adSrc").innerHTML = `<table class="qt px-ado-st"><thead><tr>${H.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${a.sources.map(s =>
      `<tr><td data-l="${H[0]}"><b>${e(s.name)}</b></td><td class="mono" data-l="${H[1]}">${s.error ? '<span class="chip px-ado-bad">לא נקרא</span>' : n(fx(s.records))}</td>
        <td data-l="${H[2]}"><span class="chip ${s.axis === "plant" ? "kind" : ""}">${s.axis === "plant" ? "שעון המתקן" : "שעון קיר"}</span></td>
        <td class="mono px-ado-nw" data-l="${H[3]}">${s.first ? `${n(e(dmy(s.first)))} עד ${n(e(dmy(s.last)))}` : '<span class="muted">ריק</span>'}</td><td class="small" data-l="${H[4]}">${e(s.used_for)}</td></tr>`).join("")}</tbody></table>`;
    const part = (v, t) => v ? `, ${n(fx(v))} ${t}` : "";
    $("adSrcNote").innerHTML = `<p>לא נספרו כאדם: ${n(fx(sk.software))} רשומות של תוכנה (העוזר בשם עצמו, הסוכנים, קריאות המסכים, וקריאות למודל של עוזר המסמכים וקורא השרטוטים, שנספרות מהשורה שלהן ביומן)${part(sk.demo_controls, "לחיצות על פקדי ההדגמה (קידום שעון, עצירה, איפוס)")}${part(sk.duplicate_request, "בקשות כפולות שלא נפתחו")}${part(sk.same_act_in_store, "שורות במרכז האישורים ובהזמנות שכבר נספרו מהיומן")}, ${n(fx(sk.failed_sign_in))} כניסות שנכשלו, ${n(fx(sk.unknown_person))} רשומות עם שם שאינו משתמש רשום${part(sk.unreadable, "שורות בלי זמן קריא")}.</p>
      <p>ריצות סוכנים בפיד: ${R.agents.length ? R.agents.map(x => `${e(x.name)} ${n(fx(x.runs))}`).join(" · ") : "אין עדיין"}${R.last_sim ? `, האחרונה ב-${n(e(dmyt(R.last_sim)))} לפי שעון המתקן` : ""}. הפיד שומר את 60 האירועים האחרונים.</p>
      <p class="muted">הצעות והחלטות נספרות מהשורה ביומן הביקורת, שנשארת גם אחרי איפוס ההדגמה. כניסות, שאלות, הצעות והחלטות נרשמות בשעון הקיר של השרת. ריצות סוכנים והחלונות של הניקויים נמדדים בשעון המתקן המדומה, שרץ מהר מהשעון האמיתי. לכן לא מחברים בין השניים.</p>`;
  }

  async function loadPeople() {
    const r = await P().api("/api/adopt/adoption" + (role ? "?role=" + encodeURIComponent(role) : ""));
    people = r.people; drawPeople();
  }

  async function load() {
    D = await P().api("/api/adopt");
    if (!D.adoption.can_see_names) role = "";
    people = D.adoption.people; if (role) { try { await loadPeople(); } catch (err) { role = ""; } }
    drawKpis(); drawFind(); drawPeople(); drawFeatures(); drawLedger(); drawCip(); drawSources();
  }

  document.addEventListener("click", async ev => {
    const rb = ev.target.closest("[data-ad-role]");
    if (rb && D && D.adoption.can_see_names) { role = rb.dataset.adRole; try { await loadPeople(); } catch (err) { P().toast("הסינון לא נטען", err.message, "amber"); } return; }
    const cb = ev.target.closest("[data-ad-cip]");
    if (cb && D) { cipI = +cb.dataset.adCip; drawCip(); }
  });

  Hub.registerView({
    id: "adopt", title: "אימוץ וערך נמדד",
    sub: "מי משתמש ב-Hub לפי היומנים של המערכת, ומה מהערך שהתיק מעריך נמדד בפועל",
    icon: IC.people, after: "finance", modes: ["m5"],
    tour: ["אימוץ וערך נמדד",
      "כאן ה-Hub מודד את עצמו. אימוץ: מי נכנס, מי שאל, מי הציע ומי החליט, ספור מהיומנים שהמערכת כבר כותבת, בלי שום שימוש מדומה. ערך: כל יוזמה בתיק עם ההערכה שלה, מול מה שהנתונים באמת מדדו. בהדגמה כמעט שום דבר לא נמדד, והמסך אומר את זה ואומר מה חסר כדי למדוד.",
      "להתחיל מהמשפט שבראש המסך: המדידה היא לתכנון הדרכה, לא להערכת עובדים, ורק מהנדס רואה שמות. אחר כך ההדרכה הבאה, ספר הערך, ולהגיד בקול שהאחוז הנמדד הוא אפס ושזה מה שהמסך בא לתקן. בניקוי ממברנות להראות את הפער של הניקוי עצמו בגרף, ושהניקוי נמדד בספיקה, לא בחשמל של 48 שעות."],
    html: `<div id="adKpis" class="kpi-row k4"></div>
      <div id="adPriv" class="px-ado-priv small"></div>
      <div id="adErr" class="px-ado-err small" hidden></div>
      <p id="adReal" class="px-ado-real small"></p>
      <article class="card"><div class="card-h band"><h2>מה המספרים אומרים, ומה עושים</h2><span class="hint">כללים כתובים, בלי מודל</span></div>
        <div class="px-ado-find" id="adFind"></div>
      </article>
      <article class="card"><div class="card-h band"><h2>אימוץ: מי משתמש, ובמה</h2><span class="hint">יומן הביקורת, יומן הקריאות למודל, מרכז האישורים והזמנות העבודה</span></div>
        <div class="px-ado-g2">
          <div><div class="px-ado-cap">משתמשים פעילים ופעולות, לכל יום <span class="muted">(30 ימים, שעון קיר)</span></div><div class="chart-box"><canvas id="adTrendChart"></canvas></div><p class="small muted" id="adTrendNote"></p></div>
          <div><div class="px-ado-cap">באילו יכולות השתמשו ב-30 הימים</div><div id="adUsed" class="px-ado-used"></div>
            <div class="px-ado-cap px-ado-gap">לא שימשו אף פעם ב-30 הימים</div><div class="chips" id="adUnused"></div></div>
        </div>
        <div class="px-ado-cap" id="adPeopleCap">לפי אדם</div>
        <div class="tabs sm px-ado-tabs" role="tablist" aria-label="תפקיד" id="adRoleTabs" hidden><button type="button" data-ad-role="" class="on">כולם</button><button type="button" data-ad-role="engineer">מהנדסים</button><button type="button" data-ad-role="operator">מפעילים</button><button type="button" data-ad-role="viewer">צופים</button></div>
        <div class="tbl-wrap" id="adPeople"></div>
        <p class="small muted" id="adPeopleNote"></p>
        <div class="px-ado-g2 px-ado-groups">
          <div><div class="px-ado-cap">לפי תפקיד</div><div id="adRoles" class="px-ado-grps"></div></div>
          <div><div class="px-ado-cap">לפי מחלקה <span class="by-est">מיפוי לדוגמה</span></div><div id="adDepts" class="px-ado-grps"></div><p class="small muted" id="adDeptNote"></p></div>
        </div>
      </article>
      <article class="card"><div class="card-h band"><h2>ספר הערך: הערכה מול מה שקרה</h2><span class="hint">נמדד · טרם חלף מספיק זמן · מוערך בלבד · לא ניתן למדידה בסימולציה</span></div>
        <div class="tbl-wrap" id="adLedger"></div>
        <div class="small px-ado-lnote" id="adLedgerNote"></div>
      </article>
      <article class="card"><div class="card-h band"><h2>ניקויי ממברנות: לפני ואחרי</h2><span class="hint">ה-Historian של המתקן המדומה</span></div>
        <div class="tabs sm px-ado-tabs" role="tablist" aria-label="ניקוי" id="adCipTabs"></div>
        <div id="adCipBody"></div>
        <div class="px-ado-cap">כל הניקויים</div>
        <div class="tbl-wrap" id="adCipTbl"></div>
        <div class="small muted px-ado-lnote" id="adCipNote"></div>
      </article>
      <article class="card"><div class="card-h band"><h2>מקורות וצירי זמן</h2><span class="hint">מה נספר, ממה, ובאיזה שעון</span></div>
        <div class="tbl-wrap" id="adSrc"></div>
        <div class="small px-ado-lnote" id="adSrcNote"></div>
      </article>`,
    load,
  });
})();

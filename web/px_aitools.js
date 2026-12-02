// plug-in screen: aitools. Registers itself with Hub.registerView (see hub.js and docs/PLUGIN_SCREENS.md).
// How an AI tool or vendor is chosen (mandatory requirements knock out, weights rank, example scores), what this
// hub really measured about itself, and pilots run to a go / change / stop decision that goes to the approvals
// center. Every number comes from /api/aitools (aitools.py); the screen only draws it.
(() => {
  if (!window.Hub || !Hub.registerView) return;
  const P = () => window.PC;
  const $ = id => document.getElementById(id);
  const { svg, tile, outcome } = Hub.ui;
  const IC = {
    chip: "M7 7h10v10H7zM9 3v4m6-4v4M9 17v4m6-4v4M3 9h4m-4 6h4m10-6h4m-4 6h4",
    target: "M12 3a9 9 0 110 18 9 9 0 010-18zm0 4a5 5 0 110 10 5 5 0 010-10zm0 4a1 1 0 110 2 1 1 0 010-2z",
    gate: "M9 12l2 2 4-4M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
    eval: "M4 20h16M7 16V9m5 7V5m5 11v-4",
    flask: "M9 3h6M10 3v6L4.5 18.5A1.7 1.7 0 006 21h12a1.7 1.7 0 001.5-2.5L14 9V3M7 15h10",
  };
  const CCOL = ["--cyan", "--blue", "--green", "--purple", "--amber", "--muted"];
  let D = null, EV = null, uc = "classified_docs", W = null, wTimer = null, chart = null, seq = 0;
  const fx = (v, d = 0) => v == null || Number.isNaN(+v) ? "-" : (+v).toLocaleString("he-IL", { minimumFractionDigits: d, maximumFractionDigits: d });
  const usd = (v, d = 4) => v == null ? "-" : "$" + (+v).toFixed(d);
  const dmy = s => s ? `${s.slice(8, 10)}.${s.slice(5, 7)}.${s.slice(0, 4)}` : "";
  const idt = s => `<bdi class="px-ait-id">${P().esc(s)}</bdi>`;   // "ap-3" stays on one line, left to right
  let stale = false;   // all weights at zero: the last valid result stays on screen, marked as such

  // ---------- KPI tiles: the decision first ----------
  function drawKpis() {
    const e = P().esc, r = EV && EV.recommendation, m = D.measured, ps = D.pilots.pilots;
    const next = ps.slice().sort((a, b) => a.days_to_gate - b.days_to_gate)[0];
    const by = d => ps.filter(p => p.decision === d).length;
    const dec = ["stop", "change", "go"].filter(by).map(d => `${by(d)} ${ps.find(p => p.decision === d).decision_he}`).join(" · ");
    $("atKpis").innerHTML =
      tile(IC.target, `ההמלצה: ${e(EV ? EV.use_case.short : "")}`, r ? e(r.short) : "אין", r ? `ציון לדוגמה ${fx(r.score)}, נקבע בפיילוט${stale ? " · תוצאה קודמת" : ""}` : "אף אפשרות לא עומדת בדרישות החובה", r ? "" : "warn")
      + tile(IC.gate, "עומדות בדרישות החובה", EV ? `${EV.eligible_count} מתוך ${EV.rows.length}` : "-", EV ? `${EV.rows.length - EV.eligible_count} נפסלו, בלי קשר לציון` : "")
      + tile(IC.eval, "eval של העוזר, הריצה החלשה", m.eval ? fx(m.eval.worst_pass_pct) + "%" : "-",
        m.eval ? `נמדד ב-${dmy(m.eval.ran_at)} · ${fx(m.eval.scenarios)} תרחישים × ${fx(m.eval.repeat)} ריצות` : "אין תוצאת eval")
      + tile(IC.flask, "פיילוטים: מה הכלל נותן עכשיו", ps.length, `${e(dec)}${next ? ` · שער קרוב ${e(next.gate_he)}, בעוד ${fx(next.days_to_gate)} ימים לפי ${e(D.pilots.clock_he)}` : ""}`, by("stop") ? "warn" : "");
  }

  // ---------- 1. choosing a tool ----------
  function drawUcTabs() {
    const e = P().esc;
    $("atUc").innerHTML = D.use_cases.map(u => `<button type="button" data-at-uc="${e(u.id)}" class="${u.id === uc ? "on" : ""}" aria-pressed="${u.id === uc}" title="${e(u.name)}">${e(u.short)}</button>`).join("");
  }
  function drawWeights() {
    const e = P().esc;
    if (!$("atW").children.length || $("atW").dataset.drawnFor !== uc) {   // not data-at-uc: that is the tab selector
      $("atW").dataset.drawnFor = uc;
      $("atW").innerHTML = EV.criteria.map(c => `<label class="px-ait-wl"><span>${e(c.name)}<small>${e(c.hint)}</small></span>
        <input type="range" min="0" max="50" step="5" value="${EV.weights[c.id]}" data-at-w="${e(c.id)}" aria-label="משקל: ${e(c.name)}">
        <output data-at-wo="${e(c.id)}"></output></label>`).join("");
    }
    if (stale) return;   // the sliders show the zeros the person set; the result below is the previous one
    EV.criteria.forEach(c => { const o = document.querySelector(`[data-at-wo="${c.id}"]`); if (o) o.innerHTML = `${P().num(fx(EV.weights[c.id]))}<small>${P().num(fx(EV.weights_pct[c.id], 0) + "%")}</small>`; });
    $("atWsum").innerHTML = EV.normalised ? `סכום ${P().num(fx(EV.weights_sum))}, מנורמל ל-100` : "סכום 100";
  }
  function drawEval() {
    const e = P().esc, n = P().num, r = EV.recommendation;
    $("atUcWhat").textContent = EV.use_case.what;
    $("atRec").innerHTML = r ? `<div class="rec-box px-ait-rec ${stale ? "px-ait-stale" : ""}"><b>המלצה ל${e(EV.use_case.short)}: ${e(r.name)}</b>
        ${stale ? '<p class="small warn-t px-ait-stale-n">כל המשקלים אפס, ולכן לא חושב ציון חדש. מוצגת התוצאה התקפה האחרונה.</p>' : ""}
        <ul>${r.why.map(x => `<li>${e(x)}</li>`).join("")}</ul><span class="small muted">${e(EV.note)}</span></div>`
      : `<div class="rec-box bad"><b>אף אפשרות לא עומדת בכל דרישות החובה. אין המלצה.</b></div>`;
    $("atReq").innerHTML = EV.requirements.map(q => { const pass = EV.rows.filter(x => x.checks.find(c => c.id === q.id && c.ok)).length;
      const cond = EV.rows.filter(x => x.checks.find(c => c.id === q.id && c.cond)).length;
      return `<li><span class="px-ait-must">חובה</span><span>${e(q.label)}${cond ? `<small>${n(fx(cond))} מהן בתנאי שהחוזה מבטיח</small>` : ""}</span><b class="${pass ? "" : "bad"}">${n(pass + "/" + EV.rows.length)}</b></li>`; }).join("");
    $("atReqNote").textContent = EV.requirements_note || "";
    drawWeights();
    const cname = Object.fromEntries(EV.criteria.map(c => [c.id, c.name]));
    $("atOpts").innerHTML = EV.rows.map(x => {
      const isRec = r && r.id === x.id;
      const badge = isRec ? '<span class="px-ait-tag">המלצה</span>' : x.eligible ? '<span class="chip ok">כשירה</span>' : '<span class="chip warn">לא כשירה</span>';
      const sm = EV.scale_max || 5;
      return `<div class="px-ait-opt ${isRec ? "rec" : ""} ${x.eligible ? "" : "out"} ${stale ? "px-ait-stale" : ""}">
        <div class="px-ait-oh"><span class="px-ait-rw"><span class="ring" style="--p:${x.score}"><b>${n(x.score)}</b></span><small>לדוגמה</small></span>
          <div><b>${e(x.name)}</b><span class="small muted">${e(x.what)}</span></div></div>
        <div class="px-ait-badge">${badge}${x.eligible ? (x.conditions.length ? '<span class="chip mid">בתנאי בחוזה</span>' : "") : `<span class="small bad">לא מומלצת, בלי קשר לציון</span>`}</div>
        <ul class="px-ait-checks">${x.checks.map(c => `<li class="${c.ok ? (c.cond ? "c" : "y") : "n"}"><i aria-hidden="true">${c.ok ? (c.cond ? "?" : "✓") : "✗"}</i>
          <span><b>${e(c.label)}</b><small>${e(c.attr)}: ${e(c.value_he)}. ${e(c.why)}</small></span></li>`).join("")}</ul>
        <ul class="px-ait-sc">${EV.criteria.map(c => { const s = x.scores[c.id]; return `<li><span>${e(cname[c.id])}</span>
          <i class="px-ait-bar"><b style="width:${100 * (s.s - 1) / (sm - 1)}%"></b></i><span class="mono">${n(s.s + "/" + sm)}</span><small>${e(s.why)}</small></li>`; }).join("")}</ul>
        <p class="small muted px-ait-ex">ציון לדוגמה, נקבע בפיילוט</p></div>`; }).join("");
    $("atRules").innerHTML = EV.rules.map(x => `<li>${e(x)}</li>`).join("");
    drawChart();
  }
  function drawChart() {
    const c = k => P().col(k), fade = (hex, out) => out && /^#[0-9a-f]{6}$/i.test(hex) ? hex + "40" : hex;
    const rows = EV.rows;
    const data = { labels: rows.map(x => x.short + (x.eligible ? "" : " (פסולה)")),
      datasets: EV.criteria.map((cr, i) => ({ label: cr.name, data: rows.map(x => x.parts[cr.id]),
        backgroundColor: rows.map(x => fade(c(CCOL[i]), !x.eligible)), borderColor: c("--panel"), borderWidth: 1, borderSkipped: false })) };
    const opts = { indexAxis: "y", animation: false, maintainAspectRatio: false,
      plugins: { legend: { position: "bottom", labels: { boxWidth: 10, font: { size: 11 }, color: c("--muted") } },
        tooltip: { callbacks: { label: t => ` ${t.dataset.label}: ${(+t.raw).toFixed(1)} נקודות לדוגמה` } } },
      scales: { x: { stacked: true, min: 0, max: 100, reverse: true, ticks: { stepSize: 20, font: { size: 10 } },
                     title: { display: true, text: "ציון לדוגמה, 0 עד 100", color: c("--muted"), font: { size: 11 } } },
        y: { stacked: true, position: "right", ticks: { font: { size: 11 } } } } };
    if (chart) { chart.data = data; chart.options = opts; chart.update("none"); } else chart = new Chart($("atChart"), { type: "bar", data, options: opts });
  }
  async function rescore(weights) {
    const my = ++seq;
    try {
      const r = await P().api("/api/aitools/score", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ use_case: uc, weights: weights || {} }) });
      if (my !== seq) return;  // a newer request is on its way
      EV = r; W = weights; stale = false; drawEval(); drawKpis();
    } catch (err) {
      if (my !== seq) return;
      $("atRec").innerHTML = `<div class="rec-box bad"><b>הציון לא חושב:</b> ${P().esc(err.message)}</div>`;
    }
  }
  function sliders() { const w = {}; document.querySelectorAll("[data-at-w]").forEach(i => { w[i.dataset.atW] = +i.value; }); return w; }

  // ---------- 2. what this hub measured ----------
  function drawMeasured() {
    const e = P().esc, n = P().num, m = D.measured, v = m.eval, a = m.agents, lv = m.live;
    $("atMeasNote").textContent = m.note;
    $("atMeasHint").textContent = [v && v.source, a && a.source, "יומן הקריאות של השרת"].filter(Boolean).join(" · ");
    const cell = (val, l, note) => `<div class="px-ait-m"><b>${val}</b><span>${l}</span><small>${note}</small></div>`;
    $("atMeas").innerHTML = (v ? cell(n(fx(v.worst_pass_pct) + "%"), "eval של העוזר, הריצה החלשה", `${fx(v.scenarios)} תרחישים × ${fx(v.repeat)} ריצות · החלטה ${e(v.decision)} · ${dmy(v.ran_at)}`)
        + cell(n(fx(v.grounding_pct, 0) + "%"), "מספרים בתשובות שמעוגנים בתוצאת כלי", `${fx(v.numbers_checked)} מספרים נבדקו`)
        + cell(n(usd(v.avg_cost_usd)), "עלות ממוצעת לשאלה", "בהרצת ה-eval, נספר מהטוקנים")
        + cell(n(fx(v.p95_s, 1) + " s"), "זמן תגובה, P95", "בהרצת ה-eval") : "")
      + (a ? cell(n(fx(a.grounded_pct) + "%"), "טקסט סוכנים שעבר בדיקת מספרים", `${fx(a.texts)} טקסטים · ${dmy(a.when)}`)
        + cell(n(fx(a.decision_violations)), "הפרות בהרצה חוזרת של החלטות", `מתוך ${fx(a.decision_points)} נקודות החלטה`) : "")
      || '<p class="small muted">אין תוצאות eval בתיקייה evals.</p>';
    $("atModels").innerHTML = v && v.by_model.length ? `<table class="qt px-ait-mt"><thead><tr><th>מודל</th><th>שאלות</th><th>עברו</th><th>עלות לשאלה</th></tr></thead><tbody>`
      + v.by_model.map(x => `<tr><td class="mono" dir="ltr">${e(x.model)}</td><td class="mono">${n(fx(x.questions))}</td><td class="mono">${n(fx(x.passed) + " (" + fx(x.pass_pct) + "%)")}</td><td class="mono">${n(usd(x.avg_cost_usd))}</td></tr>`).join("")
      + `</tbody></table><p class="small muted">ניתוב: שאלה פשוטה הולכת למודל הקטן, החלטה ופעולה למודל הגדול. אותה הרצת eval.</p>` : "";
    const pct = lv.daily_budget_usd ? Math.min(100, 100 * lv.spent_today_usd / lv.daily_budget_usd) : 0;
    $("atLive").innerHTML = `<div class="px-ait-cap">בשרת הזה, עכשיו</div><div class="px-ait-live">
        <div><span>קריאות למודל ביומן</span><b>${n(fx(lv.calls))}</b></div>
        <div><span>עלות היום מול התקרה היומית</span><b>${n(usd(lv.spent_today_usd, 2) + " / " + usd(lv.daily_budget_usd, 2))}</b><i class="px-ait-bar"><b style="width:${pct}%"></b></i></div>
        <div><span>זמן תגובה P95 בשרת</span><b>${lv.p95_seconds == null ? "-" : n(fx(lv.p95_seconds, 1) + " s")}</b></div>
        <div><span>מצב ה-AI</span><b class="${lv.killed ? "bad" : "ok"}">${lv.killed ? "מושבת" : "פועל"}</b></div></div>
      ${lv.by_model.length ? `<p class="small">${lv.by_model.map(x => `<span class="mono" dir="ltr">${e(x.model)}</span>: ${n(fx(x.calls))} קריאות, ${n(usd(x.usd))}`).join(" · ")}</p>` : ""}
      ${m.missing.map(x => `<p class="small px-ait-miss">${e(x)}</p>`).join("")}`;
  }

  // ---------- 3. pilots ----------
  function pilotAct(p) {
    const e = P().esc, s = (D.proposals || {})[p.id];
    if (s && s.status === "PENDING")
      return `<a class="px-ait-state wait" href="#/approvals" data-oc-go="${e(s.item)}">'${e(s.decision_he)}': ממתינה לאישור · פתח את ${idt(s.item)}</a>`
        + (s.decision !== p.decision ? `<span class="small warn-t">הכלל נותן עכשיו '${e(p.decision_he)}'. אחרי החלטה על הפתוחה אפשר לשלוח את החדשה</span>` : "");
    if (s && s.status === "APPROVED" && s.decision === p.decision && s.gate === p.gate)
      return `<span class="px-ait-state on">ההחלטה '${e(s.decision_he)}' לשער הזה אושרה (${idt(s.item)})</span>`;
    const ret = s && s.status === "RETURNED" ? `<a class="px-ait-state ret" href="#/approvals" data-oc-go="${e(s.item)}">הוחזרה לבדיקה: ${idt(s.item)}, '${e(s.decision_he)}'</a>
      <span class="small muted">מהנדס החזיר אותה, וההערה שלו במרכז האישורים. אפשר לעדכן את המדידות ולשלוח החלטה חדשה, שתפנה אליה.</span>` : "";
    if (!D.can_propose) return ret + `<button type="button" class="ghost" disabled title="מפעיל או מהנדס">שלח את ההחלטה למרכז האישורים</button><span class="small muted">שליחה: מפעיל או מהנדס</span>`;
    return ret + `<button type="button" data-at-pilot="${e(p.id)}">${s && (s.status === "REJECTED" || s.status === "RETURNED") ? "שלח שוב למרכז האישורים" : "שלח את ההחלטה למרכז האישורים"}</button>`
      + (s && s.status !== "RETURNED" ? `<span class="small muted">הקודמת: '${e(s.decision_he)}', ${e(s.status_he)} (${idt(s.item)})</span>` : "");
  }
  function critRow(c) {
    const e = P().esc, n = P().num, u = c.unit_he ? " " + e(c.unit_he) : "";
    const tag = c.proxy ? '<span class="px-ait-proxy">מדד עקיף</span>' : c.must ? '<span class="px-ait-must">חובה</span>' : '<span class="px-ait-opt-t">רשות</span>';
    const cls = c.status === "fail" ? (c.proxy ? "warn-t" : "bad") : c.status === "pass" ? (c.proxy ? "px-ait-pv" : "ok") : "muted";
    const small = c.status === "not_measured" ? `<span class="warn-t">טרם נמדד.</span> חסר: ${e(c.needed)}`
      : `${c.proxy ? `<span class="px-ait-pw">לא מודד את ההשערה עצמה: ${e(c.proxy_why)}.</span> ` : ""}${e(c.detail)} · ${e(c.source)}`;
    return `<li class="st-${c.status} ${c.proxy ? "st-proxy" : ""}"><span class="px-ait-dot" aria-hidden="true"></span>
      <div class="px-ait-cl"><b>${e(c.label)}</b>${tag}<small>${small}</small></div>
      <div class="px-ait-tv"><span>יעד</span><b>${n(e(c.target_shown))}${u}</b></div>
      <div class="px-ait-tv"><span>נמדד</span><b class="${cls}">${c.value == null ? "טרם נמדד" : n(e(c.value_shown)) + u}</b>${c.n_shown ? `<i>${e(c.n_shown)}</i>` : ""}</div></li>`;
  }
  function drawPilots() {
    const e = P().esc, n = P().num, pl = D.pilots;
    $("atPilHint").textContent = `${pl.pilots.length} פיילוטים · ${pl.clock_he}: ${pl.today_he}`;
    $("atDr").innerHTML = pl.rules.map(r => `<li class="d-${r.decision}"><b>${e(r.decision_he)}</b><span>${e(r.rule)}</span></li>`).join("");
    $("atPilots").innerHTML = pl.pilots.map(p => `<div class="px-ait-pil">
        <div class="px-ait-ph"><b>${e(p.name)}</b><span class="ktag ${p.stage === "pilot" ? "t-llm" : "t-det"}">${e(p.stage_he)}</span></div>
        <div class="px-ait-meta small"><span>בעלים: ${e(p.owner)}</span><span>שער: <b>${n(e(p.gate_he))}</b>, ${p.days_to_gate >= 0 ? `בעוד ${n(fx(p.days_to_gate))} ימים` : `לפני ${n(fx(-p.days_to_gate))} ימים`} לפי ${e(pl.clock_he)}</span></div>
        <p class="small"><span class="muted">השערה:</span> ${e(p.hypothesis)}</p>
        ${p.gate_basis ? `<p class="small px-ait-basis"><span class="muted">השער הכתוב בתוכנית ההטמעה (${e(p.gate_basis.stage)}):</span> ${e(p.gate_basis.gate)}${p.gate_note ? `<br><span class="muted">${e(p.gate_note)}</span>` : ""}</p>` : ""}
        <p class="small px-ait-tool">${svg(IC.chip)}<span>${e(p.tool.text)}</span></p>
        <ul class="px-ait-crit">${p.criteria.map(critRow).join("")}</ul>
        ${p.context.length ? `<ul class="px-ait-ctx small">${p.context.map(x => `<li><span class="muted">הקשר, בלי יעד:</span> ${e(x.label)}: <b>${n(e(x.value_shown))}</b>${String(x.source).includes(x.n_shown) ? "" : ` (${e(x.n_shown)})`}. <span class="muted">${e(x.source)}</span></li>`).join("")}</ul>` : ""}
        <div class="px-ait-dec d-${p.decision}"><span>לפי הכלל, נכון ל${e(pl.clock_he)}:</span><b>${e(p.decision_he)}</b>
          <ul>${p.reasons.map(x => `<li>${e(x)}</li>`).join("")}</ul></div>
        ${p.note ? `<p class="small px-ait-note">${e(p.note)}</p>` : ""}
        <div class="px-ait-act">${pilotAct(p)}</div></div>`).join("") || '<p class="small muted">אין יוזמה בשלב POC או פיילוט עם תוכנית כתובה.</p>';
    const un = pl.unplanned.map(x => `${e(x.name)} (${e(x.stage_he)})`).join(", "), mv = pl.moved_out.map(x => `${e(x.name)} (עכשיו: ${e(x.stage_he)})`).join(", ");
    $("atPilNote").innerHTML = `${un ? `ביוזמות בשלב POC או פיילוט, עוד בלי תוכנית פיילוט כתובה: ${un}. ` : ""}${mv ? `יצאו משלב הפיילוט בתיק: ${mv}. ` : ""}${e(pl.note)}
      שליחה למרכז האישורים לא מזיזה את היוזמה בתיק ולא קונה כלי: מהנדס שלא שלח מחליט, וההעברה בתיק נעשית במסך התיק.`;
  }

  // ---------- 4. vendor checklist ----------
  function drawCheck() {
    const e = P().esc, K = { "חובה": "warn", "חוזה": "mid", "משקל": "kind", "רקע": "" };
    $("atCheck").innerHTML = D.checklist.map(q => `<li><b>${e(q.q)}</b><span class="chip ${K[q.kind] || ""}">${e(q.kind)}</span><small>${e(q.why)}</small></li>`).join("");
  }

  async function load() {
    D = await P().api("/api/aitools?use_case=" + encodeURIComponent(uc));
    $("atSyn").innerHTML = `<b>ציונים לדוגמה ותוכניות סינתטיות.</b> ארבעת סוגי הכלים, הציונים (1 עד 5), התכונות, משקלי ברירת המחדל ותוכניות הפיילוט הם דוגמה לראיון, בלי שם של מוצר או ספק.
      מה שבכרטיס "נמדד במערכת הזו" ובעמודה "נמדד" של הפיילוטים מחושב בקוד, על המתקן המדומה: מקובצי ה-eval ומהמערכת שרצה עכשיו. מה שלא נמדד כתוב "טרם נמדד", עם מה שחסר כדי למדוד.
      ימים עד שער נספרים מ${P().esc(D.pilots.clock_he)}.`;
    drawUcTabs(); drawMeasured(); drawPilots(); drawCheck();
    if (stale) drawEval();                                   // all weights at zero: keep the marked previous result
    else if (W) await rescore(W); else { EV = D.evaluation; drawEval(); }   // the person's own weights survive a refresh
    drawKpis();
  }

  document.addEventListener("input", ev => {
    if (!ev.target.matches || !ev.target.matches("[data-at-w]")) return;
    const w = sliders(), tot = Object.values(w).reduce((s, x) => s + x, 0);
    const o = document.querySelector(`[data-at-wo="${ev.target.dataset.atW}"]`); if (o) o.innerHTML = P().num(fx(w[ev.target.dataset.atW]));
    clearTimeout(wTimer);
    if (tot < 1) {   // nothing to rank by: no request, the last valid result stays and says so
      seq++; stale = true; drawEval(); drawKpis();
      $("atWsum").innerHTML = '<span class="bad">כל המשקלים אפס: לא נשלח לחישוב</span>'; return;
    }
    $("atWsum").innerHTML = `סכום ${P().num(fx(tot))}${tot !== 100 ? ", מנורמל ל-100" : ""}`;
    wTimer = setTimeout(() => rescore(w), 200);
  });
  document.addEventListener("click", async ev => {
    const t = ev.target.closest("[data-at-uc]");
    if (t && D) { uc = t.dataset.atUc; W = null; drawUcTabs(); await rescore(null); return; }
    if (ev.target.closest("#atWReset") && D) { W = null; $("atW").innerHTML = ""; await rescore(null); return; }
    const pb = ev.target.closest("[data-at-pilot]"); if (!pb) return;
    pb.disabled = true;
    try {
      const r = await P().api(`/api/aitools/pilots/${encodeURIComponent(pb.dataset.atPilot)}/propose`, { method: "POST" });
      const e = P().esc;
      await load(); if (Hub.bell) Hub.bell();
      const dec = r.duplicate ? r.open_decision_he : r.decision_he;   // a duplicate shows the OPEN request's decision
      const steps = r.duplicate ? [
        { l: `קיימת בקשה פתוחה ${r.id}: '${dec}'`, note: r.note, state: "done" },
        { l: "לא נוצרה בקשה חדשה", note: "בקשה אחת פתוחה לכל פיילוט", state: "done" },
        { l: "ממתינה למהנדס שלא שלח אותה", note: "מי ששלח לא יכול לאשר", state: "now" },
        { l: `אחרי אישור: ${dec}`, note: "האישור לא מזיז את היוזמה בתיק, לא קונה כלי ולא פונה לספק", state: "next" }] : [
        { l: `נוצרה בקשה ${r.id}`, note: r.title + (r.replaces ? `. מחליפה את ${r.replaces}, שהוחזרה לבדיקה` : ""), state: "done" },
        { l: "נכנסה למרכז האישורים", note: `${(r.evidence || []).length} ראיות, כל קריטריון עם יעד ומדידה או 'טרם נמדד' · סיכון ${r.risk}`, state: "done" },
        { l: "ממתינה למהנדס שלא שלח אותה", note: "מי ששלח לא יכול לאשר", state: "now" },
        { l: `אחרי אישור: ${dec}`, note: "האישור לא מזיז את היוזמה בתיק, לא קונה כלי ולא פונה לספק", state: "next" }];
      outcome(r.duplicate ? "כבר יש בקשה פתוחה לפיילוט הזה" : "החלטת הפיילוט נשלחה. זה מה שקרה", steps,
        r.duplicate ? `<p>${e(r.note)}</p>` : `<h4>הבקשה</h4><p>${e(r.request)}</p><h4>ראיות שצורפו</h4><ul class="px-ait-ev">${(r.evidence || []).map(x => `<li>${e(x)}</li>`).join("")}</ul>`,
        [{ href: "#/approvals", focus: r.id, label: "פתח את הבקשה במרכז האישורים" }]);
    } catch (err) { P().toast("ההחלטה לא נשלחה", err.message, "amber"); pb.disabled = false; }
  });

  Hub.registerView({
    id: "aitools", title: "בחירת כלי AI ופיילוטים",
    sub: "דרישות חובה פוסלות, משקלים מדרגים, ופיילוט עם יעד שנקבע מראש עד החלטה: להמשיך, לשנות או לעצור",
    icon: IC.chip, after: "portfolio", modes: ["m5"],
    tour: ["בחירת כלי AI",
      "איך בוחרים כלי או ספק: דרישת חובה פוסלת, משקלים מדרגים. מחליפים מקרה שימוש, וההמלצה משתנה. אחר כך פיילוט עם יעד שנקבע מראש מול מה שנמדד באמת, עד החלטה במרכז האישורים.",
      "ללחוץ על 'מסמכים מסווגים': ה-API מקבל את הציון הגבוה ונפסל, כי המידע יוצא מהאתר. הציונים לדוגמה; מה שבכרטיס 'נמדד' הוא מדידה של ה-Hub עצמו. בפיילוט ה-CIP הכלל מפצל: קו B ממשיך בפיילוט, וההרחבה לקו A נעצרת, כי הטעות שבוע עד שבועיים לפני הניקוי גבוהה מהיעד הכתוב של 5 ימים. מסגרת שיודעת לומר 'לעצור' היא חלק מהשיטה."],
    html: `<div id="atKpis" class="kpi-row k4"></div>
      <p id="atSyn" class="px-ait-syn small"></p>
      <article class="card"><div class="card-h band"><h2>בחירת כלי: דרישת חובה פוסלת, משקלים מדרגים</h2><span class="chip mid">ציון לדוגמה, נקבע בפיילוט</span></div>
        <div class="tabs sm px-ait-tabs" id="atUc" role="group" aria-label="מקרה שימוש"></div>
        <p class="small muted" id="atUcWhat"></p>
        <div id="atRec"></div>
        <div class="px-ait-g2">
          <div><div class="px-ait-cap">דרישות חובה <span class="muted">(כמה אפשרויות עומדות בכל אחת)</span></div><ul class="px-ait-req" id="atReq"></ul><p class="small muted px-ait-reqn" id="atReqNote"></p>
            <div class="px-ait-cap">משקלים <span class="muted" id="atWsum"></span></div><div class="px-ait-w" id="atW"></div>
            <button type="button" class="ghost px-ait-reset" id="atWReset">חזרה למשקלים של מקרה השימוש</button></div>
          <div><div class="px-ait-cap">הרכב הציון לדוגמה לפי קריטריון <span class="muted">(נקודות מתוך 100, בהיר: נפסלה)</span></div><div class="chart-box px-ait-chart"><canvas id="atChart"></canvas></div></div>
        </div>
        <div class="px-ait-opts" id="atOpts"></div>
        <ul class="px-ait-rules small muted" id="atRules"></ul>
      </article>
      <article class="card px-ait-meas"><div class="card-h band"><h2>נמדד במערכת הזו</h2><span class="chip ok">מדידה, לא דוגמה</span><span class="hint" id="atMeasHint"></span></div>
        <p class="small" id="atMeasNote"></p>
        <div class="px-ait-mgrid" id="atMeas"></div>
        <div class="tbl-wrap" id="atModels"></div>
        <div id="atLive"></div>
      </article>
      <article class="card"><div class="card-h band"><h2>פיילוטים: יעד שנקבע מראש מול מה שנמדד</h2><span class="hint" id="atPilHint"></span></div>
        <ol class="px-ait-dr" id="atDr"></ol>
        <div class="px-ait-pils" id="atPilots"></div>
        <p class="small muted" id="atPilNote"></p>
      </article>
      <article class="card"><div class="card-h band"><h2>שאלות לספק לפני פיילוט</h2><span class="hint">התשובות נכנסות לדרישות החובה ולציונים</span></div>
        <ol class="px-ait-chk" id="atCheck"></ol>
      </article>`,
    load,
  });
})();

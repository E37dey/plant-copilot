/* Dashboard logic: polls the read-only API, draws charts, runs the assistant, handles approvals. */
(function () {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  // Session token from POST /api/login. sessionStorage is a convenience only; the server holds the session.
  let token = null, me = { name: "אורח", role: "viewer" };
  try { token = sessionStorage.getItem("pc_token"); } catch (e) { /* private mode */ }
  const ROLE_HE = { viewer: "צופה", operator: "מפעיל", engineer: "מהנדס תפעול" };
  const api = async (u, opt = {}) => {
    opt.headers = Object.assign(token ? { Authorization: "Bearer " + token } : {}, opt.headers || {});
    const r = await fetch(u, opt);
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || r.statusText);
    return j;
  };
  const css = getComputedStyle(document.documentElement);
  const col = n => css.getPropertyValue(n).trim();
  Chart.defaults.color = col("--muted");
  Chart.defaults.font.family = col("--mono");
  Chart.defaults.borderColor = "#1F3340";

  let info = null, lastAnoms = [], npfChart, secChart, lastCost = null;
  const QUESTIONS = [
    "מה מצב המתקן עכשיו?",
    "מתי קו B יצטרך ניקוי, ולמה?",
    "יש חריגות פתוחות? מה הכי דחוף?",
    "למה האנרגיה בקו A עלתה?",
    "מה הנוהל כשהעכירות ביניקה עולה?",
    "פתח הזמנת עבודה לבדיקת משאבה A",
  ];

  function k(label, value, unit, cls = "") {
    return `<div class="k ${cls}"><div class="l">${label}</div><div class="v"><bdi dir="ltr">${value ?? "-"}</bdi> <small>${unit}</small></div></div>`;
  }
  function trainCard(t) {
    const cip = t.status === "CIP";
    const npfCls = t.npf_change_pct <= -10 ? "bad" : t.npf_change_pct <= -7 ? "warn" : "ok";
    const dpCls = t.dp_change_pct >= 15 ? "bad" : t.dp_change_pct >= 10 ? "warn" : "ok";
    const body = cip
      ? `<p class="muted">הקו בניקוי CIP. הייצור בקו הזה מושהה, והקו השני ממשיך לספק.</p>`
      : `<div class="kgrid">
          ${k("אנרגיה סגולית, אגף RO", t.sec_kwh_m3, 'קוט"ש/קוב')}
          ${k("השבה", t.recovery_pct, "%")}
          ${k("דחיית מלחים", t.salt_rejection_pct, "%")}
          ${k("תוצר", t.perm_flow_m3h, "קוב/שעה")}
          ${k("לחץ הזנה", t.feed_pressure_bar, "בר")}
          ${k("ΔP מאז ניקוי", (t.dp_change_pct > 0 ? "+" : "") + t.dp_change_pct, "%", dpCls)}
          ${k("ספיקה מתוקנת", t.npf_change_pct, "%", npfCls)}
          ${k("מאז ניקוי", t.hours_since_cip != null ? Math.round(t.hours_since_cip / 24) : "-", "ימים")}
        </div>`;
    return `<div class="head"><h2>קו ${t.train}</h2><span class="pill ${cip ? "cip" : "run"}">${cip ? "ניקוי CIP" : "פעיל"}</span></div>${body}`;
  }

  async function refreshStatus() {
    const [st, inf] = await Promise.all([api("/api/status"), api("/api/info")]);
    info = inf;
    $("clock").textContent = "זמן מדומה " + (inf.clock || "").replace("T", " ");
    const stale = inf.last_tick_age_s != null && inf.last_tick_age_s > 4 * inf.tick_seconds;
    $("liveDot").classList.toggle("off", inf.paused || stale || !!inf.tick_error);
    $("liveDot").title = inf.tick_error || inf.auto_paused || (stale ? "הנתונים לא מתעדכנים" : "חי");
    if (inf.auto_paused) $("clock").title = inf.auto_paused;
    $("pauseBtn").textContent = inf.paused ? "המשך" : "השהה";
    const real = (inf.sea_now || inf.sea_source).startsWith("open-meteo");
    $("seaBadge").textContent = real ? "ים: Open-Meteo, נתון אמיתי" : "ים: עקומה עונתית (מעבר לטווח הנתונים)";
    $("seaBadge").classList.toggle("real", real);
    st.trains.forEach(t => ($("train" + t.train).innerHTML = trainCard(t)));
    const a = st.trains[0] || {};
    $("seaCard").innerHTML = `<div class="card-h"><h2>הים מול פלמחים</h2><span class="hint">Open-Meteo</span></div>
      <div class="big">${a.feed_temp_c ?? "-"}°</div><p class="muted">טמפרטורת מי הים</p>
      <p>גובה גלים: <b class="mono">${a.wave_m ?? "-"}</b> מ'</p>
      <p class="muted small">ים קר מעלה את לחץ ההזנה. גלים מעלים עכירות ומאיצים התלכלכות.</p>`;
    window.Twin && Twin.update(st, lastAnoms);
    $("modelHint").textContent = inf.assistant_ready ? `מודל: ${inf.model}` : "העוזר לא מחובר: חסר ANTHROPIC_API_KEY";
    $("atHint").textContent = inf.airtable ? "מחובר ל-Airtable" : "Airtable לא מחובר: נשמר מקומית";
  }

  async function refreshAnomalies() {
    const r = await api("/api/anomalies?days=45");
    lastAnoms = r.findings;
    $("anomCount").textContent = `${r.count} ממצאים · 45 יום`;
    $("anomList").innerHTML = r.findings.map((f, i) => `
      <li class="anom ${f.severity}">
        <h3>${esc(f.title)} · ${f.train === "*" ? "יניקה" : "קו " + f.train}</h3>
        <p class="ev">${esc(f.evidence)}</p>
        <p>${esc(f.impact)}</p>
        <p><b>מומלץ:</b> ${esc(f.suggested_action)}</p>
        <button class="ghost" data-wo="${i}" type="button">הצע הזמנת עבודה</button>
      </li>`).join("") || '<li class="muted">אין חריגות פתוחות.</li>';
  }

  async function refreshCharts() {
    const [a, b, fa, fb, sa, sb, prod] = await Promise.all([
      api("/api/trend?metric=npf_pct&train=A&days=30"), api("/api/trend?metric=npf_pct&train=B&days=30"),
      api("/api/forecast/A"), api("/api/forecast/B"),
      api("/api/trend?metric=sec_kwh_m3&train=A&days=45"), api("/api/trend?metric=sec_kwh_m3&train=B&days=45"),
      api("/api/production?days=7"),
    ]);
    const labels = (a.points.length >= b.points.length ? a : b).points.map(p => p.t.slice(5, 13).replace("T", " "));
    const pad = (arr, n) => Array(Math.max(0, n - arr.length)).fill(null).concat(arr);
    const ds = [
      { label: "קו A", data: pad(a.points.map(p => p.v), labels.length), borderColor: col("--cyan"), pointRadius: 0, borderWidth: 2, tension: .25 },
      { label: "קו B", data: pad(b.points.map(p => p.v), labels.length), borderColor: col("--amber"), pointRadius: 0, borderWidth: 2, tension: .25 },
      { label: "סף CIP (90%)", data: labels.map(() => 90), borderColor: col("--red"), borderDash: [6, 4], pointRadius: 0, borderWidth: 1 },
    ];
    if (!npfChart) {
      npfChart = new Chart($("npfChart"), { type: "line", data: { labels, datasets: ds },
        options: { animation: false, maintainAspectRatio: false, plugins: { legend: { labels: { boxWidth: 10 } } },
          scales: { x: { ticks: { maxTicksLimit: 8 } }, y: { suggestedMin: 86, suggestedMax: 101 } } } });
    } else { npfChart.data.labels = labels; npfChart.data.datasets = ds; npfChart.update(); }

    $("forecasts").innerHTML = [fa, fb].map(f => f.status === "ok" ? `
      <div class="fc"><div class="mono small">קו ${f.train} · ניקוי צפוי</div>
        <div class="d">${f.days_to_cip <= 0.5 ? "עכשיו" : "בעוד " + f.days_to_cip + " ימים"}</div>
        <p>חלון: ${f.window[0]} עד ${f.window[1]} · ביטחון: ${{ high: "גבוה", medium: "בינוני", low: "נמוך" }[f.confidence]}</p>
        <p>מוביל: ${esc(f.driver)} · ΔP ${f.dp_change_pct > 0 ? "+" : ""}${f.dp_change_pct}% · ספיקה ${f.npf_change_pct}%</p></div>`
      : `<div class="fc"><div class="mono small">קו ${f.train}</div><p>${esc(f.note || "אין חיזוי כרגע")}</p></div>`).join("");

    const sl = sa.points.map(p => p.t.slice(5));
    const sds = [
      { label: "קו A", data: sa.points.map(p => p.v), borderColor: col("--cyan"), pointRadius: 0, borderWidth: 2, tension: .25 },
      { label: "קו B", data: pad(sb.points.map(p => p.v), sl.length), borderColor: col("--amber"), pointRadius: 0, borderWidth: 2, tension: .25 },
    ];
    if (!secChart) {
      secChart = new Chart($("secChart"), { type: "line", data: { labels: sl, datasets: sds },
        options: { animation: false, maintainAspectRatio: false, plugins: { legend: { labels: { boxWidth: 10 } } }, scales: { x: { ticks: { maxTicksLimit: 8 } } } } });
    } else { secChart.data.labels = sl; secChart.data.datasets = sds; secChart.update(); }
    $("prod").innerHTML = `<span>תוצר 7 ימים: <b>${prod.production_m3.toLocaleString("he-IL")}</b> קוב</span>
      <span>אנרגיה: <b>${prod.energy_kwh.toLocaleString("he-IL")}</b> קוט"ש</span>
      <span>ממוצע: <b>${prod.sec_kwh_m3}</b> קוט"ש/קוב</span><span>זמינות: <b>${prod.availability_pct}%</b></span>`;
  }

  async function refreshProcurement() {
    const p = await api("/api/procurement");
    const q = p.quotes;
    $("rfqHint").textContent = `${q.rfq} · תקציב ${q.budget_ils.toLocaleString("he-IL")} ₪`;
    $("quotes").innerHTML = `<p class="small">${esc(q.title)}</p><table class="qt"><thead><tr><th>ספק</th><th>סה"כ ₪</th><th>אספקה</th><th>אחריות</th><th>במפרט</th></tr></thead><tbody>` +
      q.quotes.map(x => `<tr><td>${esc(x.supplier)}${x.gaps.length ? `<div class="gaps">${x.gaps.map(esc).join(" · ")}</div>` : ""}</td>
        <td>${x.total_ils.toLocaleString("he-IL")}</td><td>${x.delivery_days} ימים</td><td>${x.warranty_years} שנים</td>
        <td class="${x.compliant ? "ok" : "bad"}">${x.compliant ? "כן" : "לא"}</td></tr>`).join("") +
      `</tbody></table><p class="small muted">${esc(q.ranking_rule)}: ${q.ranked_compliant.map(esc).join(" ← ")}. ${esc(q.note)}</p>`;
    const c = p.contract;
    $("ctrHint").textContent = `${c.contract} · ${c.flags} סעיפים לבדיקה`;
    $("contract").innerHTML = c.findings.filter(f => f.status === "flag").map(f => `
      <li class="anom${f.topic === "data_access" ? " high" : ""}"><h3>סעיף ${esc(f.clause)}</h3><p class="ev">${esc(f.text)}</p>
      <p>${esc(f.issue)}</p><p class="muted small">${esc(f.why)}</p></li>`).join("") + `<li class="muted small">${esc(c.note)}</li>`;
  }

  async function refreshOpsPanel() {
    const o = await api("/api/ops");
    $("opsBox").innerHTML = k("שאלות לעוזר", o.requests, "") + k("P95", o.p95_seconds ?? "-", "שניות") +
      k("עלות ממוצעת", o.avg_cost_usd ?? "-", "$") + k("היום", o.spent_today_usd + " / " + o.daily_budget_usd, "$") +
      k("שגיאות", o.error_rate_pct ?? "-", "%") + k("ניסיונות עקיפה", o.injection_flags, "", o.injection_flags ? "warn" : "") +
      k("Kill switch", o.killed ? "פעיל" : "כבוי", "", o.killed ? "bad" : "ok") + k("גישה ל-OT", "קריאה", "בלבד");
    $("killCard").hidden = !o.killed;
    const u = await api("/api/opcua");
    if (u.error) { $("opcBox").innerHTML = `<p class="muted">${esc(u.error)}</p>`; }
    else {
      $("opcHint").textContent = u.endpoint + " · " + u.mode;
      const tags = Object.keys(u.trains.A).filter(t => t !== "_node_ids");
      $("opcBox").innerHTML = `<table class="qt"><thead><tr><th>תגית</th><th>קו A</th><th>קו B</th><th>NodeId</th></tr></thead><tbody>` +
        tags.map(t => `<tr><td class="mono">${t}</td><td>${esc(u.trains.A[t])}</td><td>${esc(u.trains.B[t])}</td><td class="mono muted">${esc(u.trains.A._node_ids[t])}</td></tr>`).join("") + `</tbody></table>`;
    }
    $("killBtn").disabled = o.killed;
  }

  async function refreshOps() {
    const [wo, au] = await Promise.all([api("/api/workorders"), api("/api/audit?n=30").catch(() => null)]);
    $("woList").innerHTML = wo.orders.map(o => `
      <li class="wo"><div class="t">${esc(o.title)}</div>
        <div class="meta">#${o.id} · קו ${esc(o.train)} · ${esc(o.kind)} · ${esc(o.priority)} · ${esc(o.created)} · מקור: ${o.source === "ai" ? "AI" : esc(o.source)}</div>
        <div>${esc(o.details)}</div>
        <div class="st ${o.status}">${{ PENDING: "ממתין לאישור", APPROVED: "אושר", REJECTED: "נדחה" }[o.status]}
          ${o.decided_by ? " · " + esc(o.decided_by) : ""}${o.airtable_id ? " · Airtable " + esc(o.airtable_id) : o.airtable_error && o.status === "APPROVED" ? " · " + esc(o.airtable_error) : ""}</div>
        ${o.status === "PENDING" ? `<div class="acts"><button data-ok="${o.id}" type="button">אשר</button><button class="ghost" data-no="${o.id}" type="button">דחה</button></div>` : ""}
      </li>`).join("") || '<li class="muted small">אין הזמנות עדיין.</li>';
    $("auditTbl").querySelector("tbody").innerHTML = !au ? '<tr><td colspan="4" class="muted">יומן הביקורת פתוח למפעיל ומעלה. צריך להתחבר.</td></tr>' :
      `<tr><td colspan="4" class="${au.chain.ok ? "ok" : "bad"} small">שרשרת hash: ${au.chain.ok ? "תקינה" : "נשברה בשורה " + au.chain.broken_at_line} · ${au.chain.records} רשומות</td></tr>` +
      au.records.map(r => `
      <tr><td>${esc(r.ts.slice(11))}</td><td class="c-${esc(String(r.caller).split(":")[0])}">${esc(r.caller)}</td><td>${esc(r.tool)}</td><td>${r.ms}</td></tr>`).join("");
  }

  // anomalies -> work order proposal (from a human click: source stays "ai" proposal semantics via tool)
  $("anomList").addEventListener("click", async e => {
    const b = e.target.closest("[data-wo]"); if (!b) return;
    const f = lastAnoms[+b.dataset.wo];
    const kind = { pump_efficiency: "pump_inspection", sensor_drift: "sensor_calibration", intake_event: "pretreatment_check" }[f.kind] || "other";
    b.disabled = true;
    try { await api("/api/workorders", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ train: f.train, kind, title: f.title, details: f.evidence + ". " + f.suggested_action, priority: f.severity === "high" ? "high" : "medium" }) }); }
    catch (e) { b.textContent = e.message; }
    refreshOps();
  });
  $("woList").addEventListener("click", async e => {
    const ok = e.target.closest("[data-ok]"), no = e.target.closest("[data-no]");
    const id = (ok || no)?.dataset.ok || (ok || no)?.dataset.no; if (!id) return;
    try { await api(`/api/workorders/${id}/decide`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approve: !!ok }) }); }
    catch (e) { (ok || no).textContent = e.message; return; }
    refreshOps();
  });
  $("killBtn").addEventListener("click", async () => {
    try { await api("/api/kill", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ on: true }) }); }
    catch (e) { alert(e.message); }
    refreshOpsPanel(); });
  $("unkillBtn").addEventListener("click", async () => {
    try { await api("/api/kill", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ on: false }) }); }
    catch (e) { alert(e.message); }
    refreshOpsPanel(); });
  $("pauseBtn").addEventListener("click", async () => {
    try { await api("/api/pause?paused=" + !(info && info.paused), { method: "POST" }); } catch (e) { alert(e.message); }
    refreshStatus(); });

  // sign-in
  async function loadMe() {
    try { me = await api("/api/me"); } catch (e) { me = { name: "אורח", role: "viewer" }; }
    if (!me.id) { token = null; try { sessionStorage.removeItem("pc_token"); } catch (e) {} }
    $("loginForm").hidden = !!me.id;
    $("meBox").hidden = !me.id;
    $("meName").textContent = me.name;
    $("meRole").textContent = ROLE_HE[me.role] || me.role;
    document.body.dataset.role = me.role;
  }
  api("/api/users").then(us => {
    $("loginUser").innerHTML = us.map(u => `<option value="${esc(u.id)}">${esc(u.name)} (${esc(ROLE_HE[u.role] || u.role)})</option>`).join("");
  }).catch(() => {});
  $("loginForm").addEventListener("submit", async e => {
    e.preventDefault();
    try {
      const r = await api("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user: $("loginUser").value, pin: $("loginPin").value }) });
      token = r.token; try { sessionStorage.setItem("pc_token", token); } catch (e2) {}
      $("loginPin").value = "";
      await loadMe(); refreshOps();
    } catch (err) { $("loginPin").value = ""; $("loginPin").placeholder = "שגוי"; }
  });
  $("logoutBtn").addEventListener("click", async () => {
    try { await api("/api/logout", { method: "POST" }); } catch (e) {}
    token = null; try { sessionStorage.removeItem("pc_token"); } catch (e) {}
    await loadMe(); refreshOps();
  });
  loadMe();

  // assistant
  $("chips").innerHTML = QUESTIONS.map(q => `<button class="chip" type="button">${esc(q)}</button>`).join("");
  $("chips").addEventListener("click", e => { const b = e.target.closest(".chip"); if (b) { $("q").value = b.textContent; $("askForm").requestSubmit(); } });
  $("askForm").addEventListener("submit", async e => {
    e.preventDefault();
    const q = $("q").value.trim(); if (!q) return;
    $("askBtn").disabled = true;
    $("answer").innerHTML = '<p class="muted">Claude עובד מול הכלים...</p>';
    try {
      const r = await api("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q }) });
      $("answer").innerHTML = `<div class="txt">${esc(r.answer)}</div>
        <ul class="trace">${r.trace.map(s => `<li class="${s.ok ? "" : "err"}">${esc(s.tool)}(${esc(Object.values(s.args).join(", "))})</li>`).join("")}</ul>`;
      lastCost = r; renderCost();
      refreshOps();
    } catch (err) {
      $("answer").innerHTML = `<div class="err-box">${esc(err.message)}</div>`;
    } finally { $("askBtn").disabled = false; }
  });

  function renderCost() {
    const qpd = +$("qpd").value;
    if (!lastCost) { $("costProj").innerHTML = `<b>${qpd}</b> שאלות ביום`; return; }
    const u = lastCost.usage;
    $("costBox").innerHTML = `<div class="n">$${lastCost.cost_usd.toFixed(4)}</div>
      <p>עלות השאלה האחרונה · ${lastCost.seconds} שניות · ${lastCost.trace.length} קריאות לכלים</p>
      <p class="mono small muted">קלט ${u.input_tokens.toLocaleString()} · פלט ${u.output_tokens.toLocaleString()} · מטמון ${u.cache_read_input_tokens.toLocaleString()} · ${esc(lastCost.model)}</p>
      <p class="small muted">ניתוב: ${esc(({simple_question:"שאלה פשוטה, מודל קטן",action:"בקשת פעולה, מודל גדול",contract_or_procurement:"חוזה או רכש, מודל גדול",several_questions:"כמה שאלות יחד, מודל גדול",other_language:"שפה אחרת, מודל גדול",suspected_injection:"חשד לעקיפה, מודל גדול",long_question:"שאלה ארוכה, מודל גדול"})[lastCost.route] || lastCost.route || "")}</p>`;
    const month = lastCost.cost_usd * qpd * 22;
    $("costProj").innerHTML = `<b>${qpd}</b> שאלות ביום · כ-<b>$${month.toFixed(0)}</b> בחודש עבודה (22 ימים)<br>
      <span class="muted small">לחישוב ROI: אם כל שאלה חוסכת 10 דקות של מהנדס, זה ${Math.round(qpd * 22 * 10 / 60)} שעות בחודש.</span>`;
  }
  $("qpd").addEventListener("input", renderCost);

  async function refreshBusiness() {
    const b = await api("/api/business");
    const c = b.concession, p = b.permit;
    const cost = b.costs.reduce((s, x) => s + (x.ils_per_month || 0), 0);
    const pt = (p.trains || []).map(t => `קו ${t.train}: ${t.pct_of_limit}%${t.days_to_limit != null ? `, ${t.days_to_limit} ימים לגבול` : ""}`).join(" · ");
    const stat = { ok: "תקין", warning: "התרעה מוקדמת", breach: "חריגה", below_commitment: "מתחת להתחייבות" };
    $("business").innerHTML =
      k("ייצור מול התחייבות", c.delivered_pct, "%", c.status === "ok" ? "" : "bad") +
      k("חפיפת ניקויים צפויה", c.cip_windows_overlap == null ? "-" : (c.cip_windows_overlap ? "כן" : "לא"), "", c.cip_windows_overlap ? "bad" : "") +
      k("היתר הזרמה", stat[p.status] || p.status, "", p.status === "ok" ? "" : "bad") +
      k("עלות חריגות אנרגיה", cost ? "₪" + cost.toLocaleString() : "0", "לחודש", cost ? "bad" : "");
    window.Twin && Twin.business && Twin.business(b);
    $("businessNote").textContent = `${c.advice} מוליכות תמלחת מול ההיתר: ${pt}. תעריף לדוגמה ${b.costs[0]?.tariff_ils_per_kwh ?? ""} ₪ לקוט"ש.`;
  }

  // boot
  Twin.init($("twin"));
  const safe = f => () => f().catch(err => console.warn(err));
  (async () => {
    await safe(refreshAnomalies)(); await safe(refreshStatus)(); await safe(refreshCharts)(); await safe(refreshOps)(); await safe(refreshProcurement)(); await safe(refreshBusiness)(); await safe(refreshOpsPanel)(); renderCost();
    setInterval(safe(refreshOpsPanel), 5000);
    setInterval(safe(refreshStatus), 3000);
    setInterval(safe(refreshAnomalies), 15000);
    setInterval(safe(refreshCharts), 15000);
    setInterval(safe(refreshBusiness), 30000);
    setInterval(safe(refreshOps), 5000);
  })();
})();

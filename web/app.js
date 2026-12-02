/* Dashboard logic: polls the read-only API, draws charts, runs the assistant, handles approvals. */
(function () {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // Session token from POST /api/login. sessionStorage is a convenience only; the server holds the session.
  let token = null, me = { name: "אורח", role: "viewer" };
  try { token = sessionStorage.getItem("pc_token"); } catch (e) { /* private mode */ }
  const ROLE_HE = { viewer: "צופה", operator: "מפעיל", engineer: "מהנדס תפעול" };
  const api = async (u, opt = {}) => {
    opt.headers = Object.assign(token ? { Authorization: "Bearer " + token } : {}, opt.headers || {});
    const r = await fetch(u, opt);
    const j = await r.json().catch(() => ({}));
    if (r.status === 401 && !u.startsWith("/api/login")) { showGate("פג תוקף ההתחברות. התחבר שוב."); }
    if (!r.ok) throw new Error(j.detail || r.statusText);
    return j;
  };
  window.pcAuth = () => (token ? { Authorization: "Bearer " + token } : {});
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

  const dm = iso => iso ? iso.slice(8, 10) + "." + iso.slice(5, 7) : "";          // 2026-12-06 -> 06.12
  // the answer is escaped first, then only **bold** and leading "#" headings are turned into markup
  const md = t => esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/^#{1,4}\s*(.+)$/gm, "<b>$1</b>");
  const num = v => `<bdi dir="ltr">${v}</bdi>`;
  const ils = v => v == null ? "-" : "₪" + Math.round(v).toLocaleString("he-IL");
  let lastFc = {}, lastSeq = 0;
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
          ${k("שינוי ספיקה מאז ניקוי", t.npf_change_pct, "%", npfCls)}
          ${k("מאז ניקוי", t.hours_since_cip != null ? Math.round(t.hours_since_cip / 24) : "-", "ימים")}
        </div>`;
    const fc = lastFc[t.train];
    const soon = !cip && fc && fc.status === "ok" && fc.days_to_cip < 30;
    const pill = cip ? `<span class="pill cip">ניקוי CIP</span>`
      : soon ? `<span class="pill soon">ניקוי בעוד ${num(Math.round(fc.days_to_cip))} ימים</span>` : `<span class="pill run">בפעולה</span>`;
    return `<div class="head"><h2>קו ${t.train}</h2>${pill}</div>${body}`;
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
    $("advBtn").hidden = !inf.demo_controls;
    const real = (inf.sea_now || inf.sea_source).startsWith("open-meteo");
    $("seaBadge").textContent = real ? "ים אמיתי מ-Open-Meteo, המתקן מדומה" : "ים: עקומה עונתית (מעבר לטווח הנתונים)";
    st.trains.forEach(t => ($("train" + t.train).innerHTML = trainCard(t)));
    const a = st.trains[0] || {};
    $("seaCard").innerHTML = `<div class="card-h"><h2>הים מול פלמחים</h2><span class="hint">נתון אמיתי</span></div>
      <p>טמפרטורה <span class="big">${num(a.feed_temp_c ?? "-")}°</span></p>
      <p>גלים <b class="mono">${num(a.wave_m ?? "-")}</b> מ'</p>
      <p class="muted small">ים קר מעלה את לחץ ההזנה. גלים מעלים עכירות.</p>`;
    window.Twin && Twin.update(st, lastAnoms);
    $("modelHint").innerHTML = inf.assistant_ready ? `מודל: <bdi dir="ltr">${esc(inf.model)}</bdi>, או Haiku לשאלה פשוטה` : "העוזר לא מחובר: חסר ANTHROPIC_API_KEY";
    $("atHint").textContent = { demo: "מערכת אחזקה: מצב הדגמה, נשמר מקומית", sap: "מחובר ל-SAP PM", airtable: "מחובר ל-Airtable",
      local: "אין מערכת אחזקה מחוברת: נשמר מקומית" }[inf.cmms] || "";
  }

  async function refreshAnomalies() {
    const r = await api("/api/anomalies?days=45");
    lastAnoms = r.findings;
    $("anomCount").textContent = `${r.count} פתוחות · לא דורשות תגובה מיידית`;
    $("anomList").innerHTML = r.findings.map((f, i) => `
      <li class="anom ${f.severity}">
        <h3>${esc(f.title)} · ${f.train === "*" ? "יניקה" : "קו " + f.train}</h3>
        <p class="ev">${esc(f.evidence)}</p>
        <p>${esc(f.impact)}</p>
        <p><b>מומלץ:</b> ${esc(f.suggested_action)}</p>
        <button class="${f.severity === "high" ? "" : "ghost"}" data-wo="${i}" type="button">הצע הזמנת עבודה</button>
      </li>`).join("") || '<li class="muted">אין חריגות פתוחות.</li>';
  }

  async function refreshCharts() {
    const [a, b, fa, fb, sa, sb, prod] = await Promise.all([
      api("/api/trend?metric=npf_pct&train=A&days=30"), api("/api/trend?metric=npf_pct&train=B&days=30"),
      api("/api/forecast/A"), api("/api/forecast/B"),
      api("/api/trend?metric=sec_kwh_m3&train=A&days=45"), api("/api/trend?metric=sec_kwh_m3&train=B&days=45"),
      api("/api/production?days=7"),
    ]);
    const labels = (a.points.length >= b.points.length ? a : b).points.map(p => dm(p.t));
    const pad = (arr, n) => Array(Math.max(0, n - arr.length)).fill(null).concat(arr);
    const ds = [
      { label: "קו A", data: pad(a.points.map(p => p.v), labels.length), borderColor: col("--cyan"), pointRadius: 0, borderWidth: 2, tension: .25 },
      { label: "קו B", data: pad(b.points.map(p => p.v), labels.length), borderColor: col("--ink"), borderDash: [5, 3], pointRadius: 0, borderWidth: 2, tension: .25 },
      { label: "סף ניקוי (90%)", data: labels.map(() => 90), borderColor: col("--red"), borderDash: [6, 4], pointRadius: 0, borderWidth: 1 },
    ];
    if (!npfChart) {
      npfChart = new Chart($("npfChart"), { type: "line", data: { labels, datasets: ds },
        options: { animation: false, maintainAspectRatio: false, plugins: { legend: { labels: { boxWidth: 10 } } },
          scales: { x: { ticks: { maxTicksLimit: 8 } }, y: { suggestedMin: 86, suggestedMax: 101 } } } });
    } else { npfChart.data.labels = labels; npfChart.data.datasets = ds; npfChart.update(); }

    lastFc = { A: fa, B: fb };
    $("forecasts").innerHTML = [fa, fb].map(f => f.status === "ok" ? `
      <div class="fc"><div class="small muted">קו ${f.train} · ניקוי צפוי</div>
        <div class="d">${f.days_to_cip <= 0.5 ? "עכשיו" : "בעוד " + num(f.days_to_cip) + " ימים"}</div>
        <p>חלון ${dm(f.window[0])} עד ${dm(f.window[1])} · ביטחון ${{ high: "גבוה", medium: "בינוני", low: "נמוך" }[f.confidence]}</p>
        <p>${esc(f.driver)} · ΔP ${num((f.dp_change_pct > 0 ? "+" : "") + f.dp_change_pct + "%")} · ספיקה ${num(f.npf_change_pct + "%")}</p></div>`
      : `<div class="fc"><div class="small muted">קו ${f.train}</div><p>${esc(f.note || "אין חיזוי כרגע")}</p></div>`).join("");

    const sl = sa.points.map(p => dm(p.t));
    const sds = [
      { label: "קו A", data: sa.points.map(p => p.v), borderColor: col("--cyan"), pointRadius: 0, borderWidth: 2, tension: .25 },
      { label: "קו B", data: pad(sb.points.map(p => p.v), sl.length), borderColor: col("--ink"), borderDash: [5, 3], pointRadius: 0, borderWidth: 2, tension: .25 },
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
      k("עלות ממוצעת", o.avg_cost_usd ?? "-", "$") + k("היום", (+o.spent_today_usd).toFixed(2) + " / " + o.daily_budget_usd, "$") +
      k("שגיאות", o.error_rate_pct ?? "-", "%") + k("ניסיונות עקיפה", o.injection_flags, "", o.injection_flags ? "warn" : "") +
      k("השבתת AI", o.killed ? "פעילה" : "כבויה", "", o.killed ? "bad" : "ok") + k("גישה ל-OT", "קריאה", "בלבד");
    $("killCard").hidden = !o.killed;
    const u = await api("/api/opcua");
    if (u.error) { $("opcBox").innerHTML = `<p class="muted small">שער OPC UA לא פעיל בהרצה הזו (${esc(u.error)}). הנתונים נקראים מההיסטוריה.</p>`; }
    else {
      $("opcHint").textContent = u.endpoint + " · " + u.mode;
      const tags = Object.keys(u.trains.A).filter(t => t !== "_node_ids");
      $("opcBox").innerHTML = `<table class="qt"><thead><tr><th>תגית</th><th>קו A</th><th>קו B</th><th>NodeId</th></tr></thead><tbody>` +
        tags.map(t => `<tr><td class="mono">${t}</td><td>${esc(u.trains.A[t])}</td><td>${esc(u.trains.B[t])}</td><td class="mono muted">${esc(u.trains.A._node_ids[t])}</td></tr>`).join("") + `</tbody></table>`;
    }
    $("killBtn").disabled = o.killed;
  }

  async function refreshOps() {
    // the audit log is for operators and engineers: a viewer does not ask for it (the server would answer 403)
    const [wo, au] = await Promise.all([api("/api/workorders"), me.role === "viewer" ? null : api("/api/audit?n=30").catch(() => null)]);
    const SRC = { ai: "העוזר", agent: "סוכן הזמנות", human: "מפעיל" };
    const KIND = { pump_inspection: "בדיקת משאבה", sensor_calibration: "כיול חיישן", pretreatment_check: "בדיקת טיפול מקדים", cip: "ניקוי", other: "אחר" };
    const PRI = { high: "גבוהה", medium: "בינונית", low: "נמוכה" };
    $("woList").innerHTML = wo.orders.map(o => `
      <li class="wo"><div class="t">#${o.id} · ${esc(o.title)}</div>
        <div class="meta">קו ${esc(o.train)} · ${KIND[o.kind] || esc(o.kind)} · עדיפות ${PRI[o.priority] || esc(o.priority)} · הוצע על ידי ${SRC[o.source] || esc(o.source)} · ${esc((o.created || "").replace("T", " "))}</div>
        <div>${esc(o.details)}</div>
        ${o.review ? `<div class="small" style="color:var(--${o.review.verdict === "ok" ? "green" : "amber"})">סוכן מבקר: ${o.review.passed}/${o.review.total} בדיקות תקינות</div>` : (o.status === "PENDING" ? '<div class="small muted">סוכן מבקר בודק...</div>' : "")}
        <div class="st ${o.status}">${{ PENDING: "ממתינה לאישור", APPROVED: "אושרה", REJECTED: "נדחתה" }[o.status]}
          ${o.decided_by ? " · " + esc(o.decided_by) : ""}${o.airtable_id ? ` · <span title="${esc(o.airtable_id)}">${o.airtable_id.startsWith("DEMO-") ? "נשלחה למערכת האחזקה (הדגמה) ✓" : "נשלחה למערכת האחזקה ✓"}</span>` : o.airtable_error && o.status === "APPROVED" ? " · " + esc(o.airtable_error) : ""}</div>
        ${o.status === "PENDING" ? `<div class="acts"><button data-ok="${o.id}" type="button">אשר</button><button class="ghost" data-no="${o.id}" type="button">דחה</button></div>` : ""}
      </li>`).join("") || '<li class="muted small">אין הזמנות עדיין.</li>';
    if (!$("auditTbl")) return;  // the governance screen draws its own filtered log (hub.js)
    $("auditTbl").querySelector("tbody").innerHTML = !au ? '<tr><td colspan="4" class="muted">היומן פתוח למפעיל ומעלה: התחבר כדי לראות אותו.</td></tr>' :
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
    refreshOps(); setTimeout(() => { refreshAgents(); refreshDecisions(); }, 1500);
  });
  async function decideClick(e) {
    const ok = e.target.closest("[data-ok]"), no = e.target.closest("[data-no]");
    const id = (ok || no)?.dataset.ok || (ok || no)?.dataset.no; if (!id) return;
    try { await api(`/api/workorders/${id}/decide`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approve: !!ok }) }); }
    catch (e) { (ok || no).textContent = e.message; return; }
    refreshOps(); refreshDecisions(); refreshAgents();
  }
  $("woList").addEventListener("click", decideClick);
  $("decisions").addEventListener("click", decideClick);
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
    if (me.id) $("gate").hidden = true;   // signed in from the header form while the gate was up
    $("loginForm").hidden = !!me.id;
    $("meBox").hidden = !me.id;
    $("meName").textContent = me.name;
    $("meRole").textContent = ROLE_HE[me.role] || me.role;
    document.body.dataset.role = me.role;
  }
  api("/api/users").then(us => {
    const opts = us.map(u => `<option value="${esc(u.id)}">${esc(u.name)} (${esc(ROLE_HE[u.role] || u.role)})</option>`).join("");
    $("loginUser").innerHTML = opts; $("gateUser").innerHTML = opts;
  }).catch(() => {});
  $("loginForm").addEventListener("submit", async e => {
    e.preventDefault();
    try {
      const r = await api("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user: $("loginUser").value, pin: $("loginPin").value }) });
      token = r.token; try { sessionStorage.setItem("pc_token", token); } catch (e2) {}
      $("loginPin").value = "";
      await loadMe(); start();
    } catch (err) { $("loginPin").value = ""; $("loginPin").placeholder = "שגוי"; }
  });
  $("logoutBtn").addEventListener("click", async () => {
    try { await api("/api/logout", { method: "POST" }); } catch (e) {}
    token = null; try { sessionStorage.removeItem("pc_token"); } catch (e) {}
    await loadMe(); showGate();
  });

  // assistant
  $("chips").innerHTML = QUESTIONS.map(q => `<button class="chip" type="button">${esc(q)}</button>`).join("");
  $("chips").addEventListener("click", e => { const b = e.target.closest(".chip"); if (b) { $("q").value = b.textContent; $("askForm").requestSubmit(); } });
  $("askForm").addEventListener("submit", async e => {
    e.preventDefault();
    const q = $("q").value.trim(); if (!q) return;
    $("askBtn").disabled = true;
    $("answer").innerHTML = '<p class="muted">Claude עובד מול הכלים...</p>';
    const offline = async why => {  // prerecorded answers, labeled as such, never shown as a live run
      const bank = await fetch("/static/offline_answers.json").then(r => r.json()).catch(() => ({}));
      const hit = (bank.assistant || {})[q];
      $("answer").innerHTML = hit ? `<div class="pre-tag">מצב הדגמה לא מקוון: תשובה שהוכנה מראש (${esc(hit.recorded)}), לא הרצה חיה</div>
        <div class="txt">${md(hit.answer)}</div><ul class="trace">${(hit.tools || []).map(t => `<li>${esc(t)}</li>`).join("")}</ul>`
        : `<div class="err-box">${esc(why)} אין תשובה מוכנה מראש לשאלה הזו. נסה אחת מהשאלות המוכנות.</div>`;
    };
    if (window.PC_OFFLINE) { await offline("העוזר לא זמין כרגע."); $("askBtn").disabled = false; return; }
    try {
      const r = await api("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q }) });
      $("answer").innerHTML = `<div class="txt">${md(r.answer)}</div>
        <ul class="trace">${r.trace.map(s => `<li class="${s.ok ? "" : "err"}">${esc(s.tool)}(${esc(Object.values(s.args).join(", "))})</li>`).join("")}</ul>`;
      lastCost = r; renderCost();
      refreshOps();
    } catch (err) {
      if (/חיבור|לא מחובר|503|Failed to fetch|NetworkError/.test(err.message)) await offline(err.message);
      else $("answer").innerHTML = `<div class="err-box">${esc(err.message)}</div>`;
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
      k("ניקוי שני הקווים באותו שבוע", c.cip_windows_overlap == null ? "-" : (c.cip_windows_overlap ? "כן" : "לא"), "", c.cip_windows_overlap ? "bad" : c.uncertainty_ranges_overlap ? "warn" : "") +
      k("היתר הזרמה", stat[p.status] || p.status, "", p.status === "ok" ? "" : "bad") +
      k("עלות חריגות אנרגיה", cost ? "₪" + cost.toLocaleString() : "0", "לחודש", cost ? "bad" : "");
    window.Twin && Twin.business && Twin.business(b);
    $("businessNote").textContent = `${c.advice} מוליכות תמלחת מול ההיתר: ${pt}. תעריף לדוגמה ${b.costs[0]?.tariff_ils_per_kwh ?? ""} ₪ לקוט"ש.`;
  }

  // ---------- decisions: options with their numbers, a recommendation, a person picks ----------
  const chosen = {};                       // decision id -> option index picked in this session
  const TWIN_OF = d => d.kind === "pump" ? "pump" + d.train : d.train;
  function optHtml(d, o, i) {
    // one big number per option, one detail line, one risk line: the comparison reads at a glance
    const rec = i === d.recommend, pick = chosen[d.id] === i;
    const when = o.days == null ? "" : o.days === 0 ? "היום" : o.date ? `${o.date} · בעוד ${num(o.days)} ימים` : `בעוד ${num(o.days)} ימים`;
    const canPick = me.role === "operator" || me.role === "engineer";
    const big = o.per_day_ils != null ? `<div class="big-n">${num(ils(o.per_day_ils))}</div><div class="big-l">ליום מחזור (${num(o.cycle_days)} ימים)</div>`
      : o.total_ils != null ? `<div class="big-n">${num(ils(o.total_ils))}</div><div class="big-l">עלות כוללת</div>`
      : o.if_fails_ils != null ? `<div class="big-n bad">${num(ils(o.if_fails_ils))}</div><div class="big-l">אם המשאבה נכשלת</div>` : "";
    const parts = [];
    if (o.lost_m3) parts.push(`${num(o.lost_m3.toLocaleString("he-IL"))} קוב ייצור`);
    if (o.energy_ils_until) parts.push(`${num(ils(o.energy_ils_until))} אנרגיה עודפת`);
    if (o.if_fails_m3) parts.push(`${num(o.if_fails_m3.toLocaleString("he-IL"))} קוב השבתה`);
    if (o.week_avg_pct_of_commitment != null) parts.push(`${num(o.week_avg_pct_of_commitment + "%")} מההתחייבות`);
    const risk = (o.risks || [])[0];
    return `<div class="opt${rec ? " rec" : ""}${pick ? " chosen" : ""}"><div class="ol"><span>${esc(o.label)}</span>${rec ? '<span class="tag-rec">מומלץ</span>' : ""}</div>
      ${when ? `<div class="small muted">${when}</div>` : ""}${big}
      ${parts.length ? `<div class="det">${parts.join(" · ")}</div>` : ""}
      ${risk ? `<div class="risk${o.past_limit || o.overlap || o.if_fails_ils ? " bad" : ""}" title="${esc((o.risks || []).join(" · "))}">${esc(risk)}</div>` : ""}
      ${canPick ? `<button class="pick ${rec ? "" : "ghost"}" data-pick="${esc(d.id)}:${i}" type="button">${pick ? "נבחר ✓" : "בחר"}</button>` : ""}</div>`;
  }
  function decHtml(d) {
    if (d.kind === "approval") {
      const rv = d.review || {};
      const canDecide = me.role === "engineer";
      return `<div class="dec u-${esc(d.urgency)}" id="dec_${esc(d.id)}" data-twin="${esc(d.train)}"><div class="dec-h"><h3>${esc(d.title)}</h3><span class="hint">הוצע על ידי ${esc(d.proposed_by)}</span></div>
        <p class="why" title="${esc(d.details)}"><b>${esc(d.why)}</b>. ${esc(d.details)}</p>
        ${rv.checks ? `<details class="chk"><summary>סוכן מבקר: ${rv.passed}/${rv.total} בדיקות ${rv.passed === rv.total ? "✓" : "!"}</summary><ul class="checks">${rv.checks.map(c => `<li class="${c.ok ? "" : "no"}">${esc(c.name)}${c.note ? ` <span class="muted">(${esc(c.note)})</span>` : ""}</li>`).join("")}</ul></details>` : '<p class="small muted">סוכן מבקר בודק...</p>'}
        <div class="acts">${canDecide ? `<button data-ok="${d.order_id}" type="button">אשר ושלח למערכת האחזקה</button><button class="ghost" data-no="${d.order_id}" type="button">דחה</button>`
          : '<span class="small muted">רק מהנדס תפעול מאשר. התחבר כמהנדס (יוסי או איליה).</span>'}
          ${d.sla_hours ? `<span class="small muted">אחרי אישור: הספק מגיע תוך ${num(d.sla_hours)} שעות (${esc(d.sla_clause)})</span>` : ""}</div></div>`;
    }
    const wi = d.whatif ? `<div class="dec-chart"><canvas id="dc_${esc(d.id)}" aria-label="ספיקה מתוקנת של קו ${esc(d.train)}, המגמה קדימה וסף הניקוי"></canvas></div>
        <div class="whatif" data-train="${d.whatif.train}" data-dec="${esc(d.id)}">
        <label for="wi_${d.id}">ומה אם ננקה בעוד</label><span><input id="wi_${d.id}" type="range" min="${d.whatif.min}" max="${d.whatif.max}" step="1" value="${Math.round(d.due_days)}"> <output>${Math.round(d.due_days)}</output> ימים</span>
        <div class="res" id="wir_${d.id}"></div></div>` : "";
    return `<div class="dec u-${esc(d.urgency)}" id="dec_${esc(d.id)}" data-twin="${esc(TWIN_OF(d))}"><div class="dec-h"><h3>${esc(d.title)}</h3><span class="hint">ביטחון ${esc(d.confidence)}</span></div>
      <p class="why" title="${esc(d.why)}">${esc(d.why)}</p>
      <div class="opts">${d.options.map((o, i) => optHtml(d, o, i)).join("")}</div>${wi}
      <p class="src">מחושב מ: ${d.sources.map(esc).join(", ")}. ${esc(d.note || "")}</p></div>`;
  }

  // a small chart inside the CIP card: the past, the trend ahead, the limit, and the what-if day
  const decCharts = {};
  const markerPlugin = { id: "whatif", afterDatasetsDraw(c) {
    const i = c.options.plugins.whatif && c.options.plugins.whatif.idx; if (i == null) return;
    const x = c.scales.x.getPixelForValue(i), { top, bottom } = c.chartArea, g = c.ctx;
    g.save(); g.strokeStyle = col("--cyan"); g.lineWidth = 2; g.setLineDash([4, 3]);
    g.beginPath(); g.moveTo(x, top); g.lineTo(x, bottom); g.stroke(); g.restore(); } };
  async function drawDecChart(d) {
    const cv = $("dc_" + d.id); if (!cv) return;
    const [tr, f] = await Promise.all([api(`/api/trend?metric=npf_pct&train=${d.train}&days=21`), api(`/api/forecast/${d.train}`)]);
    const past = tr.points, last = past.length ? past[past.length - 1].v : 100, slope = f.npf_trend_pct_per_day || 0;
    const days = d.whatif.max, start = new Date(past.length ? past[past.length - 1].t : Date.now());
    const fut = Array.from({ length: days }, (_, k) => { const t = new Date(start.getTime() + (k + 1) * 864e5);
      return String(t.getDate()).padStart(2, "0") + "." + String(t.getMonth() + 1).padStart(2, "0"); });
    const labels = past.map(p => dm(p.t)).concat(fut);
    const n0 = past.length - 1;
    const data = {
      labels, datasets: [
        { label: `קו ${d.train}`, data: past.map(p => p.v).concat(fut.map(() => null)), borderColor: col("--ink"), pointRadius: 0, borderWidth: 2, tension: .25 },
        { label: "מגמה", data: past.map((_, k) => k === n0 ? last : null).concat(fut.map((_, k) => +(last + slope * (k + 1)).toFixed(2))),
          borderColor: col("--amber"), borderDash: [5, 4], pointRadius: 0, borderWidth: 2 },
        { label: "סף ניקוי", data: labels.map(() => 90), borderColor: col("--red"), borderDash: [6, 4], pointRadius: 0, borderWidth: 1 },
      ] };
    const idx = n0 + Math.round(+document.querySelector(`#wi_${d.id}`).value);
    if (decCharts[d.id]) decCharts[d.id].destroy();
    decCharts[d.id] = new Chart(cv, { type: "line", data, plugins: [markerPlugin],
      options: { animation: false, maintainAspectRatio: false, plugins: { legend: { display: false }, whatif: { idx } },
        scales: { x: { ticks: { maxTicksLimit: 7 } }, y: { suggestedMin: 86, suggestedMax: 101 } } } });
    decCharts[d.id].$n0 = n0;
  }

  let decSig = "";
  async function refreshDecisions() {
    const r = await api("/api/decisions");
    const sig = JSON.stringify(r.decisions) + me.role + JSON.stringify(chosen);
    $("decHint").textContent = `${r.count} פתוחות · נכון ל-${dm(r.as_of)} ${r.as_of.slice(11, 16)}`;
    if (sig === decSig) return;          // keep the slider where the user left it
    decSig = sig;
    $("decisions").innerHTML = r.decisions.map(decHtml).join("") || '<p class="muted">אין החלטות פתוחות.</p>';
    r.decisions.filter(d => d.whatif).forEach(d => drawDecChart(d).catch(() => {}));
    $("decisions").querySelectorAll(".whatif").forEach(w => runWhatIf(w));
  }
  let wiTimer;
  async function runWhatIf(w) {
    const inp = w.querySelector("input"), out = w.querySelector("output"), res = w.querySelector(".res");
    out.textContent = inp.value;
    const ch = decCharts[w.dataset.dec];
    if (ch) { ch.options.plugins.whatif.idx = ch.$n0 + (+inp.value); ch.update("none"); }
    const o = await api(`/api/whatif?train=${w.dataset.train}&days=${inp.value}`);
    res.innerHTML = `${o.date}: <b>${num(ils(o.per_day_ils))}</b> ליום מחזור · ספיקה ${num(o.npf_at_pct + "%")} · אנרגיה עודפת עד אז <b>${num(ils(o.energy_ils_until))}</b> · ממוצע שבועי <b>${num(o.week_avg_pct_of_commitment + "%")}</b> מההתחייבות`
      + (o.risks.length ? `<div class="risk" style="color:var(--${o.overlap || o.past_limit ? "red" : "amber"})">${o.risks.map(esc).join(" · ")}</div>` : '<div style="color:var(--green)">בלי חפיפה ובלי מעבר לסף</div>');
  }
  $("decisions").addEventListener("input", e => {
    const w = e.target.closest(".whatif"); if (!w) return;
    w.querySelector("output").textContent = e.target.value;
    const ch = decCharts[w.dataset.dec];
    if (ch) { ch.options.plugins.whatif.idx = ch.$n0 + (+e.target.value); ch.update("none"); }
    clearTimeout(wiTimer); wiTimer = setTimeout(() => runWhatIf(w).catch(() => {}), 120);
  });
  $("decisions").addEventListener("click", async e => {
    const pk = e.target.closest("[data-pick]");
    if (pk) {
      const [id, i] = pk.dataset.pick.split(":"); pk.disabled = true;
      try {
        const r = await api("/api/decisions/choose", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ decision: id, option: +i }) });
        chosen[id] = +i;
        if (window.Hub && Hub.outcome) {  // show what the choice set in motion, not only that it was saved
          const made = r.order && !r.order.duplicate; Hub.bell();
          Hub.outcome("ההחלטה נרשמה. זה מה שקרה", [{ l: `נבחר: ${r.chosen}`, note: `על ידי ${me.name}, נרשם ביומן החתום`, state: "done" }].concat(r.order
            ? [{ l: `${made ? "נפתחה" : "כבר קיימת"} הזמנת עבודה #${r.order.id}`, note: "הבחירה הפכה להצעת הזמנה", state: "done" },
               { l: "הסוכן המבקר בודק אותה", note: "", state: "done" }, { l: "ממתינה למהנדס שלא הציע", note: "במרכז האישורים", state: "now" }]
            : [{ l: "אין פעולה לביצוע", note: r.note || "הבחירה לא דורשת הזמנה", state: "now" }]),
            "", r.order ? [{ href: "#/approvals", focus: "wo-" + r.order.id, label: "פתח את ההזמנה במרכז האישורים" }] : []);
        } else toast(`נבחר: ${r.chosen}`, r.note, "green");
        refreshDecisions(); refreshOps(); setTimeout(() => { refreshAgents(); refreshDecisions(); }, 1500);
      } catch (err) { toast("לא נשמר", err.message, "amber"); pk.disabled = false; }
      return;
    }
    if (e.target.closest("button, input, label, a")) return;
    const card = e.target.closest(".dec[data-twin]");
    if (card && window.Twin) { focusTwin(card.dataset.twin, card); }
  });
  function focusTwin(key, card) {
    document.querySelectorAll(".dec.focus").forEach(x => x.classList.remove("focus"));
    if (card) card.classList.add("focus");
    window.Twin && Twin.select(key);
  }

  // ---------- toasts ----------
  function toast(title, body, tone = "") {
    const t = document.createElement("div"); t.className = "toast " + tone;
    const b = document.createElement("b"); b.textContent = title; t.append(b);
    if (body) t.append(document.createTextNode(body));
    $("toasts").prepend(t);
    setTimeout(() => t.remove(), 6500);
    while ($("toasts").children.length > 4) $("toasts").lastChild.remove();
  }

  // ---------- agents: the work-order pipeline as a live flow, the roster and the feed ----------
  const AG = { shift_briefer: "תדריך משמרת", wo_drafter: "סוכן הזמנות", wo_critic: "סוכן מבקר", system: "מערכת" };
  const STEPS = [["זוהתה חריגה", "קוד, כל שעה"], ["טיוטת הזמנה", "סוכן או מפעיל"], ["בדיקת מבקר", "6 בדיקות"],
                 ["החלטת מהנדס", "אדם, לא מי שהציע"], ["מערכת אחזקה", "Airtable / SAP"]];
  const STEP_SEL = [".card.alerts", "#woList", "#woList", ".card.decide", "#woList"];
  let pipeLevel = -1, pipeTimer;
  function pipeState(orders, anoms) {
    const o = orders[0];
    if (!o) return { level: anoms.length ? 1 : 0, note: anoms.length ? "יש חריגה פתוחה. סוכן ההזמנות בודק כל 6 שעות אם היא נמשכת." : "אין חריגות פתוחות." };
    if (o.status === "APPROVED") return { level: 5, note: `#${o.id} אושרה ונשלחה למערכת האחזקה.` };
    if (o.status === "REJECTED") return { level: 4, note: `#${o.id} נדחתה. הדחייה נספרת ומלמדת איפה ההצעות טועות.` };
    if (o.review) return { level: 3, note: `#${o.id} עברה ${o.review.passed}/${o.review.total} בדיקות, ממתינה למהנדס.` };
    return { level: 2, note: `#${o.id} נוצרה. הסוכן המבקר בודק אותה.` };
  }
  function drawPipe(level) {
    $("pipe").innerHTML = STEPS.map(([t, s], i) => `<li class="${i < level ? "done" : i === level ? "now" : ""}" data-i="${i}">
      ${i ? '<span class="ar" aria-hidden="true">←</span>' : ""}<span class="st">${t}<small>${s}</small></span></li>`).join("");
  }
  function animatePipe(to) {
    clearTimeout(pipeTimer);
    const from = Math.max(0, pipeLevel);
    if (to <= from || pipeLevel < 0) { pipeLevel = to; drawPipe(to); return; }
    let l = from;
    const stepUp = () => { l++; drawPipe(l); if (l < to) pipeTimer = setTimeout(stepUp, 650); };
    stepUp(); pipeLevel = to;
  }
  $("pipe").addEventListener("click", e => {
    const li = e.target.closest("li"); if (!li) return;
    const el = document.querySelector(STEP_SEL[+li.dataset.i]); el && el.scrollIntoView({ behavior: "smooth", block: "center" });
  });

  async function refreshAgents() {
    const [r, wo] = await Promise.all([api("/api/agents?n=25"), api("/api/workorders")]);
    $("agHint").textContent = `שעון המתקן ${dm(r.sim_time)} ${r.sim_time.slice(11, 16)} · אף סוכן לא יכול לשנות את המתקן`;
    const ps = pipeState(wo.orders, lastAnoms.filter(a => a.severity === "high"));
    animatePipe(ps.level); $("pipeNote").textContent = ps.note;
    const op = me.role === "operator" || me.role === "engineer";
    $("agRoster").innerHTML = r.roster.map(a => `<div class="ag" title="${esc(a.does)} · ${esc(a.human)} · ${esc(a.model)}">
      <div><b>${esc(a.name)}</b> <span class="kind ${esc(a.kind)}">${a.kind === "llm" ? "עם מודל" : "דטרמיניסטי"}</span>
        <div class="nx">${esc(a.kind_he)}</div><div class="nx">${esc(a.trigger)} · הבא: ${esc(a.next_run)} · ${a.runs} ריצות</div></div>
      ${op && a.id !== "wo_critic" ? `<button class="ghost" data-run="${a.id}" type="button">הפעל עכשיו</button>` : ""}</div>`).join("");
    const maxSeq = r.feed.reduce((m, e) => Math.max(m, e.seq), 0);
    const fresh = lastSeq > 0 ? r.feed.filter(e => e.seq > lastSeq && e.status !== "running").reverse() : [];
    $("agFeed").innerHTML = r.feed.map(e => `<li class="fe a-${esc(e.agent)} s-${esc(e.status)}${lastSeq && e.seq > lastSeq ? " new" : ""}">
      <div class="eh"><span>${esc(AG[e.agent] || e.agent)}</span><span>${e.sim_time ? dm(e.sim_time) + " " + e.sim_time.slice(11, 16) : ""}</span></div>
      <div class="et">${esc(e.title)}</div>
      ${e.status === "running" ? '<div class="em">כותב...</div>' : e.lines ? `<ul>${e.lines.map(l => `<li>${esc(l)}</li>`).join("")}</ul>` : `<div>${esc(e.body)}</div>`}
      <div class="em">${e.trace && e.trace.length ? "קרא: " + e.trace.map(t => esc(t.tool)).join(", ") : ""}${e.model ? " · נוסח: " + esc(e.model) : ""}${e.note ? " · " + esc(e.note) : ""}</div></li>`).join("")
      || '<li class="muted small">הסוכנים עוד לא רצו. הם פועלים לפי שעון המתקן.</li>';
    fresh.forEach(e => {
      toast(AG[e.agent] || e.agent, e.title, e.agent === "wo_drafter" ? "amber" : e.agent === "wo_critic" ? "green" : "");
      if (e.agent === "wo_drafter" && /משאב/.test(e.title)) focusTwin(/קו B/.test(e.title) ? "pumpB" : "pumpA");
    });
    if (fresh.length) { refreshOps(); refreshDecisions(); }
    lastSeq = Math.max(lastSeq, maxSeq) || -1;
  }
  $("agRoster").addEventListener("click", async e => {
    const b = e.target.closest("[data-run]"); if (!b) return;
    b.disabled = true;
    try { await api(`/api/agents/run/${b.dataset.run}`, { method: "POST" }); } catch (err) { toast("לא הופעל", err.message, "amber"); }
    b.disabled = false; refreshAgents(); setTimeout(refreshAgents, 4000);
  });

  // demo clock: run the plant a day forward one hour at a time, so the screen moves with the clock
  $("advBtn").addEventListener("click", async () => {
    const b = $("advBtn"); b.disabled = true;
    try {
      for (let h = 0; h < 24; h++) {
        const r = await api("/api/advance?hours=1", { method: "POST" });
        b.textContent = "▶ " + r.clock.slice(11, 16);
        if (h % 4 === 3 || h === 23)  // redraw every 4 simulated hours: hour by hour the redraw, not the plant, is the slow part
          await Promise.all([refreshStatus(), refreshAgents(), window.Hub && Hub.refresh ? Hub.refresh() : null].filter(Boolean).map(p => p.catch(() => {})));
        if (r.stopped) { toast("הסימולציה נעצרה", "נגמרו נתוני הים האמיתיים", "amber"); break; }
      }
    } catch (err) { toast("השעון לא זז", err.message, "amber"); }
    b.disabled = false; b.textContent = "+24 שעות";
    await Promise.all([refreshDecisions(), refreshAnomalies(), refreshCharts(), refreshOps(), refreshBusiness()].map(p => p.catch(() => {})));
  });

  // ---------- sign-in gate and boot ----------
  let started = false;
  function showGate(msg) {
    $("gate").hidden = false; $("gateErr").textContent = msg || "";
    setTimeout(() => $("gatePin").focus(), 50);
  }
  $("gateForm").addEventListener("submit", async e => {
    e.preventDefault();
    try {
      const r = await api("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user: $("gateUser").value, pin: $("gatePin").value }) });
      token = r.token; try { sessionStorage.setItem("pc_token", token); } catch (e2) {}
      $("gatePin").value = ""; $("gate").hidden = true;
      await loadMe(); start(); window.Hub && Hub.start();
    } catch (err) { $("gatePin").value = ""; $("gateErr").textContent = err.message === "Unauthorized" ? "משתמש או קוד שגויים" : err.message; }
  });

  Twin.init($("twin"));
  const safe = f => () => f().catch(err => console.warn(err));
  function start() {
    if (started) { [refreshDecisions, refreshAgents, refreshOps, refreshStatus].forEach(f => safe(f)()); return; }
    started = true;
    (async () => {
      await safe(refreshStatus)(); await safe(refreshAnomalies)(); await safe(refreshDecisions)(); await safe(refreshAgents)();
      await safe(refreshCharts)(); await safe(refreshOps)(); await safe(refreshProcurement)(); await safe(refreshBusiness)(); await safe(refreshOpsPanel)(); renderCost();
      setInterval(safe(refreshOpsPanel), 5000);
      setInterval(safe(refreshStatus), 3000);
      setInterval(safe(refreshAnomalies), 15000);
      setInterval(safe(refreshCharts), 15000);
      setInterval(safe(refreshBusiness), 30000);
      setInterval(safe(refreshOps), 5000);
      setInterval(safe(refreshAgents), 3000);
      setInterval(safe(refreshDecisions), 20000);
    })();
  }
  // shared with hub.js (the management views)
  window.PC = { api, esc, num, ils, dm, toast, focusTwin, col, get me() { return me; },
    refresh: { decisions: () => refreshDecisions(), agents: () => refreshAgents(), ops: () => refreshOps(),
               status: () => refreshStatus(), charts: () => refreshCharts() } };
  loadMe().then(() => { if (me.id) { start(); window.Hub && Hub.start(); } else showGate(); });
})();

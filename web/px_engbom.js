// plug-in screen: engbom. Registers itself with Hub.registerView (see hub.js).
// A DXF drawing becomes a bill of materials, checks, a tender matrix and a priced quote draft. All of it is
// computed on the server by code (src/plant_copilot/engbom.py); this file only draws it.
// Every string that comes from the server (and so from the uploaded file) goes through e(), ltr() or bd()
// before it reaches innerHTML. Hub.ui.tile does not escape its label, value or note, so they are escaped here.
(() => {
  const $ = id => document.getElementById(id);
  const P = () => window.PC;
  const { svg, tile, modal, outcome } = Hub.ui;
  const IC = {
    view: "M4 3h16v18H4zM4 15h16M12 15v6M8 7h8M8 11h5",
    sheet: "M6 2h9l5 5v15H6zm8 1.5V8h4.5",
    list: "M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01",
    check: "M9 12l2 2 4-4M12 3a9 9 0 110 18 9 9 0 010-18z",
    money: "M12 3c4.4 0 8 1.3 8 3s-3.6 3-8 3-8-1.3-8-3 3.6-3 8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3",
    up: "M12 15V3m0 0L8 7m4-4l4 4M4 14v5a2 2 0 002 2h12a2 2 0 002-2v-5",
    lock: "M6 11V8a6 6 0 0112 0v3M5 11h14v10H5zM12 15v2",
  };
  const st = { id: null, an: null, q: null, list: null, zoom: 1, manual: false, pin: null, inp: null, timer: null };
  const e = s => P().esc(s), n = v => P().num(v);
  const ils2 = v => v == null ? "-" : "₪" + (+v).toLocaleString("he-IL", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const ils0 = v => v == null ? "-" : "₪" + Math.round(v).toLocaleString("he-IL");
  const qty = ln => ln.unit === "m" ? (+ln.qty).toFixed(2) + " מ'" : (+ln.qty) + " יח'";
  const ltr = s => `<bdi dir="ltr">${e(s)}</bdi>`;
  // Hebrew sentences with tags, sizes and numbers in them: each Latin or numeric run is isolated left-to-right,
  // so "DN15 PVC-U: 6.40 מ'" keeps its order inside a right-to-left line. Escaped piece by piece.
  const RUN = /\(?[A-Za-z0-9₪$][A-Za-z0-9_\-\/.+×%"₪$]*(?:[ ,:;+()]+[A-Za-z0-9₪$][A-Za-z0-9_\-\/.+×%"₪$]*)*\)?/g;
  const bd = s => { s = String(s ?? ""); let out = "", i = 0; for (const m of s.matchAll(RUN)) { out += e(s.slice(i, m.index)) + ltr(m[0]); i = m.index + m[0].length; } return out + e(s.slice(i)); };
  // Hebrew counts: the singular is its own word ("שורה אחת", not "1 שורות")
  const he = (k, one, many) => (+k === 1 ? one : many.replace("#", k));
  const SV = { HP: "מי ים בלחץ גבוה", CONC: "תרכיז", PERM: "פרמיאט", CHEM: "כימיקל", LP: "מי ים בלחץ נמוך" };
  const ZS = [1, 1.5, 2, 3, 4, 6, 8];  // zoom steps; the first view picks the smallest one that makes the tags readable

  const html = `
    <div class="px-eng-note" role="note"><span class="px-eng-note-i" aria-hidden="true">${svg(IC.lock)}</span>
      <div><b id="ebReads">המסך קורא קובצי DXF עם בלוקים ותכונות (attributes), בקוד ובלי מודל שפה.</b>
      <span class="small muted">PDF סרוק או שרטוט בלי תכונות דורשים מודל ראייה ואדם שבודק את התוצאה, וזה לא חלק מההדגמה. השרטוטים והמחירים כאן סינתטיים, לדוגמה.</span></div></div>
    <section class="px-eng-top">
      <article class="card"><div class="card-h band"><h2>טעינת שרטוט</h2><span class="hint" id="ebLoadHint">DXF</span></div>
        <div class="px-eng-acts" id="ebSamples"></div>
        <label class="px-eng-drop" id="ebDrop" for="ebFile">${svg(IC.up)}<b>העלאת DXF משלך</b>
          <span class="small">בלוקים עם התכונות TAG, SIZE, PN, MAT וקווי צנרת בשכבות PIPE-…</span>
          <input type="file" id="ebFile" accept=".dxf" class="sr"></label>
        <p class="small muted" id="ebRole"></p></article>
      <article class="card"><div class="card-h band"><h2>שרטוטים שנטענו</h2><span class="hint" id="ebListHint"></span></div><div id="ebList" class="tbl-wrap"></div></article>
    </section>
    <article class="card" id="ebEmpty"><p class="muted" id="ebEmptyT">עוד לא נטען שרטוט. "סקיד מינון" או "מקבץ RO" טוענים שרטוט לדוגמה בלחיצה אחת.</p>
      <p class="err-box small" id="ebErr" role="alert" hidden></p></article>
    <div id="ebMain" hidden>
      <div id="ebKpis" class="kpi-row k4"></div>
      <article class="card px-eng-dcard"><div class="card-h band"><h2 id="ebDwgT">השרטוט</h2><span class="hint" id="ebDwgHint"></span></div>
        <div class="px-eng-dbar"><button type="button" class="ghost" id="ebZoom">זום ×1</button><button type="button" class="ghost" id="ebSheet">הגיליון המלא</button>
          <span class="small muted">גוררים או גוללים בתוך המסגרת כדי לזוז בשרטוט. מעבר עם העכבר על שורה ב-BOM מסמן את הפריטים שלה, ולחיצה על סמל מסמנת את השורה שלו.</span></div>
        <div class="px-eng-dwg" id="ebDwg" dir="ltr"></div>
        <div class="px-eng-legend" id="ebLegend"></div>
        <p class="small muted" id="ebTb"></p></article>
      <article class="card px-eng-bcard"><div class="card-h band"><h2>כתב כמויות (BOM)</h2><span class="hint" id="ebBomHint"></span></div>
        <div id="ebBom" class="tbl-wrap"></div><p class="small muted" id="ebLen"></p></article>
      <section class="px-eng-g2 px-eng-g2b">
        <article class="card"><div class="card-h band"><h2>בדיקות</h2><span class="hint" id="ebChkHint"></span></div><ul id="ebChecks" class="px-eng-checks"></ul></article>
        <article class="card"><div class="card-h band"><h2>עמידה בדרישות המכרז</h2><span class="hint" id="ebTenHint"></span></div><div id="ebTender" class="tbl-wrap"></div></article>
      </section>
      <article class="card" id="ebQuote"><div class="card-h band"><h2>טיוטת הצעת מחיר</h2><span class="hint">הסכומים מחושבים בשרת. המחירים לדוגמה</span></div>
        <div class="px-eng-qin" id="ebIn"></div>
        <div class="px-eng-qgrid"><div id="ebTot"></div><div id="ebOpen"></div></div>
        <div class="px-eng-acts"><button type="button" id="ebSend">שלח לאישור מהנדס</button><button type="button" class="ghost" id="ebPreview">טיוטה להדפסה</button>
          <button type="button" class="ghost" id="ebCsv">הורד BOM (CSV)</button><span class="small muted" id="ebSendNote"></span></div></article>
    </div>`;

  // ---------- loading ----------
  function showErr(msg) {
    $("ebErr").textContent = msg || ""; $("ebErr").hidden = !msg;
  }
  const dname = d => d ? (d.dwg_no || d.filename || d.id) + (d.rev ? " Rev " + d.rev : "") : "";
  async function load() {
    const l = st.list = await P().api("/api/engbom");
    if (!st.inp) st.inp = { rate: l.defaults.hourly_rate_ils, overhead_pct: l.defaults.overhead_pct, margin_pct: l.defaults.margin_pct };
    $("ebReads").textContent = l.reads.split(". ")[0] + ".";
    $("ebLoadHint").textContent = `DXF · עד ${l.max_mb}MB`;
    $("ebSamples").innerHTML = l.samples.map((s, i) => `<button type="button" class="${i === 0 ? "" : "ghost"}" data-eb-sample="${e(s.key)}" ${l.can_load ? "" : "disabled"}>${e(s.label)}</button>`).join("");
    $("ebFile").disabled = !l.can_upload;
    $("ebDrop").classList.toggle("px-eng-off", !l.can_upload);
    $("ebRole").textContent = l.can_upload ? "הקובץ נשמר בשרת המקומי, וכל טעינה, העלאה ושליחה נרשמות ביומן הביקורת."
      : l.can_load ? "העלאת קובץ: מהנדס בלבד. שרטוטי הדוגמה פתוחים לך." : "צפייה בלבד. טעינת דוגמה: מפעיל ומעלה. העלאה: מהנדס.";
    $("ebListHint").textContent = l.drawings.length ? he(l.drawings.length, "שרטוט אחד", "# שרטוטים") : "";
    $("ebList").innerHTML = l.drawings.length ? `<table class="qt"><thead><tr><th>שרטוט</th><th>נטען</th><th></th></tr></thead><tbody>${l.drawings.map(d => `<tr class="${d.id === st.id ? "px-eng-cur" : ""}${d.broken ? " px-eng-bad" : ""}" data-eb-row="${e(d.id)}">
        <td><b>${ltr(dname(d))}</b>${d.sample ? ' <span class="ktag t-llm">דוגמה סינתטית</span>' : ""}${d.broken ? ' <span class="px-eng-need">פגום</span>' : ""}<div class="small muted">${e(d.title || d.filename)}</div></td>
        <td class="small">${e((d.uploaded_at || "").replace("T", " ").slice(0, 16))}<div class="muted">${e(d.by || "")}</div></td>
        <td class="px-eng-rowact">${d.broken ? "" : `<button type="button" class="ghost" data-eb-open="${e(d.id)}">פתח</button>`}${l.can_upload ? `<button type="button" class="ghost bad-b" data-eb-del="${e(d.id)}">לגיבוי</button>` : ""}</td></tr>`).join("")}</tbody></table>`
      : '<p class="muted small">עוד לא נטען שרטוט.</p>';
    if (st.id && !l.drawings.some(d => d.id === st.id && !d.broken)) { st.id = null; st.an = null; }
    if (!st.id) { const ok = l.drawings.find(d => !d.broken); if (ok) st.id = ok.id; }
    $("ebEmptyT").textContent = l.drawings.length ? "בחר שרטוט מהרשימה." : 'עוד לא נטען שרטוט. "סקיד מינון" או "מקבץ RO" טוענים שרטוט לדוגמה בלחיצה אחת.';
    $("ebEmpty").hidden = !!st.id; $("ebMain").hidden = !st.id;
    if (!st.id) return;
    const want = st.id;
    try { await open(want); showErr(""); }
    catch (err) {  // a stored drawing that no longer analyses: the list stays, the bad one says why, in one line
      st.id = null; st.an = null; $("ebEmpty").hidden = false; $("ebMain").hidden = true;
      markBad(want);
      showErr(`השרטוט ${dname(l.drawings.find(d => d.id === want))} לא נפתח: ${err.message}`);
    }
  }
  function markBad(id) {
    const tr = document.querySelector(`#ebList tr[data-eb-row="${CSS.escape(id)}"]`); if (tr) tr.classList.add("px-eng-bad");
  }

  async function open(id) {
    const an = await P().api(`/api/engbom/${encodeURIComponent(id)}`);
    st.id = id; st.an = an; st.pin = null;
    document.querySelectorAll("#ebList tr[data-eb-row]").forEach(tr => tr.classList.toggle("px-eng-cur", tr.dataset.ebRow === id));
    $("ebEmpty").hidden = true; $("ebMain").hidden = false; showErr("");
    drawDrawing(); drawBom(); drawChecks(); drawTender(); drawInputs();
    await requote();
  }

  // ---------- the drawing ----------
  function setZoom(z) {
    st.zoom = z; $("ebDwg").style.setProperty("--eb-z", z); $("ebZoom").textContent = `זום ×${z}`;
  }
  // the first zoom: the smallest step at which the smallest item tag is at least 10 px (9 px on a phone)
  function fitZoom() {
    const box = $("ebDwg"), sv = box.querySelector("svg"); if (!sv || st.manual) return;
    const bw = box.clientWidth, mt = +sv.dataset.mintag || 0, vw = +(sv.getAttribute("viewBox") || "").split(/\s+/)[2] || 0;
    if (!bw || !mt || !vw) { setZoom(1); return; }
    const want = innerWidth <= 700 ? 9 : 10;
    setZoom(ZS.find(z => mt * bw * z / vw >= want) || ZS[ZS.length - 1]);
  }
  function drawDrawing() {
    const a = st.an, t = a.title;
    $("ebDwgT").textContent = t.title || a.meta.filename || "השרטוט";
    $("ebDwgHint").innerHTML = `${ltr(t.dwg_no || "-")} · Rev ${ltr(t.rev || "-")} · ${e(t.scale || "קנה מידה לא צוין")} · יחידות ${e(a.units.name)}${a.units.assumed ? " (הונח)" : ""}`;
    $("ebDwg").innerHTML = a.svg || `<p class="muted small">${e(a.svg_note)}</p>`;
    st.sheet = false; st.manual = false; $("ebSheet").textContent = "הגיליון המלא";
    fitZoom();
    const used = new Set(a.bom.filter(l => l.family === "pipe").flatMap(l => l.services));
    $("ebLegend").innerHTML = Object.keys(SV).filter(k => used.has(k)).map(k => `<span><i class="px-eng-sw s-${k.toLowerCase()}"></i>צנרת ${SV[k]} (${k})</span>`).join("")
      + `<span><i class="px-eng-sw sy"></i>פריט בכתב הכמויות</span><span><i class="px-eng-sw hl"></i>מסומן</span>`;
    $("ebTb").innerHTML = (t.found ? `טבלת שרטוט: ${ltr(t.dwg_no)} · Rev ${ltr(t.rev)} · ${e(t.date)} · משרטט ${ltr(t.drawn || "-")} · בודק ${ltr(t.checked || "-")}` : "לא נמצא בלוק TITLEBLOCK בשרטוט.")
      + (a.revisions.length ? `<br>גרסאות: ${a.revisions.map(r => `${ltr(r.rev + " " + r.date + ": " + r.desc)}`).join(" · ")}` : "")
      + (a.svg_note ? `<br>${e(a.svg_note)}` : "");
  }
  function mark(handles) {
    const box = $("ebDwg");
    box.querySelectorAll("g.px-eng-hl").forEach(g => g.classList.remove("px-eng-hl"));
    (handles || []).forEach(h => { const g = box.querySelector(`g[data-eb="${CSS.escape(h)}"]`); if (g) g.classList.add("px-eng-hl"); });
  }
  function pinLine(line, fromDrawing) {
    const ln = st.an.bom.find(l => l.line === line);
    st.pin = st.pin === line ? null : line;
    document.querySelectorAll("#ebBom tr[data-eb-line]").forEach(tr => tr.classList.toggle("px-eng-on", tr.dataset.ebLine === st.pin));
    mark(st.pin && ln ? ln.hl : []);
    const tr = st.pin && document.querySelector(`#ebBom tr[data-eb-line="${CSS.escape(line)}"]`);
    if (tr && fromDrawing) tr.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const box = $("ebDwg").getBoundingClientRect();
    if (st.pin && !fromDrawing && (box.bottom < 0 || box.top > innerHeight)) $("ebDwg").scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  // ---------- BOM ----------
  const fq = (v, unit) => unit === "m" ? (+v).toFixed(2) : String(+v);
  function hoursCell(l) {
    const b = l.hours_basis;
    if (!b) return '<span class="muted">-</span>';
    return `${n(e((+b.hours).toFixed(2)))}<div class="small muted px-eng-hf">${n(e(`${fq(b.qty, l.unit)} × ${b.base} × ${b.material_factor} × ${b.size_factor}`))}</div>`;
  }
  function drawBom() {
    const a = st.an, fam = {};
    $("ebBomHint").textContent = `${he(a.counts.lines, "שורה אחת", "# שורות")} · ${he(a.counts.items, "פריט אחד", "# פריטים")} · ${(+a.counts.pipe_m).toFixed(2)} מ' צנרת`;
    $("ebBom").innerHTML = `<table class="qt px-eng-bom"><thead><tr><th>שורה</th><th>פריט</th><th>כמות</th><th>תגים / שכבה</th><th>מחיר ליח'</th><th>שעות (לדוגמה)</th></tr></thead><tbody>${a.bom.map(l => {
      const head = fam[l.family] ? "" : (fam[l.family] = 1, `<tr class="px-eng-fam"><td colspan="6">${e(l.family_he)}</td></tr>`);
      const spec = [l.size_label || l.size || "חסר SIZE", l.rating || "חסר PN", l.material || "חסר MAT"].map(ltr).join(" · ");
      const who = l.tags.length ? l.tags.map(ltr).join(", ") : l.family === "pipe" ? `<span class="mono small px-eng-lay">${l.layers.map(ltr).join("<br>")}</span>` : '<span class="muted small">בלי תג</span>';
      const price = l.priced ? `${e(ils0(l.unit_price))}${l.unit === "m" ? " למ'" : ""}` : `<span class="px-eng-need">${/קטלוג/.test(l.reason) ? "דורש מחיר מספק" : bd(l.reason)}</span>`;
      return `${head}<tr data-eb-line="${e(l.line)}" tabindex="0" class="${l.priced ? "" : "px-eng-np"}"><td class="mono" data-l="שורה">${e(l.line)}</td>
        <td data-l="פריט"><b>${e(l.type_he)}</b><div class="small px-eng-spec">${spec}</div></td><td class="mono" data-l="כמות">${n(e(qty(l)))}</td>
        <td class="small" data-l="תגים">${who}</td><td class="small" data-l="מחיר ליח'">${price}</td><td class="small mono" data-l="שעות (לדוגמה)">${hoursCell(l)}</td></tr>`; }).join("")}</tbody></table>`;
    $("ebLen").textContent = a.length_note + (a.nts ? " קנה המידה לא מספרי (NTS או טקסט), ולכן אורכי הצנרת לא מתומחרים." : "")
      + " שעות לשורה, לדוגמה: כמות × שעות בסיס לסוג × מקדם חומר × מקדם קוטר.";
  }

  // ---------- checks and tender ----------
  function drawChecks() {
    const c = st.an.checks, fail = c.filter(x => x.status === "fail").length, warn = c.filter(x => x.status === "warn").length, ok = c.filter(x => x.status === "ok").length;
    $("ebChkHint").textContent = `${he(fail, "אחת נכשלה", "# נכשלו")} · ${he(warn, "אחת לבדיקה", "# לבדיקה")} · ${he(ok, "אחת תקינה", "# תקינות")}`;
    $("ebChecks").innerHTML = c.map(x => `<li class="px-eng-ck ${e(x.status)}"><div class="px-eng-ckh"><span class="px-eng-st ${e(x.status)}">${e(x.status_he)}</span><b>${e(x.title)}</b></div>
      ${x.findings.length ? `<ul>${x.findings.map(f => `<li${f.hl && f.hl.length ? ` data-eb-hl="${e(f.hl.join(" "))}" tabindex="0"` : ""}>${bd(f.text)}</li>`).join("")}</ul>` : `<p class="small muted">${bd(x.note)}</p>`}</li>`).join("");
  }
  function drawTender() {
    const t = st.an.tender, k = t.counts;
    $("ebTenHint").textContent = `${he(k.met || 0, "אחת עומדת", "# עומדות")} · ${he(k.not_met || 0, "אחת לא עומדת", "# לא עומדות")} · ${k.unknown || 0} לא ניתן לקבוע`;
    $("ebTender").innerHTML = `<p class="small muted">${e(t.title)}. ${e(t.note)}</p><table class="qt px-eng-ten"><thead><tr><th>דרישה</th><th>מצב</th><th>מה נמצא</th></tr></thead><tbody>${t.rows.map(r => `<tr${r.hl.length ? ` data-eb-hl="${e(r.hl.join(" "))}" tabindex="0"` : ""}>
      <td><b>${ltr(r.id)} ${bd(r.title)}</b><div class="small muted">${bd(r.text)}</div></td><td><span class="px-eng-ts ${e(r.status)}">${e(r.status_he)}</span></td>
      <td class="small">${bd(r.detail)}${r.tags.length ? `<div class="px-eng-tags">${r.tags.map(ltr).join(", ")}</div>` : ""}</td></tr>`).join("")}</tbody></table>`
      + (t.rating_note ? `<p class="small muted px-eng-rnote">${bd(t.rating_note)}</p>` : "");
  }

  // ---------- quote ----------
  const IN = [["rate", "תעריף שעת עבודה", "₪", 5], ["overhead_pct", "תקורה", "%", 1], ["margin_pct", "תוספת רווח על העלות", "%", 1]];
  function drawInputs() {
    const b = st.list.bounds;
    if ($("ebIn").children.length) { IN.forEach(([k]) => { document.querySelectorAll(`[data-eb-in="${k}"]`).forEach(i => { i.value = st.inp[k]; }); }); return; }
    $("ebIn").innerHTML = IN.map(([k, l, u, step]) => `<label class="px-eng-in"><span>${l} (${u})</span>
      <input type="range" min="${e(b[k][0])}" max="${e(b[k][1])}" step="${step}" value="${e(st.inp[k])}" data-eb-in="${k}" aria-label="${l}">
      <input type="number" min="${e(b[k][0])}" max="${e(b[k][1])}" step="${step}" value="${e(st.inp[k])}" data-eb-in="${k}" aria-label="${l}, מספר"></label>`).join("");
  }
  async function requote() {
    if (!st.id) return;
    const q = new URLSearchParams(st.inp), id = st.id;
    try { const r = await P().api(`/api/engbom/${encodeURIComponent(id)}/quote?${q}`); if (id === st.id) { st.q = r; drawQuote(); } }
    catch (err) { $("ebTot").innerHTML = `<div class="err-box">${e(err.message)}</div>`; }
  }
  function drawQuote() {
    const q = st.q, t = q.totals, a = st.an, c = a.checks, T = a.title;
    const fails = c.filter(x => x.status === "fail").length, open = c.filter(x => x.status === "fail" || x.status === "warn").length;
    const np = q.unpriced.length;
    $("ebKpis").innerHTML = tile(IC.sheet, "שרטוט", e(T.dwg_no || "-"), e(`Rev ${T.rev || "-"} · ${T.title || a.meta.filename || ""}`))
      + tile(IC.list, "שורות בכתב הכמויות", e(a.counts.lines), e(`${he(a.counts.items, "פריט אחד", "# פריטים")} · ${(+a.counts.pipe_m).toFixed(2)} מ' צנרת`))
      + tile(IC.check, "בדיקות פתוחות", e(open), e(`${he(fails, "אחת נכשלה", "# נכשלו")} · ${open - fails} לבדיקה`), fails ? "warn" : "")
      + tile(IC.money, 'סה"כ לפני מע"מ', e(ils0(t.total_before_vat)), e(`מחירים לדוגמה · ${he(np, "שורה אחת בלי מחיר", np ? "# שורות בלי מחיר" : "כל השורות עם מחיר")}`));
    const row = (k, v, cls = "") => `<li class="${cls}"><span>${k}</span><b>${n(e(v))}</b></li>`;
    $("ebTot").innerHTML = `<ul class="spec-list px-eng-tot">${row(e(he(q.lines.length, "חומרים (שורה אחת מתומחרת)", "חומרים (# שורות מתומחרות)")), ils2(t.materials))
      + row(`עבודה (${e((+t.labour_hours).toFixed(2))} שעות לדוגמה × ${e(ils0(q.inputs.rate))})`, ils2(t.labour))
      + row(`תקורה ${e(q.inputs.overhead_pct)}%`, ils2(t.overhead)) + row(`תוספת רווח על העלות ${e(q.inputs.margin_pct)}%`, ils2(t.margin))
      + row('סה"כ לפני מע"מ', ils2(t.total_before_vat), "px-eng-sum") + row("תוקף ההצעה", q.validity_days + " ימים")}</ul>
      <p class="small muted">${bd(q.formula)}</p><p class="small muted">${bd(q.hours_formula || "")}</p><p class="small muted">${e(q.note)}</p>`;
    $("ebOpen").innerHTML = `<h3 class="sub-h">פריטים בלי מחיר (לא בסכום)</h3>${np ? `<ul class="px-eng-olist">${q.unpriced.map(u => `<li><b>${ltr(u.line)}</b> ${bd(u.label)}${u.tags.length ? " · " + u.tags.map(ltr).join(", ") : ""}<span class="small muted">${bd(u.reason)}</span></li>`).join("")}</ul>` : '<p class="small">כל השורות תומחרו.</p>'}
      <h3 class="sub-h">בדיקות פתוחות</h3>${q.open_checks.length ? `<ul class="px-eng-olist">${q.open_checks.map(x => `<li><b>${e(x.title)}</b> <span class="px-eng-st ${e(x.status)}">${e(x.status_he)}</span><span class="small muted">${bd(x.first)}</span></li>`).join("")}</ul>` : '<p class="small">אין.</p>'}
      <h3 class="sub-h">מכרז: מה לא סגור</h3>${q.tender_open.length ? `<ul class="px-eng-olist">${q.tender_open.map(r => `<li><b>${ltr(r.id)} ${bd(r.title)}</b> <span class="px-eng-ts ${e(r.status)}">${e(r.status_he)}</span></li>`).join("")}</ul>` : '<p class="small">כל הדרישות עומדות.</p>'}
      <h3 class="sub-h">לא כלול בהצעה</h3><ul class="px-eng-olist small">${q.exclusions.map(x => `<li>${bd(x)}</li>`).join("")}</ul>`;
    const can = st.list.can_send;
    $("ebSend").hidden = !can;
    $("ebSendNote").textContent = can ? (np || open ? "אפשר לשלוח גם עם פריטים בלי מחיר ובדיקות פתוחות. הם יופיעו בראיות של הבקשה." : "")
      : "שליחה לאישור: מפעיל או מהנדס.";
  }
  function printable() {
    const q = st.q, a = st.an, t = q.totals, r2 = v => e(ils2(v));
    return `<div class="px-eng-pv"><p><b>${e(a.title.title)}</b><br>${ltr(a.title.dwg_no)} Rev ${ltr(a.title.rev)} · ${ltr(new Date().toISOString().slice(0, 10))} · בתוקף ${e(q.validity_days)} ימים</p>
      <p class="small">טיוטה, לא נשלחה. שרטוט ומחירים סינתטיים, לדוגמה.</p>
      <table class="qt"><thead><tr><th>שורה</th><th>פריט</th><th>כמות</th><th>מחיר ליח'</th><th>סה"כ</th><th>שעות (לדוגמה)</th></tr></thead><tbody>${q.lines.map(l => `<tr><td>${ltr(l.line)}</td><td>${bd(l.label)}</td><td>${n(e(qty(l)))}</td><td>${n(r2(l.unit_price))}</td><td>${n(r2(l.material_cost))}</td><td>${n(e((+l.hours).toFixed(2)))}</td></tr>`).join("")}</tbody></table>
      <ul class="spec-list"><li><span>חומרים</span><b>${n(r2(t.materials))}</b></li><li><span>עבודה, ${e((+t.labour_hours).toFixed(2))} שעות לדוגמה × ${e(ils0(q.inputs.rate))}</span><b>${n(r2(t.labour))}</b></li>
        <li><span>תקורה ${e(q.inputs.overhead_pct)}%</span><b>${n(r2(t.overhead))}</b></li><li><span>תוספת רווח על העלות ${e(q.inputs.margin_pct)}%</span><b>${n(r2(t.margin))}</b></li>
        <li><span><b>סה"כ לפני מע"מ</b></span><b>${n(r2(t.total_before_vat))}</b></li></ul>
      <p class="small">${bd(q.hours_formula || "")}</p>
      <h4>פריטים בלי מחיר</h4>${q.unpriced.length ? `<ul>${q.unpriced.map(u => `<li>${ltr(u.line)} ${bd(u.label)} ${u.tags.map(ltr).join(", ")}: ${bd(u.reason)}</li>`).join("")}</ul>` : "<p>אין.</p>"}
      <h4>בדיקות פתוחות</h4>${q.open_checks.length ? `<ul>${q.open_checks.map(x => `<li>${bd(x.title)}: ${bd(x.first)}</li>`).join("")}</ul>` : "<p>אין.</p>"}
      <h4>מכרז</h4>${q.tender_open.length ? `<ul>${q.tender_open.map(x => `<li>${ltr(x.id)} ${e(x.title)}: ${e(x.status_he)}</li>`).join("")}</ul>` : "<p>כל הדרישות עומדות.</p>"}
      <h4>לא כלול</h4><ul>${q.exclusions.map(x => `<li>${bd(x)}</li>`).join("")}</ul></div>`;
  }
  function printWindow() {
    const w = window.open("", "_blank"); if (!w) { P().toast("החלון נחסם", "אפשר חלונות קופצים לאתר כדי להדפיס", "amber"); return; }
    w.document.write(`<html lang="he" dir="rtl"><head><meta charset="utf-8"><title>${e(st.an.title.dwg_no)} הצעת מחיר</title><style>body{font:13px Arial;margin:28px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:5px;text-align:start}
      .spec-list{list-style:none;padding:0;max-width:520px}.spec-list li{display:flex;justify-content:space-between;border-bottom:1px solid #ddd;padding:4px 0}.small{color:#555}</style></head><body><h2>טיוטת הצעת מחיר</h2>${printable()}</body></html>`);
    w.document.close(); w.print();
  }

  // ---------- sending for approval ----------
  const numbers = x => x && x.totals && x.inputs
    ? `${ils0(x.totals.total_before_vat)} לפני מע"מ (תעריף ${ils0(x.inputs.rate)}, תקורה ${x.inputs.overhead_pct}%, תוספת רווח ${x.inputs.margin_pct}%)` : "";
  function sentOutcome(r) {
    const ev = (r.evidence || []).length ? `<h4>ראיות שצורפו</h4><ul>${r.evidence.map(x => `<li>${bd(x)}</li>`).join("")}</ul>` : "";
    const go = [{ href: "#/approvals", focus: r.id, label: "פתח את הבקשה במרכז האישורים" }];
    if (!r.duplicate) {
      outcome("ההצעה נשלחה לאישור. זה מה שקרה", [
        { l: `נוצרה בקשה ${r.id}`, note: `${st.an.title.dwg_no} Rev ${st.an.title.rev}, ${numbers(r)}`, state: "done" },
        { l: "נכנסה למרכז האישורים, עם הראיות", note: `שורות בלי מחיר: ${r.unpriced}. בדיקות פתוחות: ${r.open_checks}. הכול כתוב בבקשה`, state: "done" },
        { l: "ממתינה למהנדס שלא שלח אותה", note: "מי ששלח את ההצעה לא יכול לאשר אותה", state: "now" },
        { l: "אחרי אישור: ההצעה יוצאת ללקוח", note: "במצב הדגמה לא נשלח שום דבר", state: "next" }], ev, go);
      return;
    }
    const steps = [{ l: `כבר קיימת בקשה ${r.id}`, note: r.totals ? `המספרים שממתינים: ${numbers(r)}` : "המספרים שממתינים כתובים בבקשה במרכז האישורים", state: "done" }];
    steps.push(r.same_inputs
      ? { l: "לא נוצרה בקשה שנייה", note: "המספרים זהים לבקשה שממתינה", state: "done" }
      : { l: "המספרים החדשים לא נשמרו", note: `${numbers(r.not_saved)}. כדי לשלוח אותם, המהנדס מחזיר את הבקשה הממתינה או דוחה אותה, ואז שולחים שוב`, state: "now" });
    steps.push({ l: "ממתינה למהנדס שלא שלח אותה", note: "מי ששלח את ההצעה לא יכול לאשר אותה", state: r.same_inputs ? "now" : "next" });
    outcome("כבר ממתינה בקשה להצעה על השרטוט הזה", steps, `<p class="small">${bd(r.note || "")}</p>${ev}`, go);
  }

  async function upload(file) {
    if (!file) return;
    if (!/\.dxf$/i.test(file.name)) { P().toast("רק קובץ DXF", /\.pdf$/i.test(file.name) ? "PDF דורש מודל ראייה ואדם שבודק, וזה לא חלק מההדגמה" : "צריך קובץ עם סיומת .dxf", "amber"); return; }
    if (file.size > st.list.max_mb * 1024 * 1024) { P().toast("הקובץ גדול מדי", `עד ${st.list.max_mb}MB`, "amber"); return; }
    const fd = new FormData(); fd.append("file", file);
    $("ebDrop").classList.add("busy");
    try { const r = await fetch("/api/engbom/upload", { method: "POST", headers: (window.pcAuth && window.pcAuth()) || {}, body: fd });
      const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.detail || r.statusText);
      P().toast(j.existing ? "השרטוט כבר נטען" : "השרטוט נקרא", `${he(j.counts.lines, "שורה אחת", "# שורות")} · ${he(j.counts.items, "פריט אחד", "# פריטים")}`, "green");
      st.id = j.id; await load();
    } catch (err) { P().toast("ההעלאה נכשלה", err.message, "amber"); }
    $("ebDrop").classList.remove("busy");
  }

  const inView = t => t.closest && t.closest('section.view[data-view="engbom"]');
  document.addEventListener("click", async ev => {
    const t = ev.target; if (!inView(t)) return;
    const sm = t.closest("[data-eb-sample]");
    if (sm) { sm.disabled = true;
      try { const r = await P().api("/api/engbom/sample", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ which: sm.dataset.ebSample }) });
        P().toast(r.existing ? "השרטוט כבר נטען, נפתח" : "שרטוט הדוגמה נטען", `${r.title.dwg_no} Rev ${r.title.rev} · שרטוט סינתטי`, "green"); st.id = r.id; await load();
      } catch (err) { P().toast("לא נטען", err.message, "amber"); }
      sm.disabled = !st.list.can_load; return; }
    const op = t.closest("[data-eb-open]");
    if (op) { const id = op.dataset.ebOpen;
      try { await open(id); } catch (err) { markBad(id); P().toast(`${dname(st.list.drawings.find(d => d.id === id))} לא נפתח`, err.message, "amber"); } return; }
    const dl = t.closest("[data-eb-del]");
    if (dl) { if (!confirm("להעביר את השרטוט לתיקיית הגיבוי? שום דבר לא נמחק.")) return;
      try { const r = await P().api(`/api/engbom/${encodeURIComponent(dl.dataset.ebDel)}`, { method: "DELETE" }); P().toast("הועבר לגיבוי", r.moved_to, "green");
        if (st.id === dl.dataset.ebDel) { st.id = null; st.an = null; } await load(); } catch (err) { P().toast("לא הועבר", err.message, "amber"); } return; }
    if (t.closest("#ebZoom")) { st.manual = true; setZoom(ZS[(ZS.indexOf(st.zoom) + 1) % ZS.length]); return; }
    if (t.closest("#ebSheet")) { const sv = $("ebDwg").querySelector("svg"); if (!sv) return; st.sheet = !st.sheet;
      sv.setAttribute("viewBox", sv.dataset[st.sheet ? "sheet" : "proc"]); $("ebSheet").textContent = st.sheet ? "אזור התהליך" : "הגיליון המלא"; fitZoom(); return; }
    if (t.closest("#ebDwg") && Date.now() - (st.dragEnd || 0) < 250) return;  // the end of a pan is not a click on a symbol
    const g = t.closest("#ebDwg g[data-eb]");
    if (g) { const ln = st.an.bom.find(l => l.hl.includes(g.dataset.eb)); if (ln) pinLine(ln.line, true); else { st.pin = null; mark([g.dataset.eb]); } return; }
    const tr = t.closest("#ebBom tr[data-eb-line]"); if (tr) { pinLine(tr.dataset.ebLine, false); return; }
    const h = t.closest("[data-eb-hl]"); if (h) { st.pin = null; document.querySelectorAll("#ebBom tr.px-eng-on").forEach(x => x.classList.remove("px-eng-on")); mark(h.dataset.ebHl.split(" ")); h.classList.add("px-eng-flash"); setTimeout(() => h.classList.remove("px-eng-flash"), 900); return; }
    if (t.closest("#ebCsv")) {
      try { const r = await fetch(`/api/engbom/${encodeURIComponent(st.id)}/bom.csv`, { headers: (window.pcAuth && window.pcAuth()) || {} }); if (!r.ok) throw new Error(r.statusText);
        const cd = r.headers.get("content-disposition") || "", star = /filename\*=UTF-8''([^;]+)/i.exec(cd), plain = /filename="([^"]+)"/.exec(cd);
        let name = "BOM.csv"; try { name = star ? decodeURIComponent(star[1]) : plain ? plain[1] : name; } catch (_) { name = plain ? plain[1] : name; }
        const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = name; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 2000); P().toast("ה-BOM ירד", name, "green");
      } catch (err) { P().toast("הקובץ לא ירד", err.message, "amber"); } return; }
    if (t.closest("#ebPreview") && st.q) { modal("טיוטת הצעת מחיר", printable() + `<div class="oc-acts"><button type="button" id="ebPrintNow">הדפס</button><button type="button" class="ghost" data-oc-close>סגור</button></div>`); return; }
    if (t.closest("#ebSend") && st.q) {
      const b = $("ebSend");
      if (!confirm(`לשלוח את הצעת המחיר (${ils0(st.q.totals.total_before_vat)} לפני מע"מ) לאישור מהנדס? שום דבר לא יוצא ללקוח לפני אישור.`)) return;
      b.disabled = true;
      try { const r = await P().api(`/api/engbom/${encodeURIComponent(st.id)}/request`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(st.inp) });
        Hub.bell(); sentOutcome(r);
      } catch (err) { P().toast("לא נשלחה", err.message, "amber"); }
      b.disabled = false; return;
    }
  });
  document.addEventListener("click", ev => { if (ev.target.id === "ebPrintNow") printWindow(); });  // inside the modal, outside the view
  document.addEventListener("mouseover", ev => {
    const tr = ev.target.closest && ev.target.closest("#ebBom tr[data-eb-line]"); if (!tr || !st.an) return;
    const ln = st.an.bom.find(l => l.line === tr.dataset.ebLine); if (ln) mark(ln.hl);
  });
  document.addEventListener("mouseout", ev => {
    const tr = ev.target.closest && ev.target.closest("#ebBom tr[data-eb-line]"); if (!tr || !st.an || tr.contains(ev.relatedTarget)) return;
    const ln = st.pin && st.an.bom.find(l => l.line === st.pin); mark(ln ? ln.hl : []);
  });
  // pan with the mouse inside the drawing box (touch scrolls natively)
  let drag = null;
  document.addEventListener("pointerdown", ev => {
    const box = ev.target.closest && ev.target.closest("#ebDwg"); if (!box || ev.pointerType !== "mouse" || ev.button !== 0) return;
    drag = { box, x: ev.clientX, y: ev.clientY, l: box.scrollLeft, t: box.scrollTop, moved: false };
  });
  document.addEventListener("pointermove", ev => {
    if (!drag) return; const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 4) { drag.moved = true; drag.box.classList.add("px-eng-pan"); }
    if (drag.moved) { drag.box.scrollLeft = drag.l - dx; drag.box.scrollTop = drag.t - dy; }
  });
  document.addEventListener("pointerup", () => { if (drag) { if (drag.moved) st.dragEnd = Date.now(); drag.box.classList.remove("px-eng-pan"); drag = null; } });
  let rz = null;
  addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(() => { if (st.an && !$("ebMain").hidden) fitZoom(); }, 200); });
  document.addEventListener("keydown", ev => { if (ev.key === "Enter" && ev.target.matches && ev.target.matches("#ebBom tr[data-eb-line], [data-eb-hl]")) ev.target.click(); });
  document.addEventListener("input", ev => {
    const k = ev.target.dataset && ev.target.dataset.ebIn; if (!k || !st.inp) return;
    const v = +ev.target.value; if (!isFinite(v)) return;
    st.inp[k] = v; document.querySelectorAll(`[data-eb-in="${k}"]`).forEach(i => { if (i !== ev.target) i.value = v; });
    clearTimeout(st.timer); st.timer = setTimeout(requote, 220);
  });
  document.addEventListener("change", ev => { if (ev.target.id === "ebFile") { upload(ev.target.files[0]); ev.target.value = ""; } });
  document.addEventListener("dragover", ev => { const d = ev.target.closest && ev.target.closest("#ebDrop"); if (d && st.list && st.list.can_upload) { ev.preventDefault(); d.classList.add("over"); } });
  document.addEventListener("dragleave", ev => { const d = ev.target.closest && ev.target.closest("#ebDrop"); if (d) d.classList.remove("over"); });
  document.addEventListener("drop", ev => { const d = ev.target.closest && ev.target.closest("#ebDrop"); if (!d) return; ev.preventDefault(); d.classList.remove("over");
    if (st.list && st.list.can_upload) upload(ev.dataTransfer.files[0]); });

  Hub.registerView({
    id: "engbom", title: "משרטוט לכתב כמויות ולהצעת מחיר",
    sub: "שרטוט DXF הופך לכתב כמויות, בדיקות, עמידה במכרז וטיוטת הצעת מחיר. קוד בלבד, בלי מודל שפה",
    icon: IC.view, after: "eng", modes: ["m5"],
    tour: ["משרטוט להצעת מחיר", "שרטוט DXF של סקיד מינון: הקוד קורא בלוקים ותכונות, בונה כתב כמויות, מתמחר מול קטלוג לדוגמה ובודק מול דרישות מכרז.",
      "בלי מודל שפה. התג הכפול והפריט בלי מחיר מופיעים בבדיקות, והשעות בכל שורה מחושבות לפי נורמות לדוגמה. 'שלח לאישור מהנדס' פותח בקשה, ומי ששלח לא מאשר."],
    html, load,
  });
})();

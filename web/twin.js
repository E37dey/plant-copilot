/* Process view in three.js (r128, UMD build in /static/vendor).
   Intake -> pretreatment -> high-pressure pumps (+ERD) -> RO trains A/B -> product tank.
   Live values come from /api/status; open anomalies light the component that owns them.
   Click a piece of equipment for its live data, open anomaly, forecast, permit or cost.
   Camera presets fly to the intake, the RO hall and the brine outfall. */
(function () {
  const C = { steel: 0x5b7380, dark: 0x1b2a33, cyan: 0x3fc8d4, amber: 0xe7a94b, red: 0xef6b6b, water: 0x0e3a48, frame: 0x2b4250 };
  let renderer, scene, camera, root, el, tags = {}, parts = {}, flows = [], clock;
  let theta = 0.62, phi = 0.92, radius = 27, dragging = false, lastX = 0, lastY = 0, idle = 0, moved = 0;
  let target = null;
  let fly = null, picks = [], hovered = null, panel, selected = null, ray, mouse;
  let business = null;
  let state = { status: null, anomalies: [] };

  function mat(color, opts = {}) {
    return new THREE.MeshStandardMaterial(Object.assign({ color, metalness: 0.55, roughness: 0.42 }, opts));
  }
  function withEdges(mesh, color = 0x3a5868) {
    const e = new THREE.LineSegments(new THREE.EdgesGeometry(mesh.geometry, 30),
      new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.55 }));
    mesh.add(e);
    return mesh;
  }
  function cyl(r, h, color, x, y, z, rotZ = 0, seg = 28) {
    const m = withEdges(new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, seg), mat(color)));
    m.position.set(x, y, z); m.rotation.z = rotZ; root.add(m); return m;
  }
  function box(w, h, d, color, x, y, z) {
    const m = withEdges(new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat(color)));
    m.position.set(x, y, z); root.add(m); return m;
  }
  function pipe(points, key) {
    const pts = points.map(p => new THREE.Vector3(...p));
    const curve = new THREE.CatmullRomCurve3(pts, false, "catmullrom", 0.05);
    const tube = new THREE.Mesh(new THREE.TubeGeometry(curve, 64, 0.13, 10, false), mat(C.dark, { metalness: 0.3 }));
    root.add(tube);
    const g = new THREE.BufferGeometry().setFromPoints(curve.getPoints(120).map(p => p.clone().add(new THREE.Vector3(0, 0.16, 0))));
    const lm = new THREE.LineDashedMaterial({ color: C.cyan, dashSize: 0.35, gapSize: 0.45, transparent: true, opacity: 0.95 });
    const line = new THREE.Line(g, lm); line.computeLineDistances(); root.add(line);
    flows.push({ key, mat: lm, speed: 1 });
    return line;
  }
  function tag(key, pos, html) {
    const d = document.createElement("div"); d.className = "tag"; d.innerHTML = html; el.appendChild(d);
    tags[key] = { el: d, pos: new THREE.Vector3(...pos) };
  }

  function build() {
    root = new THREE.Group(); scene.add(root);
    // sea
    const sea = new THREE.Mesh(new THREE.PlaneGeometry(10, 16), new THREE.MeshStandardMaterial({ color: C.water, metalness: 0.2, roughness: 0.25, transparent: true, opacity: 0.9 }));
    sea.rotation.x = -Math.PI / 2; sea.position.set(-17, -0.05, 0); root.add(sea); parts.sea = sea;
    // ground grid
    const grid = new THREE.GridHelper(60, 30, 0x16303b, 0x12232c); grid.position.y = -0.06; root.add(grid);
    // intake head + pretreatment
    parts.intake = cyl(0.7, 1.4, C.steel, -12.5, 0.7, 0);
    parts.sand1 = cyl(1.1, 3.0, C.steel, -8.5, 1.5, -1.5);
    parts.sand2 = cyl(1.1, 3.0, C.steel, -8.5, 1.5, 1.5);
    parts.cart = cyl(0.55, 1.8, C.steel, -5.8, 0.9, 0);
    // high pressure pumps + ERD
    parts.pumpA = box(1.6, 1.0, 1.1, C.steel, -2.8, 0.5, -3.2); cyl(0.38, 1.3, C.dark, -1.9, 0.55, -3.2, Math.PI / 2);
    parts.pumpB = box(1.6, 1.0, 1.1, C.steel, -2.8, 0.5, 3.2); cyl(0.38, 1.3, C.dark, -1.9, 0.55, 3.2, Math.PI / 2);
    parts.erd = box(1.0, 0.8, 2.4, C.frame, -2.8, 0.4, 0);
    // RO racks: 3 levels x 4 pressure vessels, along x
    ["A", "B"].forEach((t, i) => {
      const z0 = i === 0 ? -3.2 : 3.2;
      const frame = box(8.4, 0.12, 2.6, C.frame, 4.0, 0.15, z0); frame.material.opacity = 0.8;
      parts["vessels" + t] = [];
      for (let lv = 0; lv < 3; lv++) for (let k = 0; k < 4; k++) {
        const v = cyl(0.28, 7.6, 0xcfd9de, 4.0, 0.6 + lv * 0.72, z0 - 0.9 + k * 0.6, Math.PI / 2, 20);
        v.material = mat(0xcfd9de, { metalness: 0.25, roughness: 0.55 });
        parts["vessels" + t].push(v);
      }
      // posts
      [0.2, 7.8].forEach(dx => [-1.2, 1.2].forEach(dz => box(0.1, 2.3, 0.1, C.frame, dx, 1.15, z0 + dz)));
    });
    // product tank
    parts.tank = cyl(1.6, 2.6, C.steel, 12.5, 1.3, 0);
    // pipes
    pipe([[-15, 0.3, 0], [-13.3, 0.3, 0]], "sea");
    pipe([[-11.8, 0.4, 0], [-10, 0.4, 0], [-9.6, 0.4, -1.5]], "pre");
    pipe([[-10, 0.4, 0], [-9.6, 0.4, 1.5]], "pre");
    pipe([[-7.4, 0.4, 0], [-6.4, 0.4, 0]], "pre");
    pipe([[-5.2, 0.4, 0], [-4.4, 0.4, 0], [-4.0, 0.4, -3.2], [-3.6, 0.4, -3.2]], "feedA");
    pipe([[-4.4, 0.4, 0], [-4.0, 0.4, 3.2], [-3.6, 0.4, 3.2]], "feedB");
    pipe([[-1.2, 0.55, -3.2], [-0.2, 0.55, -3.2]], "feedA");
    pipe([[-1.2, 0.55, 3.2], [-0.2, 0.55, 3.2]], "feedB");
    // brine (concentrate) back through the ERD and out to sea, under the discharge permit
    parts.outfall = cyl(0.45, 0.9, C.steel, -15.2, 0.45, 6.2);
    const brine = pipe([[0.2, 0.25, 4.6], [-2.8, 0.25, 4.6], [-2.8, 0.25, 1.4]], "brine");
    pipe([[-3.4, 0.25, 0.9], [-6.5, 0.25, 6.2], [-14.6, 0.25, 6.2]], "brine");
    pipe([[8.2, 1.3, -3.2], [9.5, 1.3, -3.2], [10.4, 1.3, -0.8], [10.9, 1.3, -0.4]], "prodA");
    pipe([[8.2, 1.3, 3.2], [9.5, 1.3, 3.2], [10.4, 1.3, 0.8], [10.9, 1.3, 0.4]], "prodB");
    // tags
    tag("intake", [-12.5, 2.0, 0], "יניקה");
    tag("pre", [-8.5, 3.6, 0], "טיפול מקדים");
    tag("pumpA", [-2.8, 1.7, -3.2], "משאבה A");
    tag("pumpB", [-2.8, 1.7, 3.2], "משאבה B");
    tag("A", [4.0, 2.9, -3.2], "קו A");
    tag("B", [4.0, 2.9, 3.2], "קו B");
    tag("tank", [12.5, 3.2, 0], "תוצר");
    tag("outfall", [-15.2, 1.8, 6.2], "תמלחת לים");
    // what a click can select
    const pick = (key, meshes) => meshes.forEach(m => { m.userData.pick = key; picks.push(m); });
    pick("intake", [parts.intake]); pick("pre", [parts.sand1, parts.sand2, parts.cart]);
    pick("pumpA", [parts.pumpA]); pick("pumpB", [parts.pumpB]); pick("erd", [parts.erd]);
    pick("A", parts.vesselsA); pick("B", parts.vesselsB); pick("tank", [parts.tank]); pick("outfall", [parts.outfall]);
  }

  function setGlow(mesh, color, k) {
    if (!mesh || !mesh.material) return;
    mesh.material.emissive = new THREE.Color(color);
    mesh.material.emissiveIntensity = k;
  }

  function apply() {
    const st = state.status; if (!st) return;
    const by = {}; st.trains.forEach(t => (by[t.train] = t));
    const an = state.anomalies || [];
    const has = (train, kind) => an.some(f => (f.train === train || f.train === "*") && f.kind === kind);
    ["A", "B"].forEach(t => {
      const s = by[t] || {};
      const cip = s.status === "CIP";
      const q = (s.perm_flow_m3h || 180) / 180;
      flows.filter(f => f.key === "feed" + t || f.key === "prod" + t).forEach(f => { f.speed = cip ? 0 : q; f.mat.color.setHex(cip ? C.amber : C.cyan); });
      (parts["vessels" + t] || []).forEach(v => setGlow(v, cip ? C.amber : 0x000000, cip ? 0.55 : 0));
      const el = tags[t].el;
      el.className = "tag" + (cip ? " cip" : has(t, "sensor_drift") ? " alarm" : "");
      el.innerHTML = cip ? `קו ${t} · <b>ניקוי CIP</b>`
        : `קו ${t} · ΔP <b>${fmt(s.dp_change_pct, "+", "%")}</b>` + (has(t, "sensor_drift") ? " · חיישן סוטה" : "");
      const p = tags["pump" + t].el;
      p.className = "tag" + (has(t, "pump_efficiency") ? " alarm" : "");
      p.innerHTML = `משאבה ${t} · <b><bdi dir="ltr">${s.feed_pressure_bar ?? "-"}</bdi></b> בר`;
    });
    const a = by.A || {}, b = by.B || {};
    tags.intake.el.innerHTML = `יניקה · ים <b><bdi dir="ltr">${a.feed_temp_c ?? "-"}°</bdi></b>`;
    tags.intake.el.className = "tag" + (has("*", "intake_event") ? " alarm" : "");
    tags.pre.el.innerHTML = `עכירות <b><bdi dir="ltr">${a.turbidity_ntu ?? "-"} NTU</bdi></b>`;
    tags.tank.el.innerHTML = `תוצר · <b>${Math.round((a.perm_flow_m3h || 0) + (b.perm_flow_m3h || 0))}</b> קוב/שעה`;
    const pm = business && business.permit && business.permit.trains ? Math.max(...business.permit.trains.map(x => x.pct_of_limit)) : null;
    const pcol = pm == null ? C.cyan : pm >= 97 ? C.red : pm >= 90 ? C.amber : 0x6fd39a;
    flows.filter(f => f.key === "brine").forEach(f => f.mat.color.setHex(pcol));
    tags.outfall.el.innerHTML = pm == null ? "תמלחת לים" : `תמלחת · <b><bdi dir="ltr">${pm}%</bdi></b> מההיתר`;
    tags.outfall.el.className = "tag" + (pm != null && pm >= 97 ? " alarm" : pm != null && pm >= 90 ? " cip" : "");
    if (selected) showPanel(selected);
  }
  function fmt(v, plusSign, unit) { if (v == null) return "-"; return "<bdi dir=\"ltr\">" + (v > 0 ? plusSign : "") + v + unit + "</bdi>"; }

  function resize() {
    const w = el.clientWidth, h = el.clientHeight;
    renderer.setSize(w, h); camera.aspect = w / h; camera.updateProjectionMatrix();
  }
  function placeCamera() {
    camera.position.set(radius * Math.sin(phi) * Math.cos(theta), radius * Math.cos(phi), radius * Math.sin(phi) * Math.sin(theta));
    camera.position.add(target.clone().sub(new THREE.Vector3(0, 0.8, 0)));
    camera.lookAt(target);
  }
  function loop() {
    requestAnimationFrame(loop);
    const dt = clock.getDelta(), t = clock.elapsedTime;
    if (fly) {
      const k = Math.min(1, (t - fly.t0) / fly.dur), e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      theta = fly.from.theta + (fly.to.theta - fly.from.theta) * e; phi = fly.from.phi + (fly.to.phi - fly.from.phi) * e;
      radius = fly.from.radius + (fly.to.radius - fly.from.radius) * e; target.lerpVectors(fly.from.target, fly.to.target, e);
      if (k >= 1) fly = null;
    } else if (!dragging && !selected && (idle += dt) > 3 && !matchMedia("(prefers-reduced-motion: reduce)").matches) theta += dt * 0.05;
    placeCamera();
    flows.forEach(f => { f.mat.dashOffset -= dt * 1.4 * f.speed; });
    picks.forEach(m => { if (m.userData.pick === hovered || m.userData.pick === selected) setGlow(m, C.cyan, m.userData.pick === selected ? 0.35 : 0.18); });
    const an = state.anomalies || [], pulse = 0.35 + 0.35 * Math.sin(t * 4);
    const has = (train, kind) => an.some(f => (f.train === train || f.train === "*") && f.kind === kind);
    setGlow(parts.pumpA, has("A", "pump_efficiency") ? C.red : 0, has("A", "pump_efficiency") ? pulse : 0);
    setGlow(parts.pumpB, has("B", "pump_efficiency") ? C.red : 0, has("B", "pump_efficiency") ? pulse : 0);
    setGlow(parts.intake, has("*", "intake_event") ? C.red : 0, has("*", "intake_event") ? pulse : 0);
    renderer.render(scene, camera);
    const w = el.clientWidth, h = el.clientHeight;
    Object.values(tags).forEach(o => {
      const p = o.pos.clone().project(camera);
      const vis = p.z < 1;
      o.el.style.display = vis ? "" : "none";
      o.el.style.left = ((p.x + 1) / 2) * w + "px";
      o.el.style.top = ((1 - p.y) / 2) * h + "px";
    });
  }


  // ---------------------------------------------------------------- interaction
  const PRESETS = {
    "מבט על": { theta: 0.62, phi: 0.92, radius: 27, target: [0, 0.8, 0] },
    "יניקה וטיפול מקדים": { theta: 0.2, phi: 1.0, radius: 13, target: [-10, 1, 0] },
    "אולם RO": { theta: 1.1, phi: 0.95, radius: 15, target: [3.5, 1, 0] },
    "תמלחת והיתר": { theta: -0.4, phi: 1.0, radius: 14, target: [-9, 0.5, 5] },
  };
  const CLOSE = {  // close-ups used when a decision or an agent points at one machine (not shown as buttons)
    pumpA: { theta: -1.95, phi: 1.0, radius: 9.5, target: [-2.8, 0.9, -3.2] },  // from outside the hall, not through the racks
    pumpB: { theta: 1.95, phi: 1.0, radius: 9.5, target: [-2.8, 0.9, 3.2] },
  };
  const FOCUS = { intake: "יניקה וטיפול מקדים", pre: "יניקה וטיפול מקדים", outfall: "תמלחת והיתר", A: "אולם RO", B: "אולם RO" };
  function flyTo(name) {
    const p = PRESETS[name] || CLOSE[name]; if (!p) return;
    fly = { t0: clock.elapsedTime, dur: 1.2, from: { theta, phi, radius, target: target.clone() },
            to: { theta: p.theta, phi: p.phi, radius: p.radius, target: new THREE.Vector3(...p.target) } };
    idle = 0;
  }
  function buildUi() {
    const bar = document.createElement("div"); bar.className = "twin-presets";
    bar.innerHTML = Object.keys(PRESETS).map(n => `<button type="button">${n}</button>`).join("");
    bar.addEventListener("click", e => { const b = e.target.closest("button"); if (b) { closePanel(); flyTo(b.textContent); } });
    el.appendChild(bar);
    panel = document.createElement("div"); panel.className = "twin-panel"; panel.hidden = true; el.appendChild(panel);
    panel.addEventListener("click", e => { if (e.target.closest("[data-close]")) closePanel(); });
  }
  function clearHover() { picks.forEach(m => { if (m.userData.pick === hovered && m.userData.pick !== selected) setGlow(m, 0, 0); }); }
  function closePanel() {
    const old = selected; selected = null; if (panel) panel.hidden = true;
    picks.forEach(m => { if (m.userData.pick === old) setGlow(m, 0, 0); });
  }
  function select(key) {
    closePanel(); selected = key;
    if (CLOSE[key]) flyTo(key); else if (FOCUS[key]) flyTo(FOCUS[key]);
    showPanel(key);
    if (key === "A" || key === "B") fetch(`/api/forecast/${key}`, { headers: (window.pcAuth && window.pcAuth()) || {} }).then(r => r.json()).then(f => { if (selected === key) { forecast[key] = f; showPanel(key); } }).catch(() => {});
  }
  const forecast = {};
  const tx = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));  // analysis text goes into the page as text
  const n = (v, u = "") => v == null ? "-" : `<bdi dir="ltr">${tx(v)}${u}</bdi>`;
  function row(label, value) { return `<div class="tp-row"><span>${label}</span><b>${value}</b></div>`; }
  function showPanel(key) {
    if (!panel || !state.status) return;
    const by = {}; state.status.trains.forEach(t => (by[t.train] = t));
    const an = state.anomalies || [];
    const find = (train, kind) => an.find(f => (f.train === train || f.train === "*") && (!kind || f.kind === kind));
    let title = "", body = "";
    if (key === "pumpA" || key === "pumpB") {
      const t = key.slice(-1), s = by[t] || {}, f = find(t, "pump_efficiency");
      title = `משאבת לחץ גבוה ${t}`;
      body = row("לחץ הזנה", n(s.feed_pressure_bar, " bar")) + row("אנרגיה סגולית", n(s.sec_kwh_m3, " kWh/m³"));
      if (f) {
        body += `<p class="tp-alarm">${tx(f.title)}</p><p>${tx(f.evidence)}</p>`;
        if (f.cost_estimate) body += row("עלות משוערת", `₪${(f.cost_estimate.ils_per_month || 0).toLocaleString()} לחודש`) +
          `<p class="tp-note">תעריף לדוגמה ${f.cost_estimate.tariff_ils_per_kwh} ₪ לקוט"ש.</p>`;
        body += `<p class="tp-act">${tx(f.suggested_action)}</p>`;
      } else body += `<p class="tp-ok">המשאבה עובדת לפי המודל שלה.</p>`;
    } else if (key === "A" || key === "B") {
      const s = by[key] || {}, f = find(key, "sensor_drift"), fc = forecast[key];
      title = `קו RO ${key}`;
      body = row("מצב", s.status === "CIP" ? "ניקוי CIP" : "פועל") + row("ספיקה מתוקנת מאז הניקוי", n(s.npf_change_pct, "%")) +
        row("הפרש לחצים", n(s.dp_change_pct, "%")) + row("שעות מאז הניקוי", n(s.hours_since_cip)) + row("דחיית מלחים", n(s.salt_rejection_pct, "%"));
      if (fc && fc.status === "ok") body += row("ניקוי צפוי", `${n(fc.cip_due)} <small>(${fc.window[0]} עד ${fc.window[1]}, ביטחון ${fc.confidence === "low" ? "נמוך" : fc.confidence})</small>`);
      if (f) body += `<p class="tp-alarm">${tx(f.title)}</p><p>${tx(f.evidence)}</p>`;
    } else if (key === "intake" || key === "pre") {
      const a = by.A || {}, f = find("*", "intake_event");
      title = key === "intake" ? "יניקת מי ים" : "טיפול מקדים";
      body = row("טמפרטורת ים", n(a.feed_temp_c, "°C")) + row("עכירות", n(a.turbidity_ntu, " NTU")) +
        `<p class="tp-note">טמפרטורת הים והגלים: נתונים אמיתיים מ-Open-Meteo.</p>`;
      if (f) body += `<p class="tp-alarm">${tx(f.title)}</p><p>${tx(f.evidence)}</p>`;
    } else if (key === "outfall") {
      title = "הזרמת תמלחת לים";
      const pmt = business && business.permit;
      if (pmt) {
        body = pmt.trains.map(x => row(`קו ${x.train}`, `${n(x.pct_of_limit, "%")} מהגבול · ${n(x.brine_conductivity_uScm_now)} µS/cm`)).join("") +
          row("שעות מעל הגבול (30 יום)", n(pmt.trains.reduce((s, x) => s + x.hours_over_conductivity_limit, 0))) +
          `<p class="tp-note">${pmt.note}</p>`;
      } else body = "<p>טוען...</p>";
    } else if (key === "tank") {
      title = "תוצר";
      const c = business && business.concession;
      body = c ? row("ייצור מול התחייבות", n(c.delivered_pct, "%")) + row("בממוצע ביום", `${n(c.delivered_m3_per_day)} מתוך ${n(c.committed_m3_per_day)} קוב`) +
        row("חפיפת ניקויים צפויה", c.cip_windows_overlap ? "כן" : "לא") + `<p>${c.advice}</p><p class="tp-note">כמות מחייבת לדוגמה.</p>` : "<p>טוען...</p>";
    } else if (key === "erd") {
      title = "השבת אנרגיה (ERD)";
      body = "<p>מחזיר את הלחץ מהתמלחת להזנה. ירידה בנצילות שלו נראית כעלייה באנרגיה הסגולית, ולכן היא נבדקת יחד עם המשאבות.</p>";
    }
    panel.innerHTML = `<div class="tp-h"><b>${title}</b><button type="button" data-close aria-label="סגור">×</button></div>${body}`;
    panel.hidden = false;
  }

  window.Twin = {
    init(container) {
      el = container;
      if (!window.THREE) { el.innerHTML = '<p class="muted" style="padding:16px">three.js לא נטען.</p>'; return; }
      target = new THREE.Vector3(0, 0.8, 0);
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
      renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
      el.appendChild(renderer.domElement);
      scene = new THREE.Scene(); scene.fog = new THREE.Fog(0x081015, 38, 70);
      camera = new THREE.PerspectiveCamera(40, 1, 0.1, 200);
      scene.add(new THREE.HemisphereLight(0xbfe6ff, 0x0a1116, 0.75));
      const sun = new THREE.DirectionalLight(0xffffff, 0.9); sun.position.set(-8, 18, 10); scene.add(sun);
      const rim = new THREE.DirectionalLight(0x3fc8d4, 0.35); rim.position.set(10, 6, -14); scene.add(rim);
      clock = new THREE.Clock();
      build(); resize(); addEventListener("resize", resize);
      if (window.ResizeObserver) new ResizeObserver(resize).observe(el);  // the card moves between views
      const c = renderer.domElement;
      ray = new THREE.Raycaster(); mouse = new THREE.Vector2();
      const hit = e => {
        const r = c.getBoundingClientRect();
        mouse.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
        ray.setFromCamera(mouse, camera);
        const h = ray.intersectObjects(picks, false)[0];
        return h ? h.object.userData.pick : null;
      };
      c.addEventListener("pointerdown", e => { dragging = true; moved = 0; lastX = e.clientX; lastY = e.clientY; c.setPointerCapture(e.pointerId); c.style.cursor = "grabbing"; fly = null; });
      c.addEventListener("pointermove", e => {
        if (!dragging) { const k = hit(e); if (k !== hovered) { clearHover(); hovered = k; } c.style.cursor = k ? "pointer" : "grab"; return; }
        moved += Math.abs(e.clientX - lastX) + Math.abs(e.clientY - lastY);
        theta += (e.clientX - lastX) * 0.006; phi = Math.min(1.45, Math.max(0.35, phi - (e.clientY - lastY) * 0.005)); lastX = e.clientX; lastY = e.clientY; idle = 0;
      });
      c.addEventListener("pointerup", e => {
        dragging = false; idle = 0; c.style.cursor = "grab";
        if (moved < 5) { const k = hit(e); if (k) select(k); else closePanel(); }
      });
      buildUi();
      c.addEventListener("wheel", e => { if (!e.ctrlKey) return; e.preventDefault(); radius = Math.min(48, Math.max(14, radius + e.deltaY * 0.02)); }, { passive: false });
      loop();
    },
    update(status, anomalies) { state = { status, anomalies }; apply(); },
    business(b) { business = b; apply(); },
    select(key) { select(key); },
    view(name) { closePanel(); flyTo(name); },
    flash(key) {  // an agent or a decision points at this machine: select it and keep it lit
      select(key);
    },
  };
})();

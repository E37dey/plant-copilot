/* Process view in three.js (r128, UMD build in /static/vendor).
   Intake -> pretreatment -> high-pressure pumps (+ERD) -> RO trains A/B -> product tank.
   Live values come from /api/status; open anomalies light the component that owns them. */
(function () {
  const C = { steel: 0x5b7380, dark: 0x1b2a33, cyan: 0x3fc8d4, amber: 0xe7a94b, red: 0xef6b6b, water: 0x0e3a48, frame: 0x2b4250 };
  let renderer, scene, camera, root, el, tags = {}, parts = {}, flows = [], clock;
  let theta = 0.62, phi = 0.92, radius = 27, dragging = false, lastX = 0, lastY = 0, idle = 0;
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
      flows.filter(f => f.key === "feed" + t || f.key === "prod" + t).forEach(f => { f.speed = cip ? 0 : 1; f.mat.color.setHex(cip ? C.amber : C.cyan); });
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
  }
  function fmt(v, plusSign, unit) { if (v == null) return "-"; return "<bdi dir=\"ltr\">" + (v > 0 ? plusSign : "") + v + unit + "</bdi>"; }

  function resize() {
    const w = el.clientWidth, h = el.clientHeight;
    renderer.setSize(w, h); camera.aspect = w / h; camera.updateProjectionMatrix();
  }
  function placeCamera() {
    camera.position.set(radius * Math.sin(phi) * Math.cos(theta), radius * Math.cos(phi), radius * Math.sin(phi) * Math.sin(theta));
    camera.lookAt(0, 0.8, 0);
  }
  function loop() {
    requestAnimationFrame(loop);
    const dt = clock.getDelta(), t = clock.elapsedTime;
    if (!dragging && (idle += dt) > 3 && !matchMedia("(prefers-reduced-motion: reduce)").matches) theta += dt * 0.05;
    placeCamera();
    flows.forEach(f => { f.mat.dashOffset -= dt * 1.4 * f.speed; });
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

  window.Twin = {
    init(container) {
      el = container;
      if (!window.THREE) { el.innerHTML = '<p class="muted" style="padding:16px">three.js לא נטען.</p>'; return; }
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
      const c = renderer.domElement;
      c.addEventListener("pointerdown", e => { dragging = true; lastX = e.clientX; lastY = e.clientY; c.setPointerCapture(e.pointerId); c.style.cursor = "grabbing"; });
      c.addEventListener("pointermove", e => { if (!dragging) return; theta += (e.clientX - lastX) * 0.006; phi = Math.min(1.45, Math.max(0.35, phi - (e.clientY - lastY) * 0.005)); lastX = e.clientX; lastY = e.clientY; idle = 0; });
      c.addEventListener("pointerup", () => { dragging = false; idle = 0; c.style.cursor = "grab"; });
      c.addEventListener("wheel", e => { if (!e.ctrlKey) return; e.preventDefault(); radius = Math.min(48, Math.max(14, radius + e.deltaY * 0.02)); }, { passive: false });
      loop();
    },
    update(status, anomalies) { state = { status, anomalies }; apply(); },
  };
})();

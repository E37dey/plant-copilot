/* Guided tour: highlights one area at a time and explains it in plain words,
   so someone who has never seen the system learns it while using it.
   Start: the "סיור מודרך" button, or /?tour=1. Keys: arrows, Esc. */
(function () {
  const STEPS = [
    { sel: null, t: "ברוך הבא ל-AI Intelligence Hub",
      b: "אבטיפוס של מרכז AI לחברת תשתיות מים. כל המסכים עובדים על מתקן התפלה מדומה. בסיור נעבור על 13 אזורים, בערך שתי דקות, ובכל צעד המסך יתחלף לבד.",
      you: "אפשר לצאת בכל רגע עם Esc, ולחזור מכפתור סימן השאלה למעלה." },
    { view: "exec", sel: "#execKpis", t: "תמונה ניהולית",
      b: "מה מנהל רואה בבוקר: ערך מוערך של תיק היוזמות, כמה דברים מחכים להחלטה, עלות ה-AI היום ואיכות העוזר. כל מספר מחושב, וההנחה כתובה מתחתיו.",
      you: "לחיצה על כרטיס פותחת את המסך שממנו הוא בא." },
    { view: "twin", sel: "#plantCard", t: "התאום הדיגיטלי",
      b: "תמונת המתקן עם ערכים חיים מהמתקן המדומה. ציוד עם חריגה מסומן. זו תצוגה רעיונית, לא תאום הנדסי מאומת, ואין שום חיבור לבקרה.",
      you: "לחץ על משאבה כדי לראות את הטלמטריה שלה מול קו הבסיס." },
    { view: "maint", sel: "#pumpCharts", up: ".card", t: "ניטור משאבה",
      b: "חמישה אותות של משאבת P-101: אנרגיה, לחץ, ספיקה, רעידות ומיסבים. הזיהוי נעשה בקוד מול קו בסיס, לא במודל.",
      you: "\"פתח טיוטה\" שולח בקשת בדיקה למרכז האישורים. שום דבר לא נשלח לציוד." },
    { view: "ops", sel: ".card.decide", t: "החלטות עם אפשרויות",
      b: "לכל החלטה שתיים או שלוש אפשרויות עם המספרים: ייצור שאבד, עלות, וסיכון אם מחכים. המערכת ממליצה, ואתה בוחר.",
      you: "בהחלטה על ניקוי יש סליידר \"ומה אם\" שמראה מיד חפיפה עם הקו השני." },
    { view: "eng", sel: "#docForm", up: ".card", t: "עוזר הנדסי עם מקור",
      b: "שאלה על המסמכים מקבלת תשובה רק מתוכם, עם מסמך ועמוד. לחיצה על מקור פותחת את העמוד עצמו. בלי מקור מספיק, המערכת אומרת שלא מצאה.",
      you: "נסה את השאלה על דרישות הבדיקה של P-101." },
    { view: "agents", sel: "#agCards", t: "מרכז הסוכנים",
      b: "שמונה רכיבי AI, ולכל אחד: מה הוא רשאי לקרוא, אם הוא כותב, מי מאשר, כמה פעמים הוא רץ, כמה עלה ומה תוצאת הבדיקה שלו. שלושה סוכנים רצים לבד לפי שעון המתקן.",
      you: "\"הפעל עכשיו\" מריץ סוכן, והתוצאה מופיעה בציר הביצוע למטה." },
    { view: "agents", sel: "#agTimeline", up: ".card", t: "ציר ביצוע",
      b: "ריצה אמיתית מהיומן, צעד אחרי צעד: טריגר, בדיקת הרשאות, קריאה לכלים, מודל, בדיקת הפלט ואישור אדם.",
      you: "לחץ על ריצה אחרת ברשימה כדי לראות אותה." },
    { view: "approvals", sel: "#apList", t: "אדם מחליט",
      b: "כל הצעה של סוכן או של אדם מגיעה לכאן עם ראיות ובדיקות המבקר. אישור, דחייה או החזרה לבדיקה, וכל החלטה נרשמת ביומן החתום.",
      you: "רק מהנדס מאשר, ומי שהציע לא יכול לאשר לעצמו." },
    { view: "proc", sel: "#procCmp", up: ".card", t: "השוואת ספקים",
      b: "ציון משוקלל, עלות בעלות לחמש שנים וסיכונים. הצעה עם פער קריטי במפרט נחסמת גם אם הציון שלה גבוה.",
      you: "הזז את המשקלים ותראה אם ההמלצה משתנה." },
    { view: "gov", sel: "#govFlow", up: ".card", t: "ממשל AI",
      b: "שום פעולה לא יוצאת בלי אדם. כאן רואים מי רשאי לעשות מה, כמה עלה כל מודל, איך המידע מסווג, ויומן ביקורת עם סינון.",
      you: "היומן משורשר ב-hash: עריכה של שורה אחת שוברת את השרשרת ומתגלה." },
    { view: "roi", sel: "#roiIn", up: ".card", t: "ערך עסקי",
      b: "שלושה תרחישים ותקופת החזר. שעות שמתפנות הן קיבולת, לא כסף בקופה, וזה כתוב על המסך.",
      you: "שנה את ההנחות והתוצאה מתעדכנת מיד." },
    { view: "portfolio", sel: "#pfBoard", t: "תיק יוזמות",
      b: "איזה מקרה שימוש מקבל עדיפות, לפי נוסחה גלויה. קנבן לפי שלב, מטריצת השפעה, וטופס להגשת רעיון שמקבל ציון באותה נוסחה.",
      you: "" },
    { sel: "#killBtn", t: "השבתת AI",
      b: "מכבה את העוזר, הסוכנים וההצעות בלחיצה אחת. הדשבורד ממשיך להציג נתונים, ולמתקן עצמו אין שום קשר לכפתור הזה.",
      you: "הפעלה מחדש רק על ידי מהנדס." },
    { sel: null, t: "רוצה להבין מה קורה מאחורי הקלעים?",
      b: "בדף \"איך זה עובד\" יש תרשימים של המבנה, של מה שקורה כששואלים, של הזמנת עבודה ושל הסוכנים. במסך תוכנית 90 הימים: איך הייתי מתחיל בארגון.",
      you: "", link: ["/static/architecture.html", "לדף איך זה עובד"] },
  ];

  const css = `
  .tour-shade{position:fixed;inset:0;z-index:90;background:rgba(4,9,12,.62)}
  .tour-hole{position:fixed;z-index:91;border-radius:10px;box-shadow:0 0 0 2px var(--cyan),0 0 0 9999px rgba(4,9,12,.62);pointer-events:none;transition:all .25s ease}
  .tour-tip{position:fixed;z-index:92;width:min(360px,calc(100vw - 32px));background:var(--panel2);border:1px solid var(--cyan);border-radius:10px;padding:14px 16px;box-shadow:0 12px 32px rgba(0,0,0,.45);transition:top .25s ease,left .25s ease}
  .tour-tip h3{margin:0 0 6px;font-size:1rem}
  .tour-tip p{margin:0 0 8px;font-size:.9rem;line-height:1.55}
  .tour-tip .you{color:var(--green);font-size:.86rem;border-inline-start:3px solid var(--green);padding-inline-start:8px}
  .tour-nav{display:flex;align-items:center;gap:8px;margin-top:10px}
  .tour-nav .n{margin-inline-end:auto;color:var(--muted);font:500 .78rem var(--f)}
  .tour-nav a{color:var(--cyan);font-size:.88rem}
  @media (prefers-reduced-motion:reduce){.tour-hole,.tour-tip{transition:none}}`;

  let i = 0, shade, hole, tip;

  function target(s) {
    if (!s.sel) return null;
    let el = document.querySelector(s.sel);
    if (el && s.up) el = el.closest(s.up) || el;
    return el && el.offsetParent !== null ? el : null;
  }

  function place() {
    const s = STEPS[i], el = target(s);
    const vw = innerWidth, vh = innerHeight, pad = 8;
    if (!el) {
      hole.style.display = "none"; shade.style.display = "block";
      tip.style.left = Math.max(16, (vw - tip.offsetWidth) / 2) + "px";
      tip.style.top = Math.max(16, (vh - tip.offsetHeight) / 2) + "px";
      return;
    }
    shade.style.display = "none"; hole.style.display = "block";
    const r = el.getBoundingClientRect();
    hole.style.left = r.left - pad + "px"; hole.style.top = r.top - pad + "px";
    hole.style.width = r.width + pad * 2 + "px"; hole.style.height = r.height + pad * 2 + "px";
    const th = tip.offsetHeight, tw = tip.offsetWidth;
    let top = r.bottom + 14;
    if (top + th > vh - 12) top = r.top - th - 14;
    if (top < 12) top = Math.min(vh - th - 12, Math.max(12, r.top + 12));
    let left = r.left + r.width / 2 - tw / 2;
    left = Math.min(vw - tw - 16, Math.max(16, left));
    tip.style.top = top + "px"; tip.style.left = left + "px";
  }

  function show(n) {
    i = Math.max(0, Math.min(STEPS.length - 1, n));
    const s = STEPS[i], last = i === STEPS.length - 1;
    tip.innerHTML = "";
    const h = document.createElement("h3"); h.textContent = s.t;
    const p = document.createElement("p"); p.textContent = s.b;
    tip.append(h, p);
    if (s.you) { const y = document.createElement("p"); y.className = "you"; y.textContent = s.you; tip.append(y); }
    const nav = document.createElement("div"); nav.className = "tour-nav";
    const c = document.createElement("span"); c.className = "n"; c.textContent = `${i + 1} מתוך ${STEPS.length}`;
    nav.append(c);
    if (s.link) { const a = document.createElement("a"); a.href = s.link[0]; a.textContent = s.link[1]; nav.append(a); }
    if (i > 0) nav.append(btn("הקודם", "ghost", () => show(i - 1)));
    nav.append(btn(last ? "סיום" : "הבא", "", last ? end : () => show(i + 1)));
    tip.append(nav);
    if (s.view && location.hash !== "#/" + s.view) {   // each step opens its own screen first
      location.hash = "#/" + s.view; hole.style.display = "none";
      setTimeout(() => { if (STEPS[i] === s) { const e2 = target(s); if (e2) e2.scrollIntoView({ block: "center" }); setTimeout(place, 300); } }, 900);
      return;
    }
    const el = target(s);
    if (el) {
      el.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      setTimeout(place, 420);
    }
    place();
    tip.querySelector(".tour-nav button:last-child").focus({ preventScroll: true });
  }

  function btn(label, cls, fn) {
    const b = document.createElement("button"); b.type = "button"; b.textContent = label;
    if (cls) b.className = cls; b.onclick = fn; return b;
  }

  function key(e) {
    if (e.key === "Escape") end();
    else if (e.key === "ArrowLeft") show(i + 1);   // RTL: left is forward
    else if (e.key === "ArrowRight") show(i - 1);
  }

  function start() {
    if (tip) return;
    shade = document.createElement("div"); shade.className = "tour-shade";
    hole = document.createElement("div"); hole.className = "tour-hole";
    tip = document.createElement("div"); tip.className = "tour-tip";
    tip.setAttribute("role", "dialog"); tip.setAttribute("aria-live", "polite"); tip.setAttribute("aria-label", "סיור מודרך");
    shade.onclick = end;
    document.body.append(shade, hole, tip);
    addEventListener("resize", place); addEventListener("scroll", place, { passive: true });
    addEventListener("keydown", key);
    show(0);
  }

  function end() {
    if (!tip) return;
    [shade, hole, tip].forEach(x => x.remove()); shade = hole = tip = null;
    removeEventListener("resize", place); removeEventListener("scroll", place);
    removeEventListener("keydown", key);
    try { localStorage.setItem("pc_tour_seen", "1"); } catch (e) {}
  }

  const st = document.createElement("style"); st.textContent = css; document.head.append(st);
  window.Tour = { start, end, go: show };
  const b = document.getElementById("tourBtn");
  if (b) b.addEventListener("click", start);
  // Data cards fill in after the first fetch, so wait before measuring them.
  if (new URLSearchParams(location.search).get("tour") === "1") setTimeout(start, 1800);
})();

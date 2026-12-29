/*
 * Race replay player (#224). A plain script with no libraries, so the GitHub Pages app loads it
 * with <script src> and the dashboard embeds it in an iframe. Needs onboard.js first (car shapes and
 * the on-board view). File format: src/data/replay.py.
 *
 *   const data = await PitWallReplay.decode(arrayBuffer);
 *   const player = PitWallReplay.mount(element, data, { autoplay: true, corners: [[1, "", x, y], ...] });
 *   player.destroy();
 */
const PitWallReplay = (() => {
  "use strict";
  const EMPTY = -32768;
  const SPEEDS = [1, 5, 10, 20, 60];
  const TYRES = { S: "#e53935", M: "#fbc02d", H: "#9e9e9e", I: "#43a047", W: "#1e88e5" };
  const TYRE_NAMES = { S: "Soft", M: "Medium", H: "Hard", I: "Intermediate", W: "Wet" };
  const FLAGS = { SC: "Safety Car", VSC: "Virtual Safety Car", RED: "Red flag" };
  const VIEWS = { map: "Map", onboard: "On board", battle: "Battle", corner: "Corner" };
  const ICONS = {
    play: "M8 5v14l11-7z", pause: "M6 19h4V5H6zm8-14v14h4V5z",
    prev: "M6 6h2v12H6zm3.5 6 8.5 6V6z", next: "M6 18l8.5-6L6 6zm10-12v12h2V6z",
    label: "M21.4 11.6l-9-9A2 2 0 0 0 11 2H4a2 2 0 0 0-2 2v7c0 .55.2 1.05.6 1.4l9 9a2 2 0 0 0 2.8 0l7-7a2 2 0 0 0 0-2.8M5.5 7A1.5 1.5 0 1 1 7 5.500 1.5 1.5 0 0 1 5.500 7",
    fit: "M5 15H3v4a2 2 0 0 0 2 2h4v-2H5zM5 5h4V3H5a2 2 0 0 0-2 2v4h2zm14-2h-4v2h4v4h2V5a2 2 0 0 0-2-2m0 16h-4v2h4a2 2 0 0 0 2-2v-4h-2zM12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8",
    full: "M7 14H5v5h5v-2H7zm-2-4h2V7h3V5H5zm12 7h-3v2h5v-5h-2zM14 5v2h3v3h2V5z",
    onboard: "M17 10.500V7a1 1 0 0 0-1-1H4a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-3.500l4 4v-11z",
    close: "M19 6.400 17.600 5 12 10.600 6.400 5 5 6.400 10.600 12 5 17.600 6.400 19 12 13.400 17.600 19 19 17.600 13.400 12z",
  };
  const icon = name => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[name]}"/></svg>`;
  const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  /** Replay bytes -> header plus one {x, y} pair of Int16Arrays per driver. */
  async function decode(buffer) {
    const stream = new Blob([buffer]).stream().pipeThrough(new DecompressionStream("gzip"));
    const raw = await new Response(stream).arrayBuffer();
    const size = new DataView(raw).getUint32(0, true);
    const head = JSON.parse(new TextDecoder().decode(new Uint8Array(raw, 4, size)));
    if (head.v !== 1) throw new Error("This replay needs a newer version of the app");
    const values = new Int16Array(raw.slice(4 + size));
    head.drivers.forEach((d, i) => {
      for (const [k, axis] of ["x", "y"].entries()) {
        const a = values.subarray((2 * i + k) * head.n, (2 * i + k + 1) * head.n);
        for (let j = 1; j < a.length; j++) a[j] += a[j - 1];    // Int16 wraps, as the writer expects
        d[axis] = a;
      }
    });
    return head;
  }

  /** Smooth curve (Catmull-Rom) through the samples of one axis at fractional index `f`. */
  function curve(a, i, f) {
    const p1 = a[i], p2 = a[i + 1] === undefined || a[i + 1] === EMPTY ? p1 : a[i + 1];
    const p0 = i > 0 && a[i - 1] !== EMPTY ? a[i - 1] : p1;
    const p3 = a[i + 2] === undefined || a[i + 2] === EMPTY ? p2 : a[i + 2];
    return p1 + 0.5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0)));
  }

  /** Last index in sorted `rows` whose key is <= t, or -1. */
  function before(rows, t, key) {
    let lo = 0, hi = rows.length;
    while (lo < hi) { const m = (lo + hi) >> 1; if (rows[m][key] <= t) lo = m + 1; else hi = m; }
    return lo - 1;
  }

  const lapTime = s => s == null ? "–" : `${Math.floor(s / 60)}:${(s % 60).toFixed(3).padStart(6, "0")}`;
  const clock = s => {
    const v = Math.max(0, Math.floor(s)), h = Math.floor(v / 3600);
    return `${h ? h + ":" : ""}${String(Math.floor(v / 60) % 60).padStart(h ? 2 : 1, "0")}:${String(v % 60).padStart(2, "0")}`;
  };

  /** Material ripple on every button inside `root`. */
  function ripples(root) {
    root.addEventListener("pointerdown", e => {
      const b = e.target.closest("button, .ripple");
      if (!b || b.disabled) return;
      const r = b.getBoundingClientRect(), d = 2 * Math.hypot(r.width, r.height), s = document.createElement("span");
      s.className = "rp-ripple";
      s.style.cssText = `width:${d}px;height:${d}px;left:${e.clientX - r.left - d / 2}px;top:${e.clientY - r.top - d / 2}px`;
      s.addEventListener("animationend", () => s.remove());
      b.append(s);
    });
  }

  function mount(el, data, opts = {}) {
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const D = data.drivers, t0 = data.t0, end = data.end;
    const laps = Math.max(1, ...D.flatMap(d => d.laps.length ? [d.laps[d.laps.length - 1][0]] : []));
    const dt = data.dt, last = data.n - 1, isRace = data.race !== false;     // false: practice and qualifying

    const corners = opts.corners || [];     // official corners: [number, letter, x, y]

    const root = document.createElement("div");
    root.className = "rp";
    root.innerHTML = `
      <div class="rp-stage">
        <canvas role="img" aria-label="Circuit map with the position of every car"></canvas>
        <div class="rp-top"><div class="rp-lap" aria-live="off"></div><div class="rp-flag" role="status"></div></div>
        <div class="rp-tools">
          <button class="rp-icon" data-do="fit" aria-label="Show the whole circuit" title="Show the whole circuit">${icon("fit")}</button>
          <button class="rp-icon" data-do="label" aria-label="Driver names" title="Driver names" aria-pressed="true">${icon("label")}</button>
          <button class="rp-icon" data-do="full" aria-label="Full screen" title="Full screen">${icon("full")}</button>
        </div>
        <section class="rp-card" aria-label="Selected driver"></section>
      </div>
      <div class="rp-bar">
        <div class="rp-views" role="radiogroup" aria-label="Camera">${Object.entries(VIEWS).filter(([v]) => v !== "corner" || corners.length).map(([v, name]) =>
          `<button role="radio" data-view="${v}">${name}</button>`).join("")}</div>
        <div class="rp-buttons">
          <button class="rp-play" data-do="play" aria-label="Play" aria-pressed="false">${icon("play")}</button>
          <button class="rp-icon" data-do="prev" aria-label="Previous lap" title="Previous lap">${icon("prev")}</button>
          <button class="rp-icon" data-do="next" aria-label="Next lap" title="Next lap">${icon("next")}</button>
        </div>
        <div class="rp-clock"></div>
        <div class="rp-speeds" role="radiogroup" aria-label="Playback speed">${SPEEDS.map(s =>
          `<button role="radio" data-speed="${s}" aria-label="${s} times speed">${s}×</button>`).join("")}</div>
        <div class="rp-line">
          <input type="range" min="${t0}" max="${end}" step="1" aria-label="Race time">
          <div class="rp-rail"></div><div class="rp-fill"></div><div class="rp-thumb"></div>
        </div>
      </div>
      <div class="rp-board" aria-label="Running order"><div class="rp-rows"></div></div>`;
    el.replaceChildren(root);
    const $ = s => root.querySelector(s);
    const canvas = $("canvas"), ctx = canvas.getContext("2d"), stage = $(".rp-stage"), card = $(".rp-card");
    const slider = $("input"), thumb = $(".rp-thumb"), fill = $(".rp-fill"), line = $(".rp-line"), rail = $(".rp-rail");
    if (!document.fullscreenEnabled) $("[data-do=full]").remove();
    if (!isRace) { $("[data-do=prev]").remove(); $("[data-do=next]").remove(); }

    // ── State ──
    let t = clamp(opts.start ?? 0, t0, end), playing = false, rate = 0, speed = opts.speed || 10;
    let selected = -1, follow = false, labels = true, colours = {}, W = 0, H = 0, dpr = 1, lineW = 0;
    let frame = 0, lastNow = 0, lastBoard = -1e9, dirty = true, dead = false;
    const xy = D.map(() => ({ x: 0, y: 0, on: false, v: 0, h: null }));     // h: direction of travel, radians
    const scene = PitWallOnboard.create(data);
    let view = "map", rival = -1, corner = 0;       // rival: the other car of the battle camera
    let look = 0, eased = null, mapSpeed = 0, solid = false, middle = 0.44;      // eased: camera values that ease; solid: drawing in 3D
    const colourOf = D.map(d => /^#[0-9a-f]{6}$/i.test(d.colour) ? d.colour : "#888888");
    const place = D.map(() => 0);
    const pits = D.map((_, i) => data.pits.filter(p => p[1] === i).map(p => [p[0], p[2]]));

    // ── Circuit ── turned a quarter when that fills the stage better (tall phones)
    const track = data.track;
    const xs = track.map(p => p[0]), ys = track.map(p => p[1]);
    const box = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const mid = { x: (box[0] + box[1]) / 2, y: (box[2] + box[3]) / 2 };
    const bw = box[1] - box[0], bh = box[3] - box[2];
    const path = new Path2D(track.map((p, i) => `${i ? "L" : "M"}${p[0]} ${-p[1]}`).join("") + "Z");
    let turned = false, base = 1;
    const cam = { x: mid.x, y: mid.y, zoom: 1 }, goal = { x: mid.x, y: mid.y, zoom: 1 };

    function resize() {
      const r = stage.getBoundingClientRect();
      if (!r.width || !r.height) return;
      W = r.width; H = r.height; dpr = Math.min(devicePixelRatio || 1, 2.5);
      canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
      const pad = Math.min(W, H) < 420 ? 44 : 64, fit = (a, b) => Math.min((W - 2 * pad) / a, (H - 2 * pad) / b);
      turned = fit(bh, bw) > fit(bw, bh) * 1.1;
      base = turned ? fit(bh, bw) : fit(bw, bh);
      lineW = line.clientWidth;
      dirty = true;
    }
    function theme() {
      const s = getComputedStyle(document.documentElement), v = n => s.getPropertyValue(`--md-${n}`).trim();
      colours = { track: v("track"), surface: v("surface-low"), text: v("on-surface"), primary: v("primary") };
      dirty = true;
    }
    const toScreen = (x, y) => {
      const k = base * cam.zoom, dx = (x - cam.x) * k, dy = -(y - cam.y) * k;
      return turned ? [W / 2 - dy, H / 2 + dx] : [W / 2 + dx, H / 2 + dy];
    };
    const toWorldDelta = (dx, dy) => {
      const k = base * cam.zoom;
      return turned ? [dy / k, dx / k] : [dx / k, -dy / k];
    };

    // ── Race state at time t ──
    function locate() {
      const s = clamp((t - t0) / dt, 0, last), i = Math.min(Math.floor(s), last), f = s - i;
      D.forEach((d, k) => {
        const p = xy[k];
        p.on = d.x[i] !== EMPTY;
        if (!p.on) return;
        p.x = curve(d.x, i, f); p.y = curve(d.y, i, f);
        const a = Math.max(0, i - 1), b = Math.min(last, i + 2);
        p.v = d.x[a] === EMPTY || d.x[b] === EMPTY ? null : Math.hypot(d.x[b] - d.x[a], d.y[b] - d.y[a]) / 10 / ((b - a) * dt) * 3.6;
        // Direction from half a second either side; a standing car points along the track
        const ax = i > 0 && d.x[i - 1] !== EMPTY ? curve(d.x, i - 1, f) : p.x, ay = i > 0 && d.x[i - 1] !== EMPTY ? curve(d.y, i - 1, f) : p.y;
        const more = i < last && d.x[i + 1] !== EMPTY, bx = more ? curve(d.x, i + 1, f) : p.x, by = more ? curve(d.y, i + 1, f) : p.y;
        if (Math.hypot(bx - ax, by - ay) > 30) { p.h = Math.atan2(by - ay, bx - ax); p.still = false; }
        else if (!p.still || p.h == null || Math.hypot(p.x - p.sx, p.y - p.sy) > 50) { p.h = scene.headingNear(p.x / 10, p.y / 10); p.still = true; p.sx = p.x; p.sy = p.y; }
      });
    }
    const isOut = d => d.out != null && t >= d.out;
    function order() {
      place.fill(99);
      for (const [at, k, p] of data.order) { if (at > Math.max(t, 0)) break; place[k] = p; }
      return D.map((_, k) => k).sort((a, b) => (isOut(D[a]) - isOut(D[b]))
        || (isOut(D[a]) ? D[b].out - D[a].out : place[a] - place[b]) || a - b);
    }
    const lapOf = d => { const i = before(d.laps, Math.max(t, 0), 1); return i < 0 ? 0 : d.laps[i][0]; };
    const inPit = k => pits[k].some(([at, len]) => t >= at - len && t <= at);
    function tyre(d) {
      const lap = Math.max(1, lapOf(d)), i = before(d.stints, lap, 0), s = d.stints[Math.max(i, 0)];
      return s ? { code: s[1], age: s[2] + Math.max(0, lap - s[0]) } : null;
    }
    function gap(k) {
      const row = data.gaps && data.gaps.v[k];
      if (!row || t < 0) return null;
      for (let i = Math.min(Math.floor(t / data.gaps.dt), row.length - 1), n = 0; i >= 0 && n < 4; i--, n++) if (row[i] != null) return row[i];
      return null;
    }
    /** Gap to the car in front, "+1.2", or "" when it is not known. */
    function gapAhead(k, list) {
      const i = list.indexOf(k), g = gap(k), a = i > 1 ? gap(list[i - 1]) : i === 1 ? 0 : null;
      return isOut(D[k]) || g == null || a == null || g < 0 || a < 0 || g < a ? "" : `+${((g - a) / 100).toFixed(1)}`;
    }
    const gapText = g => g == null ? "" : g < 0 ? `+${-g} lap${g < -1 ? "s" : ""}` : `+${(g / 100).toFixed(1)}`;

    // ── Running order ── rows slide to their new place; the DOM changes 5 times a second at most
    const rows = D.map((d, k) => {
      const b = document.createElement("button");
      b.className = "rp-row";
      b.innerHTML = `<span class="p"></span><span class="c" style="background:${esc(d.colour)}"></span><b>${esc(d.code)}</b><span class="g"></span><span class="rp-tyre"></span>`;
      b.title = `${d.name}, ${d.team}`;
      b.onclick = () => select(selected === k && view !== "battle" ? -1 : k);
      $(".rp-rows").append(b);
      return { b, p: b.children[0], g: b.children[3], t: b.children[4], at: -1 };
    });
    const set = (node, text) => { if (node.textContent !== text) node.textContent = text; };
    let rowH = 0;
    function board() {
      const list = order(), leader = list[0];
      const h = matchMedia("(max-width: 840px)").matches ? 46 : 42;
      if (h !== rowH) { rowH = h; $(".rp-rows").style.height = `${h * D.length}px`; }
      list.forEach((k, i) => {
        const r = rows[k], d = D[k], out = isOut(d), ty = tyre(d);
        if (r.at !== i) {
          if (r.at >= 0 && playing && !calm && !out) {
            r.b.classList.remove("up", "down"); void r.b.offsetWidth; r.b.classList.add(i < r.at ? "up" : "down");
          }
          r.at = i;
          r.b.style.order = i;
        }
        r.b.style.transform = `translateY(${i * rowH}px)`;
        r.b.classList.toggle("out", out);
        r.b.setAttribute("aria-pressed", k === selected || (view === "battle" && k === rival));
        set(r.p, out ? "" : String(i + 1));
        set(r.g, out ? "Out" : inPit(k) ? "In pit" : i === 0 && place[k] < 99 ? (isRace ? "Leader" : "Fastest") : gapText(gap(k)));
        set(r.t, ty ? ty.code : "");
        r.t.style.setProperty("--t", ty ? TYRES[ty.code] || "#888" : "transparent");
        r.b.setAttribute("aria-label", `${out ? "Out" : "Position " + (i + 1)}, ${d.name}`);
      });
      const lap = clamp(lapOf(D[leader]), 1, laps);
      $(".rp-lap").innerHTML = !isRace ? clock(t) : t < 0 ? "Grid" : `Lap ${lap} <small>/ ${laps}</small>`;
      const fl = data.flags.find(f => t >= f[0] && t < f[1]), chip = $(".rp-flag");
      chip.classList.toggle("on", !!fl);
      if (fl) { chip.dataset.kind = fl[2]; set(chip, FLAGS[fl[2]]); }
      set($(".rp-clock"), `${clock(t)} / ${clock(end)}`);
      slider.setAttribute("aria-valuetext", `${clock(t)}, lap ${lap}`);
      if (card.classList.contains("on")) detail(list);
      // The 3D picture is centred on the part the card leaves free
      middle = clamp((H - (view === "map" ? 0 : card.offsetHeight)) / 2 / H, 0.25, 0.5);
    }
    const speedText = k => xy[k].v == null || isOut(D[k]) ? "–" : `${Math.round(xy[k].v)}`;
    const tyreText = k => { const ty = tyre(D[k]); return ty ? `${ty.code} · ${ty.age}` : "–"; };
    const put = (key, text) => { const n = card.querySelector(`[data-v="${key}"]`); if (n) set(n, text); };
    function detail(list) {
      if (view === "battle") return battleDetail(list);
      if (view === "corner") return cornerDetail();
      const d = D[selected], out = isOut(d), li = before(d.laps, Math.max(t, 0), 1), ty = tyre(d);
      put("pos", out ? "Out" : `P${list.indexOf(selected) + 1}`); put("speed", speedText(selected));
      put("last", lapTime(li > 0 ? d.laps[li - 1][2] : null)); put("ahead", gapAhead(selected, list) || "–"); put("tyre", tyreText(selected));
      card.querySelector("[data-v=tyre]").title = ty ? `${TYRE_NAMES[ty.code] || "Unknown"}, ${ty.age} laps old` : "";
    }
    /** Seconds between two cars at time `at`, or null. */
    function apart(a, b, at) {
      if (!data.gaps) return null;
      const i = Math.floor(at / data.gaps.dt), p = data.gaps.v[a][i], q = data.gaps.v[b][i];
      return p == null || q == null || p < 0 || q < 0 ? null : Math.abs(p - q) / 100;
    }
    function battleDetail(list) {
      for (const [n, k] of [selected, rival].entries()) {
        put(`pos${n}`, isOut(D[k]) ? "Out" : `P${list.indexOf(k) + 1}`); put(`speed${n}`, `${speedText(k)} km/h`); put(`tyre${n}`, tyreText(k));
      }
      // The gap over the last two minutes
      const dt = data.gaps ? data.gaps.dt : 4, past = [];
      for (let i = 30; i >= 0; i--) { const g = t - i * dt < 0 ? null : apart(selected, rival, t - i * dt); if (g != null) past.push([30 - i, g]); }
      const now = past.length && past[past.length - 1][0] > 27 ? past[past.length - 1][1] : null;
      put("gap", now == null ? "–" : `${now.toFixed(1)} s`);
      const max = Math.max(1, ...past.map(p => p[1]));
      card.querySelector("polyline").setAttribute("points", past.map(([x, g]) => `${x * 4},${(30 - g / max * 28).toFixed(1)}`).join(" "));
    }
    /** The last cars through this corner, with their speed at it. */
    function cornerDetail() {
      const [, , cx, cy] = corners[corner], s = Math.min(Math.floor((t - t0) / dt), last), seen = [];
      D.forEach((d, k) => {
        if (isOut(d)) return;
        for (let i = s - 1; i > Math.max(1, s - 60 / dt); i--) {
          const off = j => d.x[j] === EMPTY ? 1e9 : Math.hypot(d.x[j] - cx, d.y[j] - cy);
          if (off(i) < 400 && off(i) <= off(i - 1) && off(i) < off(i + 1)) {
            seen.push([i, k, Math.hypot(d.x[i + 1] - d.x[i - 1], d.y[i + 1] - d.y[i - 1]) / 10 / (2 * dt) * 3.6]);
            break;
          }
        }
      });
      const html = seen.sort((a, b) => b[0] - a[0]).slice(0, 4).map(([, k, v]) => `<div><dt>${esc(D[k].code)}</dt><dd>${Math.round(v)}</dd></div>`).join("");
      const dl = card.querySelector("dl");
      if (dl.innerHTML !== html) dl.innerHTML = html;
    }

    const cornerName = c => `${c[0]}${c[1]}`;
    /** Fill the card for the current view. */
    function fillCard() {
      const close = (action, name) => `<button class="rp-icon" data-do="${action}" aria-label="${name}">${icon("close")}</button>`;
      const on = selected >= 0 || view === "corner";
      card.classList.toggle("on", on);
      if (!on) return;
      card.style.setProperty("--c", selected >= 0 ? D[selected].colour : "var(--md-primary)");
      card.setAttribute("aria-label", view === "corner" ? "Corner camera" : view === "battle" ? "Battle" : "Selected driver");
      if (view === "battle") {
        const side = n => { const d = D[n ? rival : selected]; return `<div class="rp-side" style="--c:${esc(d.colour)}"><h3>${esc(d.code)} <span data-v="pos${n}"></span></h3><p data-v="speed${n}"></p><p data-v="tyre${n}"></p></div>`; };
        card.innerHTML = `${side(0)}<div class="rp-gap"><b data-v="gap"></b><svg viewBox="0 0 120 32" preserveAspectRatio="none" role="img" aria-label="Gap over the last two minutes"><polyline/></svg></div>${side(1)}
          <button class="rp-text" data-do="closest" title="Switch to the closest cars on track now">Closest</button>${close("map", "Close battle camera")}`;
      } else if (view === "corner") {
        card.innerHTML = `<div class="rp-pick"><button class="rp-icon" data-do="cornerback" aria-label="Previous corner">${icon("prev")}</button>
          <select aria-label="Corner">${corners.map((c, i) => `<option value="${i}"${i === corner ? " selected" : ""}>Turn ${esc(cornerName(c))}</option>`).join("")}</select>
          <button class="rp-icon" data-do="cornernext" aria-label="Next corner">${icon("next")}</button></div>
          <div class="rp-through"><p>Last through, km/h</p><dl></dl></div>${close("map", "Close corner camera")}`;
        card.querySelector("select").onchange = e => toCorner(Number(e.target.value));
      } else {
        const d = D[selected];
        card.innerHTML = `<div><h3>${esc(d.name)}</h3><p>${esc(d.team)}</p></div><dl>
          <div><dt>Position</dt><dd data-v="pos"></dd></div><div><dt>km/h</dt><dd data-v="speed"></dd></div>
          <div><dt>Ahead</dt><dd data-v="ahead"></dd></div><div><dt>Last lap</dt><dd data-v="last"></dd></div>
          <div><dt>Tyre, laps</dt><dd data-v="tyre"></dd></div></dl>
          <button class="rp-onboard" data-do="onboard">${icon("onboard")}On board</button>${close("unselect", "Stop following")}`;
      }
    }
    function select(k) {
      if (view === "battle" && k >= 0) {        // picking a car changes who is being fought
        if (k === rival) [selected, rival] = [rival, selected];
        else if (k !== selected) rival = k;
      } else {
        selected = k;
        if (k < 0 && (view === "onboard" || view === "battle")) return setView("map");
      }
      follow = view === "map" && selected >= 0;
      if (view === "map") { if (follow) goal.zoom = Math.max(goal.zoom, 2.6); else fit(); }
      eased = null; look = 0;
      fillCard(); bands(); redraw();
    }
    /** The two cars closest together on track now; with `k`, the car closest to `k`. */
    function closest(k = -1) {
      const list = order().filter(i => !isOut(D[i]) && xy[i].on);
      let best = null, near = Infinity;
      for (let i = 1; i < list.length; i++) for (let j = isRace ? i - 1 : 0; j < i; j++) {     // in a race only neighbours fight: the rest is lapped traffic
        const a = list[j], b = list[i];
        if (k >= 0 && a !== k && b !== k) continue;
        const far = (isRace && t > 0 ? apart(a, b, t) : null) ?? Math.hypot(xy[a].x - xy[b].x, xy[a].y - xy[b].y) / 600;
        const cost = far + (inPit(a) || inPit(b) ? 1e5 : 0);
        if (cost < near) { near = cost; best = [b, a]; }
      }
      return best;
    }
    function toBattle(pair) {
      if (pair) [selected, rival] = pair;
      else { selected = Math.max(selected, 0); rival = selected ? 0 : 1; }       // hardly anyone left on track
    }
    function toCorner(i) { corner = (i + corners.length) % corners.length; look = 0; eased = null; fillCard(); redraw(); }
    /** Camera: "map", "onboard" (selected driver, or the leader), "battle" (two cars) or "corner". */
    function setView(to) {
      if (to === view || !VIEWS[to] || (to === "corner" && !corners.length) || (to === "battle" && D.length < 2)) return;
      const from = view;
      locate();
      if (to === "onboard" && selected < 0) selected = order()[0];
      if (to === "battle") { const p = closest(selected); toBattle(p && selected >= 0 && p[1] === selected ? [p[1], p[0]] : p); }
      if (to === "corner") {        // the next one the followed car, or the leader, comes to
        const k = selected >= 0 ? selected : order()[0], at = p => scene.along(p[0] / 10, p[1] / 10), me = at([xy[k].x, xy[k].y]);
        let near = Infinity;
        corners.forEach((c, i) => { const ahead = at([c[2], c[3]]) - me, d = ahead < 0 ? ahead + scene.track.n : ahead; if (d < near) { near = d; corner = i; } });
      }
      view = to; eased = null; look = 0;
      if (from === "map") { mapSpeed = speed; setSpeed(1); }        // real time: 10x is a blur up close
      if (to === "map") { if (speed === 1) setSpeed(mapSpeed); follow = selected >= 0; if (!follow) fit(); else goal.zoom = Math.max(goal.zoom, 2.6); } else follow = false;
      root.dataset.view = to;
      root.querySelectorAll("button[data-view]").forEach(b => { b.setAttribute("aria-checked", b.dataset.view === to); b.tabIndex = b.dataset.view === to ? 0 : -1; });
      if (!calm) canvas.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 350, easing: "ease-out" });
      fillCard(); bands(); redraw();
    }
    function fit() { follow = false; goal.x = mid.x; goal.y = mid.y; goal.zoom = 1; dirty = true; }

    // ── Timeline bands: flags, and pit stops of the selected driver ──
    function bands() {
      const pc = v => `${(clamp(v, t0, end) - t0) / (end - t0) * 100}%`;
      rail.innerHTML = data.flags.map(f => `<i data-kind="${f[2]}" style="left:${pc(f[0])};width:calc(${pc(f[1])} - ${pc(f[0])})"></i>`).join("")
        + (selected >= 0 ? pits[selected].map(p => `<i data-kind="PIT" style="left:${pc(p[0])}"></i>`).join("") : "");
    }

    // ── Drawing ──
    /** Where the 3D camera is, or null when this view is drawn on the map. */
    function camera(cars, ease) {
      if (view === "onboard") {
        if (!xy[selected].on) return null;
        const me = cars[selected], pit = inPit(selected), aim = xy[selected].still ? me.h : scene.roadHeading(me, pit);
        eased = { h: eased ? eased.h + PitWallOnboard.turn(aim - eased.h) * ease(10 + rate * 4) : aim };
        me.h = eased.h;
        const list = order(), v = xy[selected].v;
        return { me: selected, inPit: pit, moving: v > 8, dash: { pos: isOut(D[selected]) ? "Out" : `P${list.indexOf(selected) + 1}`, speed: v == null ? "–" : String(Math.round(v)), gap: gapAhead(selected, list) } };
      }
      if (view === "corner") return { me: -1, eye: scene.cornerEye(corners[corner][2] / 10, corners[corner][3] / 10), middle };
      if (view !== "battle" || !xy[selected].on || !xy[rival].on) return null;
      const b = scene.battleEye(cars[selected], cars[rival]);
      if (b.apart > (eased ? 340 : 300)) return null;       // too far apart for one picture: both on the map instead
      if (!eased) eased = { ...b };
      const e = ease(4 + rate * 3);
      eased.h += PitWallOnboard.turn(b.h - eased.h) * e; eased.back += (b.back - eased.back) * e; eased.z += (b.z - eased.z) * e;
      const h = eased.h - look;       // dragging walks the camera around the two cars
      return { me: -1, turned: true, middle, eye: { x: b.x - Math.cos(h) * eased.back, y: b.y - Math.sin(h) * eased.back, z: eased.z, h, pitch: Math.atan2(eased.z, eased.back) } };
    }
    /** Draw the 3D view. False when this view has to be drawn on the map. */
    function drawScene(ease) {
      const cars = D.map((d, i) => ({ x: xy[i].x / 10, y: xy[i].y / 10, h: xy[i].h, on: xy[i].on, colour: colourOf[i], code: d.code, tyre: TYRES[(tyre(d) || {}).code] || "#888888" }));
      const c = camera(cars, ease);
      if (solid !== !!c) { solid = !!c; root.classList.toggle("solid", solid); if (!c) eased = null; }
      if (!c) return false;
      scene.draw(ctx, W, H, { cars, labels, look: c.turned ? 0 : look, ...c });
      // Small map, with the cars in question larger
      const mine = j => (view !== "corner" && j === selected) || (view === "battle" && j === rival);
      const m = Math.min(110, W * 0.26), k = m / Math.max(bw, bh);
      ctx.save();
      ctx.translate(20 + m / 2, (view === "onboard" ? 118 : 68) + m / 2); ctx.scale(k, k); ctx.translate(-mid.x, mid.y);
      ctx.lineJoin = "round"; ctx.strokeStyle = "rgb(20 18 16 / 0.75)"; ctx.lineWidth = 7 / k; ctx.stroke(path);
      ctx.strokeStyle = "#fff"; ctx.lineWidth = 2 / k; ctx.stroke(path);
      const dot = (x, y, r, colour) => { ctx.fillStyle = "#141210"; ctx.beginPath(); ctx.arc(x, -y, (r + 2) / k, 0, 7); ctx.fill(); ctx.fillStyle = colour; ctx.beginPath(); ctx.arc(x, -y, r / k, 0, 7); ctx.fill(); };
      if (view === "corner") dot(corners[corner][2], corners[corner][3], 7, "#fff");
      for (const j of D.map((_, n) => n).sort((p, q) => mine(p) - mine(q))) if (xy[j].on && !isOut(D[j])) dot(xy[j].x, xy[j].y, mine(j) ? 5 : view === "corner" ? 2 : 3, colourOf[j]);
      ctx.restore();
      return true;
    }
    function draw(ease) {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, W, H);
      if (view !== "map" && drawScene(ease)) return;
      if (view === "map" && solid) { solid = false; root.classList.remove("solid"); }
      const k = base * cam.zoom, thick = clamp(9 * Math.sqrt(cam.zoom), 9, 26);
      ctx.save();
      ctx.translate(W / 2, H / 2);
      if (turned) ctx.rotate(Math.PI / 2);
      ctx.scale(k, k);
      ctx.translate(-cam.x, cam.y);
      ctx.lineJoin = ctx.lineCap = "round";
      const fl = data.flags.find(f => t >= f[0] && t < f[1]);
      ctx.strokeStyle = fl ? { SC: "#ffa000", VSC: "#ffd54f", RED: "#c62828" }[fl[2]] : colours.track;
      ctx.lineWidth = (thick + (fl ? 5 : 0)) / k; ctx.stroke(path);
      if (fl) { ctx.strokeStyle = colours.track; ctx.lineWidth = thick / k; ctx.stroke(path); }
      ctx.restore();
      // Start line, across the first piece of the outline
      const [ax, ay] = toScreen(...track[0]), [bx, by] = toScreen(...track[2]), a = Math.atan2(by - ay, bx - ax);
      ctx.save(); ctx.translate(ax, ay); ctx.rotate(a); ctx.fillStyle = colours.text; ctx.fillRect(-1.5, -thick * 0.9, 3, thick * 1.8); ctx.restore();

      const s = clamp((t - t0) / dt, 0, last), first = i => (i === selected ? 2 : view === "battle" && i === rival ? 1 : 0);
      const list = D.map((_, i) => i).sort((p, q) => first(p) - first(q) || place[q] - place[p]);
      // Cars are drawn larger than life until the map is zoomed in far enough
      const size = clamp(6.5 * Math.pow(cam.zoom, 0.35), 6.5, 13), names = [];
      for (const i of list) {
        const p = xy[i], d = D[i];
        if (!p.on) continue;
        const [x, y] = toScreen(p.x, p.y);
        const out = isOut(d), sel = i === selected || (view === "battle" && i === rival);
        if (x < -80 || y < -80 || x > W + 80 || y > H + 80) continue;
        ctx.globalAlpha = out ? 0.3 : selected >= 0 && !sel ? 0.8 : 1;
        if (!out) {     // trail: the last 2.5 s
          ctx.strokeStyle = d.colour; ctx.lineCap = "round";
          let [px, py] = [x, y];
          for (let n = 1; n <= 10; n++) {
            const q = s - n * 0.5, j = Math.floor(q);
            if (j < 0 || d.x[j] === EMPTY) break;
            const [nx, ny] = toScreen(curve(d.x, j, q - j), curve(d.y, j, q - j));
            ctx.globalAlpha = 0.5 * (1 - n / 11); ctx.lineWidth = size * 0.8 * (1 - n / 14);
            ctx.beginPath(); ctx.moveTo(px, py); ctx.lineTo(nx, ny); ctx.stroke();
            [px, py] = [nx, ny];
          }
          ctx.globalAlpha = selected >= 0 && !sel ? 0.8 : 1;
        }
        const angle = (turned ? Math.PI / 2 : 0) - p.h, long = Math.max(size * (sel ? 4.2 : 3.6), 56 * k), r = long * (0.2 + 0.34 * Math.abs(Math.cos(angle)));
        if (sel) { ctx.fillStyle = colours.primary; ctx.globalAlpha = 0.35; ctx.beginPath(); ctx.arc(x, y, long * 0.68, 0, 7); ctx.fill(); ctx.globalAlpha = 1; }
        PitWallOnboard.drawTop(ctx, x, y, angle, long, colourOf[i], colours.surface);
        if ((labels && !out) || sel) names.push([i, x + r + 6, y, sel]);
        ctx.globalAlpha = 1;
      }
      // Names: the followed car first, then race order; one that would cover another is left out
      const drawn = [];
      for (const [i, x, y, sel] of names.reverse()) {
        if (drawn.some(([a, b]) => Math.abs(a - x) < 36 && Math.abs(b - y) < 14)) continue;
        drawn.push([x, y]);
        ctx.font = `${sel ? 700 : 500} ${sel ? 14 : 12}px Roboto, system-ui, sans-serif`;
        ctx.lineWidth = 4; ctx.strokeStyle = colours.surface; ctx.lineJoin = "round"; ctx.fillStyle = colours.text;
        ctx.strokeText(D[i].code, x, y + 4); ctx.fillText(D[i].code, x, y + 4);
      }
    }
    function timeline() {
      const f = (t - t0) / (end - t0);
      thumb.style.transform = `translateX(${f * lineW}px)`;
      fill.style.transform = `scaleX(${f})`;
      if (document.activeElement !== slider || playing) slider.value = t;
    }
    function redraw() { dirty = true; lastBoard = -1e9; }

    // ── Clock ── the speed and the camera ease to their targets, so nothing jumps
    function tick(now) {
      if (dead) return;
      frame = requestAnimationFrame(tick);
      const step = Math.min((now - lastNow) / 1000, 0.1); lastNow = now;
      const ease = r => calm ? 1 : 1 - Math.exp(-step * r);
      rate += ((playing ? speed : 0) - rate) * ease(7);
      if (!playing && rate < 0.05) rate = 0;
      if (rate) {
        t += rate * step; dirty = true;
        if (t >= end) { t = end; rate = 0; play(false); }
      }
      if (view === "battle" && !solid) {        // both cars on the map, as close as they fit
        locate();
        const a = xy[selected], b = xy[rival];
        if (a.on && b.on) {
          goal.x = (a.x + b.x) / 2; goal.y = (a.y + b.y) / 2;
          goal.zoom = clamp(Math.min(W, H) * 0.5 / (Math.hypot(a.x - b.x, a.y - b.y) * base), 1, 6);
        }
      }
      if (follow && selected >= 0) {
        locate();
        if (xy[selected].on) { goal.x = xy[selected].x; goal.y = xy[selected].y; }
      }
      const away = Math.abs(goal.x - cam.x) + Math.abs(goal.y - cam.y) + Math.abs(goal.zoom - cam.zoom) * 500;
      if (away > 0.5) {
        const e = ease(follow || view === "battle" ? 9 + rate * 1.5 : 7);    // keeps up at 60x
        cam.x += (goal.x - cam.x) * e; cam.y += (goal.y - cam.y) * e; cam.zoom += (goal.zoom - cam.zoom) * e;
        dirty = true;
      }
      if (look && !fingers.size) { look = Math.abs(look) < 0.004 ? 0 : look * (1 - ease(5)); dirty = true; }
      if (!dirty) return;
      dirty = false;
      locate();
      if (now - lastBoard > 200) { lastBoard = now; board(); }
      else if (!rate) dirty = true;         // finish with an up-to-date board
      draw(ease); timeline();
    }
    function play(on) {
      if (on && t >= end - 0.5) t = 0;
      playing = on;
      const b = $("[data-do=play]");
      b.innerHTML = icon(on ? "pause" : "play");
      b.setAttribute("aria-pressed", on); b.setAttribute("aria-label", on ? "Pause" : "Play");
      redraw();
    }
    function seek(to) { t = clamp(to, t0, end); redraw(); }
    function lapJump(dir) {
      const lead = D[order()[0]], now = clamp(lapOf(lead), 1, laps), row = lead.laps.find(l => l[0] === now);
      // "Previous" goes to the start of this lap first, unless it has only just begun
      const to = dir > 0 ? now + 1 : row && t - row[1] > 4 ? now : now - 1;
      const target = lead.laps.find(l => l[0] === to);
      seek(target ? target[1] : dir > 0 ? end : 0);
    }
    function setSpeed(v) {
      speed = v;
      root.querySelectorAll("[data-speed]").forEach(b => {
        const on = Number(b.dataset.speed) === v;
        b.setAttribute("aria-checked", on); b.tabIndex = on ? 0 : -1;
      });
    }

    // ── Input ──
    const actions = {
      onboard: () => setView("onboard"), map: () => setView("map"), closest: () => { locate(); toBattle(closest()); eased = null; look = 0; fillCard(); bands(); redraw(); },
      cornerback: () => toCorner(corner - 1), cornernext: () => toCorner(corner + 1),
      play: () => play(!playing), prev: () => lapJump(-1), next: () => lapJump(1), fit: () => { if (view !== "map") setView("map"); select(-1); }, unselect: () => select(-1),
      label: b => { labels = !labels; b.setAttribute("aria-pressed", labels); dirty = true; },
      full: () => document.fullscreenElement ? document.exitFullscreen() : root.requestFullscreen().catch(() => {}),
    };
    root.addEventListener("click", e => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.speed) setSpeed(Number(b.dataset.speed));
      else if (b.dataset.view) setView(b.dataset.view);
      else if (b.dataset.do) actions[b.dataset.do](b);
    });
    slider.addEventListener("input", () => seek(Number(slider.value)));
    function keys(e) {
      if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest("input[type=text], select, dialog")) return;
      const radio = e.target.closest("[data-speed]"), camera = e.target.closest("button[data-view]");
      if (radio && /^Arrow/.test(e.key)) {
        const i = clamp(SPEEDS.indexOf(speed) + (e.key === "ArrowRight" || e.key === "ArrowUp" ? 1 : -1), 0, SPEEDS.length - 1);
        setSpeed(SPEEDS[i]); root.querySelector(`[data-speed="${speed}"]`).focus();
      } else if (camera && /^Arrow/.test(e.key)) {
        const all = [...root.querySelectorAll("button[data-view]")], b = all[clamp(all.indexOf(camera) + (e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1), 0, all.length - 1)];
        setView(b.dataset.view); b.focus();
      } else if (e.key === " " && !e.target.closest("button")) play(!playing);
      else if (e.key === "ArrowRight" && e.target !== slider) seek(t + 10);
      else if (e.key === "ArrowLeft" && e.target !== slider) seek(t - 10);
      else if (e.key === "Escape" && view !== "map") setView("map");
      else if (e.key === "Escape" && selected >= 0) select(-1);
      else if ({ m: 1, o: 1, b: 1, c: 1 }[e.key]) setView({ m: "map", o: "onboard", b: "battle", c: "corner" }[e.key]);
      else return;
      e.preventDefault();
    }
    document.addEventListener("keydown", keys);

    // Drag to move, wheel or pinch to zoom around the pointer, tap a car to follow it
    const fingers = new Map();
    let moved = 0, pinch = 0;
    function zoomAt(px, py, factor) {
      if (view !== "map") return;
      const z = clamp(goal.zoom * factor, 1, 14);
      if (!follow) {
        const [dx, dy] = toWorldDelta(px - W / 2, py - H / 2), k = 1 - goal.zoom / z;
        goal.x += dx * k; goal.y += dy * k;
        if (z === 1) { goal.x = mid.x; goal.y = mid.y; }
      }
      goal.zoom = z; dirty = true;
    }
    const at = e => { const r = canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    canvas.addEventListener("wheel", e => { e.preventDefault(); zoomAt(...at(e), Math.exp(-clamp(e.deltaY, -120, 120) * 0.003)); }, { passive: false });
    canvas.addEventListener("dblclick", e => zoomAt(...at(e), 2));
    canvas.addEventListener("pointerdown", e => { canvas.setPointerCapture(e.pointerId); fingers.set(e.pointerId, at(e)); moved = fingers.size > 1 ? 99 : 0; pinch = 0; });
    canvas.addEventListener("pointermove", e => {
      const old = fingers.get(e.pointerId);
      if (!old) return;
      const now = at(e);
      fingers.set(e.pointerId, now);
      if (fingers.size === 1) {
        moved += Math.hypot(now[0] - old[0], now[1] - old[1]);
        if (moved < 6) return;
        if (view !== "map") { if (solid) look = clamp(look - (now[0] - old[0]) / W * 2, -1.3, 1.3); dirty = true; return; }     // look around
        follow = false;
        const [dx, dy] = toWorldDelta(now[0] - old[0], now[1] - old[1]);
        goal.x = clamp(goal.x - dx, box[0], box[1]); goal.y = clamp(goal.y - dy, box[2], box[3]);
        cam.x = goal.x; cam.y = goal.y; dirty = true;
      } else {
        const [a, b] = [...fingers.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        if (pinch) zoomAt((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, d / pinch);
        pinch = d;
      }
    });
    const up = e => {
      const p = fingers.get(e.pointerId);
      fingers.delete(e.pointerId); pinch = 0;
      if (!p || view !== "map" || moved >= 6 || e.type !== "pointerup") return;
      let best = -1, near = 26;
      xy.forEach((c, i) => { if (!c.on) return; const [x, y] = toScreen(c.x, c.y), d = Math.hypot(x - p[0], y - p[1]); if (d < near) { near = d; best = i; } });
      if (best >= 0) select(best === selected ? -1 : best);
    };
    canvas.addEventListener("pointerup", up);
    canvas.addEventListener("pointercancel", up);

    const sizes = new ResizeObserver(() => { resize(); redraw(); });
    sizes.observe(stage); sizes.observe(line);
    const themes = new MutationObserver(theme);
    themes.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    if (opts.ripples !== false) ripples(root);
    root.dataset.view = view;
    root.querySelectorAll("button[data-view]").forEach((b, i) => { b.setAttribute("aria-checked", !i); b.tabIndex = i ? -1 : 0; });
    theme(); resize(); setSpeed(speed); bands();
    lastNow = performance.now();
    frame = requestAnimationFrame(tick);
    if (opts.autoplay && !calm) play(true);

    return {
      seek, select, play, setSpeed, setView,
      get view() { return view; }, get rival() { return rival; },
      get time() { return t; }, get playing() { return playing; }, get selected() { return selected; },
      destroy() {
        dead = true;
        cancelAnimationFrame(frame); sizes.disconnect(); themes.disconnect();
        document.removeEventListener("keydown", keys);
        el.replaceChildren();
      },
    };
  }

  return { decode, mount, ripples, before, curve, lapTime, TYRES, TYRE_NAMES };
})();

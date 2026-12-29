/*
 * The 3D views of the replay player (on board, battle and corner cameras) and its car shapes. No
 * libraries: a small 3D projection drawn on the same 2D canvas. Loaded before replay.js.
 *
 * What is real: every car's position, the shape of the circuit and pit lane, and the readings on
 * the wheel. What is not in the data and only drawn: hills (the ground is flat), track width,
 * barriers, trees and the driver's hands. The steering angle follows the bend of the track.
 *
 * Lengths here are metres; replay files use tenths of a metre.
 */
const PitWallOnboard = (() => {
  "use strict";
  const STEP = 4, HALF_ROAD = 7, WALL = 18, FAR = 650, NEAR = 0.25, EYE = { x: -0.35, z: 1.04 };
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const turn = a => Math.atan2(Math.sin(a), Math.cos(a));      // angle into -PI..PI

  const shades = new Map();
  /** "#rrggbb" made lighter or darker. */
  function shade(hex, f) {
    const key = hex + f;
    let c = shades.get(key);
    if (!c) {
      const n = parseInt(hex.slice(1), 16) || 0;
      c = `rgb(${[n >> 16, (n >> 8) & 255, n & 255].map(v => Math.round(clamp(v * f + (f > 1 ? 12 : 0), 0, 255))).join(",")})`;
      shades.set(key, c);
    }
    return c;
  }

  // ── Paths ──
  /** Points [x, y] -> evenly spaced, smoothed path with a direction and a bend (1/m) at each point. */
  function makePath(points, closed) {
    const p = [points[0]];
    for (const q of points) if (Math.hypot(q[0] - p[p.length - 1][0], q[1] - p[p.length - 1][1]) > 3) p.push(q);
    if (p.length < 4) return null;
    if (closed) {       // drop a tail that runs past the first point
      const dx = p[1][0] - p[0][0], dy = p[1][1] - p[0][1];
      const over = q => { const ex = q[0] - p[0][0], ey = q[1] - p[0][1]; return Math.hypot(ex, ey) < 60 && ex * dx + ey * dy > -6 * Math.hypot(dx, dy); };
      while (p.length > 20 && over(p[p.length - 1])) p.pop();
      p.push(p[0]);
    }
    let X = [], Y = [], left = 0;
    for (let i = 1; i < p.length; i++) {
      const [ax, ay] = p[i - 1], [bx, by] = p[i], d = Math.hypot(bx - ax, by - ay);
      for (; left < d; left += STEP) { X.push(ax + (bx - ax) * left / d); Y.push(ay + (by - ay) * left / d); }
      left -= d;
    }
    const n = X.length, at = closed ? i => (i + n) % n : i => clamp(i, 0, n - 1);
    const smooth = (a, w) => a.map((_, i) => { let s = 0; for (let j = -w; j <= w; j++) s += a[at(i + j)]; return s / (2 * w + 1); });
    X = smooth(smooth(X, 3), 3); Y = smooth(smooth(Y, 3), 3);
    const tx = [], ty = [];
    for (let i = 0; i < n; i++) {
      const dx = X[at(i + 1)] - X[at(i - 1)], dy = Y[at(i + 1)] - Y[at(i - 1)], d = Math.hypot(dx, dy) || 1;
      tx.push(dx / d); ty.push(dy / d);
    }
    const bend = smooth(tx.map((_, i) => turn(Math.atan2(ty[at(i + 2)], tx[at(i + 2)]) - Math.atan2(ty[at(i - 2)], tx[at(i - 2)])) / (4 * STEP)), 2);
    return { X, Y, tx, ty, bend, n, at, closed };
  }
  /** Nearest place on a path as a fractional index. Prefers track that runs the way (hx, hy), so a bridge or a parallel straight is not picked. */
  function nearest(path, x, y, hx = 0, hy = 0) {
    let best = 0, cost = Infinity;
    for (let i = 0; i < path.n; i++) {
      const c = Math.hypot(path.X[i] - x, path.Y[i] - y) + (hx || hy ? 25 * (1 - path.tx[i] * hx - path.ty[i] * hy) : 0);
      if (c < cost) { cost = c; best = i; }
    }
    return best + clamp(((x - path.X[best]) * path.tx[best] + (y - path.Y[best]) * path.ty[best]) / STEP, -0.5, 0.5);
  }
  function headingAt(path, s) {
    const i = Math.floor(s), f = s - i, a = path.at(i), b = path.at(i + 1);
    return Math.atan2(path.ty[a] * (1 - f) + path.ty[b] * f, path.tx[a] * (1 - f) + path.tx[b] * f);
  }
  const bendAt = (path, s) => { const i = Math.floor(s), f = s - i; return path.bend[path.at(i)] * (1 - f) + path.bend[path.at(i + 1)] * f; };

  // ── Car, seen from above ── 1 unit long, nose towards +x
  const top = (() => {
    const p = s => new Path2D(s);
    return {
      edge: p("M-.52-.2H-.36V-.23H-.12V-.15H.2V-.23H.38V-.08L.44-.2H.54V.2H.44L.38.08V.23H.2V.15H-.12V.23H-.36V.2H-.52Z"),
      tyres: p("M-.36-.22h.2v.09h-.2zM-.36.13h.2v.09h-.2zM.2-.21h.17v.08h-.17zM.2.13h.17v.08h-.17z"),
      body: p("M-.44-.04-.3-.07-.18-.15.04-.15.14-.07.3-.045.48-.03V.03L.3.045.14.07.04.15-.18.15-.3.07-.44.04Z"),
      wings: p("M.43-.19h.08v.38h-.08zM-.51-.17h.1v.34h-.1z"),
      cockpit: p("M-.04-.045.12-.035V.035L-.04.045Z"),
    };
  })();
  /** Draw a car at (x, y) on the map. `angle` is on screen, `size` its length in pixels. */
  function drawTop(ctx, x, y, angle, size, colour, edge) {
    ctx.save();
    ctx.translate(x, y); ctx.rotate(angle); ctx.scale(size, size);
    ctx.lineJoin = "round"; ctx.lineWidth = 3 / size; ctx.strokeStyle = edge; ctx.stroke(top.edge);
    ctx.fillStyle = "#0c0c0c"; ctx.fill(top.tyres);
    ctx.fillStyle = shade(colour, 0.72); ctx.fill(top.wings);
    ctx.fillStyle = colour; ctx.fill(top.body);
    ctx.fillStyle = "#111"; ctx.fill(top.cockpit);
    ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(0.02, 0, 0.026, 0, 7); ctx.fill();
    ctx.restore();
  }

  // ── Car, in 3D ── boxes: [x from, x to, y from, y to, z from, z to, colour ("" = team), brightness]
  const both = b => [b, [b[0], b[1], -b[3], -b[2], ...b.slice(4)]];
  const TYRE = "#1b1b1d";
  const FRONT = [
    ...both([1.25, 1.97, 0.66, 0.98, 0, 0.72, TYRE, 1]),
    [2.55, 2.95, -0.95, 0.95, 0.1, 0.19, "", 0.75], ...both([2.45, 2.95, 0.93, 0.97, 0.1, 0.36, "", 1]),
    [0.95, 1.8, -0.2, 0.2, 0.22, 0.6, "", 1], [1.8, 2.75, -0.13, 0.13, 0.2, 0.44, "", 1],
  ];
  const CAR = [
    ...FRONT,
    ...both([-1.95, -1.23, 0.6, 1.0, 0, 0.72, TYRE, 1]),
    [-1.3, 1.0, -0.72, 0.72, 0.06, 0.16, "#17171a", 1], ...both([-0.95, 0.5, 0.26, 0.7, 0.16, 0.6, "", 0.9]),
    [-0.1, 0.95, -0.28, 0.28, 0.16, 0.66, "", 1], [-1.75, -0.1, -0.2, 0.2, 0.16, 0.86, "", 1],
    [-0.05, 0.28, -0.13, 0.13, 0.66, 0.9, "#f2f2f2", 1], [0.45, 0.52, -0.04, 0.04, 0.66, 0.92, "#222", 1], ...both([-0.25, 0.5, 0.26, 0.31, 0.88, 0.94, "#222", 1]),
    [-2.45, -2.1, -0.48, 0.48, 0.8, 0.93, "", 0.8], ...both([-2.5, -1.95, 0.48, 0.52, 0.3, 0.95, "", 1]),
    [-2.12, -2.02, -0.06, 0.06, 0.28, 0.4, "#ff2a1f", 1.3],
  ];
  const SIMPLE = [[-2.4, 2.8, -0.9, 0.9, 0, 0.7, "", 0.8]];
  const FACES = [[0, 0.68], [1, 0.9], [2, 0.8], [3, 0.8], [5, 1.12]];     // rear, nose, right, left, top; and their light

  /** The scenery of one replay: circuit, pit lane, barriers and trees. */
  function create(data) {
    const track = makePath(data.track.map(p => [p[0] / 10, p[1] / 10]), true);
    const EMPTY = -32768;
    /** Pit lane: the way one car took on a normal stop. */
    const pit = (() => {
      const stops = data.pits.filter(p => p[2] > 12 && p[2] < 60).sort((a, b) => a[2] - b[2]);
      for (const [out, k, len] of stops.slice(Math.floor(stops.length / 3))) {
        const d = data.drivers[k], pts = [];
        for (let j = Math.max(0, Math.floor((out - len - 3 - data.t0) / data.dt)); j <= Math.min(data.n - 1, (out + 6 - data.t0) / data.dt); j++)
          if (d.x[j] !== EMPTY) pts.push([d.x[j] / 10, d.y[j] / 10]);
        const path = pts.length > 10 && makePath(pts, false);
        if (path) return path;
      }
      return null;
    })();
    const clear = (x, y, room, pitRoom) => {
      for (let i = 0; i < track.n; i++) if (Math.abs(track.X[i] - x) < room && Math.hypot(track.X[i] - x, track.Y[i] - y) < room) return false;
      if (pit) for (let i = 0; i < pit.n; i++) if (Math.hypot(pit.X[i] - x, pit.Y[i] - y) < pitRoom) return false;
      return true;
    };
    const side = (path, i, off, z = 0) => { const a = path.at(i); return [path.X[a] - path.ty[a] * off, path.Y[a] + path.tx[a] * off, z]; };
    const walls = [], trees = [];
    let seed = 7;
    const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
    for (const s of [-1, 1]) {
      const open = [];
      for (let i = 0; i < track.n; i++) { const p = side(track, i, s * WALL); open.push(clear(p[0], p[1], WALL - 1.5, 6)); }
      for (let i = 0; i < track.n; i += 2) {
        if (open[i] && open[track.at(i + 1)] && open[track.at(i + 2)])
          walls.push({ a: side(track, i, s * WALL), b: side(track, i + 2, s * WALL), c: i % 16 < 8 ? "#dfe3e6" : "#b9c0c5" });
        if (random() < 0.3) {
          const p = side(track, i, s * (28 + random() * 45));
          if (clear(p[0], p[1], 26, 24)) trees.push({ x: p[0], y: p[1], h: 6 + random() * 7, c: random() < 0.5 ? "#2f5d34" : "#3b6d3a" });
        }
      }
    }

    /**
     * Draw the scene. `cars`: {x, y, h, on, colour, code, tyre} in metres and radians. The camera is
     * the driver of car `me`, or `eye` {x, y, z, h, pitch} when `me` is -1. `dash`: {pos, speed, gap}
     * for the steering wheel. `look`: the camera turned, in radians. `middle`: where the camera's
     * centre line sits, from the top of the picture (0-1). `lens`: 1 is normal, more is closer.
     */
    function draw(ctx, W, H, { me, eye, cars, inPit, look = 0, labels, dash, moving, middle = 0.44, lens = 1 }) {
      const own = me >= 0, car = own ? cars[me] : null, path = inPit && pit ? pit : track;
      const steer = own && moving ? clamp(bendAt(path, nearest(path, car.x, car.y, Math.cos(car.h), Math.sin(car.h)) + 2) * 30, -1.5, 1.5) : 0;
      if (own) eye = { x: car.x + Math.cos(car.h) * EYE.x, y: car.y + Math.sin(car.h) * EYE.x, z: EYE.z, h: car.h, pitch: 0 };
      const h = eye.h - look, fx = Math.cos(h), fy = Math.sin(h), ex = eye.x, ey = eye.y, ez = eye.z;
      const F = Math.max(W * 0.62, H * 0.75) * lens, cy = H * middle, cp = Math.cos(eye.pitch), sp = Math.sin(eye.pitch);
      const horizon = cy - F * sp / cp;        // the camera points down by `pitch`

      // World -> camera [right, up, forward] -> screen, cutting off what is behind the camera
      const cam = p => {
        const dx = p[0] - ex, dy = p[1] - ey, f = dx * fx + dy * fy, u = (p[2] || 0) - ez;
        return [dx * fy - dy * fx, u * cp + f * sp, f * cp - u * sp];
      };
      const put = c => [W / 2 + F * c[0] / c[2], cy - F * c[1] / c[2]];
      function poly(points) {
        const c = points.map(cam), out = [];
        for (let i = 0; i < c.length; i++) {
          const a = c[i], b = c[(i + 1) % c.length];
          if (a[2] >= NEAR) out.push(a);
          if ((a[2] >= NEAR) !== (b[2] >= NEAR)) { const f = (NEAR - a[2]) / (b[2] - a[2]); out.push([a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, NEAR]); }
        }
        out.forEach((q, i) => { const [x, y] = put(q); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
        if (out.length) ctx.closePath();
      }
      const seen = (x, y, room = 40 + ez) => { const c = cam([x, y]); return c[2] > -room && c[2] < FAR && Math.abs(c[0]) < Math.max(c[2], 0) * W / F + room; };

      // Sky and ground
      if (horizon > 0) {
        const sky = ctx.createLinearGradient(0, 0, 0, horizon);
        sky.addColorStop(0, "#4d8fd1"); sky.addColorStop(1, "#d4e6f3");
        ctx.fillStyle = sky; ctx.fillRect(0, 0, W, horizon + 1);
      }
      const land = ctx.createLinearGradient(0, horizon, 0, H);
      land.addColorStop(0, "#a9bf9c"); land.addColorStop(0.12, "#6d9a5b"); land.addColorStop(1, "#55853f");
      ctx.fillStyle = land; ctx.fillRect(0, Math.max(horizon, 0), W, H);

      /** One flat strip along a path; pieces share one fill, so no seams show between them. */
      const show = p => { const list = []; for (let i = 0; i < (p.closed ? p.n : p.n - 1); i++) if (seen(p.X[i], p.Y[i])) list.push(i); return list; };
      const strip = (p, list, colour, from, to, pick) => {
        ctx.fillStyle = colour; ctx.beginPath();
        for (const i of list) if (!pick || pick(i)) poly([side(p, i, from), side(p, i, to), side(p, i + 1, to), side(p, i + 1, from)]);
        ctx.fill();
      };
      const road = show(track), curb = i => Math.abs(track.bend[i]) > 0.004;
      strip(track, road, "rgb(255 255 255 / 0.07)", -WALL, WALL, i => i % 8 < 4);     // mown bands, for a sense of speed
      if (pit) { const lane = show(pit); strip(pit, lane, "#5a5d61", -4, 4); strip(pit, lane, "#e8e8e8", 3.7, 3.9); strip(pit, lane, "#e8e8e8", -3.9, -3.7); }
      for (const s of [-1, 1]) {
        strip(track, road, "#d32f2f", s * HALF_ROAD, s * (HALF_ROAD + 1.2), i => curb(i) && i % 2);
        strip(track, road, "#f5f5f5", s * HALF_ROAD, s * (HALF_ROAD + 1.2), i => curb(i) && !(i % 2));
      }
      strip(track, road, "#4b4d52", -HALF_ROAD, HALF_ROAD);
      strip(track, road, "rgb(0 0 0 / 0.06)", -HALF_ROAD, HALF_ROAD, i => i % 6 < 3);
      strip(track, road, "rgb(0 0 0 / 0.14)", -1.6, 1.6);       // rubber on the racing line
      strip(track, road, "#f2f2f2", HALF_ROAD - 0.35, HALF_ROAD - 0.1); strip(track, road, "#f2f2f2", 0.1 - HALF_ROAD, 0.35 - HALF_ROAD);
      if (seen(track.X[0], track.Y[0])) {
        const line = (across, along, colour) => {
          ctx.fillStyle = colour; ctx.beginPath();
          for (const j of across) for (const a of along) {
            const o = j - HALF_ROAD, [x, y] = side(track, 0, o), [x2, y2] = side(track, 0, o + 1), tx = track.tx[0], ty = track.ty[0];
            if ((j + a) % 2 === 0 || colour === "#f5f5f5") poly([[x + tx * a, y + ty * a], [x2 + tx * a, y2 + ty * a], [x2 + tx * (a + 1), y2 + ty * (a + 1)], [x + tx * (a + 1), y + ty * (a + 1)]]);
          }
          ctx.fill();
        };
        const all = Array.from({ length: 2 * HALF_ROAD }, (_, i) => i);
        line(all, [0, 1], "#f5f5f5"); line(all, [0, 1], "#161616");
      }

      // Everything that stands up, far to near
      const things = [], add = (x, y, paint) => { const c = cam([x, y]); if (c[2] > -6 && c[2] < FAR) things.push([c[2], paint]); };
      const fill = (points, colour) => { ctx.fillStyle = colour; ctx.beginPath(); poly(points); ctx.fill(); };
      const up = (p, z) => [p[0], p[1], z];
      for (const w of walls) {
        const x = (w.a[0] + w.b[0]) / 2, y = (w.a[1] + w.b[1]) / 2;
        if (seen(x, y)) add(x, y, () => { fill([w.a, w.b, up(w.b, 1.1), up(w.a, 1.1)], w.c); fill([up(w.a, 0.75), up(w.b, 0.75), up(w.b, 0.95), up(w.a, 0.95)], "#c8553d"); });
      }
      for (const tr of trees) if (seen(tr.x, tr.y)) add(tr.x, tr.y, () => {
        const c = cam([tr.x, tr.y]);
        if (c[2] < 4) return;
        const [x, y] = put(c), u = F / c[2] * tr.h;
        ctx.fillStyle = "#4e3b2a"; ctx.fillRect(x - u * 0.03, y - u * 0.3, u * 0.06, u * 0.3);
        ctx.fillStyle = tr.c; ctx.beginPath(); ctx.ellipse(x, y - u * 0.62, u * 0.28, u * 0.4, 0, 0, 7); ctx.fill();
      });
      {   // gantry over the start line
        const l = side(track, 0, 9), r = side(track, 0, -9);
        if (seen(track.X[0], track.Y[0])) add(track.X[0], track.Y[0], () => {
          for (const p of [l, r]) { const q = [p[0] + track.ty[0] * 0.5, p[1] - track.tx[0] * 0.5]; fill([p, q, up(q, 6.6), up(p, 6.6)], "#2b2d31"); }
          fill([up(l, 5.4), up(r, 5.4), up(r, 6.6), up(l, 6.6)], "#1d1f23");
          for (let i = 0; i < 5; i++) {
            const g = 0.3 + i * 0.1, m = [l[0] + (r[0] - l[0]) * g, l[1] + (r[1] - l[1]) * g, 6], c = cam(m);
            if (c[2] > 2) { const [x, y] = put(c); ctx.fillStyle = "#5c1512"; ctx.beginPath(); ctx.arc(x, y, F / c[2] * 0.35, 0, 7); ctx.fill(); }
          }
        });
      }
      const tags = [];
      // Positions are only good to a metre or so: slide a car that would overlap another one sideways
      const placed = own ? [car] : [];
      cars.forEach((o, i) => {
        if (i === me || !o.on || !seen(o.x, o.y, 6 + ez)) return;
        for (const p of placed) {
          const c0 = Math.cos(p.h), s0 = Math.sin(p.h), along = Math.abs((o.x - p.x) * c0 + (o.y - p.y) * s0), across = (o.y - p.y) * c0 - (o.x - p.x) * s0;
          const room = 2.15 * clamp(6.3 - along, 0, 1);
          if (Math.abs(across) < room) { const push = (across < 0 ? -room : room) - across; o = { ...o, x: o.x - s0 * push, y: o.y + c0 * push }; }
        }
        placed.push(o);
        const away = Math.hypot(o.x - ex, o.y - ey);
        add(o.x, o.y, () => boxes(away > 220 * lens ? SIMPLE : CAR, o, 0));
        if (labels && away < 260 * lens) tags.push([away, o]);
      });

      /** Draw a car's boxes, far to near, and only the sides that face the driver. */
      function boxes(model, o, wheelTurn) {
        const co = Math.cos(o.h), si = Math.sin(o.h), dx = ex - o.x, dy = ey - o.y;
        const lx = dx * co + dy * si, ly = -dx * si + dy * co;        // the driver's eye, seen from that car
        const world = (x, y, z) => [o.x + x * co - y * si, o.y + x * si + y * co, z];
        const far = b => Math.hypot((b[0] + b[1]) / 2 - lx, (b[2] + b[3]) / 2 - ly, (b[4] + b[5]) / 2 - ez);
        for (const b of [...model].sort((p, q) => far(q) - far(p))) {
          let [x0, x1, y0, y1, z0, z1, c, f] = b;
          const a = wheelTurn && c === TYRE ? wheelTurn : 0, mx = (x0 + x1) / 2, my = (y0 + y1) / 2, ca = Math.cos(a), sa = Math.sin(a);
          const at = (x, y, z) => a ? world(mx + (x - mx) * ca - (y - my) * sa, my + (x - mx) * sa + (y - my) * ca, z) : world(x, y, z);
          if (c === TYRE && model !== SIMPLE && Math.hypot(lx, ly) < 90) { round(b, at, o, lx, ly); continue; }
          const open = [lx < x0, lx > x1, ly < y0, ly > y1, false, ez > z1];
          for (const [n, light] of FACES) {
            if (!open[n]) continue;
            const q = n === 0 ? [[x0, y0, z0], [x0, y1, z0], [x0, y1, z1], [x0, y0, z1]] : n === 1 ? [[x1, y0, z0], [x1, y1, z0], [x1, y1, z1], [x1, y0, z1]]
              : n === 2 ? [[x0, y0, z0], [x1, y0, z0], [x1, y0, z1], [x0, y0, z1]] : n === 3 ? [[x0, y1, z0], [x1, y1, z0], [x1, y1, z1], [x0, y1, z1]]
              : [[x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]];
            fill(q.map(p => at(...p)), shade(c || o.colour, f * light));
          }
        }
      }
      /** A wheel: the tread facing the driver, then the side with the rim and the compound's colour. */
      function round([x0, x1, y0, y1, , z1], at, o, lx, ly) {
        const N = 14, R = z1 / 2, mx = (x0 + x1) / 2, ring = (y, k) => Array.from({ length: N }, (_, i) => {
          const a = i / N * 2 * Math.PI; return at(mx + Math.cos(a) * R * k, y, R + Math.sin(a) * R * k); });
        const p = ring(y0, 1), q = ring(y1, 1);
        for (let i = 0; i < N; i++) {
          const a = (i + 0.5) / N * 2 * Math.PI, j = (i + 1) % N;
          if (Math.cos(a) * (lx - mx) + Math.sin(a) * (ez - R) > R) fill([p[i], p[j], q[j], q[i]], shade("#2c2d31", 0.62 + 0.5 * Math.max(0, Math.sin(a))));
        }
        const y = ly < y0 ? y0 : ly > y1 ? y1 : null;
        if (y != null) for (const [k, c] of [[1, "#17181a"], [0.86, o.tyre], [0.76, "#17181a"], [0.6, "#3a3c41"], [0.2, "#0c0c0d"]]) fill(ring(y, k), c);
      }
      things.sort((a, b) => b[0] - a[0]);
      for (const [f, paint] of things) { ctx.globalAlpha = clamp((FAR - f) / 200, 0, 1); paint(); }
      ctx.globalAlpha = 1;

      // Names over the cars ahead, nearest first
      const drawn = [];
      ctx.textAlign = "center"; ctx.font = "500 12px Roboto, system-ui, sans-serif";
      for (const [, o] of tags.sort((a, b) => a[0] - b[0])) {
        const c = cam([o.x, o.y, 1.5]);
        if (c[2] < 5) continue;
        const [x, y] = put(c);
        if (drawn.some(d => Math.abs(d[0] - x) < 44 && Math.abs(d[1] - y) < 20)) continue;
        drawn.push([x, y]);
        ctx.fillStyle = "rgb(20 18 16 / 0.8)"; ctx.beginPath(); ctx.roundRect(x - 20, y - 24, 40, 18, 5); ctx.fill();
        ctx.fillStyle = o.colour; ctx.fillRect(x - 20, y - 20, 3, 10);
        ctx.fillStyle = "#fff"; ctx.fillText(o.code, x + 1, y - 11);
      }

      ctx.textAlign = "start";
      if (!own) return;
      // This car: nose and front wheels in 3D, then the halo, hands and wheel
      boxes(FRONT, car, steer * 0.22);
      const u = Math.min(W, H * 1.5) / 100, cx = W / 2 - Math.tan(clamp(-look, -1.2, 1.2)) * F * 0.9;
      if (Math.abs(cx - W / 2) < W) {
        ctx.lineCap = "round";
        ctx.strokeStyle = "rgb(24 24 27 / 0.94)"; ctx.lineWidth = 4.6 * u;
        ctx.beginPath(); ctx.moveTo(cx - 62 * u, horizon - 6 * u); ctx.quadraticCurveTo(cx, horizon - 40 * u, cx + 62 * u, horizon - 6 * u); ctx.stroke();
        ctx.strokeStyle = shade(car.colour, 1); ctx.lineWidth = 0.7 * u; ctx.stroke();
        // The driver looks past the centre post with two eyes, so it is see-through
        ctx.fillStyle = "rgb(24 24 27 / 0.42)"; ctx.beginPath();
        ctx.moveTo(cx - 0.9 * u, horizon - 22 * u); ctx.lineTo(cx + 0.9 * u, horizon - 22 * u); ctx.lineTo(cx + 1.5 * u, H); ctx.lineTo(cx - 1.5 * u, H); ctx.fill();
        // Cockpit sides
        for (const s of [-1, 1]) {
          ctx.fillStyle = shade(car.colour, 0.55); ctx.beginPath();
          ctx.moveTo(cx + s * 25 * u, H); ctx.quadraticCurveTo(cx + s * 30 * u, H - 11 * u, cx + s * 58 * u, H - 13 * u); ctx.lineTo(cx + s * 80 * u, H); ctx.fill();
        }
        wheel(ctx, cx, H - 8.5 * u, u, -steer, car.colour, dash);
      }
      ctx.textAlign = "start";
    }

    const along = (x, y) => nearest(track, x, y);      // place on the circuit, in steps of STEP metres
    /** Direction of the track at a place, for cars that stand still. */
    const headingNear = (x, y) => headingAt(track, nearest(track, x, y));
    /** Direction of the road (track or pit lane) under a moving car, a little ahead: steadier than its own positions. */
    function roadHeading(car, inPit) {
      const path = inPit && pit ? pit : track, hx = Math.cos(car.h), hy = Math.sin(car.h), s = nearest(path, car.x, car.y, hx, hy);
      const i = path.at(Math.round(s));
      return Math.hypot(path.X[i] - car.x, path.Y[i] - car.y) > 25 ? car.h : headingAt(path, s + 1.5);
    }
    /** A camera on a mast outside the corner at (x, y), looking at the cars that arrive. */
    function cornerEye(x, y) {
      const s = Math.round(nearest(track, x, y)), out = track.bend[track.at(s)] > 0 ? -1 : 1;
      const [ex, ey] = side(track, s + 7, out * 23), [tx, ty] = side(track, s - 5, 0), away = Math.hypot(tx - ex, ty - ey), z = 8;
      return { x: ex, y: ey, z, h: Math.atan2(ty - ey, tx - ex), pitch: Math.atan2(z, away) * 0.8 };
    }
    /** A camera in the air behind two cars, following the track when they are close together. */
    function battleEye(a, b) {
      const ahead = (p, q) => (q.x - p.x) * Math.cos(p.h) + (q.y - p.y) * Math.sin(p.h);
      const [rear, front] = ahead(a, b) >= 0 ? [a, b] : [b, a], apart = Math.hypot(front.x - rear.x, front.y - rear.y);
      const line = Math.atan2(front.y - rear.y, front.x - rear.x), h = rear.h + turn(line - rear.h) * clamp((apart - 8) / 30, 0, 1);
      return { apart, h, x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, back: apart / 2 + 13 + apart * 0.22, z: 5 + apart * 0.16 };
    }
    return { draw, along, headingNear, roadHeading, cornerEye, battleEye, track, pit };
  }

  function wheel(ctx, x, y, u, angle, colour, dash) {
    ctx.save();
    ctx.translate(x, y); ctx.rotate(clamp(angle, -1.5, 1.5)); ctx.scale(u, u);
    const box = (a, b, w, h, r, c) => { ctx.fillStyle = c; ctx.beginPath(); ctx.roundRect(a, b, w, h, r); ctx.fill(); };
    box(-17, -7.5, 34, 15, 4, "#1c1d20");
    box(-16, -6.5, 32, 13, 3.5, "#2a2c30");
    for (const s of [-1, 1]) {
      box(s * 17 - 2.6, -8, 5.2, 15, 2.6, "#101113");
      box(s * 17 - 3.4, -4.5, 6.8, 9.5, 3.2, shade(colour, 0.85));       // gloves
      for (let i = 0; i < 3; i++) box(s * 17 - 3.4, -3.6 + i * 2.7, 6.8, 0.35, 0.1, "rgb(0 0 0 / 0.3)");
      ["#e53935", "#fbc02d", "#43a047"].forEach((c, i) => { ctx.fillStyle = c; ctx.beginPath(); ctx.arc(s * 11.4, -4 + i * 3.6, 0.9, 0, 7); ctx.fill(); });
    }
    box(-9, -6, 18, 11, 1.2, "#050608");
    ctx.textAlign = "center"; ctx.fillStyle = "#fff"; ctx.font = "700 6px Roboto, system-ui, sans-serif"; ctx.fillText(dash.speed, 0, 0.4);
    ctx.font = "500 2px Roboto, system-ui, sans-serif"; ctx.fillStyle = "#b8bcc4"; ctx.fillText("km/h", 0, 2.5);
    ctx.font = "700 2.3px Roboto, system-ui, sans-serif"; ctx.fillStyle = "#ffd54f"; ctx.fillText(dash.pos, -6.4, 4.2);
    ctx.fillStyle = "#80e27e"; ctx.fillText(dash.gap, 5.4, 4.2);
    ctx.restore();
  }

  return { create, drawTop, turn };
})();

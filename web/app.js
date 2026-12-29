/* Pit Wall web app (#224): race list and race page. Addresses: #/ and #/race/<session key>. */
(() => {
  "use strict";
  const R = PitWallReplay;
  const view = document.getElementById("view"), title = document.getElementById("title"), back = document.getElementById("back");
  const bar = document.querySelector(".bar"), info = document.getElementById("info");
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
  const loaded = new Set();
  let races = null, season = null, player = null, turn = 0;

  // ── Shell ──
  R.ripples(document.body);
  document.getElementById("theme").onclick = () => {
    const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("theme", next); } catch { /* storage can be blocked */ }
    barColour();
  };
  const barColour = () => document.querySelector("meta[name=theme-color]").content =
    getComputedStyle(document.documentElement).getPropertyValue("--md-surface").trim();
  barColour();
  document.getElementById("about").onclick = () => info.showModal();
  info.addEventListener("click", e => { if (e.target === info) info.close(); });
  back.onclick = () => { location.hash = "#/"; };
  addEventListener("scroll", () => bar.classList.toggle("lifted", scrollY > 4), { passive: true });

  const date = d => new Date(d + "T12:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
  const label = r => r.session === "Sprint" ? `${r.name} Sprint` : r.name;

  async function get(url, kind) {
    const r = await fetch(url);
    if (r.ok) loaded.add(url);
    if (!r.ok) throw new Error(r.status === 404 ? "This race is not available" : `The server answered ${r.status}`);
    return r[kind]();
  }
  function wait(text) { view.innerHTML = `<div class="state" role="status"><div class="spin"></div><p>${esc(text)}</p></div>`; }
  function fail(e) {
    view.innerHTML = `<div class="state" role="alert"><p>${esc(e instanceof TypeError ? "Could not load this. Check your connection. Only races you have opened before work offline." : e.message)}</p><button class="fill">Try again</button></div>`;
    view.querySelector("button").onclick = route;
  }
  /** Change the page, with the browser's view transition where there is one. */
  function swap(change, card) {
    if (!document.startViewTransition || calm) return change();
    if (card) card.style.viewTransitionName = "race";
    const t = document.startViewTransition(change);
    t.ready.catch(() => {}); t.finished.catch(() => {});    // skipped when another one starts
    return t.updateCallbackDone;
  }

  // ── Race list ──
  function outline(points) {
    const xs = points.map(p => p[0]), ys = points.map(p => -p[1]);
    const x = Math.min(...xs), y = Math.min(...ys), w = Math.max(...xs) - x, h = Math.max(...ys) - y, m = Math.max(w, h) * 0.04;
    return `<svg viewBox="${x - m} ${y - m} ${w + 2 * m} ${h + 2 * m}" aria-hidden="true"><path pathLength="100" d="M${points.map((p, i) => `${xs[i]} ${ys[i]}`).join("L")}Z"/></svg>`;
  }
  function card(r, i, hero) {
    return `<a class="race ripple${hero ? " hero" : ""}" style="--i:${i}" href="#/race/${r.key}" data-key="${r.key}">
      <div><h2>${esc(label(r))}</h2><p>${esc(date(r.date))}<br>${esc(r.circuit)} · ${r.laps} laps</p>${hero ? '<span class="go">Watch the latest race</span>' : ""}</div>${outline(r.track)}</a>`;
  }
  function list() {
    const years = [...new Set(races.map(r => r.year))];
    season = season || years[0];
    const hero = races.find(r => r.session === "Race") || races[0];
    const shown = races.filter(r => r.year === season);
    view.innerHTML = `${card(hero, 0, true)}
      <div class="chips" role="group" aria-label="Season">${years.map(y => `<button data-year="${y}" aria-pressed="${y === season}">${y}</button>`).join("")}</div>
      <div class="races">${shown.map((r, i) => card(r, i)).join("")}</div>`;
    view.querySelector(".chips").onclick = e => {
      const y = Number(e.target.closest("button")?.dataset.year);
      if (!y || y === season) return;
      season = y;
      view.querySelectorAll(".chips button").forEach(b => b.setAttribute("aria-pressed", Number(b.dataset.year) === y));
      view.querySelector(".races").innerHTML = races.filter(r => r.year === y).map((r, i) => card(r, i)).join("");
    };
  }

  // ── Race page ──
  function race(r, data) {
    view.innerHTML = `<div class="tabs" role="tablist">
        ${[["replay", "Replay"], ["laps", "Lap chart"], ["tyres", "Tyres"]].map(([id, name], i) =>
          `<button role="tab" id="t-${id}" aria-controls="p-${id}" aria-selected="${!i}" tabindex="${i ? -1 : 0}">${name}</button>`).join("")}<i></i></div>
      <section class="panel" id="p-replay" role="tabpanel" aria-labelledby="t-replay"></section>
      <section class="panel chart" id="p-laps" role="tabpanel" aria-labelledby="t-laps" hidden></section>
      <section class="panel chart" id="p-tyres" role="tabpanel" aria-labelledby="t-tyres" hidden></section>`;
    player = R.mount(view.querySelector("#p-replay"), data, { autoplay: true, ripples: false, corners: r.corners || [] });
    const tabs = [...view.querySelectorAll("[role=tab]")], mark = view.querySelector(".tabs i");
    const slide = b => { mark.style.width = `${b.offsetWidth}px`; mark.style.transform = `translateX(${b.offsetLeft}px)`; };
    const build = { laps: () => lapChart(view.querySelector("#p-laps"), data), tyres: () => tyres(view.querySelector("#p-tyres"), data) };
    function open(b) {
      tabs.forEach(x => {
        const on = x === b;
        x.setAttribute("aria-selected", on); x.tabIndex = on ? 0 : -1;
        document.getElementById(x.getAttribute("aria-controls")).hidden = !on;
      });
      const id = b.id.slice(2);
      if (build[id]) build[id]();         // drawn again each time, so its animation plays
      if (id !== "replay") player.play(false);
      slide(b);
    }
    tabs.forEach((b, i) => {
      b.onclick = () => open(b);
      b.onkeydown = e => {
        const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
        if (!step) return;
        e.stopPropagation(); e.preventDefault();
        const n = tabs[(i + step + tabs.length) % tabs.length]; n.focus(); open(n);
      };
    });
    slide(tabs[0]);
    const resized = new ResizeObserver(() => slide(tabs.find(b => b.getAttribute("aria-selected") === "true")));
    resized.observe(view.querySelector(".tabs"));
  }

  /** Order at the end of the race: [driver index, ...], retired cars last. */
  function finish(data) {
    const place = data.drivers.map(() => 99);
    for (const [, k, p] of data.order) place[k] = p;
    return place.map((_, k) => k).sort((a, b) => (data.drivers[a].out != null) - (data.drivers[b].out != null)
      || (data.drivers[a].out != null ? data.drivers[b].out - data.drivers[a].out : place[a] - place[b]));
  }
  const lapsOf = d => d.laps.length ? d.laps[d.laps.length - 1][0] : 0;

  function lapChart(el, data) {
    const D = data.drivers, total = Math.max(...D.map(lapsOf)), rowsN = D.length;
    // Position at the start of each lap, and at the end of the race
    const place = D.map(() => 99), lines = D.map(() => []);
    const marks = D.flatMap((d, k) => [...d.laps.map(l => [l[1], k, l[0] - 1]), ...(d.out == null ? [[data.end, k, lapsOf(d)]] : [])]).sort((a, b) => a[0] - b[0]);
    let e = 0;
    for (const [t, k, lap] of marks) {
      while (e < data.order.length && data.order[e][0] <= Math.max(t, 0)) { place[data.order[e][1]] = data.order[e][2]; e++; }
      if (place[k] < 99) lines[k].push([lap, place[k]]);
    }
    const W = 1100, rh = 26, L = 56, Rr = 60, T = 12, H = T + rowsN * rh + 28;
    const x = lap => L + lap / total * (W - L - Rr), y = p => T + (p - 0.5) * rh;
    const step = total > 60 ? 10 : 5;
    let svg = "";
    for (let l = 0; l <= total; l += step) svg += `<line class="grid" x1="${x(l)}" x2="${x(l)}" y1="${T}" y2="${H - 28}"/><text x="${x(l)}" y="${H - 8}" text-anchor="middle">${l || "Grid"}</text>`;
    D.forEach((d, k) => {
      if (!lines[k].length) return;
      const pts = lines[k].map(([l, p]) => `${x(l).toFixed(1)},${y(p)}`).join(" "), [fl, fp] = lines[k][0], [ll, lp] = lines[k][lines[k].length - 1];
      svg += `<g class="d" data-k="${k}"><title>${esc(d.name)}: started P${fp}, ${d.out != null ? `out on lap ${lapsOf(d)}` : `finished P${lp}`}</title>
        <polyline pathLength="1" stroke="${esc(d.colour)}" points="${pts}"/><polyline class="hit" points="${pts}"/>
        <text x="${x(fl) - 10}" y="${y(fp) + 4}" text-anchor="end">${esc(d.code)}</text><text x="${x(ll) + 10}" y="${y(lp) + 4}">${esc(d.code)}</text></g>`;
    });
    el.innerHTML = `<h2>Position by lap</h2><p class="hint">Tap or hover over a line to pick out a driver.</p><div class="scroll"><svg class="lapchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Position of every driver on each lap">${svg}</svg></div>`;
    const chart = el.querySelector("svg");
    let held = null;
    const pick = k => {
      chart.classList.toggle("pick", k != null);
      chart.querySelectorAll("g.d").forEach(g => g.classList.toggle("on", g.dataset.k === k));
    };
    chart.onpointerover = e => { const g = e.target.closest("g.d"); if (e.pointerType === "mouse") pick(g ? g.dataset.k : held); };
    chart.onpointerleave = () => pick(held);
    chart.onclick = e => { const g = e.target.closest("g.d"); held = g && g.dataset.k !== held ? g.dataset.k : null; pick(held); };
  }

  function tyres(el, data) {
    const total = Math.max(...data.drivers.map(lapsOf)), used = new Set();
    const rows = finish(data).map((k, i) => {
      const d = data.drivers[k], n = lapsOf(d);
      const bars = d.stints.filter(s => s[0] <= n).map((s, j, all) => {
        const to = j + 1 < all.length ? all[j + 1][0] - 1 : n, count = to - s[0] + 1;
        used.add(s[1]);
        const name = R.TYRE_NAMES[s[1]] || "Unknown tyre";
        return count < 1 ? "" : `<span class="${s[1] === "W" || s[1] === "I" || s[1] === "S" ? "w" : ""}" style="--t:${R.TYRES[s[1]] || "#888"};--i:${i};left:${(s[0] - 1) / total * 100}%;width:${count / total * 100}%" title="${name}: laps ${s[0]} to ${to}${s[2] ? `, ${s[2]} laps old when fitted` : ""}">${count > total / 18 ? count : ""}</span>`;
      }).join("");
      return `<dt>${esc(d.code)}</dt><dd>${bars}</dd>`;
    }).join("");
    el.innerHTML = `<h2>Tyre strategy</h2><p class="hint">In finishing order. The number is the length of the stint in laps.</p><dl class="stints">${rows}</dl>
      <div class="legend">${Object.keys(R.TYRES).filter(c => used.has(c)).map(c => `<span><i style="--t:${R.TYRES[c]}"></i>${R.TYRE_NAMES[c]}</span>`).join("")}</div>`;
  }

  // ── Routing ──
  async function route() {
    const mine = ++turn, key = Number((location.hash.match(/^#\/race\/(\d+)$/) || [])[1]);
    const leaving = view.querySelector(`[data-key="${key}"]`);
    if (player) { player.destroy(); player = null; }
    try {
      if (!races) { wait("Loading races"); races = (await get("data/index.json", "json")).races; }
      if (mine !== turn) return;
      const r = key && races.find(x => x.key === key);
      if (key && !r) throw new Error("This race is not available");
      if (!r) {
        await swap(() => { head("Pit Wall", false); list(); });
        return;
      }
      season = r.year;
      // Wait for the page change itself: a saved race can load before the transition starts
      await swap(() => { head(`${label(r)} ${r.year}`, true); wait("Loading the race"); }, leaving);
      const data = await R.decode(await get(`data/${key}.bin`, "arrayBuffer"));
      if (mine === turn) race(r, data);
    } catch (e) {
      if (mine === turn) { head(key ? "Race" : "Pit Wall", !!key); fail(e); }
    }
  }
  function head(text, inside) {
    title.textContent = innerWidth < 600 ? text.replace("Grand Prix", "GP") : text;
    document.title = inside ? `${text} replay · Pit Wall` : "Pit Wall: F1 race replays";
    back.hidden = !inside;
    scrollTo(0, 0);
  }
  addEventListener("hashchange", () => { route(); title.focus({ preventScroll: true }); });
  route();
  if ("serviceWorker" in navigator) {
    // On the first visit the data arrives before the worker does: ask again, so it is saved for offline use
    if (!navigator.serviceWorker.controller) {
      navigator.serviceWorker.addEventListener("controllerchange", () => loaded.forEach(u => fetch(u).catch(() => {})), { once: true });
    }
    navigator.serviceWorker.register("sw.js").catch(() => {});
  }
})();

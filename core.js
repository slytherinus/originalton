"use strict";
/* Shared data + filter logic for every page design.
 * A design page provides containers (any subset): #filters, #updated, #alerts, #cinema-rows,
 * #nc-list, #hb-list, #ex-list, #exclusions, #held-back, and calls OV.start({render}).
 * render(rows, ctx) receives the filtered showings and helpers.
 */
window.OV = (() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const langName = (() => {
    try { const dn = new Intl.DisplayNames(["en"], { type: "language" }); return (c) => (c ? dn.of(c) : "Unknown"); }
    catch { return (c) => c || "Unknown"; }
  })();
  const TZ = "Europe/Berlin";
  const fmtDay = new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: TZ });
  const fmtDayShort = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: TZ });
  const fmtWd = new Intl.DateTimeFormat("en-GB", { weekday: "short", timeZone: TZ });
  const fmtDom = new Intl.DateTimeFormat("en-GB", { day: "numeric", timeZone: TZ });
  const fmtTime = new Intl.DateTimeFormat("de-DE", { hour: "2-digit", minute: "2-digit", timeZone: TZ });
  const fmtStamp = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: TZ });
  const dayFmt = new Intl.DateTimeFormat("sv-SE", { timeZone: TZ });
  const dayKey = (iso) => dayFmt.format(new Date(iso));
  const noon = (d) => new Date(d + "T12:00:00");

  const store = {
    get(k, d) { try { const v = localStorage.getItem("ovkino." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem("ovkino." + k, JSON.stringify(v)); } catch {} },
  };

  function km(a, b) {
    const r = Math.PI / 180, dLat = (b.lat - a.lat) * r, dLon = (b.lon - a.lon) * r;
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(dLon / 2) ** 2;
    return 12742 * Math.asin(Math.sqrt(h));
  }

  const FORMAT_ORDER = ["IMAX", "Dolby Cinema", "Dolby Atmos", "4DX", "ScreenX", "D-BOX", "V-MAX", "MXP", "iSense", "PLF", "3D", "HFR", "HDR"];
  const BOOK = {
    seats: ["Choose seats", "Opens the seat map for this showing"],
    showing: ["Book", "Opens the booking page for this showing"],
    film: ["Book", "Opens the film's page at the cinema"],
    cinema: ["Programme", "Opens the cinema's programme - pick the showing there"],
  };

  let DATA, CINEMAS = {}, origin, renderFn, root;
  const state = { date: "", film: "", lang: "", format: "", st: { original: true, dubbed: false, german: false }, germanFilms: false, sort: "time" };

  const isGermanLanguage = (s) => s.language === "de" || (!s.language && s.film && s.film.original_language === "de");

  const h = {
    $, esc, langName, fmtDay, fmtDayShort, fmtWd, fmtDom, fmtTime, fmtStamp, dayKey, noon,
    cinema: (s) => CINEMAS[s.cinema] || { name: s.cinema },
    dist: (s) => CINEMAS[s.cinema]?._km ?? 9999,
    kmText: (c) => (c && c._km != null ? Math.round(c._km) + " km" : ""),
    // data older than 4 h (e.g. UCI: only checkable from the home PC) -> say when it was checked
    checkedNote: (c) => (c && c.last_checked && Date.now() - new Date(c.last_checked) > 4 * 36e5
      ? "checked " + fmtStamp.format(new Date(c.last_checked)) : ""),
    time: (s) => fmtTime.format(new Date(s.start)),
    statusText(s) {
      if (s.status === "original") return h.langShort(s);
      if (s.status === "dubbed") return `Dubbed (${(s.dub_language || "").split("/").map(langName).join(", ")})`;
      return "German";
    },
    langShort(s) {
      if (s.status === "dubbed") return "Dub " + (s.dub_language || "").toUpperCase();
      if (s.status === "german") return "DE";
      const sub = /OmeU/i.test(s.raw_label) ? " + EN subs" : /OmU|OmdU|SUBS|Untertit/i.test(s.raw_label) ? " + subs" : "";
      return (s.language ? langName(s.language) : "Original") + sub;
    },
    statusBadge: (s, cls = "badge") => `<span class="${cls} st-${s.status}" title="${esc(s.raw_label)}">${esc(h.statusText(s))}</span>`,
    formatBadges: (s, cls = "fmt") => (s.formats || []).map((f) => `<span class="${cls}">${esc(f)}</span>`).join(""),
    book: (s) => BOOK[s.booking?.level] || BOOK.cinema,
    bookLink(s, cls = "book", label) {
      const [text, title] = h.book(s);
      return `<a class="${cls} lvl-${esc(s.booking?.level)}" href="${esc(s.booking?.url)}" target="_blank" rel="noopener" title="${esc(title)}">${esc(label || text)}</a>`;
    },
    poster(s, cls = "poster") {
      const p = s.poster;
      if (p && p.url) return `<img class="${cls}" src="${esc(p.url)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.replaceWith(OV.placeholderEl(this.dataset.t, this.className))" data-t="${esc(s.title)}">`;
      return h.placeholder(s.title, cls);
    },
    placeholder(title, cls = "poster") {
      return `<div class="${cls} ph" aria-hidden="true"><span>${esc(initials(title))}</span></div>`;
    },
    groupBy(rows, keyFn) {
      const m = new Map();
      for (const r of rows) { const k = keyFn(r); if (!m.has(k)) m.set(k, []); m.get(k).push(r); }
      return m;
    },
    origTitle: (s) => (s.film && s.film.original_title && s.film.original_title !== s.title ? s.film.original_title : ""),
    state, store,
    get DATA() { return DATA; }, get CINEMAS() { return CINEMAS; },
  };

  function initials(t) {
    return String(t || "?").replace(/\(.*?\)/g, "").split(/[\s:–-]+/).filter((w) => /^[\p{L}\d]/u.test(w)).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
  }
  function placeholderEl(title, cls) {
    const d = document.createElement("div");
    d.innerHTML = h.placeholder(title, (cls || "poster").replace(/\bph\b/, ""));
    return d.firstChild;
  }

  /* ---------- filters ---------- */
  function filterHtml() {
    return `
      <div class="f-days" role="group" aria-label="Date" id="f-days"></div>
      <div class="f-row">
        <label class="f-sel"><span>Film</span><select id="f-film"></select></label>
        <label class="f-sel"><span>Language</span><select id="f-lang"></select></label>
        <label class="f-sel"><span>Format</span><select id="f-format"></select></label>
        <label class="f-sel"><span>Sort</span><select id="f-sort"><option value="time">By time</option><option value="distance">By distance</option></select></label>
      </div>
      <div class="f-row f-checks">
        <label class="chk"><input type="checkbox" id="f-st-original"> Original</label>
        <label class="chk"><input type="checkbox" id="f-st-dubbed"> Dubbed (non-German)</label>
        <label class="chk"><input type="checkbox" id="f-st-german"> German</label>
        <label class="chk"><input type="checkbox" id="f-german-films"> German-language films</label>
      </div>
      <div class="f-row f-loc">
        <span class="f-origin">Distance from <strong id="origin-label"></strong></span>
        <button type="button" id="btn-geo">Use my location</button>
        <form id="pc-form"><input id="pc" inputmode="numeric" pattern="[0-9]{5}" maxlength="5" placeholder="Postcode" aria-label="Postcode"><button>Set</button></form>
      </div>`;
  }

  function fillSelect(sel, options, value) {
    sel.innerHTML = options.map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join("");
    sel.value = options.some(([v]) => v === value) ? value : "";
  }

  function upcoming() {
    const cutoff = Date.now() - 10 * 60e3;
    return DATA.showings.filter((s) => new Date(s.start).getTime() >= cutoff);
  }

  function buildFilters() {
    Object.assign(state, {
      date: store.get("date", ""), film: store.get("film", ""), lang: store.get("lang", ""), format: store.get("format", ""),
      germanFilms: store.get("germanFilms", false), sort: store.get("sort", "time"),
    });
    for (const k of ["original", "dubbed", "german"]) state.st[k] = store.get("st-" + k, k === "original");
    const all = upcoming();
    const days = [...new Set(all.map((s) => dayKey(s.start)))].sort();
    if (state.date && !days.includes(state.date)) state.date = "";
    const today = dayKey(new Date().toISOString());
    const tomorrow = dayKey(new Date(Date.now() + 864e5).toISOString());
    $("f-days").innerHTML = [["", "All", "days"], ...days.map((d) => [d, d === today ? "Today" : d === tomorrow ? "Tmrw" : fmtWd.format(noon(d)), fmtDom.format(noon(d))])]
      .map(([v, a, b]) => `<button type="button" data-day="${v}" aria-pressed="${v === state.date}"><span>${esc(a)}</span><b>${esc(b)}</b></button>`).join("");
    const films = [...new Set(all.map((s) => s.title))].sort((a, b) => a.localeCompare(b, "de"));
    fillSelect($("f-film"), [["", "All films"], ...films.map((f) => [f, f])], state.film);
    const langs = [...new Set(all.map((s) => s.language || "?"))].sort();
    fillSelect($("f-lang"), [["", "All languages"], ...langs.map((l) => [l, l === "?" ? "Unknown" : langName(l)])], state.lang);
    const fmts = FORMAT_ORDER.filter((f) => all.some((s) => (s.formats || []).includes(f)));
    fillSelect($("f-format"), [["", "Any format"], ...fmts.map((f) => [f, f])], state.format);
    $("f-sort").value = state.sort;
    for (const k of ["original", "dubbed", "german"]) $("f-st-" + k).checked = state.st[k];
    $("f-german-films").checked = state.germanFilms;
  }

  function readFilters() {
    state.film = $("f-film").value; state.lang = $("f-lang").value; state.format = $("f-format").value; state.sort = $("f-sort").value;
    for (const k of ["original", "dubbed", "german"]) state.st[k] = $("f-st-" + k).checked;
    state.germanFilms = $("f-german-films").checked;
    for (const k of ["date", "film", "lang", "format", "germanFilms", "sort"]) store.set(k, state[k]);
    for (const k in state.st) store.set("st-" + k, state.st[k]);
  }

  function filtered() {
    const f = state;
    return upcoming().filter((s) => {
      if (!f.st[s.status]) return false;
      if (f.date && dayKey(s.start) !== f.date) return false;
      if (f.film && s.title !== f.film) return false;
      if (f.lang && (s.language || "?") !== f.lang) return false;
      if (f.format && !(s.formats || []).includes(f.format)) return false;
      if (!f.germanFilms && s.status !== "german" && isGermanLanguage(s)) return false;
      return true;
    }).sort((a, b) => (f.sort === "distance" ? h.dist(a) - h.dist(b) : 0) || a.start.localeCompare(b.start) || h.dist(a) - h.dist(b));
  }

  function render() {
    for (const b of $("f-days").children) b.setAttribute("aria-pressed", String(b.dataset.day === state.date));
    renderFn(filtered(), h);
  }

  /* ---------- static parts ---------- */
  function renderInfo() {
    const set = (id, html) => { const el = $(id); if (el) el.innerHTML = html; };
    if ($("updated")) { $("updated").textContent = fmtStamp.format(new Date(DATA.generated_at)); $("updated").dateTime = DATA.generated_at; }
    if ($("home-name")) $("home-name").textContent = DATA.home.name;

    const alerts = [];
    const ageH = (Date.now() - new Date(DATA.generated_at)) / 36e5;
    if (ageH > 7) alerts.push(["bad", `Data is ${Math.round(ageH)} hours old - the updater may be failing.`]);
    if (!DATA.tmdb_enabled) alerts.push(["bad", "TMDB check was off for this run: non-German dubs labelled OV by the cinema may be listed as Original."]);
    for (const c of DATA.cinemas) {
      if (!c.ok) alerts.push(["bad", `${c.name}: last update failed (${c.error}). Showing data from ${c.last_checked ? fmtStamp.format(new Date(c.last_checked)) : "never"}.`]);
      for (const w of c.warnings || []) alerts.push(["", `${c.name}: ${w}`]);
      if (c.ok && !c.pc_expired && h.checkedNote(c)) alerts.push(["", `${c.name}: showtimes last ${h.checkedNote(c)}${c.origin === "pc" ? " (only checkable from the home PC; kept for up to 24 hours)" : ""}.`]);
    }
    set("alerts", alerts.map(([cls, t]) => `<div class="alert ${cls}">${esc(t)}</div>`).join(""));

    const byKm = DATA.cinemas.slice().sort((a, b) => a._km - b._km);
    set("cinema-rows", byKm.map((c) => {
      const n = c.counts || {};
      const listed = (n.original || 0) + (n.dubbed || 0) + (n.german || 0);
      const checked = c.last_checked ? fmtStamp.format(new Date(c.last_checked)) : "never";
      return `<tr><td><a href="${esc(c.website)}" target="_blank" rel="noopener">${esc(c.name)}</a></td>
        <td class="num">${Math.round(c._km)}</td><td class="num">${listed}</td><td class="num">${n.not_covered ?? "-"}</td>
        <td>${esc(c.source)}</td><td>${esc(checked)}${c.ok ? "" : ` <span class="err">(failed)</span>`}</td></tr>`;
    }).join(""));

    set("nc-list", byKm.filter((c) => (c.counts?.not_covered || 0) > 0)
      .map((c) => `<li><a href="${esc(c.website)}" target="_blank" rel="noopener">${esc(c.name)}</a> (${Math.round(c._km)} km): ${c.counts.not_covered} of ${c.counts.total} showings</li>`).join("") || "<li>None</li>");

    const hb = DATA.held_back || [];
    if ($("held-back")) $("held-back").hidden = !hb.length;
    const hbGroups = h.groupBy(hb, (x) => x.cinema + "|" + x.title);
    set("hb-list", [...hbGroups.values()].map((g) => {
      const x = g[0];
      const audio = x.audio.length ? x.audio.map(langName).join("/") : "a non-English language";
      return `<li><b>${esc(x.title)}</b> – ${esc(CINEMAS[x.cinema]?.name || x.cinema)}, ${g.length}×: labelled ${esc(x.raw_label.split(",").filter((t) => /^(OV|OMU|AUDIO_)/.test(t)).join(", ") || x.raw_label)}, audio ${esc(audio)}; no confident TMDB match, so it can't be verified that it isn't a dub.</li>`;
    }).join(""));

    const ex = DATA.tmdb_exclusions || [];
    if ($("exclusions")) $("exclusions").hidden = !ex.length;
    set("ex-list", ex.map((e) => `<li>${esc(e.title)} – ${esc(CINEMAS[e.cinema]?.name || e.cinema)}, ${esc(fmtStamp.format(new Date(e.start)))}: audio ${esc(e.audio.map(langName).join("/"))}; TMDB <a href="https://www.themoviedb.org/movie/${e.tmdb_id}" target="_blank" rel="noopener">${esc(e.tmdb_title)}</a> (${esc(e.tmdb_languages.map(langName).join(", "))})</li>`).join(""));
  }

  function setOrigin(o, label) {
    origin = o; $("origin-label").textContent = label; store.set("origin", { ...o, label });
    for (const c of DATA.cinemas) c._km = km(origin, c);
    renderInfo(); render();
  }

  async function geocodePostcode(pc) {
    const cache = store.get("pc-cache", {});
    if (cache[pc]) return cache[pc];
    const r = await fetch(`https://nominatim.openstreetmap.org/search?postalcode=${encodeURIComponent(pc)}&country=de&format=json&limit=1`);
    const j = await r.json();
    if (!j.length) throw new Error("not found");
    cache[pc] = { lat: +j[0].lat, lon: +j[0].lon }; store.set("pc-cache", cache);
    return cache[pc];
  }

  async function start(opts) {
    renderFn = opts.render;
    root = $("filters");
    root.innerHTML = filterHtml();
    try {
      DATA = await (await fetch(opts.data || "showtimes.json", { cache: "no-cache" })).json();
    } catch (e) {
      (opts.onError || ((m) => { document.body.insertAdjacentHTML("beforeend", `<p class="empty">${esc(m)}</p>`); }))(`Could not load showtimes.json (${e.message}).`);
      return;
    }
    CINEMAS = Object.fromEntries(DATA.cinemas.map((c) => [c.id, c]));
    buildFilters();
    const saved = store.get("origin", null);
    setOrigin(saved ? { lat: saved.lat, lon: saved.lon } : DATA.home, saved ? saved.label : DATA.home.name);

    $("f-days").addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-day]");
      if (!b) return;
      state.date = b.dataset.day; store.set("date", state.date); render();
    });
    for (const id of ["f-film", "f-lang", "f-format", "f-sort", "f-st-original", "f-st-dubbed", "f-st-german", "f-german-films"])
      $(id).addEventListener("change", () => { readFilters(); render(); });
    $("btn-geo").addEventListener("click", () => {
      if (!navigator.geolocation) return alert("Geolocation is not available in this browser.");
      navigator.geolocation.getCurrentPosition(
        (p) => setOrigin({ lat: p.coords.latitude, lon: p.coords.longitude }, "your location"),
        (e) => alert("Could not get your location: " + e.message), { maximumAge: 600000, timeout: 15000 });
    });
    $("pc-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const pc = $("pc").value.trim();
      if (!/^\d{5}$/.test(pc)) return alert("Please enter a 5-digit German postcode.");
      try { setOrigin(await geocodePostcode(pc), pc); } catch { alert("Postcode not found."); }
    });
  }

  return { start, placeholderEl, helpers: h };
})();

"""Website-vs-scrape audit for every cinema (run weekly by GitHub Actions, or by hand).

    python tools/audit.py                    # all enabled cinemas
    python tools/audit.py cinestar-dortmund  # some
    python tools/audit.py --json tools/out/audit.json

For each cinema the cinema's OWN website is opened in headless Chromium (robots.txt
respected, polite pace, no cookies accepted, nothing clicked except week navigation) and
what a visitor sees is compared with what our adapter extracted:

  cineweb    every showing: series heading + badges per time         (match: film/day/time)
  cinestar   every film page: group heading, version icons, language (match: session id)
  uci        programme page: the visible OV/OmU badge on every time  (match: booking id)
  cineprog   programme page: version icons per film entry            (match: film id)
  kinoprogramm (cinemas without a readable own source): the cinema's own website is
             scanned for OV markings next to film titles (film level - their sites have no
             common structure). Cineplex sites block automated browsers; their check is the
             filmstarts cross-check that runs with every scrape.

Problems (MISSED / EXTRA / GERMAN-CONFLICT / SITE-ONLY / SCRAPE-ONLY / UNREADABLE) go to stdout
and, with --json, to a file the GitHub workflow turns into issues.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from scraper.adapters import ADAPTERS  # noqa: E402
from scraper.http import Http, RobotsDisallowed  # noqa: E402
from scraper.labels import apply_title_tag, clean_title, version_from_text, version_from_title  # noqa: E402
from scraper.models import GERMAN, ORIGINAL  # noqa: E402
from scraper.run import load_config  # noqa: E402
from scraper.timeutil import now_berlin  # noqa: E402

PROBLEM_KINDS = {"MISSED", "EXTRA", "GERMAN-CONFLICT", "SITE-ONLY", "SCRAPE-ONLY", "UNREADABLE"}
# Wording that marks an original version on cinema websites (in addition to labels.version_from_text)
EXTRA_OV = re.compile(r"Original\s*\(\s*(?:mit\s+)?Untertitel(?:n)?\s*\)|\bOmU\b|\bOmeU\b|\bOmdU\b|\bOV\b|"
                      r"Originalversion|Originalfassung|original version", re.I)


def is_ov_text(text: str) -> bool:
    return bool(text) and (version_from_text(text) == ORIGINAL or bool(EXTRA_OV.search(text)))


def norm(t: str) -> str:
    return re.sub(r"\W+", " ", t or "").strip().casefold()


class Audit:
    def __init__(self, cinema: dict, http: Http, browser):
        self.c, self.http, self.browser = cinema, http, browser
        self.problems: list = []
        self.lines: list = []
        self.checked = 0

    def note(self, kind: str, text: str) -> None:
        line = f"  {kind:15s} {text}"
        self.lines.append(line)
        if kind in PROBLEM_KINDS:
            self.problems.append({"cinema": self.c["id"], "name": self.c["name"], "kind": kind, "detail": text})

    def page(self, url: str, wait_ms: int = 1500, ready: str | None = None):
        """Open url. ready = CSS selector to wait for (for sites whose trackers never let the
        network go idle); otherwise wait for network idle, at most 30 s."""
        self.http.check_allowed(url)              # robots.txt
        self.http._wait(urlsplit(url).netloc)     # polite pace, shared with the scraper's limiter
        pg = self.browser.new_page(locale="de-DE", user_agent=self.http.user_agent)
        pg.goto(url, wait_until="domcontentloaded", timeout=60000)
        try:
            if ready:
                pg.wait_for_selector(ready, timeout=30000)
            else:
                pg.wait_for_load_state("networkidle", timeout=30000)
        except Exception:
            pass                                  # judged by what is on the page
        pg.wait_for_timeout(wait_ms)
        return pg

    def scrape(self) -> list:
        raws, _ = ADAPTERS[self.c["adapter"]].fetch(self.http, self.c, now_berlin())
        for r in raws:
            apply_title_tag(r)
        return raws


# ---------------------------------------------------------------- cineweb -----
CINEWEB_JS = r"""() => {
  const out = [];
  for (const block of document.querySelectorAll('.movie-block')) {
    const title = (block.querySelector('.playtimes-sticky-title, h2, h3')?.textContent || '').trim();
    const heads = [...block.querySelectorAll('.playtimes-table-head__weekdays .weekday-head')].map(e => e.textContent.trim());
    let tbl = 0;
    for (const wrap of block.querySelectorAll('.playtimes-table-wrapper')) {
      tbl++;
      const series = [...wrap.querySelectorAll('.performance-attributes li')].map(e => e.textContent.trim()).filter(Boolean);
      wrap.querySelectorAll('tbody td').forEach((td, i) => {
        for (const btn of td.querySelectorAll('.playtime-button')) {
          const t = btn.querySelector('.playtime'); if (!t) continue;
          const badges = [...btn.querySelectorAll('span')].filter(s => s !== t).map(s => s.textContent.trim()).filter(Boolean);
          let day = heads[i % heads.length] || '';
          if (/^heute/i.test(day) && heads[(i % heads.length) + 1]) day = 'BEFORE ' + heads[(i % heads.length) + 1];
          out.push({title, day, time: t.textContent.trim(), series, badges, tbl});
        }
      });
    }
    for (const cal of block.querySelectorAll('.playtimes-calendar')) {
      const wrap = cal.closest('.playtimes-calendar-wrapper') || cal.parentElement;
      const series = [...wrap.querySelectorAll('.performance-attributes li')].map(e => e.textContent.trim()).filter(Boolean);
      for (const btn of cal.querySelectorAll('.playtime-button')) {
        const [day, time, ...badges] = [...btn.querySelectorAll('span')].map(s => s.textContent.trim()).filter(Boolean);
        if (day && /^\d{1,2}:\d{2}$/.test(time || '')) out.push({title, day, time, series, badges, tbl: 0});
      }
    }
  }
  return out;
}"""
CINEWEB_NEXT = r"""() => { let n = 0; for (const b of document.querySelectorAll('.playtimes-tables__pagination__next button:not([disabled])')) { b.click(); n++; } return n; }"""


def resolve_day(label: str, today: date) -> date | None:
    if label.lower().startswith("heute"):
        return today
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.", label)
    if not m:
        return None
    d, mo = int(m.group(1)), int(m.group(2))
    for y in (today.year, today.year + 1):
        cand = date(y, mo, d)
        if cand >= today - timedelta(days=1):
            return cand - timedelta(days=1) if label.startswith("BEFORE ") else cand
    return None


def audit_cineweb(a: Audit) -> None:
    base = a.c["params"]["base_url"].rstrip("/")
    raws = a.scrape()
    pool = {}
    for r in raws:
        pool.setdefault((norm(r.title), r.start.date(), r.start.strftime("%H:%M")), []).append(r)
    today = now_berlin().date()
    pg = a.page(base + "/programm")
    seen, site = set(), []
    for _ in range(3):
        for s in pg.evaluate(CINEWEB_JS):
            d = resolve_day(s["day"], today)
            key = (s["title"], d, s["time"], s["tbl"], tuple(s["series"]), tuple(s["badges"]))
            if d and key not in seen:
                seen.add(key)
                site.append(s | {"date": d})
        if not pg.evaluate(CINEWEB_NEXT):
            break
        pg.wait_for_timeout(2500)
    pg.close()
    site_keys = set()
    for s in sorted(site, key=lambda s: (s["date"], s["time"])):
        key = (norm(s["title"]), s["date"], s["time"])
        site_keys.add(key)
        labels = s["series"] + s["badges"]
        vis = next((x for x in labels if is_ov_text(x)), None) or (
            "title" if version_from_title(s["title"])[0] == ORIGINAL else None)
        lst = pool.get(key) or []
        r = next((x for x in lst if (x.version == ORIGINAL) == bool(vis)), lst[0] if lst else None)
        if r:
            lst.remove(r)
        where = f"{s['date']} {s['time']} {s['title']} [{'; '.join(labels) or '-'}]"
        a.checked += 1
        if r is None:
            a.note("SITE-ONLY", where)
        elif vis and r.version != ORIGINAL:
            a.note("MISSED", f"{where} -> scrape: {r.version} ({r.raw_label})")
        elif r.version == ORIGINAL and not vis:
            a.note("EXTRA", f"{where} -> scrape: original ({r.raw_label})")
    last = max((k[1] for k in site_keys), default=today)
    for key, lst in pool.items():
        for r in lst:
            if key in site_keys and r.version != ORIGINAL:
                a.note("info", f"{r.start:%Y-%m-%d %H:%M} {r.title}: 2nd showing at the same time, website draws one button")
            elif today <= key[1] <= last:
                a.note("SCRAPE-ONLY", f"{r.start:%Y-%m-%d %H:%M} {r.title} ({r.raw_label})")


# --------------------------------------------------------------- cinestar -----
CINESTAR_JS = r"""() => {
  const out = [];
  for (const g of document.querySelectorAll('.ShowtimeGroupView')) {
    const title = (g.querySelector('.group-title')?.textContent || '').trim();
    const icons = [...g.querySelectorAll('.group-icon img')].map(i => (i.getAttribute('alt') || '') + ' ' + (i.getAttribute('title') || '')).join(' | ');
    const langs = [...g.querySelectorAll('.group-icon img.lang-icon')].map(i => i.getAttribute('title') || '');
    for (const a of g.querySelectorAll('a.timeButton')) {
      const m = (a.getAttribute('href') || '').match(/movieSessionId=(\d+)/);
      out.push({session: m ? m[1] : null, time: a.querySelector('time')?.getAttribute('datetime') || '', title, icons, langs});
    }
  }
  return out;
}"""
GERMAN_NAMES = {"deutsch", "german"}


def audit_cinestar(a: Audit) -> None:
    from scraper.adapters import cinestar as cs
    raws = a.scrape()
    by_session = {}
    for r in raws:
        m = re.search(r"movieSessionId=(\d+)", r.booking_url or "")
        if m:
            by_session[m.group(1)] = r
    shows = a.http.get_json(f"{cs.BASE}/api/cinema/{a.c['params']['cinestar_id']}/show/")
    pages = sorted({m.get("detailLink") for m in shows if m.get("detailLink")})
    found, horizon = set(), now_berlin() + timedelta(days=14)
    for link in pages:
        try:
            pg = a.page(urljoin(cs.BASE, link), wait_ms=1500, ready="a.timeButton, .ShowtimeDayView")
            items = pg.evaluate(CINESTAR_JS)
            pg.close()
        except Exception as e:  # one page failing is not a mismatch; many would show as SCRAPE-ONLY
            a.note("info", f"could not read {link}: {type(e).__name__}")
            continue
        for it in items:
            sid = it["session"]
            if not sid or sid in found:
                continue
            found.add(sid)
            r = by_session.get(sid)
            text = f"{it['time'][:16]} {link.rsplit('/', 1)[-1]} [{it['title']}; {it['icons']}]"
            a.checked += 1
            if r is None:
                a.note("SITE-ONLY", text)
                continue
            vis = is_ov_text(it["title"]) or is_ov_text(it["icons"])
            site_langs = {x.strip().casefold() for x in it["langs"] if x.strip()}
            if vis and r.version != ORIGINAL:
                a.note("MISSED", f"{text} -> scrape: {r.version} ({r.raw_label})")
            elif r.version == ORIGINAL and not vis:
                a.note("EXTRA", f"{text} -> scrape: original ({r.raw_label})")
            elif r.version == GERMAN and site_langs and not site_langs <= GERMAN_NAMES:
                a.note("GERMAN-CONFLICT", f"{text} -> scrape says German, website language icon {sorted(site_langs)}")
    for sid, r in by_session.items():
        if sid not in found and now_berlin() <= r.start <= horizon and r.start.date() > now_berlin().date():
            a.note("SCRAPE-ONLY", f"{r.start:%Y-%m-%d %H:%M} {r.title} ({r.raw_label})")


# -------------------------------------------------------------------- uci -----
UCI_JS = r"""() => [...document.querySelectorAll('a[href*="buchung.uci-kinowelt.de/?perf_id="]')].map(a => ({
  url: a.href, sub: [...a.querySelectorAll('.performance-badge__subtext')].map(s => s.textContent.trim()).join(' '),
  time: a.getAttribute('data-date') + ' ' + a.getAttribute('data-time')}))"""


def audit_uci(a: Audit) -> None:
    raws = a.scrape()
    by_url = {r.booking_url: r for r in raws}
    p = a.c["params"]
    pg = a.page(f"https://www.uci-kinowelt.de/kinoprogramm/{p['slug']}/{p['site_id']}", wait_ms=2500)
    items = pg.evaluate(UCI_JS)
    pg.close()
    seen = set()
    for it in items:
        if it["url"] in seen:
            continue
        seen.add(it["url"])
        r = by_url.get(it["url"])
        a.checked += 1
        if r is None:
            a.note("SITE-ONLY", f"{it['time']} {it['url']}")
            continue
        vis = is_ov_text(it["sub"])
        where = f"{r.start:%Y-%m-%d %H:%M} {r.title} [badge: {it['sub'] or '-'}]"
        if vis and r.version != ORIGINAL:
            a.note("MISSED", f"{where} -> scrape: {r.version}")
        elif r.version == ORIGINAL and not vis:
            a.note("EXTRA", f"{where} -> scrape: original ({r.raw_label})")
    for url, r in by_url.items():
        if url not in seen:
            a.note("SCRAPE-ONLY", f"{r.start:%Y-%m-%d %H:%M} {r.title} ({r.raw_label})")


# --------------------------------------------------------------- cineprog -----
CINEPROG_JS = r"""() => [...document.querySelectorAll('article.movie-box, article.movie-box-list')].map(b => ({
  href: b.querySelector('a[href*="/detail/"]')?.getAttribute('href') || '',
  title: (b.querySelector('[itemprop=name], h3')?.textContent || '').trim(),
  icons: [...b.querySelectorAll('.movie-tec-icon')].map(e => e.textContent.trim()),
  series: (b.querySelector('.movie-series-box')?.textContent || '').trim()}))"""


def audit_cineprog(a: Audit) -> None:
    raws = a.scrape()
    by_film = {}
    for r in raws:
        m = re.search(r"/p_(\d+)\.jpg", r.poster_url or "")
        if m:
            by_film.setdefault(m.group(1), []).append(r)
    base = a.c["params"]["base_url"].rstrip("/")
    pg = a.page(base + "/programm?filter=all", wait_ms=2500)
    boxes = pg.evaluate(CINEPROG_JS)
    pg.close()
    seen = set()
    for b in boxes:
        m = re.search(r"/detail/(\d+)", b["href"])
        if not m or m.group(1) in seen:
            continue
        fid = m.group(1)
        seen.add(fid)
        vis = any(is_ov_text(x) for x in b["icons"] + [b["series"]]) or version_from_title(b["title"])[0] == ORIGINAL
        rs = by_film.get(fid, [])
        a.checked += 1
        where = f"{b['title']} [icons: {', '.join(b['icons']) or '-'}; {b['series'] or '-'}] ({len(rs)} showings)"
        if not rs:
            a.note("info", f"{where}: on the website, no upcoming showings in the data")
        elif vis and any(r.version != ORIGINAL for r in rs):
            a.note("MISSED", f"{where} -> scrape: {sorted({str(r.version) for r in rs})}")
        elif not vis and any(r.version == ORIGINAL for r in rs):
            a.note("EXTRA", f"{where} -> scrape: original")
    today = now_berlin().date()
    for fid, rs in by_film.items():
        upcoming = [r for r in rs if r.start.date() >= today]
        if fid not in seen and upcoming:
            a.note("SCRAPE-ONLY", f"film {fid} {upcoming[0].title}: {len(upcoming)} showings, not on the programme page")


# ------------------------------------------------- kinoprogramm (own site) -----
def audit_own_site(a: Audit) -> None:
    """Film-level: which films does the cinema's own site mark as OV? Compare with ours."""
    if a.c["params"].get("filmstarts_theater"):
        a.note("info", "Cineplex: website blocks automated browsers; checked by the filmstarts cross-check on every scrape")
        return
    raws = [r for r in a.scrape() if r.start >= now_berlin()]
    titles = {norm(clean_title(r.title)): r.title for r in raws}
    ours_ov = {norm(clean_title(r.title)) for r in raws if r.version == ORIGINAL}
    url = a.c.get("audit_url") or a.c["website"]
    try:
        pg = a.page(url, wait_ms=2500)
    except RobotsDisallowed as e:
        a.note("info", f"own website not checked: {e}")
        return
    except Exception as e:
        a.note("UNREADABLE", f"own website {url}: {type(e).__name__}: {str(e)[:120]}")
        return
    texts = [pg.inner_text("body")]
    # one level down: the programme page, if the start page links to one
    links = pg.eval_on_selector_all("a[href]", "as => as.map(a => [a.textContent.trim(), a.href])")
    pg.close()
    prog = [h for t, h in links if re.search(r"programm|spielplan|kinoprogramm|filme|tickets", f"{t} {h}", re.I)
            and urlsplit(h).netloc == urlsplit(url).netloc][:2]
    for h in prog:
        try:
            p2 = a.page(h, wait_ms=2000)
            texts.append(p2.inner_text("body"))
            p2.close()
        except Exception:
            pass
    lines = [ln.strip() for t in texts for ln in t.splitlines() if ln.strip()]
    # Only a marking in the SAME short line as the title counts ("Das Drama (OmU)", "OMU: MARSUPILAMI",
    # "Dune (OV)"): menus ("Originalversion" as a category filter) and descriptions ("Originalfassung
    # mit deutschem Voiceover") next to a title proved too noisy (audit 2026-12-08).
    site_ov, mentioned = {}, set()
    for ln in lines:
        if len(ln) > 120:
            continue
        nl, cl = norm(ln), norm(clean_title(ln))
        hits = {nt for nt in titles if len(nt) > 3 and (nt in nl or (len(cl) > 3 and nt.startswith(cl)))}
        mentioned |= hits
        if hits and (is_ov_text(ln) or version_from_title(ln)[0] == ORIGINAL):
            for nt in hits:
                site_ov.setdefault(nt, ln)
    a.checked += len(titles)
    src = "kinoprogramm.com" if a.c["adapter"] == "kinoprogramm" else "the scrape"
    for nt in sorted(set(site_ov) - ours_ov):
        a.note("MISSED", f"{titles[nt]}: the cinema's website shows \"{site_ov[nt]}\"; no original showing in {src}")
    for nt in sorted(ours_ov - set(site_ov)):
        # info only: several cinemas state the language in the description, not next to the title
        where = "the cinema's website lists it without a marking next to the title" if nt in mentioned \
            else "film not found on the cinema's start/programme page"
        a.note("info", f"{titles[nt]}: original per {src}; {where}")
    if not mentioned and titles:
        a.note("info", "none of the films appear on the start/programme page - website not comparable")


READERS = {"cineweb": audit_cineweb, "cinestar": audit_cinestar, "uci": audit_uci,
           "cineprog": audit_cineprog, "kinoprogramm": audit_own_site,
           "tribe_events": audit_own_site, "ufc": audit_own_site, "wp_theatre": audit_own_site}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--json", help="write problems to this file")
    ap.add_argument("--origin", choices=("any", "cloud", "pc"), default="any",
                    help="cloud: skip pc_only cinemas (their sites block cloud servers); pc: only those")
    args = ap.parse_args()
    settings, cinemas, _ = load_config()
    http = Http(settings["http"]["user_agent"], settings["http"]["min_interval_seconds"], settings["http"]["timeout_seconds"])
    selected = [c for c in cinemas if c.get("enabled", True) and (not args.ids or c["id"] in args.ids)
                and (args.origin == "any" or bool(c.get("pc_only")) == (args.origin == "pc"))]
    problems, summary = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for c in selected:
            a = Audit(c, http, browser)
            t0 = time.monotonic()
            try:
                READERS[c["adapter"]](a)
            except Exception as e:
                a.note("UNREADABLE", f"audit failed: {type(e).__name__}: {str(e)[:200]}")
            print(f"\n=== {c['name']} ({c['adapter']}): {a.checked} checked, {len(a.problems)} problem(s), "
                  f"{time.monotonic() - t0:.0f}s")
            for ln in a.lines:
                print(ln)
            problems += a.problems
            summary.append({"cinema": c["id"], "checked": a.checked, "problems": len(a.problems)})
        browser.close()
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps({"generated_at": now_berlin().isoformat(timespec="minutes"),
                                               "summary": summary, "problems": problems},
                                              ensure_ascii=False, indent=1), "utf-8")
    print(f"\nTOTAL: {len(problems)} problem(s) in {sum(1 for s in summary if s['problems'])} cinema(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

# Originalton

**https://slytherinus.github.io/originalton/** – cinema showings in **original version** (OV / OmU / OmeU …) within 70 km of Meschede, plus
UCI Ruhr Park. Updated every 3 hours from two sides – GitHub Actions in the cloud and a hidden job on the
home PC – and served as a static page via GitHub Pages.

The page only states what is certain:

| Shown as | Only when |
|---|---|
| **Original** | the cinema (or its listing source) labels the showing explicitly: a badge such as "OV"/"OmU", a series heading such as "Cinema Original Soundtrack", a title suffix "(OmU)", or wording like "Original version" |
| **German** | a verified German-language label, or a written confirmation in `config/confirmations.toml` |
| **not covered** | everything else – no guessing |

Also:

- **Voice-over:** a showing with a voice-over (German or otherwise) is never listed as Original.
- **Descriptions:** a clear version statement in the cinema's **own** description counts as a label,
  e.g. "Deutsch und Türkisch mit deutschen Untertiteln" (Original) or "deutsche Fassung" (German).
  Only clear statements count, never prose. A statement next to one date in a date list, or in a
  programme of several films, is not applied. Neither is a film-level text when only some of that
  film's showings carry their own label. Every such case is listed in the run log
  (`DESCRIPTION`, `VOICE-OVER`, `DESCRIPTION-UNSURE`).
- **The cinema's own website beats kinoprogramm.com.** Where a cinema's site is machine-readable, it is the source.

TMDB is used for posters and for one **removal** rule: an "OV" showing whose audio language is
not an original language of the film is a dub (e.g. a Ukrainian dub labelled "OV") and is moved
out of Original. If a non-English OV showing can't be matched to TMDB with certainty, it is
held back and listed on the page instead of being shown as Original.

## How it works

```
config/cinemas.toml        52 cinemas: which adapter, which source, coordinates
config/confirmations.toml  written confirmations / your own rules ("unmarked = German")
scraper/adapters/          one module per source platform
    cinestar.py              CineStar JSON API (Dortmund, Hagen, Siegen)
    cineweb.py               cineweb-based cinema sites (Schauburg, Cineworld Lünen, …)
    uci.py                   UCI programme pages (Paderborn, Ruhr Park)
    cineprog.py              cineprog-based sites (Kinorama Unna, JAC Attendorn)
    tribe_events.py          WordPress events feed (Kino Babylon / Pelmke Hagen)
    wp_theatre.py            "Theater for WordPress" programme (bambi Gütersloh)
    ufc.py                   Uni-Film-Club Dortmund
    kinoprogramm.py          kinoprogramm.com (all others), Cineplex cross-checked with filmstarts.de
    sweetsixteen.py          sweetSixteen's own film facts, laid over its kinoprogramm.com showtimes
scraper/classify.py        the certainty rules above
scraper/run.py             runs everything -> docs/showtimes.json
scraper/merge.py           per-cinema merge of home-PC and cloud results
docs/                      the website (index.html, core.js) – reads showtimes.json
tools/audit.py             weekly website-vs-scrape comparison
tools/alerts.py            opens GitHub issues when something is wrong
tools/publish.py           merges one run into the live site (gh-pages) and pushes it
tools/pc_job.py            the home-PC job (Task Scheduler "Originalton update")
.github/workflows/         scrape.yml (every 3 h), audit.yml (weekly)
```

## Run it locally

Needs Python 3.11+.

```powershell
pip install -r requirements.txt
$env:TMDB_API_KEY = "<your key>"          # only in this terminal; never put it in a file
python -m scraper.run                      # all cinemas -> docs/showtimes.json
python -m scraper.run --only schauburg-dortmund
python -m http.server 8765 --directory docs   # then open http://127.0.0.1:8765
python -m unittest                         # tests (some need tests/fixtures/, which stay local)
```

Audit (needs a headless browser):

```powershell
pip install -r requirements-audit.txt
python -m playwright install chromium
python tools/audit.py                      # all cinemas, or give cinema ids
python tools/check_booking_links.py        # where booking links land (read-only, never picks seats)
```

## Adding a cinema

1. Find the cinema on its own website and on kinoprogramm.com.
2. Add a `[[cinema]]` block to `config/cinemas.toml` (copy a similar one). If its website runs on a
   platform that already has an adapter (CineStar, cineweb, UCI, cineprog), use that adapter –
   own sources are more reliable than kinoprogramm.com.
3. `python -m scraper.run --only <id>` and `python tools/audit.py <id>`: the audit must show 0 problems.

## Confirmations ("unmarked = German")

A showing without a label is *not covered* unless `config/confirmations.toml` says otherwise for
that cinema – either a cinema's written answer (`decided_by = "cinema"`, keep the mail) or your own
rule (`decided_by = "user"`, e.g. the Cineplex rule: Cineplex marks every OV as "OV <language>").
With `requires_crosscheck = true` the rule only runs when kinoprogramm.com's OV markings agree
with filmstarts.de in that same scrape; otherwise the showings fall back to *not covered* and an
issue is opened.

## Home PC + cloud

Some sources block cloud servers (UCI always; the filmstarts cross-check for Cineplex often). So two
updaters publish to the same site, and **each cinema uses its freshest successful scrape** from
either side (`scraper/merge.py`):

- **Cloud** (`scrape.yml`, every 3 h): all cinemas except UCI. Keeps the site fresh when the PC is off.
- **Home PC** (`tools/pc_job.py`, Task Scheduler task *Originalton update*, every 3 h): all cinemas.
  Runs hidden, only while you're logged in, catches up after sleep, never wakes the PC.
  Log: `%LOCALAPPDATA%\Originalton\pc_job.log`. Needs the user environment variable `TMDB_API_KEY`
  and the GitHub CLI login (`gh auth login`).
- UCI data (and full Cineplex data) stays on the site for **24 hours** after the last PC scrape, with
  the check time shown; after that those cinemas are "not covered" until the PC runs again.
- A Cineplex result from the cloud whose cross-check didn't pass is used only if there is no PC
  result from the last 24 hours.

## Alerts – you only hear from it when something is wrong

GitHub opens an issue (and mails you) when:

- a cinema returns 0 showings,
- a cinema has had no successful scrape from either side for 5 hours (sources that only block the
  cloud never alert; UCI only counts while the PC is running),
- the home PC hasn't published for 48 hours,
- TMDB lookups fail (e.g. the API key expired),
- the Cineplex safeguard trips (disagreement / lost version info; "filmstarts unavailable" only after 12 h),
- the weekly audit finds a mismatch between a cinema's website and the scrape, or can't read a website.

While an issue is open, the same problem is not reported again. Close it once fixed.
Where the audit can't look: Cineplex websites block automated browsers (they're covered by the
filmstarts cross-check on every scrape instead); some small cinemas' sites are unreadable or forbid
robots – see the last audit report (Actions → audit → artifact `audit-report`).

## Data sources & etiquette

Requests use the user agent in `config/settings.toml`, respect robots.txt, wait at least 2 s
between requests to the same host and never bypass bot protection. Film data and posters:
[TMDB](https://www.themoviedb.org) – *This product uses the TMDB API but is not endorsed or
certified by TMDB.* Showtimes belong to the cinemas; always check the cinema's own page before buying.

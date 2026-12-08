"""kinoprogramm.com cinema page - for cinemas whose own site cannot be read (Cineplex).

Each film block has day sections; each day has version groups:
    <div data-kino-week-version="originalfassung"> ... times ... </div>
    <div data-kino-week-version="original-mit-untertiteln"> ... </div>
    <div data-kino-week-version="deutsch"> ... </div>

IMPORTANT: "deutsch" is kinoprogramm's DEFAULT key (it is used even for cinemas whose data
has no language field at all, verified 2026-12-07), so it is treated as "no info".
Only the original-version keys count as labels.

For Cineplex cinemas the OV labels are additionally cross-checked against filmstarts.de
(which carries Cineplex's own flag for ~2 days): a showing is dropped when filmstarts has
data for that day and does not confirm it as an original version.
"""
from __future__ import annotations

import html as htmllib
import re
from datetime import datetime, timedelta

from ..labels import apply_site_facts, apply_title_tag, clean_title, formats_from_tokens
from ..models import BOOKING_CINEMA, BOOKING_SHOWING, ORIGINAL, RawShowing
from ..timeutil import berlin
from . import filmstarts, sweetsixteen

OWN_FACTS = {"sweetsixteen": sweetsixteen.fetch_facts}   # params.own_facts -> reader of the cinema's own film facts

SOURCE = "kinoprogramm.com"
BASE = "https://www.kinoprogramm.com"

FILM_SPLIT = '<article class="kino-week-film'
TITLE_RE = re.compile(r'font-semibold leading-tight[^>]*>([^<]+)</a>')
DAY_RE = re.compile(r'(?s)data-kino-week-day="(\d{4}-\d{2}-\d{2})"(.*?)</section>')
VERSION_RE = re.compile(r'(?s)data-kino-week-version="([^"]*)">(.*?)</div>')
LABEL_RE = re.compile(r'<p[^>]*>([^<]+)</p>')
TIME_RE = re.compile(r'kino-week-time">(\d{2}:\d{2})<')

POSTER_RE = re.compile(r'<img[^>]+src="(/media/images/poster/[^"]+)"')
ORIGINAL_KEYS = ("original-mit-englischen-untertiteln", "original-mit-deutschen-untertiteln",
                 "original-mit-untertiteln", "originalfassung", "omu", "ov")
OTHER_KEYS = ("deutsch",)


def _format_tokens(key: str, label: str) -> list:
    """Version keys carry formats as a suffix, e.g. 'deutschmxp-3d' -> ['mxp', '3d']."""
    for base in ORIGINAL_KEYS + OTHER_KEYS:
        if key.startswith(base):
            return [t for t in key[len(base):].split("-") if t] + [label]
    return [label]


def parse(page: str, cinema_id: str, booking_fallback: str) -> list:
    out, seen = [], set()
    for block in page.split(FILM_SPLIT)[1:]:
        tm = TITLE_RE.search(block)
        if not tm:
            continue
        title = htmllib.unescape(tm.group(1)).strip()
        pm = POSTER_RE.search(block)
        poster = BASE + pm.group(1) if pm else None
        for day in DAY_RE.finditer(block):
            date = day.group(1)
            for v in VERSION_RE.finditer(day.group(2)):
                key = v.group(1)
                label_m = LABEL_RE.search(v.group(2))
                label = htmllib.unescape(label_m.group(1)).strip() if label_m else key
                version = ORIGINAL if key.startswith(ORIGINAL_KEYS) else None
                for t in TIME_RE.finditer(v.group(2)):
                    if (title, date, t.group(1), key) in seen:
                        continue
                    seen.add((title, date, t.group(1), key))
                    local = datetime.strptime(f"{date} {t.group(1)}", "%Y-%m-%d %H:%M")
                    out.append(RawShowing(
                        cinema_id=cinema_id, title=title, start=berlin(local),
                        raw_label=label if version else f"{label} (kinoprogramm default, not a label)",
                        version=version, label_source=SOURCE, booking_url=booking_fallback,
                        booking_level=BOOKING_CINEMA, formats=formats_from_tokens(_format_tokens(key, label)),
                        poster_url=poster,
                        # a visible label group means the listing distinguishes versions at all
                        extra={"kp_labelled": label_m is not None},
                    ))
    return out


def crosscheck(showings: list, fs_times: list) -> tuple:
    """Apply the filmstarts veto. Returns (kept showings, notes)."""
    notes = []
    covered_days = {f.start.date() for f in fs_times}
    fs_orig: dict = {}
    for f in fs_times:
        if f.is_original:
            fs_orig.setdefault(f.start, []).append(f)
    kept = []
    for s in showings:
        if s.version != ORIGINAL or s.start.date() not in covered_days:
            if s.version == ORIGINAL:
                s.extra["crosscheck"] = "no filmstarts data for this day"
            kept.append(s)
            continue
        matches = fs_orig.get(s.start)
        if matches:
            s.extra["crosscheck"] = "confirmed by filmstarts (Cineplex flag)"
            # Only borrow the deep booking link and formats when the match is unambiguous.
            if len(matches) == 1:
                m = matches[0]
                if m.booking_url:
                    # Cineplex checkout of this showing; behind a Cloudflare check for automated
                    # browsers, so the seat map could not be verified -> "showing" level.
                    s.booking_url, s.booking_level = m.booking_url, BOOKING_SHOWING
                s.formats = formats_from_tokens(list(s.formats) + list(m.experiences))
            kept.append(s)
        else:
            notes.append(f"dropped {s.title} {s.start:%Y-%m-%d %H:%M}: kinoprogramm says original, "
                         f"filmstarts (Cineplex flag) does not")
    kp_orig_count = {}
    for s in showings:
        if s.version == ORIGINAL:
            kp_orig_count[s.start] = kp_orig_count.get(s.start, 0) + 1
    for start, fl in fs_orig.items():
        if len(fl) > kp_orig_count.get(start, 0):
            notes.append(f"filmstarts flags an original version at {start:%Y-%m-%d %H:%M} "
                         f"that kinoprogramm does not - not added")
            # we can't tell which unlabelled showing at that time it is: none may become German
            for s in kept:
                if s.start == start and s.version != ORIGINAL:
                    s.extra["not_german"] = True
    return kept, notes


def _key(title: str) -> str:
    return re.sub(r"\W+", " ", clean_title(title)).strip().casefold()


DISAGREE = ("dropped ", "filmstarts flags an original")


def german_rule_gate(showings: list, notes: list, filmstarts_ok: bool) -> str | None:
    """Why the Cineplex 'unmarked = German' rule must NOT run this time (None = it may run).

    It needs proof that kinoprogramm carries Cineplex's OV markings for this cinema: a listing
    with version label groups, a working filmstarts cross-check, and no disagreement with it."""
    if not filmstarts_ok:
        return "filmstarts cross-check unavailable"
    if not any(s.extra.get("kp_labelled") for s in showings):
        return "kinoprogramm.com has no version info for this cinema"
    if any(n.startswith(DISAGREE) for n in notes):
        return "kinoprogramm.com and filmstarts disagree on OV this run"
    return None


def fetch(http, cinema: dict, now) -> tuple:
    p = cinema["params"]
    page = http.get_text(BASE + p["path"])
    showings = parse(page, cinema["id"], p.get("booking_fallback", cinema["website"]))
    notes = []
    # Past showings first: filmstarts no longer lists them, which would look like a disagreement.
    showings = [s for s in showings if s.start >= now]
    if p.get("max_days"):
        limit = now + timedelta(days=int(p["max_days"]))
        showings = [s for s in showings if s.start <= limit]
    for s in showings:          # title tags count as labels - and must face the cross-check too
        apply_title_tag(s)
    if p.get("own_facts"):      # the cinema's own website beats kinoprogramm.com (2026-12-08)
        try:
            facts = OWN_FACTS[p["own_facts"]](http, cinema["website"])
            by_title = {}
            for s in showings:
                by_title.setdefault(_key(s.title), []).append(s)
            for title, text in facts.items():
                if _key(title) in by_title:
                    apply_site_facts(by_title[_key(title)], text, "cinema website")
        except Exception as e:
            notes.append(f"cinema's own website not readable ({type(e).__name__}); kinoprogramm.com labels used")
    if p.get("filmstarts_theater"):
        fs_ok = True
        try:
            fs = [f for f in filmstarts.fetch(http, p["filmstarts_theater"]) if f.start >= now]
        except Exception as e:  # cross-check source down: keep labels, say so
            notes.append(f"filmstarts cross-check unavailable ({e}); OV labels not cross-checked")
            fs, fs_ok = [], False
        showings, cc_notes = crosscheck(showings, fs)
        notes += cc_notes
        blocked = german_rule_gate(showings, cc_notes, fs_ok and bool(fs))
        for s in showings:
            s.extra["crosscheck_ok"] = blocked is None
        if blocked:
            notes.append(f"'unmarked = German' rule not applied: {blocked}")
    return showings, notes

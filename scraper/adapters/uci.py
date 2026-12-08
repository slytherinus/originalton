"""UCI Kinowelt cinema programme page (server-rendered HTML).

    https://www.uci-kinowelt.de/kinoprogramm/<slug>/<site_id>

Every showtime is a booking link carrying the cinema's own version tokens:
    <a href="https://buchung.uci-kinowelt.de/?perf_id=...&site_id=71"
       data-version="omu|2d|465" data-date="20261208" data-time="19:45"
       data-tracking-film-id="413041" data-tracking-auditorium="Kino 3">
Version tokens: "ov" / "omu" are explicit labels (the page legend: "Filmvorstellung in
Originalsprache [mit Untertiteln]"). There is NO German token - unlabelled showings are
"no info" unless a written confirmation exists. Format tokens: imax, isens (iSense), 3d;
numeric tokens are series badges (GRETA app, Infinity Vision, ...) and are ignored.
"""
from __future__ import annotations

import html as htmllib
import re
from datetime import datetime

from ..labels import formats_from_tokens
from ..models import BOOKING_SHOWING, ORIGINAL, RawShowing
from ..timeutil import berlin

SOURCE = "cinema website (UCI)"
BASE = "https://www.uci-kinowelt.de"

PERF_RE = re.compile(
    r'<a href="(https://buchung\.uci-kinowelt\.de/\?perf_id=[^"]+)"[^>]*?'
    r'data-time="(\d{2}:\d{2})"\s+data-date="(\d{8})"\s+data-version="([^"]*)"'
    r'(?:(?!</a>).)*?data-tracking-film-id="(\d+)"', re.S)
POSTER_RE = re.compile(
    r'id="poster_(\d+)"[^>]*?data-film-title="([^"]*)"(?:(?!posterline-box__content).)*?'
    r'<img[^>]+src="([^"]+)"', re.S)
LABELS = {"ov": "OV", "omu": "OmU", "omeu": "OmeU", "omdu": "OmdU"}


def parse(page: str, cinema_id: str) -> list:
    films = {}
    for m in POSTER_RE.finditer(page):
        src = m.group(3)
        films[m.group(1)] = (htmllib.unescape(m.group(2)).strip(), BASE + src if src.startswith("/") else src)
    out, seen = [], set()
    for m in PERF_RE.finditer(page):
        url = htmllib.unescape(m.group(1))
        if url in seen:
            continue
        seen.add(url)
        tokens = [t for t in m.group(4).split("|") if t]
        film_id = m.group(5)
        title, poster = films.get(film_id, (None, None))
        if not title:
            continue
        labels = [LABELS[t] for t in tokens if t in LABELS]
        local = datetime.strptime(f"{m.group(3)} {m.group(2)}", "%Y%m%d %H:%M")
        out.append(RawShowing(
            cinema_id=cinema_id, title=title, start=berlin(local),
            raw_label="|".join(tokens), version=ORIGINAL if labels else None, label_source=SOURCE,
            # buchung.uci-kinowelt.de with perf_id: the booking flow of exactly this showing
            booking_url=url, booking_level=BOOKING_SHOWING,
            formats=formats_from_tokens(tokens), poster_url=poster,
        ))
    return out


def fetch(http, cinema: dict, now) -> tuple:
    p = cinema["params"]
    page = http.get_text(f"{BASE}/kinoprogramm/{p['slug']}/{p['site_id']}")
    showings = parse(page, cinema["id"])
    notes = [] if showings else ["UCI page parsed to 0 showings"]
    return showings, notes

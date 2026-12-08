"""Uni-Film-Club Dortmund: semester programme on ufc.tu-dortmund.de (server-rendered).

    <a href='/vorstellung/2334-Das+Drama+%28OmU%29'> <img src='images/movies/2196/images.medium.jpg'>
      <div class='movie-card-desc'><h4>Das Drama (OmU)</h4>Mo. 14. Dezember, 20:15 Uhr</div></a>

Version labels are written into the title "(OmU)" (labels.apply_title_tag). The date has no
year: it is the next occurrence of that day/month not more than ~2 months in the past
(the page lists the whole semester, past screenings included).
(Audit 2026-12-08: kinoprogramm.com listed "Das Drama" without its OmU label.)
"""
from __future__ import annotations

import html as htmllib
import re
from datetime import datetime, timedelta
from urllib.parse import urljoin

from ..labels import apply_description, apply_title_tag
from ..models import BOOKING_FILM, RawShowing
from ..timeutil import berlin

SOURCE = "cinema website (Uni-Film-Club)"
CARD_RE = re.compile(r"<a href='(/vorstellung/[^']+)'[^>]*>\s*<img src='([^']+)'.*?<h4>(.*?)</h4>\s*"
                     r"[A-Za-z]{2}\.\s*(\d{1,2})\.\s*([A-Za-zäÄ]+),\s*(\d{1,2}):(\d{2})\s*Uhr", re.S)
MONTHS = {m: i for i, m in enumerate(["januar", "februar", "märz", "april", "mai", "juni", "juli", "august",
                                       "september", "oktober", "november", "dezember"], 1)}


def parse(page: str, cinema_id: str, base_url: str, today) -> list:
    out = []
    for href, img, title, day, month, hh, mm in CARD_RE.findall(page):
        mon = MONTHS.get(month.lower())
        if not mon:
            continue
        year = today.year
        if datetime(year, mon, int(day)).date() < today - timedelta(days=60):
            year += 1
        r = RawShowing(
            cinema_id=cinema_id, title=htmllib.unescape(title).strip(),
            start=berlin(datetime(year, mon, int(day), int(hh), int(mm))),
            raw_label="", version=None, label_source=SOURCE,
            booking_url=urljoin(base_url, href), booking_level=BOOKING_FILM,
            poster_url=urljoin(base_url + "/", img))
        apply_title_tag(r)
        out.append(r)
    return out


def fetch(http, cinema: dict, now) -> tuple:
    base = cinema["params"]["base_url"].rstrip("/")
    showings = parse(http.get_text(base + "/"), cinema["id"], base, now.date())
    notes = []
    for r in showings:          # the screening page's own text, for showings in the next 14 days
        if now <= r.start <= now + timedelta(days=14):
            try:
                page = http.get_text(r.booking_url)
                apply_description([r], htmllib.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<script.*?</script>", " ", page))))
            except Exception as e:
                notes.append(f"screening page not readable ({type(e).__name__}): {r.booking_url}")
    return showings, notes

"""WordPress "Theater for WordPress" programme page (server-rendered) - bambi & Löwenherz Gütersloh.

    <site>/programm/

    <div class="wp_theatre_event"> ... <div class="wp_theatre_event_title"><a href="<film page>">OMU: MARSUPILAMI</a></div>
        <div class="wp_theatre_event_datetime">17.12.2026</div> <div class="wp_theatre_event_datetime">20:00</div>
        <ul class="wpt_production_categories"> <li ...>Vorschau Filmreihen</li> ...

Version labels are written into the title ("OMU: ..."), picked up by labels.apply_title_tag;
category names (series) are kept in raw_label and checked too. Nothing else is a label.
(Audit 2026-12-08: kinoprogramm.com listed this cinema only two days ahead, with other times.)
"""
from __future__ import annotations

import html as htmllib
import re
from datetime import datetime, timedelta

from ..labels import apply_description, apply_title_tag, version_from_text
from ..models import BOOKING_FILM, ORIGINAL, RawShowing
from ..timeutil import berlin

SOURCE = "cinema website (Theater for WordPress)"
EVENT_RE = re.compile(r'<div class="wp_theatre_event">(.*?)</ul>\s*</div>', re.S)
TITLE_RE = re.compile(r'wp_theatre_event_title"><a href="([^"]+)">(.*?)</a>', re.S)
DT_RE = re.compile(r'wp_theatre_event_datetime">(\d\d\.\d\d\.\d{4})</div>\s*'
                   r'<div class="wp_theatre_event_datetime">(\d\d:\d\d)</div>')
CAT_RE = re.compile(r'<li class="wpt_production_category[^"]*">(.*?)</li>')
IMG_RE = re.compile(r'<img[^>]*?\ssrc="([^"]+)"')


def parse(page: str, cinema_id: str) -> list:
    out, seen = [], set()
    for block in EVENT_RE.findall(page):
        t, d = TITLE_RE.search(block), DT_RE.search(block)
        if not (t and d) or (t.groups(), d.groups()) in seen:   # the page repeats events in a 2nd listing
            continue
        seen.add((t.groups(), d.groups()))
        title = htmllib.unescape(re.sub(r"<[^>]+>", "", t.group(2))).strip()
        cats = [htmllib.unescape(c).strip() for c in CAT_RE.findall(block)]
        series = [c for c in cats if version_from_text(c) == ORIGINAL]
        img = IMG_RE.search(block)
        r = RawShowing(
            cinema_id=cinema_id, title=title,
            start=berlin(datetime.strptime(f"{d.group(1)} {d.group(2)}", "%d.%m.%Y %H:%M")),
            raw_label=" | ".join(f"series: {c}" for c in series), version=ORIGINAL if series else None,
            label_source=SOURCE, booking_url=t.group(1), booking_level=BOOKING_FILM,
            poster_url=img.group(1) if img else None)
        apply_title_tag(r)
        out.append(r)
    return out


def film_text(page: str) -> str:
    """The film page's own text (entry content, without menus/footer)."""
    i = page.find('class="entry-content"')
    if i < 0:
        return ""
    j = min([k for k in (page.find("<footer", i), page.find("</article>", i)) if k > 0] or [len(page)])
    return htmllib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page[i:j])))


def fetch(http, cinema: dict, now) -> tuple:
    page = http.get_text(cinema["params"]["base_url"].rstrip("/") + "/programm/")
    showings = parse(page, cinema["id"])
    # The cinema's own film text can state the version ("ORIGINAL FRANZÖSISCHE FASSUNG mit dt.
    # Untertiteln") or a voice-over: read it for every film playing in the next 14 days.
    by_film = {}
    for r in showings:
        by_film.setdefault(r.booking_url, []).append(r)
    notes = []
    for url, rs in by_film.items():
        if not any(now <= r.start <= now + timedelta(days=14) for r in rs):
            continue
        try:
            apply_description(rs, film_text(http.get_text(url)))
        except Exception as e:
            notes.append(f"film page not readable ({type(e).__name__}): {url}")
    return showings, notes

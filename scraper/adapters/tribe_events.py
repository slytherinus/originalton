"""WordPress "The Events Calendar" REST API - used by cinemas that publish their programme as
WordPress events (Kino Babylon im Kulturzentrum Pelmke, Hagen).

    <site>/wp-json/tribe/events/v1/events?per_page=50   -> {"events": [...], "next_rest_url": ...}

Each event has a title, a start time ("2026-12-11 22:00:00", local time), categories and a URL.
Only events in the configured category (params.category, e.g. "kino-programm") are showings.
Version labels: the cinema writes them into the title, e.g. "Sinn und Sinnlichkeit (OmdU English)"
- picked up by labels.apply_title_tag. Unlabelled titles carry no version info.
(Audit 2026-12-08: kinoprogramm.com lacked both OmdU showings of the Pelmke programme.)
"""
from __future__ import annotations

import html as htmllib
import re
from datetime import datetime

from ..labels import apply_description, apply_title_tag
from ..models import BOOKING_FILM, RawShowing
from ..timeutil import berlin

SOURCE = "cinema website (WordPress events)"
MAX_PAGES = 4


def parse(events: list, cinema_id: str, category: str) -> list:
    out = []
    for e in events:
        if category not in {c.get("slug") for c in e.get("categories", [])}:
            continue
        title = htmllib.unescape(e.get("title", "")).strip()
        start = berlin(datetime.strptime(e["start_date"][:16], "%Y-%m-%d %H:%M"))
        img = e.get("image") or {}
        r = RawShowing(cinema_id=cinema_id, title=title, start=start, raw_label="", version=None,
                       label_source=SOURCE, booking_url=e.get("url"), booking_level=BOOKING_FILM,
                       poster_url=img.get("url") if isinstance(img, dict) else None)
        apply_title_tag(r)
        # the event text, e.g. "Dok. Deutsch und Türkisch mit deutschen Untertiteln"
        apply_description([r], htmllib.unescape(re.sub(r"<[^>]+>", " ", e.get("description") or "")))
        out.append(r)
    return out


def fetch(http, cinema: dict, now) -> tuple:
    p = cinema["params"]
    url = p["base_url"].rstrip("/") + "/wp-json/tribe/events/v1/events?per_page=50"
    events = []
    for _ in range(MAX_PAGES):
        data = http.get_json(url)
        events += data.get("events", [])
        url = data.get("next_rest_url")
        if not url:
            break
    return parse(events, cinema["id"], p.get("category", "kino-programm")), []

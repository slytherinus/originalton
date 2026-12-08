"""cineweb platform (e.g. Schauburg Dortmund, Cineworld Lünen, Universum Soest).

The cinema's own schedule widget calls
    <base>/programm/api/filtered-films
which returns films -> performance groups -> performances. Each performance has an
explicit "releases" value set by the cinema ("OmU", "OV", "2D", "Deutsch", ...) and a
direct "bookingLink".

The group's attributeName is printed by the website as the heading of that group's
showtimes (e.g. "Kin-O-Ton - Filme in der Originalversion mit deutschen Untertiteln" above
a table of times whose release is only "2D"). When it explicitly says "Originalversion" /
"OmU" / ... it is the cinema's label for every showing in that group. (Audit 2026-12-07:
Schauburg had 8 such showings that the release value alone missed.)
"""
from __future__ import annotations

import html as htmllib
from datetime import datetime
from urllib.parse import urlsplit

from ..labels import apply_description, apply_title_tag, formats_from_tokens, version_from_text
from ..models import BOOKING_FILM, BOOKING_SEATS, BOOKING_SHOWING, GERMAN, ORIGINAL, RawShowing
from ..timeutil import berlin

SOURCE = "cinema website (cineweb)"
# Booking hosts verified (tools/check_booking_links.py) to open the seat map of the showing.
# Verified with tools/check_booking_links.py: the link opens the seat map of that showing.
SEAT_MAP_HOSTS = {"ticket-cloud.de",    # Schauburg, 2026-12-07
                  "www.kinoheld.de"}    # Cineworld Lünen, 2026-12-08


def _release_keys(releases) -> list:
    if isinstance(releases, dict):
        return [str(k) for k in releases.keys()]
    if isinstance(releases, list):
        return [str(k) for k in releases]
    return [str(releases)] if releases else []


def parse(data: dict, cinema_id: str, base_url: str) -> list:
    out = []
    for film in data.get("films", []):
        first = len(out)
        title = htmllib.unescape(film.get("filmTitle") or "").strip()
        year = film.get("year") if isinstance(film.get("year"), int) else None
        slug = film.get("slug")
        poster = film.get("posterUrl") if str(film.get("posterUrl", "")).startswith("http") else None
        for group in film.get("performances", []) or []:
            group_name = htmllib.unescape(group.get("attributeName") or "")
            group_version = version_from_text(group_name)
            perfs = group.get("performances") or {}
            perfs = perfs.values() if isinstance(perfs, dict) else perfs
            for p in perfs:
                status = str(p.get("status", "")).lower()
                if "cancel" in status or "abgesagt" in status:
                    continue
                keys = _release_keys(p.get("releases"))
                labels = [k for k in keys if version_from_text(k)]
                if group_version:
                    labels.append(f"series: {group_name}")
                versions = {version_from_text(k) for k in keys} | {group_version}
                extra = {}
                if ORIGINAL in versions and GERMAN in versions:
                    version = None          # the cinema's own labels contradict each other
                    labels.append("(conflicting labels)")
                    extra["not_german"] = True
                else:
                    version = ORIGINAL if ORIGINAL in versions else GERMAN if GERMAN in versions else None
                local = datetime.strptime(f'{p["date"]} {p["time"][:5]}', "%Y-%m-%d %H:%M")
                if p.get("bookingLink"):
                    booking = p["bookingLink"]
                    host = urlsplit(booking).netloc.removeprefix("www.").removeprefix("web2.")
                    level = BOOKING_SEATS if host in SEAT_MAP_HOSTS else BOOKING_SHOWING
                else:
                    booking, level = (f"{base_url}/programm/film/{slug}" if slug else base_url), BOOKING_FILM
                out.append(RawShowing(
                    cinema_id=cinema_id, title=title, start=berlin(local),
                    raw_label=" | ".join(labels) if labels else ", ".join(keys), version=version, label_source=SOURCE,
                    booking_url=booking, booking_level=level, year=year,
                    formats=formats_from_tokens(keys + [group_name] + [
                        str(a.get("title", "")) for a in (p.get("performanceAuditoriumAttributeTitle") or [])
                        if isinstance(a, dict)]),
                    poster_url=poster, extra=extra,
                ))
        film_showings = out[first:]
        for r in film_showings:
            apply_title_tag(r)
        # the cinema's own film text (user decision 2026-12-08: clear version statements count)
        apply_description(film_showings, htmllib.unescape(f"{film.get('shortText') or ''} | {film.get('text') or ''}"))
    return out


def fetch(http, cinema: dict, now) -> tuple:
    base = cinema["params"]["base_url"].rstrip("/")
    data = http.get_json(f"{base}/programm/api/filtered-films")
    return parse(data, cinema["id"], base), []

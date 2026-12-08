"""Adapters: one per data platform.

Each adapter module provides
    SOURCE: str                         human-readable source name
    fetch(http, cinema, now) -> (list[RawShowing], list[str] notes)
and a pure parse(...) function that the tests call with saved fixtures.

Every RawShowing must fill: title, start, raw_label, version (only from an explicit label),
booking_url + booking_level (deepest link the source allows), formats, poster_url (if any).
"""
from . import cinestar, cineprog, cineweb, kinoprogramm, tribe_events, uci, ufc, wp_theatre

ADAPTERS = {
    "cinestar": cinestar,
    "cineprog": cineprog,
    "cineweb": cineweb,
    "kinoprogramm": kinoprogramm,
    "tribe_events": tribe_events,
    "uci": uci,
    "ufc": ufc,
    "wp_theatre": wp_theatre,
}

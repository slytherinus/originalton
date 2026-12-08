"""CineStar: the JSON API that cinestar.de itself calls.

    https://www.cinestar.de/api/cinema/                 -> cinema list (ticketing link)
    https://www.cinestar.de/api/cinema/<id>/show/       -> films with showtimes

Each showtime has an attribute list, e.g.
    ["2D", "LANG_DE", "FSK_6"]                         German
    ["AUDIO_OmU", "LANG_EN", "OV", "OMU"]             English original with German subtitles
    ["LANG_UK", "OV", "LANG_ALL"]                      labelled OV, audio Ukrainian
    ["AUDIO_OmeU", "LANG_HI", "OV", "OMU", "LANG_IN"]  LANG_IN = "Indian languages" group:
                                                       LANG_HI is then NOT a precise audio language
"""
from __future__ import annotations

import logging
from datetime import datetime

from ..labels import formats_from_tokens
from ..models import BOOKING_CINEMA, BOOKING_SEATS, GERMAN, ORIGINAL, RawShowing
from ..timeutil import CEST, CET, berlin

log = logging.getLogger(__name__)
SOURCE = "CineStar API"
BASE = "https://www.cinestar.de"

ORIGINAL_FLAGS = {"OV", "OMU", "OMEU", "AUDIO_OV", "AUDIO_OmU", "AUDIO_OmeU", "AUDIO_OmdU"}
LANG_MAP = {
    "LANG_DE": "de", "LANG_EN": "en", "LANG_TR": "tr", "LANG_ARAB": "ar", "LANG_IT": "it",
    "LANG_FR": "fr", "LANG_JA": "ja", "LANG_KO": "ko", "LANG_UK": "uk", "LANG_PL": "pl",
    "LANG_ES": "es", "LANG_RU": "ru", "LANG_HI": "hi", "LANG_FA": "fa", "LANG_KU": "ku",
    "LANG_PT": "pt", "LANG_ZH": "zh", "LANG_NL": "nl", "LANG_EL": "el", "LANG_HR": "hr",
}
# Group markers: when present, the LANG_ codes are not a precise audio language.
IMPRECISE_GROUPS = {"LANG_IN"}
IGNORED_LANG = {"LANG_ALL"}


def _parse_dt(s: str) -> datetime:
    # "2026-12-08 13:45 CET" / "2026-06-08 13:45 CEST"
    local = datetime.strptime(s[:16], "%Y-%m-%d %H:%M")
    if s.endswith("CEST"):
        return local.replace(tzinfo=CEST)
    if s.endswith("CET"):
        return local.replace(tzinfo=CET)
    return berlin(local)


def classify_attributes(attrs: list) -> tuple:
    """-> (version, raw_label, audio_langs) from one showtime's attribute list."""
    attrs = [str(a) for a in attrs]
    lang_codes = [a for a in attrs if a.startswith("LANG_") and a not in IGNORED_LANG]
    is_original = any(a in ORIGINAL_FLAGS or a.upper() in ORIGINAL_FLAGS for a in attrs)
    raw_label = ",".join(a for a in attrs if a.startswith(("LANG_", "AUDIO_")) or a.upper() in ("OV", "OMU", "OMEU"))

    precise = not any(a in IMPRECISE_GROUPS for a in lang_codes)
    unknown = [a for a in lang_codes if a not in LANG_MAP and a not in IMPRECISE_GROUPS]
    if unknown:
        log.warning("CineStar: unknown language attribute(s) %s - treating audio as imprecise", unknown)
        precise = False
    audio = tuple(sorted({LANG_MAP[a] for a in lang_codes if a in LANG_MAP})) if precise else ()

    if is_original:
        other = [a for a in lang_codes if a not in ("LANG_DE", *IMPRECISE_GROUPS)]
        subs = any(a.upper() in ("OMU", "OMEU", "SUBS", "AUDIO_OMU", "AUDIO_OMEU", "AUDIO_OMDU") for a in attrs)
        if "LANG_DE" in lang_codes and other and not subs:
            # e.g. BTS live viewing: AUDIO_OV + LANG_KO + LANG_DE, website shows only "Deutsch"
            # (audit 2026-12-08). OV and German at once without subtitles: neither is certain.
            return None, "conflict: " + raw_label, ()
        return ORIGINAL, raw_label, audio
    if [a for a in lang_codes if a not in IMPRECISE_GROUPS] == ["LANG_DE"]:
        return GERMAN, raw_label, ("de",)
    return None, raw_label, ()


def parse(shows: list, cinema_id: str, ticketing_link: str | None, website: str) -> list:
    out = []
    for movie in shows:
        title = movie.get("title", "").strip()
        year = None
        if movie.get("startDate"):
            try:
                year = int(str(movie["startDate"])[:4])
            except ValueError:
                pass
        poster = movie.get("poster") if str(movie.get("poster", "")).startswith("http") else None
        for st in movie.get("showtimes", []):
            attrs = [str(a) for a in st.get("attributes", [])]
            version, raw_label, audio = classify_attributes(attrs)
            conflict = raw_label.startswith("conflict: ")
            nonenglish = any(a.startswith("LANG_") and a not in ("LANG_EN", *IGNORED_LANG) for a in attrs)
            booking, level = website, BOOKING_CINEMA
            if ticketing_link and st.get("systemId"):
                # Verified 2026-12-07: opens the seat map of this showing (tools/check_booking_links.py).
                booking = ticketing_link.replace("%SYSTEM_SESSION_ID%", str(st["systemId"]))
                level = BOOKING_SEATS
            out.append(RawShowing(
                cinema_id=cinema_id, title=title, start=_parse_dt(st["datetime"]),
                raw_label=raw_label, version=version, label_source=SOURCE,
                booking_url=booking, booking_level=level,
                audio_langs=audio if version else (), audio_nonenglish=bool(version == ORIGINAL and nonenglish),
                year=year, formats=formats_from_tokens(attrs + [st.get("name", "")]), poster_url=poster,
                extra={"cinestar_attrs": attrs, "cinestar_movie": movie.get("movie")} | (
                    {"not_german": True} if conflict else {}),
            ))
    return out


def movie_meta(data: dict) -> dict:
    """CineStar /api/movie/{id} -> the facts used to confirm a TMDB match."""
    people = []
    for key in ("directors", "casts"):
        v = data.get(key)
        if isinstance(v, (list, dict)):
            for p in (v.values() if isinstance(v, dict) else v):
                name = p.get("name") if isinstance(p, dict) else p
                if isinstance(name, str):
                    people.append(name)
    for key in ("directors", "casts"):
        people += [p for p in (data.get("unmappedStars") or {}).get(key, []) if isinstance(p, str)]
    return {"ov_title": data.get("ovTitle") or data.get("title"), "year": data.get("productionYear"),
            "runtime": data.get("duration"), "people": people, "country": data.get("productionCountry")}


def fetch(http, cinema: dict, now) -> tuple:
    cid = cinema["params"]["cinestar_id"]
    if "cinestar_cinemas" not in http.cache:
        http.cache["cinestar_cinemas"] = http.get_json(f"{BASE}/api/cinema/")
    cinemas = http.cache["cinestar_cinemas"]
    info = next((c for c in cinemas if c.get("id") == cid), {})
    shows = http.get_json(f"{BASE}/api/cinema/{cid}/show/")
    showings = parse(shows, cinema["id"], info.get("ticketingLink"), cinema["website"])
    # Film facts only where the strict dub rule may need them (OV + non-English audio).
    metas = http.cache.setdefault("cinestar_movie_meta", {})
    for s in showings:
        mid = s.extra.get("cinestar_movie")
        if not mid or not s.audio_nonenglish or s.start < now:
            continue
        if mid not in metas:
            try:
                metas[mid] = movie_meta(http.get_json(f"{BASE}/api/movie/{mid}"))
            except Exception:
                metas[mid] = None
        if metas[mid]:
            s.extra["meta"] = metas[mid]
    return showings, []

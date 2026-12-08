"""cineprog platform (e.g. Kinorama Unna): the cinema's programme page embeds
    <script> var programm = {"filme": {"film_<id>": {...}}} </script>

Per film:
  filmfakten      titel, Versionsmarker ("2D|OmU"), plakat_ids
  vorstellungen   one block (dict) or several (list), one per version, each with
                  vorstellungen_fakten: OrigVersion / OmitU = "1" (the cinema's explicit OV / OmU
                  flags), nachtext ("Originalfassung mit deutschen Untertiteln"), DreiD, DolbyAtmos,
                  imax, screenX, VierDX, DBox ...
                  termine: {"datum_YYYY-MM-DD": showing | [showing, ...]}
                  showing: zeit, link_fixticket (kinoheld booking of that showing)
There is no German flag: unflagged showings are "no info".
"""
from __future__ import annotations

import json
from datetime import datetime

from ..labels import apply_description, apply_title_tag, formats_from_tokens, version_from_text
from ..models import BOOKING_FILM, BOOKING_SEATS, BOOKING_SHOWING, ORIGINAL, RawShowing
from ..timeutil import berlin

SOURCE = "cinema website (cineprog)"
MARK = "var programm = "
FORMAT_FLAGS = {"DreiD": "3D", "HFRDreiD": "3D HFR", "HFR": "HFR", "DolbyAtmos": "Dolby Atmos", "imax": "IMAX",
                "screenX": "ScreenX", "VierDX": "4DX", "DBox": "D-BOX", "HDR": "HDR"}


def _on(v) -> bool:
    return v in ("1", 1, True, "Ja", "ja")


def _list(v) -> list:
    if isinstance(v, list):
        return v
    return [v] if isinstance(v, dict) and v else []


def _text(v) -> str:
    return v if isinstance(v, str) else ""


def extract(page: str) -> dict:
    i = page.index(MARK) + len(MARK)
    return json.JSONDecoder().raw_decode(page, i)[0]


def parse(data: dict, cinema_id: str, base_url: str) -> list:
    out, seen = [], set()
    for fid, film in (data.get("filme") or {}).items():
        ff = film.get("filmfakten") or {}
        title = _text(ff.get("titel")).strip()
        if not title:
            continue
        idf = _text(ff.get("idf")) or fid.removeprefix("film_")
        poster = f"{base_url}/images/Breite_400px_RGB/p_{idf}.jpg" if ff.get("plakat_ids") else None
        film_marker = _text(ff.get("Versionsmarker"))
        blocks = _list(film.get("vorstellungen"))
        for block in blocks:
            vf = block.get("vorstellungen_fakten") or {}
            labels = []
            if _on(vf.get("OrigVersion")):
                labels.append("OV")
            if _on(vf.get("OmitU")):
                labels.append("OmU")
            nachtext = _text(vf.get("nachtext"))
            if version_from_text(nachtext) == ORIGINAL:
                labels.append(nachtext)
            # the film-level marker describes the film's only version block
            if len(blocks) == 1 and version_from_text(film_marker) == ORIGINAL:
                labels.append(film_marker)
            version = ORIGINAL if labels else None
            tokens = [name for flag, name in FORMAT_FLAGS.items() if _on(vf.get(flag))]
            if len(blocks) == 1:
                tokens += film_marker.split("|")
            block_showings = []
            for day, entries in (block.get("termine") or {}).items():
                for t in _list(entries):
                    date, time = _text(t.get("datum")), _text(t.get("zeit"))
                    if not date or not time:
                        continue
                    link = _text(t.get("link_fixticket")) or _text(t.get("link_mobile")) or _text(t.get("external_ticket_url"))
                    key = (title, date, time, link)
                    if key in seen:
                        continue
                    seen.add(key)
                    local = datetime.strptime(f"{date} {time[:5]}", "%Y-%m-%d %H:%M")
                    block_showings.append(RawShowing(
                        cinema_id=cinema_id, title=title, start=berlin(local),
                        raw_label=", ".join(dict.fromkeys(labels)) or film_marker or "(no version flag)",
                        version=version, label_source=SOURCE,
                        booking_url=link or f"{base_url}/detail/{idf}",
                        # kinoheld showId links open the seat map (verified 2026-12-08, Kinorama Unna)
                        booking_level=(BOOKING_SEATS if "kinoheld.de" in link else BOOKING_SHOWING)
                        if link else BOOKING_FILM,
                        formats=formats_from_tokens(tokens), poster_url=poster,
                    ))
            for r in block_showings:
                apply_title_tag(r)
            # the cinema's own fact line, e.g. "polnische Sprachfassung mit deutschen Untertiteln"
            apply_description(block_showings, f"{nachtext} | {_text(ff.get('nachtext'))}")
            out += block_showings
    return out


def fetch(http, cinema: dict, now) -> tuple:
    base = cinema["params"]["base_url"].rstrip("/")
    page = http.get_text(f"{base}/programm?filter=all")
    return parse(extract(page), cinema["id"], base), []

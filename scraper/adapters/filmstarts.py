"""filmstarts.de theater page - used ONLY to cross-check Cineplex OV labels.

The HTML page lists ~2 days of showtimes. Each showtime carries Cineplex's own flags in
data-experiences (e.g. "Localization.Version.Original") and an obfuscated booking link
in its class attribute ("ACr" inserted into a base64 string).

filmstarts' "Format: Deutsch" heading is a default (no flag), so it is never used.
Its /_/ JSON endpoints are disallowed by robots.txt and are not used.
"""
from __future__ import annotations

import base64
import html as htmllib
import json
import re
from dataclasses import dataclass
from datetime import datetime

SHOWTIME_RE = re.compile(
    r'<span class="(?:(ACr\S+) )?showtimes-hour-item[^"]*"\s+data-experiences="([^"]*)"'
    r'\s+data-showtime-id="(\d+)"\s+data-showtime-time="([^"]+)"')


@dataclass
class FsShowtime:
    start: datetime
    is_original: bool
    booking_url: str | None
    experiences: tuple = ()


def decode_link(obfuscated: str | None) -> str | None:
    if not obfuscated:
        return None
    b64 = obfuscated.replace("ACr", "")
    b64 += "=" * (-len(b64) % 4)
    try:
        url = base64.b64decode(b64).decode("utf-8")
    except Exception:
        return None
    return url if url.startswith("http") else None


def parse(html: str) -> list:
    out = []
    for m in SHOWTIME_RE.finditer(html):
        exp = htmllib.unescape(m.group(2))
        try:
            exp_list = tuple(json.loads(exp))
        except ValueError:
            exp_list = ()
        out.append(FsShowtime(
            start=datetime.fromisoformat(m.group(4)),
            is_original="Localization.Version.Original" in exp,
            booking_url=decode_link(m.group(1)),
            experiences=exp_list,
        ))
    return out


def fetch(http, theater_id: str) -> list:
    return parse(http.get_text(f"https://www.filmstarts.de/kinoprogramm/kino/{theater_id}/"))

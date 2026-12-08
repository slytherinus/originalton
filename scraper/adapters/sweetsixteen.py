"""sweetSixteen Dortmund: the cinema's own film facts, laid over kinoprogramm.com's showtimes.

Its monthly calendar is incomplete (regular showings are missing - checked 2026-12-08), so the
showtimes still come from kinoprogramm.com; but what the cinema says about a film beats
kinoprogramm.com (user decision 2026-12-08). Read from the homepage ("Heute im Kino") and the monthly programme:

    https://www.sweetsixteen-kino.de/monatsprogramm/
    <h1 class="entry-title">monatsprogramm für Dezember 2026</h1>
    <div class="row ..."><div class="date"><div>03. Do.</div></div><div class="entries">
      <div class="eintrag"><a href="<film page>">17:00 Uhr - From Inside Out – Die Architektur ...</a></div>
      <div class="movieinfo ..."><h3>...</h3><div class="meta-info"><ul>
          <li>DE/CH 2026</li> ... <li>Doku: Originalfassung mit deutschen Voiceover und ggf. Untertiteln</li>

The fact list under each film is the cinema's own description: clear version statements count
(labels.apply_description), and a voice-over means "never Original" (user rules 2026-12-08).
Example: kinoprogramm.com calls "From Inside Out" OmU; the cinema says "Originalfassung mit
deutschen Voiceover" -> voice-over -> never Original.
"""
from __future__ import annotations

import html as htmllib
import re

SOURCE = "cinema website (sweetSixteen)"


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def film_facts(page: str) -> dict:
    """{film title: its fact list} from the homepage or the monthly programme."""
    out = {}
    for m in re.finditer(r"<h[13]>(.*?)</h[13]>\s*(?:</a>\s*)?<div class=\"meta-info\">\s*<ul>(.*?)</ul>", page, re.S):
        title = re.sub(r"^\d{1,2}:\d{2}:\s*", "", _text(m.group(1)))
        out.setdefault(title, " | ".join(_text(li) for li in re.findall(r"<li>(.*?)</li>", m.group(2), re.S)))
    return out


def fetch_facts(http, base_url: str) -> dict:
    base = base_url.rstrip("/")
    facts = {}
    for path in ("/", "/monatsprogramm/"):
        facts |= film_facts(http.get_text(base + path))
    return facts

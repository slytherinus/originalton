"""Open sample booking links in headless Chromium and report where they land.

    python tools/check_booking_links.py [docs/showtimes.json]

Read-only: the script never clicks, selects seats or submits forms. It loads the page,
waits, takes a screenshot (tools/out/booking_<cinema>.png) and looks for signs of a seat map.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tools" / "out"
SEAT_WORDS = re.compile(r"Sitzplan|Saalplan|Leinwand|Platzwahl|Plätze wählen|Sitzplatz|Sitze wählen|"
                        r"select (your )?seats?|screen", re.I)
TICKET_WORDS = re.compile(r"Ticket(art|s)? wählen|Anzahl|Ticketart|Tickets auswählen|Preis", re.I)
BLOCK_WORDS = re.compile(r"Just a moment|Verify you are human|Checking your browser|Zugriff verweigert|Access denied", re.I)


def samples(data: dict) -> list:
    """One upcoming showing per cinema (prefer one with a non-fallback link)."""
    rank = {"seats": 0, "showing": 1, "film": 2, "cinema": 3}
    picked = {}
    for s in data["showings"]:
        s["booking_url"] = s["booking"]["url"]
        c = s["cinema"]
        if c not in picked or rank[s["booking"]["level"]] < rank[picked[c]["booking"]["level"]]:
            picked[c] = s
    return list(picked.values())


def per_host(items: list) -> list:
    """One sample per booking system (host) - enough to verify where its links land."""
    from urllib.parse import urlsplit
    seen, out = set(), []
    for s in items:
        host = urlsplit(s["booking_url"]).netloc
        key = (host, s["booking"]["level"])
        if key not in seen and s["booking"]["level"] != "cinema":
            seen.add(key)
            out.append(s)
    return out


def main() -> None:
    data = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "docs/showtimes.json").read_text("utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(locale="de-DE", viewport={"width": 1280, "height": 900})
        for s in per_host(samples(data)):
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            try:
                page.goto(s["booking_url"], wait_until="domcontentloaded", timeout=45000)
                try:
                    page.wait_for_load_state("networkidle", timeout=20000)
                except Exception:
                    pass
                page.wait_for_timeout(3000)
                text = page.inner_text("body")[:20000]
                seat_elems = page.locator("[class*=seat i], [id*=seat i], [class*=sitz i], [data-seat]").count()
                shot = OUT / f"booking_{s['cinema']}.png"
                page.screenshot(path=str(shot))
                verdict = ("BLOCKED (bot check)" if BLOCK_WORDS.search(text) else
                           "SEAT MAP" if seat_elems > 20 or (SEAT_WORDS.search(text) and seat_elems) else
                           "TICKET/PRICE STEP" if TICKET_WORDS.search(text) else "OTHER")
                print(f"\n== {s['cinema']} | {s['title']} {s['start']}")
                print(f"   link : {s['booking_url']}")
                print(f"   lands: {page.url}")
                print(f"   title: {page.title()!r} | seat-like elements: {seat_elems} | verdict: {verdict}")
                print(f"   text : {re.sub(r'\\s+', ' ', text)[:300]}")
                print(f"   shot : {shot}")
            except Exception as e:
                print(f"\n== {s['cinema']}: ERROR {type(e).__name__}: {e}")
            page.close()
        browser.close()


if __name__ == "__main__":
    main()

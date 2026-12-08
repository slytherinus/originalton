"""Run all enabled adapters and write docs/showtimes.json.

    python -m scraper.run                 # all enabled cinemas
    python -m scraper.run --only schauburg-dortmund
    python -m scraper.run --no-tmdb       # local testing without a TMDB key
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from .adapters import ADAPTERS
from .classify import classify, showing_language
from .http import Http
from .labels import apply_title_tag
from .merge import merge
from .models import ORIGINAL
from .timeutil import now_berlin
from .tmdb import Tmdb

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("scraper")
TMDB_POSTER = "https://image.tmdb.org/t/p/w342"
RULE_BLOCKED = "'unmarked = German' rule not applied: "


def load_config(root: Path = ROOT) -> tuple:
    settings = tomllib.loads((root / "config/settings.toml").read_text("utf-8"))
    cinemas = tomllib.loads((root / "config/cinemas.toml").read_text("utf-8"))["cinema"]
    conf_file = root / "config/confirmations.toml"
    confirmations = tomllib.loads(conf_file.read_text("utf-8")).get("confirmation", []) if conf_file.exists() else []
    for c in confirmations:
        c["date"] = str(c["date"])
    return settings, cinemas, {c["cinema_id"]: c for c in confirmations}


def cinema_record(c: dict) -> dict:
    return {k: c.get(k) for k in ("id", "name", "address", "lat", "lon", "website")} | {
        "source": ADAPTERS[c["adapter"]].SOURCE}


def run(args) -> int:
    settings, cinemas, confirmations = load_config()
    out_path = Path(args.out)
    prev_path = Path(args.prev) if args.prev else out_path
    prev = json.loads(prev_path.read_text("utf-8")) if prev_path.exists() else {}
    prev_cinemas = {c["id"]: c for c in prev.get("cinemas", [])}

    http = Http(settings["http"]["user_agent"], settings["http"]["min_interval_seconds"],
                settings["http"]["timeout_seconds"])
    tmdb = Tmdb(http, ROOT / "data/tmdb_cache.json", settings["tmdb"]["cache_days"])
    if not tmdb.enabled and not args.no_tmdb:
        log.error("No TMDB credentials. Set TMDB_API_KEY (or TMDB_READ_TOKEN), or pass --no-tmdb "
                  "(then the dub rule cannot run and the page shows a warning).")
        return 2
    if args.no_tmdb:
        tmdb.api_key = tmdb.read_token = None

    now = now_berlin()
    horizon = now + timedelta(days=settings["site"]["days_ahead"])
    selected = [c for c in cinemas if c.get("enabled", True) and (not args.only or c["id"] in args.only)
                and not (args.origin == "cloud" and c.get("pc_only"))]   # their sites block cloud servers

    out_cinemas, showings, exclusions, held_back = [], [], [], []
    for c in selected:
        rec = cinema_record(c)
        adapter = ADAPTERS[c["adapter"]]
        try:
            raws, notes = adapter.fetch(http, c, now)
        except Exception as e:  # merge.py decides what is shown instead (an earlier good scrape)
            log.error("%s: FAILED - %s", c["name"], e)
            old = prev_cinemas.get(c["id"], {})
            rec |= {"ok": False, "origin": args.origin, "error": f"{type(e).__name__}: {e}",
                    "rule_blocked": old.get("rule_blocked"), "last_checked": None,
                    "last_attempt": now.isoformat(timespec="minutes"), "counts": {}, "notes": []}
            out_cinemas.append(rec)
            continue

        raws = [r for r in raws if now <= r.start <= horizon]
        counts = {"original": 0, "german": 0, "dubbed": 0, "not_covered": 0, "total": len(raws)}
        def lookup(r):
            try:
                info, why = tmdb.match(r.title, r.year)
                if info is None and r.extra.get("meta"):
                    # stricter second chance with the cinema's own film facts
                    info2, why2 = tmdb.match_with_meta(r.title, r.extra["meta"])
                    if info2 is not None:
                        return info2, why2
                    why = f"{why}; with cinema film data: {why2}"
                return info, why
            except Exception as e:
                # Lookup failed: treated as "no confident match" (the strict dub rule then
                # holds back OV showings with non-English audio).
                msg = f"TMDB lookup failed ({type(e).__name__}); treated as no match"
                if msg not in notes:
                    notes.append(msg)
                return None, "lookup failed"

        for r in raws:
            apply_title_tag(r)
            info, why = lookup(r) if r.version == ORIGINAL else (None, "")
            cl = classify(r, c, confirmations.get(c["id"]), info)
            # user decision 2026-12-08: list every showing decided by the cinema's own description
            for key, what in (("description_label", "DESCRIPTION"), ("voiceover", "VOICE-OVER"),
                              ("description_unsure", "DESCRIPTION-UNSURE")):
                if r.extra.get(key):
                    log.info("    %s %s %s: \"%s\" -> %s (%s)", what, r.start.strftime("%Y-%m-%d %H:%M"), r.title,
                             r.extra[key], cl.status or "not covered", cl.reason)
            if cl.status is None:
                counts["not_covered"] += 1
                if cl.held_back:
                    hb = {"cinema": c["id"], "start": r.start.isoformat(timespec="minutes"), "title": r.title,
                          "raw_label": r.raw_label, "audio": list(r.audio_langs), "tmdb": why}
                    held_back.append(hb)
                continue
            if r.version != ORIGINAL:          # listed German showing: TMDB only for the poster
                info, why = lookup(r)
            counts[cl.status] += 1
            if info and info.poster_path:
                poster = {"url": TMDB_POSTER + info.poster_path, "source": "tmdb"}
            elif r.poster_url:
                poster = {"url": r.poster_url, "source": "cinema"}
            else:
                poster = None
            item = {
                "cinema": c["id"], "start": r.start.isoformat(timespec="minutes"), "title": r.title,
                "status": cl.status, "language": showing_language(r, cl.status, info),
                "raw_label": r.raw_label, "reason": cl.reason,
                "formats": list(r.formats),
                "booking": {"url": r.booking_url, "level": r.booking_level},
                "poster": poster,
                "film": {"tmdb_id": info.tmdb_id, "original_title": info.original_title,
                         "original_language": info.original_language} if info else None,
            }
            if cl.dub_language:
                item["dub_language"] = cl.dub_language
            showings.append(item)
            if cl.tmdb_exclusion:
                ex = {"cinema": c["id"], "start": item["start"], "title": r.title, "audio": list(r.audio_langs),
                      "raw_label": r.raw_label, "tmdb_id": info.tmdb_id, "tmdb_title": info.original_title,
                      "tmdb_languages": sorted(info.original_langs), "match": why}
                exclusions.append(ex)
                log.warning("TMDB-EXCLUSION %s | %s %s | audio %s not in TMDB %s \"%s\" %s (%s)",
                            c["name"], item["start"], r.title, ex["audio"], info.tmdb_id,
                            info.original_title, ex["tmdb_languages"], why)
        warnings = []
        if not raws:
            warnings.append("Source returned 0 showings - its website may have changed.")
        # The Cineplex safeguard: remember since when the 'unmarked = German' rule is blocked
        # (the health check only alerts on persistent "unavailable", immediately on the rest).
        rule_blocked = None
        for n in notes:
            if n.startswith(RULE_BLOCKED):
                why = n[len(RULE_BLOCKED):]
                old_rb = prev_cinemas.get(c["id"], {}).get("rule_blocked") or {}
                rule_blocked = {"reason": why,
                                "since": old_rb.get("since") if old_rb.get("reason") == why
                                else now.isoformat(timespec="minutes")}
        rec |= {"ok": True, "origin": args.origin, "error": None, "rule_blocked": rule_blocked,
                "last_checked": now.isoformat(timespec="minutes"),
                "last_attempt": now.isoformat(timespec="minutes"), "stale": False,
                "counts": counts, "notes": notes, "warnings": warnings}
        out_cinemas.append(rec)
        log.info("%-22s %4d showings | original %3d | german %3d | dubbed %2d | not covered %3d",
                 c["name"], counts["total"], counts["original"], counts["german"], counts["dubbed"],
                 counts["not_covered"])
        for n in notes:
            log.info("    note: %s", n)
        mine = [h for h in held_back if h["cinema"] == c["id"]]
        for title in sorted({h["title"] for h in mine}):
            hs = [h for h in mine if h["title"] == title]
            log.warning("    HELD-BACK %s x%d [%s] audio %s - can't verify it isn't a dub (TMDB: %s)",
                        title, len(hs), hs[0]["raw_label"], hs[0]["audio"] or "non-English (imprecise)",
                        hs[0]["tmdb"])

    tmdb.save()
    showings.sort(key=lambda s: (s["start"], s["cinema"], s["title"]))
    fresh = {
        "generated_at": now.isoformat(timespec="minutes"),
        "origin": args.origin,
        "home": {"name": settings["site"]["home_name"], "lat": settings["site"]["home_lat"],
                 "lon": settings["site"]["home_lon"]},
        "tmdb_enabled": tmdb.enabled,
        "cinemas": out_cinemas,
        "showings": showings,
        "tmdb_exclusions": exclusions,
        "held_back": held_back,
    }
    if args.fresh_out:      # this run only - tools/publish.py merges it into the live site
        Path(args.fresh_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.fresh_out).write_text(json.dumps(fresh, ensure_ascii=False, indent=1), "utf-8")
    # per cinema: freshest successful scrape from either side (scraper/merge.py)
    data = merge(prev, fresh, cinemas, now)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    log.info("wrote %s: %d showings, %d cinemas (this run: %d showings, %d cinemas, %d HTTP requests)", out_path,
             len(data["showings"]), len(data["cinemas"]), len(showings), len(out_cinemas), http.request_count)
    if out_cinemas and all(not c["ok"] for c in out_cinemas):
        return 1
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--only", nargs="*", help="cinema ids to scrape")
    p.add_argument("--no-tmdb", action="store_true", help="skip TMDB (dub rule disabled)")
    p.add_argument("--out", default=str(ROOT / "docs/showtimes.json"), help="merged dataset to write")
    p.add_argument("--prev", help="published dataset to merge into (default: --out)")
    p.add_argument("--fresh-out", help="also write this run's own results here (for tools/publish.py)")
    p.add_argument("--origin", choices=("pc", "cloud"), default="pc",
                   help="where this run happens; 'cloud' skips pc_only cinemas")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)-7s %(message)s", stream=sys.stdout)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())

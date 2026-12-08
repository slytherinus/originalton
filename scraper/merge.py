"""Merge one scrape run (from the home PC or the cloud) into the published dataset, per cinema.

User decision 2026-12-08: every cinema uses its freshest *successful* scrape, from whichever
side made it.
  - pc_only cinemas (UCI: its sites block cloud servers) are only scraped on the home PC.
    Their PC data stays on the site for PC_KEEP_HOURS after the last PC scrape (with the
    last-checked time shown); after that the cinema drops to "not covered".
  - pc_preferred cinemas (the Cineplex cinemas whose 'unmarked = German' rule needs the
    filmstarts cross-check, which is unreliable from cloud servers): a cloud result where that
    cross-check didn't pass is "degraded" - it is used only if there is no usable PC result
    from the last PC_KEEP_HOURS.
  - Other cinemas: freshest successful scrape. If nobody could scrape a cinema this time,
    its previous showings stay, marked as stale (as before).
"""
from __future__ import annotations

from datetime import datetime, timedelta

PC_KEEP_HOURS = 24


def _ts(s):
    return datetime.fromisoformat(s) if s else None


def _degraded(rec: dict, cfg: dict) -> bool:
    return bool(cfg.get("pc_preferred") and rec.get("origin") == "cloud" and rec.get("rule_blocked"))


def _expired(rec: dict, cfg: dict, now: datetime) -> bool:
    if not (cfg.get("pc_only") or cfg.get("pc_preferred")) or rec.get("origin") != "pc":
        return False
    t = _ts(rec.get("last_checked"))
    return t is None or now - t > timedelta(hours=PC_KEEP_HOURS)


def merge(base: dict, fresh: dict, cinemas_cfg: list, now: datetime) -> dict:
    """base = the published dataset (may be {}), fresh = this run's results (only the cinemas it
    scraped; failures have ok=False). Returns the new published dataset."""
    sources = {"base": base or {}, "fresh": fresh}
    recs = {name: {c["id"]: c for c in d.get("cinemas", [])} for name, d in sources.items()}
    out_cinemas, showings, exclusions, held_back = [], [], [], []

    def take(src: str, cid: str) -> None:
        d = sources[src]
        showings.extend(s for s in d.get("showings", []) if s["cinema"] == cid and _ts(s["start"]) >= now)
        exclusions.extend(e for e in d.get("tmdb_exclusions", []) if e["cinema"] == cid and _ts(e["start"]) >= now)
        held_back.extend(h for h in d.get("held_back", []) if h["cinema"] == cid and _ts(h["start"]) >= now)

    for cfg in cinemas_cfg:
        if not cfg.get("enabled", True):
            continue
        cid = cfg["id"]
        b, f = recs["base"].get(cid), recs["fresh"].get(cid)
        cands = [(src, r) for src, r in (("fresh", f), ("base", b))
                 if r and r.get("ok") and r.get("last_checked") and not _expired(r, cfg, now)]
        good = [x for x in cands if not _degraded(x[1], cfg)]
        pick = max(good or cands, key=lambda x: _ts(x[1]["last_checked"]), default=None)
        if pick:
            src, rec = pick
            rec = dict(rec)
            if f and not f.get("ok"):           # this run failed, but an earlier scrape is still good
                rec["last_failure"] = {"origin": f.get("origin"), "at": f.get("last_attempt"), "error": f.get("error")}
            out_cinemas.append(rec)
            take(src, cid)
            continue
        if cfg.get("pc_only") or cfg.get("pc_preferred"):
            # no usable data from the last 24 h: the cinema drops to "not covered"
            last = (b or {}).get("last_checked") if (b or {}).get("origin") == "pc" else None
            prev = f or b or {}
            rec = {k: prev.get(k) for k in ("id", "name", "address", "lat", "lon", "website", "source") if prev.get(k)}
            rec |= {"id": cid, "name": cfg["name"], "ok": True, "error": None, "origin": None,
                    "last_checked": last, "pc_expired": True, "counts": {"total": 0, "not_covered": 0},
                    "notes": [], "warnings": [
                        "Only checkable from the home PC, which hasn't updated it in the last 24 hours"
                        + (f" (last checked {last[:16].replace('T', ' ')})" if last else "") + ": not covered for now."]}
            out_cinemas.append(rec)
            continue
        # nobody could scrape it: keep the previous showings, marked stale (as before)
        prev = b or f
        if prev:
            rec = dict(prev) | {"ok": False, "stale": True,
                                "error": (f or prev).get("error") or prev.get("error"),
                                "last_attempt": (f or prev).get("last_attempt")}
            if f and not f.get("ok"):
                rec["last_failure"] = {"origin": f.get("origin"), "at": f.get("last_attempt"), "error": f.get("error")}
            if b:
                rec["origin"] = b.get("origin")     # where its last good data came from
            out_cinemas.append(rec)
            if b:
                take("base", cid)

    publishers = dict((base or {}).get("publishers") or {})
    publishers[fresh.get("origin", "unknown")] = fresh["generated_at"]
    showings.sort(key=lambda s: (s["start"], s["cinema"], s["title"]))
    return {
        "generated_at": now.isoformat(timespec="minutes"),
        "home": fresh.get("home") or (base or {}).get("home"),
        "tmdb_enabled": fresh.get("tmdb_enabled", True),
        "publishers": publishers,
        "cinemas": out_cinemas,
        "showings": showings,
        "tmdb_exclusions": exclusions,
        "held_back": held_back,
    }

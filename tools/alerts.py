"""Turn scrape results / audit results into GitHub issues - only when something is wrong.

    python tools/alerts.py --data docs/showtimes.json            # after every scrape
    python tools/alerts.py --audit tools/out/audit.json          # after the weekly audit
    (add --dry-run to only print; without GITHUB_TOKEN it always only prints)

Alerts (on the merged live data - scraper/merge.py):
  * a cinema returned 0 showings
  * a cinema has had no successful scrape from either side (home PC or cloud) for
    >= UNREACHABLE_HOURS. Sources that only block the cloud never alert (user rule 2026-12-08):
    pc_only cinemas only count while the home PC is running, and a failure that happens only
    in the cloud while the PC still gets through is ignored.
  * the home PC hasn't published for PC_SILENT_HOURS
  * TMDB lookups failed (key invalid/expired or TMDB down) - the dub check can't run
  * the Cineplex safeguard tripped for a cinema whose 'unmarked = German' rule needs the
    cross-check: immediately when kinoprogramm.com and filmstarts disagree or kinoprogramm.com
    lost its version info; after SAFEGUARD_HOURS when filmstarts is merely unavailable.
    Not for cloud results of pc_preferred cinemas (filmstarts is unreliable from the cloud).
  * the weekly website audit found a mismatch, or could not read a cinema's website

One issue per problem title. While an issue with the same title is open nothing new is
filed (no repeated mails). When you have fixed the cause, close the issue; if the problem
comes back, a new issue (= a new mail) is opened.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scraper.run import RULE_BLOCKED, load_config  # noqa: E402

LABEL = "originalton-alert"
UNREACHABLE_HOURS = 5      # scrape runs every 3 h -> two failed runs in a row
SAFEGUARD_HOURS = 12
PC_SILENT_HOURS = 48       # user rule 2026-12-08
API = "https://api.github.com"


def hours_since(iso: str | None, now: datetime) -> float:
    return (now - datetime.fromisoformat(iso)).total_seconds() / 3600 if iso else 0.0


def data_alerts(data: dict, confirmations: dict, cinemas_cfg: dict | None = None) -> list:
    """Alerts on the MERGED live dataset (scraper/merge.py). cinemas_cfg: id -> config."""
    now = datetime.fromisoformat(data["generated_at"])
    cfgs = cinemas_cfg or {}
    out = []
    tmdb_failed = []
    pc_last = (data.get("publishers") or {}).get("pc")
    pc_recent = pc_last is not None and hours_since(pc_last, now) < UNREACHABLE_HOURS
    if pc_last and hours_since(pc_last, now) >= PC_SILENT_HOURS:
        out.append(("Home PC hasn't published for 48 hours",
                    f"The home PC last published showtimes at {pc_last} ({hours_since(pc_last, now):.0f} hours ago).\n\n"
                    "Cinemas that only work from the home PC (UCI) and the full Cineplex data are 'not covered' "
                    "after 24 hours without it. If the PC was simply off, nothing to do. Otherwise check "
                    "Task Scheduler -> 'Originalton update' and the log in %LOCALAPPDATA%\\Originalton\\pc_job.log."))
    for c in data["cinemas"]:
        name, cid = c["name"], c["id"]
        cfg = cfgs.get(cid, {})
        pc_side = cfg.get("pc_only") or cfg.get("pc_preferred")
        if c.get("pc_expired"):
            continue                    # no PC data for 24 h: covered by the "home PC" alert (user rule)
        age = hours_since(c.get("last_checked"), now) if c.get("last_checked") else float("inf")
        # Unreachable = no successful scrape from either side for 5 h. For pc_only cinemas only
        # when the home PC itself is running (cloud servers are blocked there by design).
        fail = c.get("last_failure") or {"error": c.get("error"), "origin": c.get("origin")}
        cloud_only_block = fail.get("origin") == "cloud" and c.get("origin") == "pc"   # works from the PC
        if age >= UNREACHABLE_HOURS and (not cfg.get("pc_only") or pc_recent) and not cloud_only_block:
            out.append((f"{name}: source unreachable",
                        f"**{name}** (`{cid}`, source: {c.get('source')}) has had no successful update for "
                        f"{'ever' if age == float('inf') else f'{age:.0f} hours'}"
                        f"{' - even from the home PC' if cfg.get('pc_only') else ''}.\n\n"
                        f"Last error ({fail.get('origin') or '?'}): `{fail.get('error')}`\n\nLast successful check: "
                        f"{c.get('last_checked') or 'never'}. The site keeps showing its last known future showings, marked as stale."))
        if not c.get("ok"):
            continue
        if c.get("counts", {}).get("total", 0) == 0:
            out.append((f"{name}: 0 showings",
                        f"**{name}** (`{cid}`) returned 0 showings for the next 14 days (source: {c.get('source')}).\n\n"
                        "Either the cinema has no programme online (holiday, closure) or its website/source changed "
                        "and the adapter no longer finds anything."))
        if any("TMDB lookup failed" in n for n in c.get("notes", [])):
            tmdb_failed.append(name)
        conf = confirmations.get(cid) or {}
        rb = c.get("rule_blocked")
        # a blocked cross-check from cloud servers is expected for pc_preferred cinemas: no alert (user rule)
        if conf.get("requires_crosscheck") and rb and not (pc_side and c.get("origin") == "cloud"):
            persistent = hours_since(rb.get("since"), now) >= SAFEGUARD_HOURS
            if "unavailable" not in rb["reason"] or persistent:
                out.append((f"{name}: Cineplex safeguard tripped",
                            f"The rule *\"Cineplex marks all OV showings; unmarked = German\"* was **not applied** to "
                            f"**{name}** (`{cid}`) since {rb.get('since')}: {rb['reason']}.\n\n"
                            "Until it passes again, this cinema's unmarked showings are listed as *not covered* "
                            "instead of German. Details from the scrape:\n\n"
                            + "\n".join(f"- {n}" for n in c.get("notes", []) if not n.startswith(RULE_BLOCKED))))
    if tmdb_failed:
        out.append(("TMDB lookups failing",
                    "TMDB lookups failed during the scrape (cinemas: " + ", ".join(tmdb_failed) + ").\n\n"
                    "Most likely the `TMDB_API_KEY` secret is invalid/expired, or TMDB is down. Without TMDB the "
                    "dub check can't run, so OV showings with non-English audio are held back."))
    return out


def audit_alerts(audit: dict) -> list:
    by_cinema = {}
    for p in audit["problems"]:
        by_cinema.setdefault((p["cinema"], p["name"]), []).append(p)
    out = []
    for (cid, name), ps in sorted(by_cinema.items()):
        unreadable = all(p["kind"] == "UNREADABLE" for p in ps)
        title = f"{name}: website audit {'could not read the website' if unreadable else 'found mismatches'}"
        lines = "\n".join(f"- **{p['kind']}** {p['detail']}" for p in ps[:60])
        more = f"\n- ... and {len(ps) - 60} more" if len(ps) > 60 else ""
        out.append((title, f"Weekly website-vs-scrape audit of **{name}** (`{cid}`), {audit['generated_at']}:\n\n"
                           f"{lines}{more}\n\n"
                           "MISSED = the cinema's website marks it as original, we don't. EXTRA = we list it as "
                           "original, the website doesn't. SITE-ONLY / SCRAPE-ONLY = showing only on one side. "
                           "GERMAN-CONFLICT = we say German, the website shows another language."))
    return out


def gh(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                                          "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


def file_issues(alerts: list, dry_run: bool) -> None:
    repo, owner = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_REPOSITORY_OWNER")
    if dry_run or not (os.environ.get("GITHUB_TOKEN") and repo):
        for title, body in alerts:
            print(f"[would open issue] {title}\n{body}\n")
        return
    open_titles = set()
    page = 1
    while True:
        batch = gh("GET", f"/repos/{repo}/issues?state=open&labels={LABEL}&per_page=100&page={page}")
        open_titles |= {i["title"] for i in batch}
        if len(batch) < 100:
            break
        page += 1
    run = (f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
           if os.environ.get("GITHUB_RUN_ID") else "home PC (log: %LOCALAPPDATA%\\Originalton\\pc_job.log)")
    for title, body in alerts:
        if title in open_titles:
            print(f"already open, not filed again: {title}")
            continue
        footer = f"\n\n---\nRun: {run}\nClose this issue once it's fixed; it is reopened as a new issue if it happens again."
        if owner:
            footer += f"\n\n@{owner}"
        gh("POST", f"/repos/{repo}/issues", {"title": title, "body": body + footer, "labels": [LABEL]})
        print(f"opened issue: {title}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data")
    ap.add_argument("--audit")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    alerts = []
    if args.data:
        _, cinemas, confirmations = load_config()
        alerts += data_alerts(json.loads(Path(args.data).read_text("utf-8")), confirmations,
                              {c["id"]: c for c in cinemas})
    if args.audit:
        p = Path(args.audit)
        if p.exists():
            alerts += audit_alerts(json.loads(p.read_text("utf-8")))
        else:
            alerts.append(("Weekly website audit did not run", f"`{args.audit}` was not written - the audit crashed. "
                                                                "See the workflow log."))
    if not alerts:
        print("all fine - nothing to report")
        return 0
    file_issues(alerts, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())

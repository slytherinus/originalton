"""Publish one scrape run to the live site (branch gh-pages), merged per cinema.

    python tools/publish.py --origin pc    --fresh out/fresh.json
    python tools/publish.py --origin cloud --fresh out/fresh.json --site docs

Used by the home PC (tools/pc_job.py) and the cloud workflow. Both may publish at nearly the
same time, so this never overwrites blindly: it fetches the live showtimes.json, merges this
run into it (scraper/merge.py: per cinema the freshest successful scrape wins), and pushes with
--force-with-lease. If the other side published in between, the push is refused and the merge
is redone on top of the new live data (up to 5 tries).

gh-pages always holds exactly one commit (no growing history). --site also refreshes the page
files from that folder (the cloud does this, from main); the PC only updates showtimes.json.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scraper.merge import merge  # noqa: E402
from scraper.run import load_config  # noqa: E402
from scraper.timeutil import now_berlin  # noqa: E402

BRANCH = "gh-pages"
GIT = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)     # no console flashing up on Windows


def git(*args, env=None, ok_fail=False, data: bytes | None = None) -> str:
    p = subprocess.run([GIT, *args], cwd=ROOT, input=data, capture_output=True, env=env,
                       creationflags=NO_WINDOW)
    if p.returncode and not ok_fail:
        raise RuntimeError(f"git {' '.join(args[:3])} failed: {p.stderr.decode(errors='replace').strip()}")
    return p.stdout.decode().strip() if p.returncode == 0 else ""


def publish(fresh: dict, origin_remote: str, site: Path | None, tries: int = 5) -> dict:
    _, cinemas, _ = load_config()
    for attempt in range(1, tries + 1):
        ref = f"refs/remotes/{origin_remote}/{BRANCH}"
        git("fetch", "-q", "--prune", origin_remote, f"+refs/heads/{BRANCH}:{ref}", ok_fail=True)
        base_sha = git("rev-parse", "-q", "--verify", ref, ok_fail=True)   # "" = no live site yet
        base = {}
        if base_sha:
            raw = git("show", f"{base_sha}:showtimes.json", ok_fail=True)
            base = json.loads(raw) if raw else {}
        merged = merge(base, fresh, cinemas, now_berlin())
        body = json.dumps(merged, ensure_ascii=False, indent=1).encode("utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
            if base_sha:
                git("read-tree", base_sha, env=env)
            else:
                git("read-tree", "--empty", env=env)
            files = {}
            if site:
                for f in site.rglob("*"):
                    if f.is_file() and f.name != "showtimes.json":
                        files[f.relative_to(site).as_posix()] = f.read_bytes()
                files[".nojekyll"] = b""
            files["showtimes.json"] = body
            for path, content in files.items():
                blob = git("hash-object", "-w", "--stdin", data=content)
                git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
            tree = git("write-tree", env=env)
        commit = git("commit-tree", tree, "-m", f"Showtimes {merged['generated_at']} ({fresh['origin']})")
        pushed = subprocess.run(
            [GIT, "push", "-q", f"--force-with-lease=refs/heads/{BRANCH}:{base_sha}", origin_remote,
             f"{commit}:refs/heads/{BRANCH}"], cwd=ROOT, capture_output=True, creationflags=NO_WINDOW)
        if pushed.returncode == 0:
            print(f"published ({fresh['origin']}, try {attempt}): {len(merged['showings'])} showings")
            return merged
        err = pushed.stderr.decode(errors="replace")
        if "stale info" not in err and "rejected" not in err and "fetch first" not in err:
            raise RuntimeError(f"push failed: {err.strip()}")
        print(f"the live site changed while publishing (try {attempt}) - merging again")
    raise RuntimeError("could not publish: the live site kept changing")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fresh", required=True, help="this run's results (scraper.run --fresh-out)")
    ap.add_argument("--site", help="folder with the page files to publish too (index.html, core.js)")
    ap.add_argument("--out", help="also write the merged dataset here (for tools/alerts.py)")
    ap.add_argument("--remote", default="origin")
    args = ap.parse_args()
    fresh = json.loads(Path(args.fresh).read_text("utf-8"))
    merged = publish(fresh, args.remote, Path(args.site) if args.site else None)
    if args.out:
        Path(args.out).write_text(json.dumps(merged, ensure_ascii=False, indent=1), "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

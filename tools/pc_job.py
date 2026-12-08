"""Home-PC update job, started by Windows Task Scheduler ("Originalton update", every 3 hours).

    pythonw tools/pc_job.py            # what the scheduled task runs (no window)
    python  tools/pc_job.py --audit    # also force the weekly UCI website audit now

Scrapes ALL cinemas from this PC (including UCI, whose sites block cloud servers, and the
Cineplex cross-check that is unreliable from the cloud) and publishes the results to the live
site via tools/publish.py, which merges per cinema with what the cloud published.
Once a week it also audits the UCI websites (the cloud audit skips them) and files an issue on
mismatches. Everything is logged to %LOCALAPPDATA%\\Originalton\\pc_job.log; no window opens.

Needs: the TMDB key in the user environment variable TMDB_API_KEY, and the GitHub CLI login
(gh auth login) that git uses to push.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Originalton"
LOG = HOME / "pc_job.log"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
AUDIT_EVERY_DAYS = 7
PY = Path(sys.executable).with_name("python.exe") if os.name == "nt" else Path(sys.executable)
GH = shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "slytherinus/originalton"


def log(msg: str) -> None:
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def run(*args: str, env: dict | None = None, timeout: int = 3600) -> int:
    log("$ " + " ".join(args))
    with LOG.open("a", encoding="utf-8") as f:
        p = subprocess.run(args, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, env=env,
                           creationflags=NO_WINDOW, timeout=timeout)
    if p.returncode:
        log(f"exit code {p.returncode}")
    return p.returncode


def user_env(name: str) -> str | None:
    """From this process, else from the saved user variables (set after Task Scheduler started)."""
    if os.environ.get(name):
        return os.environ[name]
    if os.name != "nt":
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return winreg.QueryValueEx(k, name)[0] or None
    except OSError:
        return None


def trim_log(max_bytes: int = 2_000_000) -> None:
    if LOG.exists() and LOG.stat().st_size > max_bytes:
        LOG.write_bytes(LOG.read_bytes()[-max_bytes // 2:])


def main() -> int:
    HOME.mkdir(parents=True, exist_ok=True)
    trim_log()
    log("=== Originalton PC update ===")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    key = user_env("TMDB_API_KEY")
    if not key:
        log("ERROR: TMDB_API_KEY is not set for this Windows user - nothing published. See README "
            "('Home PC updates').")
        return 2
    env["TMDB_API_KEY"] = key
    fresh, merged = HOME / "fresh.json", HOME / "merged.json"
    fresh.unlink(missing_ok=True)

    # the live data, so the scraper can carry over "safeguard since" times etc.
    base = HOME / "base.json"
    git = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"
    ok = run(git, "fetch", "-q", "origin", "+refs/heads/gh-pages:refs/remotes/origin/gh-pages") == 0
    if ok:
        with base.open("wb") as f:
            ok = subprocess.run([git, "show", "origin/gh-pages:showtimes.json"], cwd=ROOT, stdout=f,
                                stderr=subprocess.DEVNULL, creationflags=NO_WINDOW).returncode == 0
    if not ok:
        base.write_text("{}", "utf-8")

    t0 = time.monotonic()
    run(str(PY), "-m", "scraper.run", "--origin", "pc", "--prev", str(base),
        "--out", str(HOME / "preview.json"), "--fresh-out", str(fresh), env=env)
    if not fresh.exists():
        log("ERROR: the scrape produced no results - nothing published")
        return 1
    log(f"scrape took {time.monotonic() - t0:.0f}s")
    if run(str(PY), "tools/publish.py", "--fresh", str(fresh), "--out", str(merged), env=env, timeout=600):
        log("ERROR: publishing failed (no internet, or the GitHub login expired: run 'gh auth login')")
        return 1

    stamp = HOME / "last_audit"
    due = not stamp.exists() or time.time() - stamp.stat().st_mtime > AUDIT_EVERY_DAYS * 86400
    if due or "--audit" in sys.argv:
        out = HOME / "audit.json"
        out.unlink(missing_ok=True)
        run(str(PY), "tools/audit.py", "--origin", "pc", "--json", str(out), env=env)
        token = subprocess.run([GH, "auth", "token"], capture_output=True, text=True,
                               creationflags=NO_WINDOW).stdout.strip()
        if token:
            run(str(PY), "tools/alerts.py", "--audit", str(out),
                env=env | {"GITHUB_TOKEN": token, "GITHUB_REPOSITORY": REPO,
                           "GITHUB_REPOSITORY_OWNER": REPO.split("/")[0]})
        else:
            log("no GitHub login for alerts (run 'gh auth login'); audit result is in " + str(out))
        stamp.touch()
    log("done")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:      # pythonw has no console: make sure every crash ends up in the log
        HOME.mkdir(parents=True, exist_ok=True)
        log(f"CRASH: {type(e).__name__}: {e}")
        sys.exit(1)

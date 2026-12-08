# ov-kino – notes for Claude

## Standing permission: installing tools
If a task needs a tool or app that isn't installed (Node.js, Git, Playwright browsers, Python packages, …),
install it without asking first:
- Use **winget** or **pip** only, from official sources (official winget package IDs such as
  `OpenJS.NodeJS.LTS`, `Git.Git`; packages from PyPI; `python -m playwright install chromium`).
- Afterwards, tell the user exactly what was installed and how.
- If an install needs the user (Windows admin/UAC popup, restarting the editor, a reboot), stop and
  tell them exactly what to click or do.

## Project rules (agreed with the user)
- Certainties only. A showing is listed as **Original** only with an explicit OV/OmU/… label in the
  source; as **German** only with a verified German label or a written confirmation in
  `config/confirmations.toml`; everything else is "not covered". No guessed statuses.
- kinoprogramm.com "Deutsch" and filmstarts "Format: Deutsch" are defaults, never labels.
- TMDB may only remove a showing from Original (dub rule), never add one.
- Be polite to cinema sites: identifiable user agent, robots.txt, rate limit, no bypassing bot protection.
- Booking-link tests must never select or reserve seats.

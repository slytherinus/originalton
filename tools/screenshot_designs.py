"""Screenshot the design pages at desktop and phone width and report console errors.

    python tools/screenshot_designs.py [base_url] [page ...]

Needs the docs folder served, e.g.  python -m http.server 8765 --bind 127.0.0.1 --directory docs
Screenshots go to tools/out/<page>_<viewport>.png (viewport) and ..._full.png (full page).
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent / "out"
VIEWPORTS = {"desktop": dict(viewport={"width": 1366, "height": 900}),
             "phone": dict(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)}


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765/"
    pages = sys.argv[2:] or ["design-a.html", "design-b.html", "design-c.html"]
    OUT.mkdir(parents=True, exist_ok=True)
    problems = 0
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name in pages:
            for vp, opts in VIEWPORTS.items():
                ctx = browser.new_context(locale="en-GB", timezone_id="Europe/Berlin", **opts)
                page = ctx.new_page()
                msgs = []
                page.on("console", lambda m: m.type in ("error", "warning") and msgs.append(f"console.{m.type}: {m.text}"))
                page.on("pageerror", lambda e: msgs.append(f"pageerror: {e}"))
                page.on("requestfailed", lambda r: msgs.append(f"requestfailed: {r.url} ({r.failure})"))
                page.goto(base + name, wait_until="networkidle")
                page.wait_for_timeout(800)
                stem = f"{Path(name).stem}_{vp}"
                page.screenshot(path=str(OUT / f"{stem}.png"))
                page.screenshot(path=str(OUT / f"{stem}_full.png"), full_page=True)
                height = page.evaluate("document.documentElement.scrollHeight")
                # any visible element sticking out past the right edge (also catches clipped content)
                overflow = page.evaluate("""() => {
                    const w = document.documentElement.clientWidth; let n = 0;
                    for (const el of document.querySelectorAll('body *')) {
                        const r = el.getBoundingClientRect();
                        if (r.width && r.right > w + 1 && getComputedStyle(el).position !== 'fixed'
                            && !el.closest('.f-days, .table-wrap')) n++;
                    }
                    return n;
                }""")
                n = page.locator("#list a[href]").count()
                print(f"{stem:20s} links={n:4d} height={height:6d}px h-overflow={overflow} issues={len(msgs)}")
                for m in msgs:
                    print("    ", m)
                problems += len(msgs) + bool(overflow)
                ctx.close()
        browser.close()
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

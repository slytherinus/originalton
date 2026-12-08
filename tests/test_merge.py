"""Per-cinema merge of home-PC and cloud scrapes (user decision 2026-12-08)."""
import unittest
from datetime import datetime

from scraper.merge import merge

CFG = [{"id": "uci", "name": "UCI", "pc_only": True}, {"id": "cp", "name": "CP", "pc_preferred": True},
       {"id": "x", "name": "X"}]
NOW = datetime.fromisoformat("2026-12-08T12:00+01:00")


def rec(cid, origin, checked, ok=True, **kw):
    return {"id": cid, "name": cid.upper(), "ok": ok, "origin": origin, "last_checked": checked,
            "last_attempt": checked or "2026-12-08T12:00+01:00", "counts": {"total": 1}} | kw


def show(cid, tag):
    return {"cinema": cid, "start": "2026-12-09T20:00+01:00", "title": tag}


def data(origin, at, recs, shows):
    return {"generated_at": at, "origin": origin, "cinemas": recs, "showings": shows,
            "tmdb_exclusions": [], "held_back": []}


def titles(d, cid):
    return [s["title"] for s in d["showings"] if s["cinema"] == cid]


class MergeTest(unittest.TestCase):
    def test_freshest_success_wins_per_cinema(self):
        base = data("pc", "2026-12-08T09:00+01:00", [rec("x", "pc", "2026-12-08T09:00+01:00")], [show("x", "pc")])
        fresh = data("cloud", "2026-12-08T12:00+01:00", [rec("x", "cloud", "2026-12-08T12:00+01:00")],
                     [show("x", "cloud")])
        self.assertEqual(titles(merge(base, fresh, CFG, NOW), "x"), ["cloud"])

    def test_failed_run_keeps_the_earlier_success(self):
        base = data("pc", "2026-12-08T09:00+01:00", [rec("x", "pc", "2026-12-08T09:00+01:00")], [show("x", "pc")])
        fresh = data("cloud", "2026-12-08T12:00+01:00", [rec("x", "cloud", None, ok=False, error="403")], [])
        m = merge(base, fresh, CFG, NOW)
        self.assertEqual(titles(m, "x"), ["pc"])
        self.assertEqual(m["cinemas"][-1]["last_failure"]["origin"], "cloud")

    def test_pc_only_kept_24h_then_not_covered(self):
        base = data("pc", "2026-12-08T09:00+01:00", [rec("uci", "pc", "2026-12-07T13:00+01:00")], [show("uci", "pc")])
        fresh = data("cloud", "2026-12-08T12:00+01:00", [], [])
        self.assertEqual(titles(merge(base, fresh, CFG, NOW), "uci"), ["pc"])            # 23 h old
        base["cinemas"][0]["last_checked"] = "2026-12-07T11:00+01:00"                    # 25 h old
        m = merge(base, fresh, CFG, NOW)
        self.assertEqual(titles(m, "uci"), [])
        [u] = [c for c in m["cinemas"] if c["id"] == "uci"]
        self.assertTrue(u["pc_expired"])
        self.assertIn("2026-12-07 11:00", u["warnings"][0])

    def test_degraded_cloud_result_does_not_replace_recent_pc_data(self):
        blocked = {"reason": "filmstarts cross-check unavailable", "since": "2026-12-08T12:00+01:00"}
        base = data("pc", "2026-12-08T06:00+01:00", [rec("cp", "pc", "2026-12-08T06:00+01:00")], [show("cp", "pc")])
        fresh = data("cloud", "2026-12-08T12:00+01:00", [rec("cp", "cloud", "2026-12-08T12:00+01:00",
                                                              rule_blocked=blocked)], [show("cp", "cloud")])
        self.assertEqual(titles(merge(base, fresh, CFG, NOW), "cp"), ["pc"])
        base["cinemas"][0]["last_checked"] = "2026-12-07T06:00+01:00"     # PC data too old -> degraded cloud data
        self.assertEqual(titles(merge(base, fresh, CFG, NOW), "cp"), ["cloud"])

    def test_good_cloud_result_wins_for_pc_preferred(self):
        base = data("pc", "2026-12-08T06:00+01:00", [rec("cp", "pc", "2026-12-08T06:00+01:00")], [show("cp", "pc")])
        fresh = data("cloud", "2026-12-08T12:00+01:00", [rec("cp", "cloud", "2026-12-08T12:00+01:00")],
                     [show("cp", "cloud")])
        self.assertEqual(titles(merge(base, fresh, CFG, NOW), "cp"), ["cloud"])

    def test_publishers_heartbeat(self):
        base = data("pc", "2026-12-08T09:00+01:00", [], []) | {"publishers": {"pc": "2026-12-08T09:00+01:00"}}
        m = merge(base, data("cloud", "2026-12-08T12:00+01:00", [], []), CFG, NOW)
        self.assertEqual(m["publishers"], {"pc": "2026-12-08T09:00+01:00", "cloud": "2026-12-08T12:00+01:00"})

    def test_past_showings_drop(self):
        old = {"cinema": "x", "start": "2026-12-08T10:00+01:00", "title": "past"}
        fresh = data("pc", "2026-12-08T12:00+01:00", [rec("x", "pc", "2026-12-08T12:00+01:00")], [old, show("x", "f")])
        self.assertEqual(titles(merge({}, fresh, CFG, NOW), "x"), ["f"])


if __name__ == "__main__":
    unittest.main()

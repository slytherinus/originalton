"""Which merged live data / audit results open a GitHub issue (and which stay quiet)."""
import unittest

from tools.alerts import audit_alerts, data_alerts

CONF = {"cp": {"requires_crosscheck": True}}
CFG = {"cp": {"pc_preferred": True}, "uci": {"pc_only": True}}
AT = "2026-12-08T12:00+01:00"


def cinema(cid="x", **kw):
    return {"id": cid, "name": cid.upper(), "ok": True, "source": "s", "origin": "cloud",
            "last_checked": AT, "counts": {"total": 5}, "notes": []} | kw


def run(*cinemas, pc=AT):
    data = {"generated_at": AT, "cinemas": list(cinemas), "publishers": {"pc": pc} if pc else {}}
    return [t for t, _ in data_alerts(data, CONF, CFG)]


class DataAlertTest(unittest.TestCase):
    def test_all_fine_is_silent(self):
        self.assertEqual(run(cinema(), cinema("cp", origin="pc"), cinema("uci", origin="pc")), [])

    def test_zero_showings(self):
        self.assertEqual(run(cinema(counts={"total": 0})), ["X: 0 showings"])

    def test_recent_success_is_enough(self):
        # this run failed, but the last good scrape is 3 h old
        self.assertEqual(run(cinema(last_checked="2026-12-08T09:00+01:00",
                                    last_failure={"origin": "cloud", "error": "HTTP 500"})), [])

    def test_no_success_from_either_side_for_hours(self):
        self.assertEqual(run(cinema(ok=False, stale=True, last_checked="2026-12-08T06:00+01:00",
                                    last_failure={"origin": "cloud", "error": "HTTP 500"})),
                         ["X: source unreachable"])

    def test_cloud_only_block_is_silent(self):
        # works from the home PC (last good data from there), fails only in the cloud
        self.assertEqual(run(cinema(ok=False, stale=True, origin="pc", last_checked="2026-12-08T03:00+01:00",
                                    last_failure={"origin": "cloud", "error": "HTTP 403"})), [])

    def test_pc_only_cinema_alerts_only_while_the_pc_runs(self):
        stale = cinema("uci", ok=False, stale=True, origin="pc", last_checked="2026-12-08T03:00+01:00",
                       last_failure={"origin": "pc", "error": "HTTP 403"})
        self.assertEqual(run(stale), ["UCI: source unreachable"])            # PC published at 12:00
        self.assertEqual(run(stale, pc="2026-12-08T03:00+01:00"), [])          # PC off since 03:00

    def test_expired_pc_data_is_silent(self):
        self.assertEqual(run(cinema("uci", pc_expired=True, origin=None, counts={"total": 0}),
                             pc="2026-12-07T08:00+01:00"), [])

    def test_pc_silent_for_48_hours(self):
        self.assertEqual(run(cinema(), pc="2026-12-06T11:00+01:00"), ["Home PC hasn't published for 48 hours"])

    def test_safeguard_from_the_pc_alerts(self):
        rb = {"reason": "kinoprogramm.com and filmstarts disagree on OV this run", "since": AT}
        self.assertEqual(run(cinema("cp", origin="pc", rule_blocked=rb)), ["CP: Cineplex safeguard tripped"])

    def test_safeguard_from_the_cloud_is_silent(self):
        rb = {"reason": "kinoprogramm.com and filmstarts disagree on OV this run", "since": AT}
        self.assertEqual(run(cinema("cp", origin="cloud", rule_blocked=rb)), [])

    def test_safeguard_unavailable_only_when_persistent(self):
        rb = {"reason": "filmstarts cross-check unavailable", "since": "2026-12-08T06:00+01:00"}
        self.assertEqual(run(cinema("cp", origin="pc", rule_blocked=rb)), [])
        rb["since"] = "2026-12-07T20:00+01:00"
        self.assertEqual(run(cinema("cp", origin="pc", rule_blocked=rb)), ["CP: Cineplex safeguard tripped"])

    def test_safeguard_ignored_without_confirmation(self):
        rb = {"reason": "kinoprogramm.com has no version info for this cinema", "since": "2026-12-01T00:00+01:00"}
        self.assertEqual(run(cinema("arnsberg", origin="pc", rule_blocked=rb)), [])

    def test_tmdb_failure(self):
        self.assertEqual(run(cinema(notes=["TMDB lookup failed (HTTPError); treated as no match"])),
                         ["TMDB lookups failing"])


class AuditAlertTest(unittest.TestCase):
    def test_one_issue_per_cinema(self):
        a = {"generated_at": "t", "problems": [
            {"cinema": "a", "name": "A", "kind": "MISSED", "detail": "1"},
            {"cinema": "a", "name": "A", "kind": "EXTRA", "detail": "2"},
            {"cinema": "b", "name": "B", "kind": "UNREADABLE", "detail": "3"}]}
        self.assertEqual([t for t, _ in audit_alerts(a)],
                         ["A: website audit found mismatches", "B: website audit could not read the website"])

    def test_clean_audit_is_silent(self):
        self.assertEqual(audit_alerts({"generated_at": "t", "problems": []}), [])


if __name__ == "__main__":
    unittest.main()

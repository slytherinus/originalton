"""Which scrape/audit results open a GitHub issue (and which stay quiet)."""
import unittest

from tools.alerts import audit_alerts, data_alerts

CONF = {"cp": {"requires_crosscheck": True}}


def cinema(cid="x", **kw):
    return {"id": cid, "name": cid.upper(), "ok": True, "source": "s", "counts": {"total": 5}, "notes": []} | kw


def run(*cinemas, at="2026-12-08T12:00+01:00"):
    return [t for t, _ in data_alerts({"generated_at": at, "cinemas": list(cinemas)}, CONF)]


class DataAlertTest(unittest.TestCase):
    def test_all_fine_is_silent(self):
        self.assertEqual(run(cinema(), cinema("cp")), [])

    def test_zero_showings(self):
        self.assertEqual(run(cinema(counts={"total": 0})), ["X: 0 showings"])

    def test_one_failed_run_is_not_enough(self):
        self.assertEqual(run(cinema(ok=False, failing_since="2026-12-08T09:00+01:00")), [])

    def test_failing_for_hours(self):
        self.assertEqual(run(cinema(ok=False, failing_since="2026-12-08T06:00+01:00", error="HTTPError 500")),
                         ["X: source unreachable"])

    def test_safeguard_disagreement_alerts_at_once(self):
        rb = {"reason": "kinoprogramm.com and filmstarts disagree on OV this run", "since": "2026-12-08T12:00+01:00"}
        self.assertEqual(run(cinema("cp", rule_blocked=rb)), ["CP: Cineplex safeguard tripped"])

    def test_safeguard_unavailable_only_when_persistent(self):
        rb = {"reason": "filmstarts cross-check unavailable", "since": "2026-12-08T06:00+01:00"}
        self.assertEqual(run(cinema("cp", rule_blocked=rb)), [])
        rb["since"] = "2026-12-07T20:00+01:00"
        self.assertEqual(run(cinema("cp", rule_blocked=rb)), ["CP: Cineplex safeguard tripped"])

    def test_safeguard_ignored_without_confirmation(self):
        # Arnsberg/Olpe: rule never applies there, so "no version info" is the normal state.
        rb = {"reason": "kinoprogramm.com has no version info for this cinema", "since": "2026-12-01T00:00+01:00"}
        self.assertEqual(run(cinema("arnsberg", rule_blocked=rb)), [])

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

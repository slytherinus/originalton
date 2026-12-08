"""Parser tests against saved real responses (fixtures from 2026-12-07).

If a cinema changes its site, re-save a fresh response into tests/fixtures and update
the expectations here.
"""
import json
import unittest
from datetime import datetime
from pathlib import Path

from scraper.adapters import cinestar, cineprog, cineweb, filmstarts, kinoprogramm, sweetsixteen, tribe_events, uci, ufc, wp_theatre
from scraper.models import BOOKING_CINEMA, BOOKING_FILM, BOOKING_SEATS, BOOKING_SHOWING, GERMAN, ORIGINAL
from scraper.timeutil import CET

FX = Path(__file__).parent / "fixtures"
TICKETING = "https://webticketing3.cinestar.de/?cinemaId=33931&movieSessionId=%SYSTEM_SESSION_ID%"


def find(showings, title_part, when):
    return [s for s in showings if title_part in s.title and s.start == when]


class CineStarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads((FX / "cinestar_show_15.json").read_text("utf-8"))
        cls.s = cinestar.parse(data, "cinestar-dortmund", TICKETING, "https://www.cinestar.de/kino-dortmund")

    def test_count(self):
        self.assertEqual(len(self.s), 655)

    def test_english_omu(self):
        [x] = find(self.s, "Panem", datetime(2026, 12, 9, 13, 45, tzinfo=CET))
        self.assertEqual(x.version, ORIGINAL)
        self.assertEqual(x.audio_langs, ("en",))
        self.assertIn("movieSessionId=", x.booking_url)
        self.assertNotIn("%SYSTEM_SESSION_ID%", x.booking_url)
        self.assertEqual(x.booking_level, BOOKING_SEATS)
        self.assertTrue(x.poster_url and x.poster_url.startswith("http"))

    def test_formats(self):
        imax = [s for s in self.s if "IMAX" in s.formats]
        self.assertTrue(imax)                        # Dortmund has an IMAX screen (Saal 8)
        self.assertTrue(all(isinstance(s.formats, tuple) for s in self.s))

    def test_ukrainian_is_flagged_non_english(self):
        ice = [s for s in self.s if s.title.startswith("Ice Age") and "LANG_UK" in s.raw_label]
        self.assertTrue(all(s.audio_nonenglish for s in ice))
        mayan = [s for s in self.s if s.title.startswith("Mayan")]
        self.assertTrue(all(s.audio_nonenglish for s in mayan))   # LANG_IN: imprecise, but not English

    def test_german(self):
        german = [s for s in self.s if s.title == "Wie verhext"]
        self.assertTrue(german)
        self.assertTrue(all(s.version == GERMAN for s in german))

    def test_ukrainian_labelled_ov_keeps_audio(self):
        ice = [s for s in self.s if s.title.startswith("Ice Age") and "LANG_UK" in s.raw_label]
        self.assertTrue(ice)
        self.assertTrue(all(s.version == ORIGINAL and s.audio_langs == ("uk",) for s in ice))

    def test_indian_language_group_is_not_precise(self):
        mayan = [s for s in self.s if s.title.startswith("Mayan")]
        self.assertTrue(mayan)
        self.assertTrue(all(s.version == ORIGINAL and s.audio_langs == () for s in mayan))

    def test_attribute_rules(self):
        self.assertEqual(cinestar.classify_attributes(["2D", "LANG_DE"])[0], GERMAN)
        self.assertEqual(cinestar.classify_attributes(["2D"])[0], None)          # no language at all
        # OV + Korean + German, no subtitles: the website shows only "Deutsch" (BTS live viewing,
        # audit 2026-12-08) -> contradictory, not covered
        v, label, audio = cinestar.classify_attributes(["AUDIO_OV", "LANG_KO", "SoVo", "LANG_DE"])
        self.assertEqual((v, audio), (None, ()))
        self.assertTrue(label.startswith("conflict: "))
        # German-language opera with subtitles is a real OmU (Live aus der MET: Parsifal)
        v, _, audio = cinestar.classify_attributes(["2D", "AUDIO_OmU", "LANG_DE", "OV", "OMU", "SUBS", "LANG_ALL"])
        self.assertEqual((v, audio), (ORIGINAL, ("de",)))


class CinewebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads((FX / "cineweb_schauburg.json").read_text("utf-8"))
        cls.s = cineweb.parse(data, "schauburg-dortmund", "https://schauburg-kino.com")

    def test_count(self):
        self.assertEqual(len(self.s), 64)
        # 14 by release value ("OmU") + 3 labelled only by their series heading
        self.assertEqual(sum(s.version == ORIGINAL for s in self.s), 17)

    def test_series_heading_is_a_label(self):
        # website prints "Kin-O-Ton - Filme in der Originalversion mit deutschen Untertiteln" above
        # this showing; its release value is only "2D"
        [x] = find(self.s, "La Bola negra", datetime(2026, 12, 13, 19, 45, tzinfo=CET))
        self.assertEqual(x.version, ORIGINAL)
        self.assertIn("Kin-O-Ton", x.raw_label)
        # same film in the plain "Digital 4K" group: no marking -> no info
        [y] = find(self.s, "La Bola negra", datetime(2026, 12, 14, 20, 0, tzinfo=CET))
        self.assertIsNone(y.version)
        # "Theater im Kino - Originalversion mit deutschen Untertiteln" + release "2D"
        el = [s for s in self.s if s.title.startswith("Poreia Theatre")]
        self.assertTrue(el and all(s.version == ORIGINAL for s in el))

    def test_series_label_synthetic(self):
        data = {"films": [{"filmTitle": "X", "performances": [
            {"attributeName": "Cinema Original Soundtrack - Original version with subtitles",
             "performances": {"1": {"date": "2026-12-20", "time": "20:00:00", "releases": {"2D": "2D"}}}},
            {"attributeName": "Deutsche Fassung",
             "performances": {"2": {"date": "2026-12-21", "time": "20:00:00", "releases": {"OmU": "OmU"}}}},
        ]}]}
        a, b = cineweb.parse(data, "c", "https://example.org")
        self.assertEqual(a.version, ORIGINAL)                 # English wording counts
        self.assertIsNone(b.version)                          # contradicting labels -> no info
        self.assertTrue(b.extra.get("not_german"))

    def test_omu_with_booking_link(self):
        [x] = find(self.s, "You Can See Everything", datetime(2026, 12, 8, 20, 15, tzinfo=CET))
        self.assertEqual(x.version, ORIGINAL)
        self.assertTrue(x.raw_label.startswith("OmU | series: Kin-O-Ton"))
        self.assertEqual(x.booking_url, "https://ticket-cloud.de/Schauburg-Dortmund/Show/308895")
        self.assertEqual(x.booking_level, BOOKING_SEATS)
        self.assertEqual(x.year, 2026)
        self.assertTrue(x.poster_url)

    def test_2d_is_no_info(self):
        lm = [s for s in self.s if s.title == "Lieblingsmenschen"]
        self.assertTrue(lm)
        self.assertTrue(all(s.version is None for s in lm))


class KinoprogrammTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        page = (FX / "kinoprogramm_pollux.html").read_text("utf-8")
        cls.s = kinoprogramm.parse(page, "pollux-paderborn", "https://www.cineplex.de/paderborn/programm")
        cls.fs = filmstarts.parse((FX / "filmstarts_pollux.html").read_text("utf-8"))

    def test_deutsch_is_never_a_label(self):
        self.assertTrue(self.s)
        self.assertFalse(any(s.version == GERMAN for s in self.s))

    def test_original_labels(self):
        [x] = find(self.s, "Violent Night", datetime(2026, 12, 7, 19, 45, tzinfo=CET))
        self.assertEqual(x.version, ORIGINAL)
        self.assertEqual(x.raw_label, "Originalfassung")
        [y] = find(self.s, "You Can See Everything", datetime(2026, 12, 7, 19, 15, tzinfo=CET))
        self.assertEqual(y.raw_label, "Original mit Untertiteln")

    def test_filmstarts_parse_and_link_decode(self):
        # fixture has 37 data-showtime-time entries, 10 carrying Localization.Version.Original
        self.assertEqual(len(self.fs), 37)
        self.assertEqual(sum(f.is_original for f in self.fs), 10)
        vn = [f for f in self.fs if f.start == datetime(2026, 12, 7, 19, 45, tzinfo=CET)]
        self.assertEqual(vn[0].booking_url, "https://tickets.cineplex.de/checkout/352/B90A1C00023FWBXJYB")

    def test_crosscheck_agrees_on_fixture_days(self):
        kept, notes = kinoprogramm.crosscheck(list(self.s), self.fs)
        self.assertEqual(notes, [])
        x = find(kept, "Violent Night", datetime(2026, 12, 7, 19, 45, tzinfo=CET))[0]
        self.assertTrue(x.booking_url.startswith("https://tickets.cineplex.de/checkout/"))
        self.assertEqual(x.booking_level, BOOKING_SHOWING)
        # beyond filmstarts' days: cinema programme page only
        later = [s for s in kept if s.extra.get("crosscheck") == "no filmstarts data for this day"]
        self.assertTrue(all(s.booking_level == BOOKING_CINEMA for s in later))

    def test_format_suffixes(self):
        self.assertEqual(kinoprogramm._format_tokens("deutschmxp-3d", "Deutsch MXP 3D")[:2], ["mxp", "3d"])
        fm = [s for s in self.s if "MXP" in s.formats or "PLF" in s.formats]
        self.assertTrue(fm)

    def test_crosscheck_drops_disagreement(self):
        fs = [f for f in self.fs if f.start != datetime(2026, 12, 7, 19, 45, tzinfo=CET)]
        kept, notes = kinoprogramm.crosscheck(list(self.s), fs)
        self.assertFalse(find(kept, "Violent Night", datetime(2026, 12, 7, 19, 45, tzinfo=CET)))
        self.assertEqual(len(notes), 1)


class CineplexRuleGateTest(unittest.TestCase):
    """The 'unmarked = German' rule only runs when kinoprogramm provably carries OV markings."""

    @classmethod
    def setUpClass(cls):
        page = (FX / "kinoprogramm_pollux.html").read_text("utf-8")
        cls.s = kinoprogramm.parse(page, "pollux-paderborn", "u")
        cls.fs = filmstarts.parse((FX / "filmstarts_pollux.html").read_text("utf-8"))

    def test_gate_passes_on_agreement(self):
        kept, notes = kinoprogramm.crosscheck(list(self.s), self.fs)
        self.assertIsNone(kinoprogramm.german_rule_gate(kept, notes, True))

    def test_gate_blocks_on_disagreement_and_marks_showing(self):
        fs = list(self.fs)
        # filmstarts flags an extra OV at a time where kinoprogramm only has "deutsch"
        de = next(s for s in self.s if s.version is None and s.start.date() == fs[0].start.date())
        fs.append(filmstarts.FsShowtime(de.start, True, None))
        kept, notes = kinoprogramm.crosscheck([kinoprogramm.RawShowing(**{**vars(s), "extra": dict(s.extra)})
                                               for s in self.s], fs)
        self.assertIsNotNone(kinoprogramm.german_rule_gate(kept, notes, True))
        self.assertTrue(all(s.extra.get("not_german") for s in kept if s.start == de.start and s.version is None))

    def test_gate_blocks_without_version_info(self):
        bare = [kinoprogramm.RawShowing(**{**vars(s), "extra": {"kp_labelled": False}}) for s in self.s]
        self.assertIn("no version info", kinoprogramm.german_rule_gate(bare, [], True))
        self.assertIn("unavailable", kinoprogramm.german_rule_gate(list(self.s), [], False))


class UciTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = uci.parse((FX / "uci_paderborn.html").read_text("utf-8"), "uci-paderborn")

    def test_counts(self):
        self.assertEqual(len(self.s), 324)                      # unique booking links on the page
        self.assertEqual(sum(s.version == ORIGINAL for s in self.s), 11)
        self.assertFalse(any(s.version == GERMAN for s in self.s))   # UCI has no German token

    def test_omu_showing(self):
        [x] = find(self.s, "Panem", datetime(2026, 12, 8, 19, 45, tzinfo=CET))
        self.assertEqual((x.version, x.raw_label), (ORIGINAL, "omu|2d|465"))
        self.assertIn("perf_id=D8792000023DUBRXMB", x.booking_url)
        self.assertEqual(x.booking_level, BOOKING_SHOWING)
        self.assertTrue(x.poster_url.startswith("https://www.uci-kinowelt.de/"))
        self.assertIn("3D", {f for s in self.s for f in s.formats})


class CineprogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        page = (FX / "cineprog_unna.html").read_text("utf-8")
        cls.s = cineprog.parse(cineprog.extract(page), "kinorama-unna", "https://www.filmcenter-unna.de")

    def test_counts(self):
        self.assertEqual(len(self.s), 236)        # = unique kinoheld showIds on the page
        self.assertEqual(sum(s.version == ORIGINAL for s in self.s), 13)

    def test_omu_flag_and_link(self):
        [x] = find(self.s, "You Can See Everything", datetime(2026, 12, 8, 19, 0, tzinfo=CET))
        self.assertEqual(x.version, ORIGINAL)
        self.assertIn("showId=41249", x.booking_url)
        self.assertIn("Dolby Atmos", {f for s in self.s if s.title == "Wie Verhext" for f in s.formats})

    def test_multiple_showings_per_day_are_kept(self):
        by_day = {}
        for s in self.s:
            by_day.setdefault((s.title, s.start.date()), []).append(s)
        self.assertTrue(any(len(v) > 1 for v in by_day.values()))

    def test_kinoheld_links_open_the_seat_map(self):
        self.assertEqual({s.booking_level for s in self.s if "kinoheld.de" in s.booking_url}, {BOOKING_SEATS})


class TribeEventsTest(unittest.TestCase):
    """Kino Babylon (Pelmke): version labels live in the event title."""

    @classmethod
    def setUpClass(cls):
        events = json.loads((FX / "pelmke_events.json").read_text("utf-8"))
        cls.s = tribe_events.parse(events, "babylon-hagen", "kino-programm")

    def test_only_cinema_events(self):
        self.assertEqual(len(self.s), 29)
        self.assertFalse([s for s in self.s if "Comedy" in s.title or "Kneipenquiz" in s.title])

    def test_description_statement_is_a_label(self):
        [x] = find(self.s, "Der zweite Anschlag", datetime(2026, 12, 8, 17, 30, tzinfo=CET))
        self.assertEqual(x.version, ORIGINAL)
        self.assertEqual(x.audio_langs, ("de", "tr"))
        self.assertIn("Deutsch und Türkisch mit deutschen Untertiteln", x.raw_label)

    def test_dated_label_in_a_date_list_is_not_applied(self):
        # "Alle Termine: ... 11.12. 22.00 (OmdU English)" in the 19:00 event's text
        [x] = find(self.s, "Sinn und Sinnlichkeit", datetime(2026, 12, 11, 19, 0, tzinfo=CET))
        self.assertIsNone(x.version)

    def test_short_film_programme_is_unsure(self):
        [x] = [s for s in self.s if s.title == "Kurze Filme am kürzesten Tag"]
        self.assertIsNone(x.version)
        self.assertIn("several films", x.extra["description_unsure"])

    def test_title_tag_is_a_label(self):
        ov = [s for s in self.s if s.version == ORIGINAL and "title tag" in s.raw_label]
        self.assertEqual([(s.title, s.start) for s in ov],
                         [("Sinn und Sinnlichkeit (OmdU English)", datetime(2026, 12, 11, 22, 0, tzinfo=CET)),
                          ("Sinn und Sinnlichkeit (OmdU English)", datetime(2026, 12, 29, 20, 0, tzinfo=CET))])
        [plain] = find(self.s, "Sinn und Sinnlichkeit", datetime(2026, 12, 11, 19, 0, tzinfo=CET))
        self.assertIsNone(plain.version)          # unlabelled = no info, not German


class SweetSixteenTest(unittest.TestCase):
    """The cinema's own film facts override kinoprogramm.com."""

    def test_voiceover_fact_overrides_listing(self):
        from scraper.labels import apply_site_facts
        from scraper.models import RawShowing
        facts = sweetsixteen.film_facts((FX / "sweetsixteen_home.html").read_text("utf-8"))
        text = facts["From Inside Out – Die Architektur von Peter Zumthor (Bundesstart)"]
        r = RawShowing(cinema_id="s", title="FROM INSIDE OUT - Die Architektur von Peter Zumthor",
                       start=datetime(2026, 12, 8, 20, 30, tzinfo=CET), raw_label="Original mit Untertiteln",
                       version=ORIGINAL, label_source="kinoprogramm.com", booking_url="x")
        apply_site_facts([r], text, "cinema website")
        self.assertIn("Voiceover", r.extra["voiceover"])


class WpTheatreTest(unittest.TestCase):
    """bambi Gütersloh: "OMU: TITLE" prefix is the label; repeated listings count once."""

    @classmethod
    def setUpClass(cls):
        cls.s = wp_theatre.parse((FX / "bambi_programm.html").read_text("utf-8"), "bambi")

    def test_prefix_label_and_dedup(self):
        self.assertEqual(len(self.s), 56)
        ov = [(s.title, s.start) for s in self.s if s.version == ORIGINAL]
        self.assertEqual(ov, [("OMU: MARSUPILAMI", datetime(2026, 12, 17, 20, 0, tzinfo=CET)),
                              ("OMU: MARSUPILAMI", datetime(2026, 12, 20, 17, 30, tzinfo=CET))])
        [bola] = find(self.s, "LA BOLA NEGRA", datetime(2026, 12, 8, 19, 45, tzinfo=CET))
        self.assertIsNone(bola.version)
        self.assertEqual(bola.booking_level, BOOKING_FILM)


class UfcTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = ufc.parse((FX / "ufc.html").read_text("utf-8"), "ufc", "https://ufc.tu-dortmund.de",
                          datetime(2026, 12, 8).date())

    def test_semester_dates_and_omu(self):
        self.assertEqual(len(self.s), 19)
        [d] = find(self.s, "Das Drama (OmU)", datetime(2026, 12, 14, 20, 15, tzinfo=CET))
        self.assertEqual(d.version, ORIGINAL)
        [inv] = [s for s in self.s if s.title == "The Invite (OmU)"]
        self.assertEqual(inv.start.year, 2027)    # January/February belong to next year
        [r] = find(self.s, "Rocky", datetime(2026, 12, 9, 20, 15, tzinfo=CET))
        self.assertIsNone(r.version)


if __name__ == "__main__":
    unittest.main()

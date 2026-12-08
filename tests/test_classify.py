import unittest
from datetime import datetime

from scraper.classify import classify, showing_language
from scraper.labels import clean_title, version_from_text
from scraper.models import GERMAN, ORIGINAL, RawShowing, TmdbInfo
from scraper.timeutil import CEST, CET, berlin, to_berlin

ICE_AGE = TmdbInfo(1, "Ice Age", "Ice Age 6", "en", ("en",))
OPERA = None   # no confident TMDB match


def raw(version, label="", audio=(), title="Film"):
    return RawShowing("c", title, datetime(2026, 12, 9, 20, 0, tzinfo=CET), label, version, "test", "u",
                      audio_langs=audio)


VERIFIED = {"german_label_verified": True}
UNVERIFIED = {"german_label_verified": False}
CONFIRMED = {"unlabelled_is_german": True, "date": "2026-12-20", "source": "email"}


class ClassifyTest(unittest.TestCase):
    def test_labelled_original(self):
        c = classify(raw(ORIGINAL, "OmU", ("en",)), UNVERIFIED, None, ICE_AGE)
        self.assertEqual(c.status, "original")

    def test_ukrainian_dub_is_removed_by_tmdb(self):
        c = classify(raw(ORIGINAL, "LANG_UK,OV", ("uk",)), VERIFIED, None, ICE_AGE)
        self.assertEqual((c.status, c.dub_language, c.tmdb_exclusion), ("dubbed", "uk", True))

    def test_non_english_audio_without_tmdb_match_is_held_back(self):
        c = classify(raw(ORIGINAL, "LANG_UK,OV", ("uk",)), VERIFIED, None, OPERA)
        self.assertIsNone(c.status)
        self.assertTrue(c.held_back)
        self.assertIn("can't verify it isn't a dub", c.reason)
        # imprecise non-English group (e.g. LANG_IN) without a language code: also held back
        r = raw(ORIGINAL, "LANG_IN,OV")
        r.audio_nonenglish = True
        self.assertTrue(classify(r, VERIFIED, None, None).held_back)

    def test_english_or_unstated_audio_without_tmdb_match_goes_by_label(self):
        self.assertEqual(classify(raw(ORIGINAL, "OV", ("en",)), VERIFIED, None, OPERA).status, "original")
        self.assertEqual(classify(raw(ORIGINAL, "OmU"), UNVERIFIED, None, OPERA).status, "original")

    def test_no_explicit_audio_goes_by_label(self):
        c = classify(raw(ORIGINAL, "Originalfassung"), UNVERIFIED, None, ICE_AGE)
        self.assertEqual(c.status, "original")

    def test_one_matching_language_is_enough(self):
        c = classify(raw(ORIGINAL, "x", ("de", "en")), VERIFIED, None, ICE_AGE)
        self.assertEqual(c.status, "original")

    def test_tmdb_never_adds_original(self):
        c = classify(raw(None, ""), UNVERIFIED, None, ICE_AGE)
        self.assertIsNone(c.status)

    def test_german_needs_verified_label(self):
        self.assertEqual(classify(raw(GERMAN, "LANG_DE"), VERIFIED, None, None).status, "german")
        self.assertIsNone(classify(raw(GERMAN, "Deutsch"), UNVERIFIED, None, None).status)

    def test_written_confirmation(self):
        c = classify(raw(None, ""), UNVERIFIED, CONFIRMED, None)
        self.assertEqual(c.status, "german")
        self.assertIn("2026-12-20", c.reason)
        # a confirmation never overrides an explicit OV label
        self.assertEqual(classify(raw(ORIGINAL, "OV"), UNVERIFIED, CONFIRMED, None).status, "original")

    def test_language(self):
        self.assertEqual(showing_language(raw(ORIGINAL, "OmU", ("en",)), "original", None), "en")
        self.assertEqual(showing_language(raw(ORIGINAL, "OV"), "original", ICE_AGE), "en")
        self.assertIsNone(showing_language(raw(ORIGINAL, "OV"), "original", None))


CINEPLEX = {"unlabelled_is_german": True, "requires_crosscheck": True, "date": "2026-12-07",
            "source": "cineplex.de", "reason": "Cineplex marks all OV showings; this one isn't marked"}


class CineplexRuleTest(unittest.TestCase):
    def test_unmarked_is_german_with_reason(self):
        r = raw(None, "Deutsch (kinoprogramm default, not a label)")
        r.extra["crosscheck_ok"] = True
        c = classify(r, UNVERIFIED, CINEPLEX, None)
        self.assertEqual((c.status, c.reason), ("german", "Cineplex marks all OV showings; this one isn't marked"))

    def test_not_applied_without_crosscheck(self):
        self.assertIsNone(classify(raw(None, "x"), UNVERIFIED, CINEPLEX, None).status)

    def test_never_overrides_ov_or_conflict(self):
        r = raw(ORIGINAL, "Originalfassung"); r.extra["crosscheck_ok"] = True
        self.assertEqual(classify(r, UNVERIFIED, CINEPLEX, None).status, "original")
        r = raw(None, "x"); r.extra.update(crosscheck_ok=True, not_german=True)
        self.assertIsNone(classify(r, UNVERIFIED, CINEPLEX, None).status)


class TitleTagTest(unittest.TestCase):
    def test_tags(self):
        from scraper.labels import version_from_title
        for t in ["Arsa (OmU)", "Dune (engl. OV)", "Hadoota (arab. OmeU)", "Film - OmU", "Film OV",
                  "Film [Originalfassung mit Untertiteln]", "Film (Original version with subtitles)", "Film (OmdU)",
                  "OMU: MARSUPILAMI", "OmU: Film", "Sinn und Sinnlichkeit (OmdU English)"]:
            self.assertEqual(version_from_title(t)[0], ORIGINAL, t)
        for t in ["Die Original-Story", "Originals", "Ovid", "Film (1946)", "Gov", "Film - Best of Cinema",
                  "Das Original", "OV-Projekt Teil 2", "Ovation: Ein Film", "OVERLORD: Teil 2"]:
            self.assertIsNone(version_from_title(t)[0], t)

    def test_apply_fills_missing_and_flags_conflict(self):
        from scraper.labels import apply_title_tag
        r = raw(None, "2D", title="Arsa (OmU)"); apply_title_tag(r)
        self.assertEqual(r.version, ORIGINAL)
        self.assertIn("title tag (OmU)", r.raw_label)
        r = raw(GERMAN, "LANG_DE", title="Arsa (OmU)"); apply_title_tag(r)
        self.assertIsNone(r.version)
        self.assertTrue(r.extra["not_german"])


class DescriptionTest(unittest.TestCase):
    """User decisions 2026-12-08: clear statements in the cinema's own description count;
    a voice-over is never Original."""

    def test_statements(self):
        from scraper.labels import description_facts as d
        for text, v in [("Dok. Deutsch und Türkisch mit deutschen Untertiteln", ORIGINAL),
                        ("polnische Sprachfassung mit deutschen Untertiteln", ORIGINAL),
                        ("ORIGINAL FRANZÖSISCHE FASSUNG mit dt. Untertiteln", ORIGINAL),
                        ("Wir zeigen den Film in der deutschen Fassung.", GERMAN),
                        ("Wie Verhext (ukrainische Sprachfassung)", None),          # a dub, not an original
                        ("Die Originalversion von 1980 war ein Erfolg.", None),    # prose
                        ("Deutsch mit deutschen Untertiteln (barrierefrei)", None),
                        ("Läuft in deutscher Fassung und am Dienstag als OmU", None)]:   # both -> unsure
            self.assertEqual(d(text)["version"], v, text)
        self.assertTrue(d("Doku: Originalfassung mit deutschen Voiceover und ggf. Untertiteln")["voiceover"])

    def test_film_text_does_not_fill_a_mixed_entry(self):
        from scraper.labels import apply_description
        a, b = raw(ORIGINAL, "OmU"), raw(None, "")
        apply_description([a, b], "englische Sprachfassung mit deutschen Untertiteln")
        self.assertEqual((a.version, b.version), (ORIGINAL, None))

    def test_voiceover_is_never_original(self):
        r = raw(ORIGINAL, "Original mit Untertiteln")
        r.extra["voiceover"] = "Originalfassung mit deutschen Voiceover"
        self.assertIsNone(classify(r, {}, None, None).status)
        r = raw(ORIGINAL, "OmU", title="Doku (Voice-Over)")
        self.assertIsNone(classify(r, {}, None, None).status)

    def test_description_german_counts(self):
        from scraper.labels import apply_description
        r = raw(None, "")
        apply_description([r], "Der Film läuft in deutscher Fassung.")
        self.assertEqual(classify(r, {}, None, None).status, "german")


class LabelTest(unittest.TestCase):
    def test_version_from_text(self):
        for t in ["OV", "OmU", "OmeU", "OmdU", "OmU+", "O.m.U.", "Originalfassung", "Original mit Untertiteln",
                  "Original mit englischen Untertiteln", "original version", "2D, OV"]:
            self.assertEqual(version_from_text(t), ORIGINAL, t)
        for t in ["Deutsch", "DF", "deutsche Fassung", "2D Deutsch"]:
            self.assertEqual(version_from_text(t), GERMAN, t)
        for t in ["2D", "3D", "HFR", "Dolby Atmos", "", "Best of"]:
            self.assertIsNone(version_from_text(t), t)

    def test_formats(self):
        from scraper.labels import formats_from_tokens
        self.assertEqual(formats_from_tokens(["IMAX", "3D", "OV"]), ("IMAX", "3D"))
        self.assertEqual(formats_from_tokens(["Auditorium.Experience.DolbyAtmos", "Auditorium.Experience.DBox",
                                              "Auditorium.Experience.PLF"]), ("Dolby Atmos", "D-BOX", "PLF"))
        self.assertEqual(formats_from_tokens(["V-MAX", "Recliner", "2D"]), ("V-MAX",))
        self.assertEqual(formats_from_tokens(["Deutsch", "Best of"]), ())

    def test_clean_title(self):
        self.assertEqual(clean_title("Mayan – Chapter 1 (Malayalam OmeU)"), "Mayan – Chapter 1")
        self.assertEqual(clean_title("Drive - Best of Cinema"), "Drive")
        self.assertEqual(clean_title("Preview: Dune: Part Three"), "Dune: Part Three")


class TimeTest(unittest.TestCase):
    def test_dst_boundaries(self):
        self.assertEqual(berlin(datetime(2026, 3, 29, 1, 59)).tzinfo, CET)
        self.assertEqual(berlin(datetime(2026, 3, 29, 3, 0)).tzinfo, CEST)
        self.assertEqual(berlin(datetime(2026, 10, 25, 3, 0)).tzinfo, CET)
        self.assertEqual(berlin(datetime(2026, 12, 9, 20, 0)).utcoffset().total_seconds(), 3600)
        self.assertEqual(to_berlin(datetime(2026, 7, 1, 12, 0, tzinfo=CET)).hour, 13)


if __name__ == "__main__":
    unittest.main()

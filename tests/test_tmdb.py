"""TMDB matching with a fake API (no network)."""
import unittest

from scraper.tmdb import Tmdb, fold, normalize


class FakeTmdb(Tmdb):
    def __init__(self, search, details):
        super().__init__(http=None, cache_path="/nonexistent/cache.json", api_key="x")
        self.search, self.details = search, details

    def _get(self, path, params):
        if path == "/search/movie":
            return {"results": self.search.get(params["query"], [])}
        mid = int(path.rsplit("/", 1)[1])
        return self.details[mid]


def cand(i, title, year, original=None):
    return {"id": i, "title": title, "original_title": original or title, "release_date": f"{year}-01-01"}


def det(runtime, cast=(), directors=(), lang="tr"):
    return {"runtime": runtime, "title": "t", "original_title": "o", "original_language": lang,
            "spoken_languages": [{"iso_639_1": lang}], "poster_path": None,
            "credits": {"cast": [{"name": n} for n in cast],
                        "crew": [{"name": n, "job": "Director"} for n in directors]}}


META = {"ov_title": "2 Aile Arasinda", "year": "2026", "runtime": 143, "people": ["Engin Günaydin", "Demet Evgar"]}


class MetaMatchTest(unittest.TestCase):
    def test_fold(self):
        self.assertEqual(fold(normalize("2 Aile Arasında")), fold(normalize("2 Aile Arasinda")))
        self.assertEqual(fold(normalize("Çatlı 2")), "catli 2")

    def test_unique_confirmed_match(self):
        t = FakeTmdb({"2 Aile Arasinda": [cand(1, "2 Aile Arasında", 2026), cand(2, "2 Aile Arasında", 2019)]},
                     {1: det(137, cast=["Engin Günaydın"]), 2: det(140, cast=["Engin Günaydın"])})
        info, why = t.match_with_meta("2 Aile Arasinda", META)
        self.assertEqual(info.tmdb_id, 1)          # the 2019 film is outside the year window
        self.assertIn("unique confirmed", why)

    def test_two_confirmed_candidates_is_ambiguous(self):
        t = FakeTmdb({"2 Aile Arasinda": [cand(1, "2 Aile Arasında", 2026), cand(2, "2 Aile Arasinda", 2025)]},
                     {1: det(143), 2: det(141)})
        info, why = t.match_with_meta("2 Aile Arasinda", META)
        self.assertIsNone(info)
        self.assertIn("2 confirmed candidates", why)

    def test_title_and_year_alone_are_not_enough(self):
        t = FakeTmdb({"2 Aile Arasinda": [cand(1, "2 Aile Arasında", 2026)]}, {1: det(95, cast=["Someone Else"])})
        info, _ = t.match_with_meta("2 Aile Arasinda", META)
        self.assertIsNone(info)

    def test_no_year_no_match(self):
        t = FakeTmdb({}, {})
        self.assertIsNone(t.match_with_meta("X", {"ov_title": "X"})[0])


if __name__ == "__main__":
    unittest.main()

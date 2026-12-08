"""TMDB lookup with strict matching and an on-disk cache.

A match is "confident" only if exactly one search result has the same normalized title
(German or original title) - narrowed by release year when we have a year hint.
Anything else (no result, several candidates) -> no match, and the label decides.

Auth: TMDB_API_KEY (v3 key) or TMDB_READ_TOKEN (v4 read access token) env variable.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlencode

from .labels import clean_title
from .models import TmdbInfo

log = logging.getLogger(__name__)
API = "https://api.themoviedb.org/3"


def fold(text: str) -> str:
    """Accent-insensitive form: 'Arasında' == 'Arasinda', 'Çatlı' == 'Catli'."""
    t = text.replace("ı", "i").replace("İ", "I").replace("ß", "ss")
    t = unicodedata.normalize("NFKD", t)
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def normalize(title: str) -> str:
    t = unicodedata.normalize("NFKC", title).casefold().replace("ß", "ss")
    t = re.sub(r"[&+]", " and ", t)
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


class Tmdb:
    def __init__(self, http, cache_path: Path, cache_days: int = 30,
                 api_key: str | None = None, read_token: str | None = None):
        self.http = http
        self.api_key = api_key if api_key is not None else os.environ.get("TMDB_API_KEY")
        self.read_token = read_token if read_token is not None else os.environ.get("TMDB_READ_TOKEN")
        self.cache_path = Path(cache_path)
        self.max_age = cache_days * 86400
        self.cache = {"search": {}, "movie": {}}
        if self.cache_path.exists():
            try:
                self.cache = json.loads(self.cache_path.read_text("utf-8"))
            except ValueError:
                log.warning("TMDB cache unreadable - starting fresh")

    @property
    def enabled(self) -> bool:
        return bool(self.api_key or self.read_token)

    def save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=0), "utf-8")

    def _get(self, path: str, params: dict) -> dict:
        headers = {}
        if self.read_token:
            headers["Authorization"] = f"Bearer {self.read_token}"
        else:
            params = {**params, "api_key": self.api_key}
        return self.http.get_json(f"{API}{path}?{urlencode(params)}", headers=headers, check_robots=False)

    def _fresh(self, entry: dict | None) -> bool:
        return bool(entry) and time.time() - entry.get("t", 0) < self.max_age

    # -- public ----------------------------------------------------------------
    def match(self, listed_title: str, year_hint: int | None = None) -> tuple:
        """-> (TmdbInfo | None, explanation)"""
        if not self.enabled:
            return None, "TMDB disabled"
        query = clean_title(listed_title)
        key = f"{normalize(query)}|{year_hint or ''}"
        entry = self.cache["search"].get(key)
        if not self._fresh(entry):
            data = self._get("/search/movie", {"query": query, "language": "de-DE", "include_adult": "false"})
            q = normalize(query)
            cands = [r for r in data.get("results", [])
                     if q in (normalize(r.get("title", "")), normalize(r.get("original_title", "")))]
            if year_hint and len(cands) > 1:
                cands = [r for r in cands if r.get("release_date", "")[:4].isdigit()
                         and year_hint - 2 <= int(r["release_date"][:4]) <= year_hint + 1]
            if len(cands) == 1:
                entry = {"t": time.time(), "id": cands[0]["id"], "why": "unique exact title match"}
            else:
                entry = {"t": time.time(), "id": None,
                         "why": f"{len(cands)} exact-title candidates for '{query}'"}
            self.cache["search"][key] = entry
        if entry["id"] is None:
            return None, entry["why"]
        return self.movie(entry["id"]), entry["why"]

    def match_with_meta(self, listed_title: str, meta: dict) -> tuple:
        """Stricter second chance for showings that would otherwise be held back.

        meta (from the cinema's own data): ov_title, year, runtime, people (directors + cast).
        A candidate must have an accent-insensitive exact title match (listed or original title),
        a release year within +-1 of meta.year, and at least one confirming fact: runtime within
        10 minutes, or a shared director/cast name. Exactly one candidate may pass.
        -> (TmdbInfo | None, explanation)
        """
        if not self.enabled:
            return None, "TMDB disabled"
        year = int(meta["year"]) if str(meta.get("year") or "").isdigit() else None
        if not year:
            return None, "no production year in the cinema data"
        titles = [t for t in dict.fromkeys([meta.get("ov_title") or "", clean_title(listed_title)]) if t]
        key = "meta|" + "|".join(fold(normalize(t)) for t in titles) + f"|{year}|{meta.get('runtime') or ''}"
        entry = self.cache.setdefault("meta", {}).get(key)
        if not self._fresh(entry):
            wanted = {fold(normalize(t)) for t in titles}
            cands = {}
            for t in titles:
                for lang in ("de-DE", None):
                    params = {"query": t, "include_adult": "false"} | ({"language": lang} if lang else {})
                    for r in self._get("/search/movie", params).get("results", []):
                        if {fold(normalize(r.get("title", ""))), fold(normalize(r.get("original_title", "")))} & wanted:
                            cands[r["id"]] = r
            people = {fold(normalize(p)) for p in meta.get("people") or [] if p}
            passing, why = [], []
            for cid, r in cands.items():
                ry = r.get("release_date", "")[:4]
                if not (ry.isdigit() and abs(int(ry) - year) <= 1):
                    why.append(f"{cid}: year {ry or '?'}")
                    continue
                d = self._get(f"/movie/{cid}", {"append_to_response": "credits"})
                rt_ok = bool(meta.get("runtime") and d.get("runtime")) and abs(int(meta["runtime"]) - d["runtime"]) <= 10
                credits = d.get("credits") or {}
                names = {fold(normalize(c.get("name", ""))) for c in credits.get("cast", [])[:30]} | {
                    fold(normalize(c.get("name", ""))) for c in credits.get("crew", []) if c.get("job") == "Director"}
                shared = people & names
                if rt_ok or shared:
                    passing.append(cid)
                    why.append(f"{cid}: year {ry}" + (f", runtime {d.get('runtime')}" if rt_ok else "")
                               + (f", shared {sorted(shared)[:2]}" if shared else ""))
                else:
                    why.append(f"{cid}: year {ry}, no runtime/people confirmation")
            ok = len(passing) == 1
            entry = {"t": time.time(), "id": passing[0] if ok else None,
                     "why": ("unique confirmed match (" if ok else f"{len(passing)} confirmed candidates (")
                            + "; ".join(why or ["no exact-title candidates"]) + ")"}
            self.cache["meta"][key] = entry
        if entry["id"] is None:
            return None, entry["why"]
        return self.movie(entry["id"]), entry["why"]

    def movie(self, tmdb_id: int) -> TmdbInfo:
        sid = str(tmdb_id)
        entry = self.cache["movie"].get(sid)
        if not self._fresh(entry) or "poster_path" not in entry:
            d = self._get(f"/movie/{tmdb_id}", {"language": "de-DE"})
            poster = d.get("poster_path")
            if not poster:  # no German poster -> fall back to the original-language one
                poster = (self._get(f"/movie/{tmdb_id}", {}) or {}).get("poster_path")
            entry = {"t": time.time(), "title": d.get("title", ""), "original_title": d.get("original_title", ""),
                     "original_language": d.get("original_language", ""),
                     "spoken": [s.get("iso_639_1") for s in d.get("spoken_languages", []) if s.get("iso_639_1")],
                     "poster_path": poster}
            self.cache["movie"][sid] = entry
        return TmdbInfo(tmdb_id=tmdb_id, title=entry["title"], original_title=entry["original_title"],
                        original_language=entry["original_language"], spoken_languages=tuple(entry["spoken"]),
                        poster_path=entry.get("poster_path"))

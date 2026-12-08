"""Normalized data model shared by all adapters."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

# What a source explicitly says about a showing's version.
ORIGINAL = "original"   # explicit OV / OmU / OmeU / Originalfassung ... label
GERMAN = "german"       # explicit German label (only trusted if the cinema's label is verified)

# How deep a booking link goes (verified per source with tools/check_booking_links.py):
BOOKING_SEATS = "seats"        # seat map of this exact showing
BOOKING_SHOWING = "showing"    # this showing's checkout, but not verified to reach the seat map
BOOKING_FILM = "film"          # the film's page at this cinema
BOOKING_CINEMA = "cinema"      # the cinema's program page

# Canonical format badges (see labels.formats_from_tokens).
FORMATS = ("IMAX", "Dolby Cinema", "Dolby Atmos", "4DX", "ScreenX", "D-BOX", "V-MAX", "MXP", "iSense", "PLF",
           "3D", "HFR", "HDR")


@dataclass
class RawShowing:
    """One showing exactly as an adapter read it from its source."""

    cinema_id: str
    title: str                       # title as listed by the cinema
    start: datetime                  # timezone-aware
    raw_label: str                   # version label text as found in the source ("" if none)
    version: Optional[str]           # ORIGINAL, GERMAN or None (= source says nothing)
    label_source: str                # e.g. "CineStar API", "kinoprogramm.com"
    booking_url: str
    audio_langs: tuple = ()          # ISO 639-1 codes the source states explicitly (precise only)
    audio_nonenglish: bool = False   # source explicitly marks a non-English language, even if imprecise
    year: Optional[int] = None       # release year hint for TMDB matching
    formats: tuple = ()              # canonical FORMATS present for this showing
    poster_url: Optional[str] = None  # the cinema's own image for the film, if its data has one
    booking_level: str = BOOKING_CINEMA
    extra: dict = field(default_factory=dict)


@dataclass
class TmdbInfo:
    tmdb_id: int
    title: str
    original_title: str
    original_language: str
    spoken_languages: tuple          # ISO 639-1
    poster_path: Optional[str] = None

    @property
    def original_langs(self) -> set:
        return set(self.spoken_languages) | {self.original_language}


@dataclass
class Classified:
    status: Optional[str]            # "original" | "german" | "dubbed" | None (= not covered)
    reason: str
    dub_language: Optional[str] = None
    tmdb_exclusion: bool = False
    held_back: bool = False          # labelled original, but can't verify it isn't a dub

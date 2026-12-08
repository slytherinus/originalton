"""Turn a RawShowing into exactly one certain status - or "not covered".

  original  the source explicitly labels it as an original version
            (unless the TMDB dub rule below removes it, or it is held back:
            explicit non-English audio + no confident TMDB match -> can't verify it isn't a dub
            -> not covered)
  dubbed    labelled original, but its explicit audio language(s) are not among the
            film's original spoken languages on TMDB (confident match only) -> a dub
  german    a verified German label, or the cinema confirmed in writing that its
            unlabelled showings are German
  never Original: a showing with a voice-over (user rule 2026-12-08)
  None      not covered: no certain information. Not shown as a showing.

TMDB can only ever REMOVE a showing from "original"; it never adds one.
"""
from __future__ import annotations

from typing import Optional

from .labels import VOICEOVER
from .models import GERMAN, ORIGINAL, Classified, RawShowing, TmdbInfo


def classify(raw: RawShowing, cinema: dict, confirmation: Optional[dict],
             tmdb: Optional[TmdbInfo]) -> Classified:
    src = raw.label_source
    m = VOICEOVER.search(f"{raw.title} | {raw.raw_label}")
    vo = raw.extra.get("voiceover") or (m and f"{raw.title} | {raw.raw_label}".strip(" |"))
    if raw.version == ORIGINAL and vo:
        # user rule 2026-12-08: a showing with a voice-over (German or otherwise) is never Original
        return Classified(status=None, reason=f"voice-over ('{vo}'): never listed as Original")
    if raw.version == ORIGINAL:
        non_english = raw.audio_nonenglish or any(lang != "en" for lang in raw.audio_langs)
        if tmdb is None and non_english:
            stated = "/".join(raw.audio_langs) or "a non-English language"
            return Classified(
                status=None, held_back=True,
                reason=(f"labelled '{raw.raw_label}' ({src}) with audio {stated}, but no confident TMDB match: "
                        f"can't verify it isn't a dub"))
        if raw.audio_langs and tmdb is not None:
            originals = tmdb.original_langs
            if not set(raw.audio_langs) & originals:
                langs = "/".join(raw.audio_langs)
                return Classified(
                    status="dubbed", dub_language=langs, tmdb_exclusion=True,
                    reason=(f"labelled '{raw.raw_label}' ({src}), but audio '{langs}' is not an original "
                            f"language of \"{tmdb.original_title}\" (TMDB {tmdb.tmdb_id}: "
                            f"{', '.join(sorted(originals))})"))
        reason = f"labelled '{raw.raw_label}' ({src})"
        if raw.extra.get("crosscheck"):
            reason += f"; {raw.extra['crosscheck']}"
        return Classified(status="original", reason=reason)

    if raw.version == GERMAN and cinema.get("german_label_verified"):
        return Classified(status="german", reason=f"labelled '{raw.raw_label}' ({src})")
    if raw.version == GERMAN and raw.extra.get("description_label"):
        # the cinema's own description states it (user decision 2026-12-08)
        return Classified(status="german", reason=f"the cinema's own description says '{raw.extra['description_label']}'")

    if (confirmation and confirmation.get("unlabelled_is_german") and raw.version is None
            and not raw.extra.get("not_german")):
        if confirmation.get("requires_crosscheck") and not raw.extra.get("crosscheck_ok"):
            return Classified(status=None, reason="German rule not applied: OV markings not cross-checked this run")
        reason = confirmation.get("reason") or (
            f"no OV label; cinema confirmed in writing on {confirmation['date']} "
            f"that unlabelled showings are German ({confirmation['source']})")
        return Classified(status="german", reason=reason)

    return Classified(status=None, reason="no certain language information")


def showing_language(raw: RawShowing, status: str, tmdb: Optional[TmdbInfo]) -> Optional[str]:
    """Language to display/filter by. Explicit audio first, else TMDB original language."""
    if status == "german":
        return "de"
    if len(raw.audio_langs) == 1:
        return raw.audio_langs[0]
    if status == "original" and tmdb is not None:
        if not raw.audio_langs or tmdb.original_language in raw.audio_langs:
            return tmdb.original_language
    return None

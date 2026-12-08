"""Recognise explicit version labels in free text.

Only explicit markings count. Anything not matched here is "no info".
"""
from __future__ import annotations

import re
from typing import Optional

from .models import GERMAN, ORIGINAL

# Short tokens are case-sensitive so that English "of" never counts as "OF".
_ORIGINAL_SHORT = re.compile(r"(?<![A-Za-z])(?:OV|OF|OmU\+?|OmdU|OmeU|O\.m\.U\.|O\.V\.)(?![A-Za-z])")
_ORIGINAL_LONG = re.compile(
    r"Originalfassung|Originalversion|original\s+version|"
    r"Original\s+mit\s+(?:deutschen\s+|englischen\s+)?Untertiteln?|"
    r"Original\s+with\s+(?:german\s+|english\s+)?subtitles",
    re.IGNORECASE)
_GERMAN_SHORT = re.compile(r"(?<![A-Za-z])(?:DF|Deutsch)(?![A-Za-z])")
_GERMAN_LONG = re.compile(r"deutsche\s+Fassung|dt\.\s*Fassung|German\s+version", re.IGNORECASE)


def version_from_text(text: str) -> Optional[str]:
    """ORIGINAL / GERMAN if a *label* text explicitly says so, else None.

    Use on label fields only (release names, version tags), never on film titles.
    """
    if not text:
        return None
    if _ORIGINAL_SHORT.search(text) or _ORIGINAL_LONG.search(text):
        return ORIGINAL
    if _GERMAN_SHORT.search(text) or _GERMAN_LONG.search(text):
        return GERMAN
    return None


# Version tags that cinemas put into film titles: "Arsa (OmU)", "Dune (engl. OV)", "Film - OmU",
# "Hadoota (arab. OmeU)", "Film (Originalfassung mit Untertiteln)". Only a tag in parentheses /
# brackets or a trailing "- OmU" / " OV" token counts; words inside the title itself never do.
_TITLE_TAG = re.compile(r"[(\[]([^()\[\]]{1,60})[)\]]|\s[-–]\s([^-–]{1,40})$|\s(OmU\+?|OmeU|OmdU|OV)$")
# A version prefix with a colon: "OMU: MARSUPILAMI" (Bambi Gütersloh), "OV: Dune". Any case -
# the colon right after the token makes it a tag, not a word of the title.
_TITLE_PREFIX = re.compile(r"^\s*(OmU\+?|OmeU|OmdU|OV)\s*:\s*\S", re.IGNORECASE)


def version_from_title(title: str) -> tuple:
    """-> (ORIGINAL / GERMAN / None, the tag text) from an explicit version tag in a title."""
    m = _TITLE_PREFIX.match(title or "")
    if m:
        return ORIGINAL, m.group(1)
    for m in _TITLE_TAG.finditer(title or ""):
        tag = next(g for g in m.groups() if g)
        v = version_from_text(tag)
        if v:
            return v, tag.strip()
    return None, ""


def apply_title_tag(r) -> None:
    """A version tag the cinema put in the title is an explicit label too (run for every
    adapter). It fills a missing version; if it contradicts the source's own label, neither
    is certain -> version None. Idempotent."""
    if r.extra.get("title_tag_done"):
        return
    r.extra["title_tag_done"] = True
    tv, tag = version_from_title(r.title)
    if not tv:
        return
    if r.version is None:
        r.version = tv
        r.raw_label = f"title tag ({tag})" + (f"; {r.raw_label}" if r.raw_label else "")
    elif r.version != tv:
        r.version = None
        r.extra["not_german"] = True       # contradicting labels: no rule may call it German
        r.raw_label = f"conflict: title tag ({tag}) vs label {r.raw_label}"


# Format tokens as they appear in the sources -> canonical badge (models.FORMATS).
_FORMAT_PATTERNS = [
    (r"(?<![A-Za-z])IMAX(?![A-Za-z])", "IMAX"),
    (r"Dolby\s*Cinema|DolbyCinema", "Dolby Cinema"),
    (r"Dolby\s*Atmos|DolbyAtmos|(?<![A-Za-z])Atmos(?![A-Za-z])", "Dolby Atmos"),
    (r"(?<![A-Za-z0-9])4\s?DX(?![A-Za-z])", "4DX"),
    (r"Screen\s?X", "ScreenX"),
    (r"D-?BOX", "D-BOX"),
    (r"V-?MAX", "V-MAX"),
    (r"(?<![A-Za-z])MXP(?![A-Za-z])", "MXP"),
    (r"(?<![A-Za-z])i-?Sens(?:e)?(?![A-Za-z])", "iSense"),
    (r"(?<![A-Za-z])PLF(?![A-Za-z])|Premium\s*Large\s*Format", "PLF"),
    (r"(?<![A-Za-z0-9])3D(?![A-Za-z])|Format\.3D", "3D"),
    (r"(?<![A-Za-z])HFR(?![A-Za-z])", "HFR"),
    (r"(?<![A-Za-z])HDR(?![A-Za-z])", "HDR"),
]
_FORMAT_ORDER = ["IMAX", "Dolby Cinema", "Dolby Atmos", "4DX", "ScreenX", "D-BOX", "V-MAX", "MXP", "iSense", "PLF",
                 "3D", "HFR", "HDR"]


def formats_from_tokens(tokens) -> tuple:
    """Canonical format badges found in a list of label tokens (case-insensitive)."""
    found = set()
    for tok in tokens:
        for pat, name in _FORMAT_PATTERNS:
            if re.search(pat, str(tok), re.IGNORECASE):
                found.add(name)
    return tuple(f for f in _FORMAT_ORDER if f in found)


# Strip version / event decorations from a listed title before searching TMDB.
_TITLE_NOISE = [
    r"\((?:[^)]*\b(?:OmU|OmeU|OmdU|OV|OF|Originalfassung|Original)\b[^)]*)\)",
    r"\b(?:OmU|OmeU|OmdU|OV)\b",
    r"\[(?:[^\]]*)\]",
    r"\s+[-–]\s+(?:Best of Cinema|Seniorenkino|Mitternachtspremiere|CineAnime|CineSpecial|"
    r"Das Kinoerlebnis|Kinoerlebnis|Preview|Vorpremiere|Sneak|CineLady.*)$",
    r"^(?:Preview|Vorpremiere|CineSpecial|CineLady (?:Preview|Special)|Happy Family Preview|"
    r"Mein erster Kinobesuch|IMAX|3D)\s*:\s*",
    r"\s+(?:2D|3D|IMAX|4DX|Dolby Atmos)$",
    r"\s*\([^()]*\)\s*$",          # "(mit Gespräch)", "(Kirchen + Kino)", "(Bundesstart)"
    r"^OM[DE]?U\s*:\s*",
]


def clean_title(title: str) -> str:
    t = title
    for _ in range(2):
        for p in _TITLE_NOISE:
            t = re.sub(p, "", t, flags=re.IGNORECASE).strip()
    return re.sub(r"\s{2,}", " ", t).strip(" -–:")


# --- Version statements in a cinema's OWN description text (user decision 2026-12-08) -------------
# "Deutsch und Türkisch mit deutschen Untertiteln", "polnische Sprachfassung mit deutschen
# Untertiteln", "ORIGINAL FRANZÖSISCHE FASSUNG mit dt. Untertiteln", "OMU-Fassung",
# "Originalfassung mit Untertiteln", "deutsche Fassung". Only such clear statements count -
# never prose like "die Originalversion von 1980". A dubbed version ("ukrainische Sprachfassung"
# without subtitles) is NOT an original. Voice-over: a showing with a voice-over is never Original.
LANG_CODES = {
    "deutsch": "de", "englisch": "en", "französisch": "fr", "spanisch": "es", "italienisch": "it",
    "türkisch": "tr", "polnisch": "pl", "ukrainisch": "uk", "russisch": "ru", "arabisch": "ar",
    "persisch": "fa", "farsi": "fa", "kurdisch": "ku", "japanisch": "ja", "koreanisch": "ko",
    "chinesisch": "zh", "mandarin": "zh", "kantonesisch": "zh", "hindi": "hi", "tamil": "ta",
    "telugu": "te", "malayalam": "ml", "portugiesisch": "pt", "niederländisch": "nl", "dänisch": "da",
    "schwedisch": "sv", "norwegisch": "no", "finnisch": "fi", "griechisch": "el", "hebräisch": "he",
    "ungarisch": "hu", "tschechisch": "cs", "rumänisch": "ro", "kroatisch": "hr", "serbisch": "sr",
    "bosnisch": "bs", "albanisch": "sq", "georgisch": "ka", "armenisch": "hy", "vietnamesisch": "vi",
    "isländisch": "is", "thai": "th", "urdu": "ur", "bengali": "bn", "punjabi": "pa",
}
_LW = r"(?:[A-Za-zÄÖÜäöüß]+isch|deutsch|hindi|tamil|telugu|malayalam|farsi|mandarin|thai|urdu|bengali|punjabi)(?:e|en|er|es)?"
_SUBS = r"mit\s+(?:deutschen|dt\.|englischen|engl\.)?\s*Untertitel(?:n)?"
VOICEOVER = re.compile(r"voice[\s-]?over|Off[-\s](?:Sprecher|Stimme|Kommentar)", re.IGNORECASE)
_DESC_ORIGINAL = [
    # "<lang> (Sprach)Fassung mit deutschen Untertiteln" (optionally "Original ..." in front)
    re.compile(rf"(?:Original\s+)?(?P<langs>{_LW})\s+(?:Sprach|Original)?fassung\s+{_SUBS}", re.IGNORECASE),
    # "Deutsch und Türkisch mit deutschen Untertiteln", "Englisch mit dt. Untertiteln"
    re.compile(rf"(?P<langs>{_LW}(?:\s*(?:,|und|&|/)\s*{_LW})*)\s+{_SUBS}", re.IGNORECASE),
    re.compile(rf"Original(?:fassung|version|sprache|ton)?\s+{_SUBS}", re.IGNORECASE),
    re.compile(rf"in\s+(?:der\s+)?(?:(?P<langs>{_LW})\s+)?Original(?:fassung|version|sprache)\b", re.IGNORECASE),
    re.compile(r"\bOM[DE]?U[-\s]Fassung\b", re.IGNORECASE),
    re.compile(r"(?<![A-Za-z])(?:OmU\+?|OmdU|OmeU|O\.m\.U\.)(?![A-Za-z])"),
]
_DATE_BEFORE = re.compile(r"\d{1,2}\.\d{1,2}\.(?:\d{2,4})?,?\s*(?:\d{1,2}[.:]\d{2}\s*(?:Uhr)?)?\s*\(?\s*$")
_RUNTIME = re.compile(r"\b(\d{1,3})\s*Min\b")
_DESC_GERMAN = re.compile(r"\bdeutschen?\s+(?:Sprach|Synchron)?fassung\b|\bin\s+deutscher\s+(?:Sprache|Sprachfassung|Fassung)\b|"
                          r"\bdeutsch\s+synchronisiert\b|\bdt\.\s*Fassung\b", re.IGNORECASE)


def _langs(text: str) -> tuple:
    """-> (ISO codes, all languages known?) for the language words in a statement."""
    codes, known = set(), True
    for w in re.findall(_LW, text or "", re.IGNORECASE):
        base = re.sub(r"(?:e|en|er|es)$", "", w.lower()) if w.lower() not in LANG_CODES else w.lower()
        code = LANG_CODES.get(base) or LANG_CODES.get(w.lower())
        if code:
            codes.add(code)
        else:
            known = False
    return tuple(sorted(codes)), known


def description_facts(text: str) -> dict:
    """What a cinema's own description says about the version.

    -> {"version": ORIGINAL/GERMAN/None, "statement": str, "voiceover": str|None,
        "langs": tuple, "langs_known": bool}. Original + German statements together -> None."""
    text = re.sub(r"\s+", " ", text or "")
    out = {"version": None, "statement": "", "voiceover": None, "langs": (), "langs_known": False}
    vo = VOICEOVER.search(text)
    if vo:
        # quote the statement itself: from the previous "|" or ";" to the next one (at most ~150 chars)
        a = max(max(text.rfind(s, 0, vo.start()) for s in ("|", ";")) + 1, vo.start() - 80)
        ends = [i for i in (text.find(s, vo.end()) for s in ("|", ";")) if i >= 0]
        out["voiceover"] = text[a: min(ends + [vo.end() + 60])].strip(" .")
    orig, dated = None, []
    for pat in _DESC_ORIGINAL:
        for m in pat.finditer(text):
            # "Alle Termine: Fr, 11.12. 22.00 (OmdU English)": a label for ONE listed date -> not this event
            if _DATE_BEFORE.search(text[max(0, m.start() - 30): m.start()]):
                dated.append(m.group(0))
                continue
            langs, known = _langs(m.groupdict().get("langs") or "")
            if langs == ("de",) and known and "Original" not in m.group(0) and "Om" not in m.group(0).title():
                continue    # "Deutsch mit deutschen Untertiteln" = German with subtitles, not OV
            orig = orig or (m.group(0).strip(), langs, known and bool(langs))
    if (orig or dated) and len(set(_RUNTIME.findall(text))) > 1:
        # a programme of several films (short-film night): the statement may cover only one of them
        out["statement"] = f"conflict: several films in this programme, '{(orig or dated)[0]}' may refer to one"
        return out
    german = _DESC_GERMAN.search(text)
    if orig and german:
        out["statement"] = f"conflict: '{orig[0]}' vs '{german.group(0)}'"
        return out
    if orig:
        out.update(version=ORIGINAL, statement=orig[0], langs=orig[1], langs_known=orig[2])
    elif german:
        out.update(version=GERMAN, statement=german.group(0).strip(), langs=("de",), langs_known=True)
    return out


def apply_description(showings: list, text: str) -> None:
    """Apply the cinema's own description of ONE film entry to its showings.

    It fills the showings only if none of them carries its own label (otherwise it can't be
    told which showings the text means). An explicit label the description contradicts ->
    no certain version. A voice-over marks every showing (never Original)."""
    f = description_facts(text)
    for r in showings:
        if f["voiceover"]:
            r.extra["voiceover"] = f["voiceover"]
    if f["statement"].startswith("conflict: "):
        for r in showings:
            r.extra.setdefault("description_unsure", f["statement"])
        return
    if not f["version"]:
        return
    labelled = [r for r in showings if r.version is not None and not r.extra.get("description_label")]
    for r in labelled:
        if r.version != f["version"]:   # the cinema's own texts contradict each other
            r.version = None
            r.extra["not_german"] = True
            r.raw_label = f"conflict: {r.raw_label} vs description '{f['statement']}'"
    if labelled:
        # Mixed entry (some showings labelled, others not): the description can't tell which
        # showings it means - the unlabelled ones stay 'no info'.
        for r in showings:
            if r.version is None:
                r.extra.setdefault("description_unsure", f"description says '{f['statement']}', "
                                                         "but only some showings of this film are labelled")
        return
    for r in showings:
        if r.version is None and not r.extra.get("not_german"):
            r.version = f["version"]
            r.raw_label = f"description: {f['statement']}" + (f"; {r.raw_label}" if r.raw_label else "")
            r.extra["description_label"] = f["statement"]
            if f["version"] == ORIGINAL:
                if f["langs_known"]:
                    r.audio_langs = f["langs"]
                r.audio_nonenglish = any(c != "en" for c in f["langs"]) or not f["langs_known"]


def apply_site_facts(showings: list, text: str, site: str) -> None:
    """The cinema's OWN website says this about a film whose showtimes come from a listing
    service (kinoprogramm.com). The cinema's website wins (user decision 2026-12-08):
    a voice-over marks every showing; a clear version statement replaces the listing's label -
    unless the listing labels only some showings of the film (then it can't be told which
    showings the cinema means: those stay as they are, the rest 'no info')."""
    f = description_facts(text)
    for r in showings:
        if f["voiceover"]:
            r.extra["voiceover"] = f["voiceover"]
        if f["statement"].startswith("conflict: "):
            r.extra.setdefault("description_unsure", f"{site}: {f['statement']}")
    if not f["version"]:
        return
    versions = {r.version for r in showings}
    if len(versions) > 1:
        for r in showings:
            r.extra.setdefault("description_unsure", f"{site} says '{f['statement']}', but the listing "
                                                     "labels the film's showings differently")
        return
    for r in showings:
        if r.version != f["version"]:
            r.raw_label = f"{site}: {f['statement']} (listing said: {r.raw_label or 'nothing'})"
            r.version = f["version"]
        else:
            r.raw_label = f"{site}: {f['statement']}; {r.raw_label}"
        r.extra["description_label"] = f["statement"]
        if f["version"] == ORIGINAL:
            if f["langs_known"]:
                r.audio_langs = f["langs"]
            r.audio_nonenglish = any(c != "en" for c in f["langs"]) or not f["langs_known"]

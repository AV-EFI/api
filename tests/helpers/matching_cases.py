"""Test cases for the assessment of work pairs in matching.

Each case is a pair of simplified works and the expected decision of
the rules in ``docs/matching.md``. The works are modelled on pairs
seen in the snapshot of 07.12.2026, reduced to the fields the rules
look at. They are valid ``avefi:WorkVariant`` records, which
``test_matching_cases.py`` checks.

Reason codes name what a decision rests on, so that each match can
state its evidence:

- title: ``title_equal`` (after normalisation rules 1 and 2),
  ``title_subtitle`` (rule 3), ``title_typo`` (rule 4)
- exclusions: ``part_of``, ``siblings``, ``part_number``,
  ``conflicting_id``, ``work_type``, ``trailer``, ``year`` (years do
  not overlap or one is missing), ``missing_evidence`` (no common
  director or no common place)
- criteria: ``director`` (Director, Creator or Filmmaker), ``place``;
  ``same_id`` is named as a reason but replaces neither

Title, year, director and place are all required (metadata group,
17.12.2026). Film editor and camera are built into some works to show
that they do not count.

A case lists the reasons that must appear; the assessment may give
more. Where the real person does not matter, people carry placeholder
names such as "Muster, Max".
"""

from dataclasses import dataclass, field

ISSUERS = {
    "DK": (
        "https://w3id.org/isil/DE-MUS-407010",
        "Deutsche Kinemathek - Museum für Film und Fernsehen",
    ),
    "FMD": (
        "https://w3id.org/isil/DE-MUS-432511",
        "Filmmuseum der Landeshauptstadt Düsseldorf",
    ),
    "HDF": ("https://w3id.org/isil/DE-2282", "Haus des Dokumentarfilms"),
    "TIB": (
        "https://w3id.org/isil/DE-89",
        "Technische Informationsbibliothek (TIB)",
    ),
}

TITLE_REASONS = {"title_equal", "title_subtitle", "title_typo"}
EXCLUSION_REASONS = {
    "part_of",
    "siblings",
    "part_number",
    "conflicting_id",
    "work_type",
    "trailer",
    "year",
    "missing_evidence",
}
EVIDENCE_REASONS = {"same_id", "director", "place"}
REASONS = TITLE_REASONS | EXCLUSION_REASONS | EVIDENCE_REASONS


def _agents(activity_category, activity_type, names):
    return {
        "category": activity_category,
        "type": activity_type,
        "has_agent": [
            {"category": "avefi:Agent", "type": "Person", "has_name": name}
            for name in names
        ],
    }


def work(
    handle,
    title,
    *,
    issuer="DK",
    date=None,
    directors=(),
    director_type="Director",
    editors=(),
    camera=(),
    countries=(),
    alternative_titles=(),
    form=(),
    same_as=(),
    part_of=(),
    work_type="Monographic",
):
    """Build a document as stored in the index for one work."""
    activities = []
    if directors:
        activities.append(
            _agents("avefi:DirectingActivity", director_type, directors)
        )
    if editors:
        activities.append(
            _agents("avefi:EditingActivity", "FilmEditor", editors)
        )
    if camera:
        activities.append(
            _agents("avefi:CinematographyActivity", "Cinematographer", camera)
        )
    event = {"category": "avefi:ProductionEvent"}
    if activities:
        event["has_activity"] = activities
    if date:
        event["has_date"] = date
    if countries:
        event["located_in"] = [
            {"category": "avefi:GeographicName", "has_name": country}
            for country in countries
        ]
    issuer_id, issuer_name = ISSUERS[issuer]
    record = {
        "category": "avefi:WorkVariant",
        "type": work_type,
        "described_by": [
            {"has_issuer_id": issuer_id, "has_issuer_name": issuer_name}
        ],
        "has_primary_title": {"has_name": title, "type": "PreferredTitle"},
    }
    if alternative_titles:
        record["has_alternative_title"] = [
            {"has_name": alt, "type": "AlternativeTitle"}
            for alt in alternative_titles
        ]
    if len(event) > 1:
        record["has_event"] = [event]
    if form:
        record["has_form"] = list(form)
    if same_as:
        record["same_as"] = [
            {"category": category, "id": identifier}
            for category, identifier in same_as
        ]
    if part_of:
        record["is_part_of"] = [
            {"category": "avefi:AVefiResource", "id": parent}
            for parent in part_of
        ]
    return {"handle": f"21.11155/TEST-{handle}", "has_record": record}


@dataclass(frozen=True)
class Case:
    id: str
    a: dict
    b: dict
    match: bool
    reasons: frozenset = field(default_factory=frozenset)
    note: str = ""


def case(id, a, b, *, match, reasons=(), note=""):
    return Case(id, a, b, match, frozenset(reasons), note)


WOLF = "Wolf, Konrad"
MURNAU = "Murnau, Friedrich Wilhelm"
REITZ = "Reitz, Edgar"
PETERSEN = "Petersen, Wolfgang"

CASES = [
    # Rule 1 and plain normalisation: case, umlauts, punctuation
    case(
        "case-only",
        work(
            "01A",
            "SOLO SUNNY",
            issuer="FMD",
            date="1979",
            directors=["Wolf, Konrad"],
            countries=["Deutschland"],
        ),
        work(
            "01B",
            "Solo Sunny",
            date="1978/1980",
            directors=[WOLF],
            countries=["Deutschland"],
        ),
        match=True,
        reasons={"title_equal", "director"},
        note="Cross-institution duplicates differ mostly in case only.",
    ),
    case(
        "sharp-s-and-umlaut",
        work(
            "02A",
            "Schloß Vogelöd",
            date="1921",
            directors=[MURNAU],
            countries=["Deutschland"],
        ),
        work(
            "02B",
            "Schloss Vogeloed",
            issuer="FMD",
            date="1921",
            directors=[MURNAU],
            countries=["Deutschland"],
        ),
        match=True,
        reasons={"title_equal", "director"},
        note="Rule 1: ß and ss, ö and oe are the same.",
    ),
    case(
        "director-name-order",
        work(
            "03A",
            "Rotation",
            date="1948/1949",
            directors=["Staudte, Wolfgang"],
            countries=["Deutschland"],
        ),
        work(
            "03B",
            "ROTATION",
            issuer="FMD",
            date="1949",
            directors=["Wolfgang Staudte"],
            countries=["Deutschland"],
        ),
        match=True,
        reasons={"title_equal", "director"},
        note="'Surname, first name' and 'first name surname' are equal.",
    ),
    # Rule 2: leading articles
    case(
        "leading-article",
        work(
            "04A",
            "Stunde Null",
            date="1976/1977",
            directors=[REITZ],
            countries=["Deutschland"],
        ),
        work(
            "04B",
            "DIE STUNDE NULL",
            issuer="FMD",
            date="1977",
            directors=[REITZ],
            countries=["Deutschland"],
        ),
        match=True,
        reasons={"title_equal", "director"},
    ),
    # Alternative titles count as well
    case(
        "alternative-title",
        work(
            "05A",
            "Der Seewolf",
            date="1971",
            directors=["Muster, Max"],
            countries=["Deutschland"],
        ),
        work(
            "05B",
            "Lupul Marilor",
            issuer="FMD",
            date="1971",
            directors=["Muster, Max"],
            countries=["Deutschland"],
            alternative_titles=["Der Seewolf"],
        ),
        match=True,
        reasons={"title_equal", "director"},
    ),
    # Rule 3: title followed by a subtitle needs strong evidence
    case(
        "subtitle-with-director",
        work(
            "06A",
            "Schloß Vogelöd",
            date="1921",
            directors=[MURNAU],
            countries=["Deutschland"],
        ),
        work(
            "06B",
            "Schloss Vogelöd - Die Enthüllung eines Geheimnisses",
            issuer="FMD",
            date="1921",
            directors=[MURNAU],
            countries=["Deutschland"],
        ),
        match=True,
        reasons={"title_subtitle", "director"},
    ),
    case(
        "subtitle-without-strong-evidence",
        work("07A", "Schloß Vogelöd", date="1921", countries=["Deutschland"]),
        work(
            "07B",
            "Schloss Vogelöd - Die Enthüllung eines Geheimnisses",
            issuer="FMD",
            date="1921",
            countries=["Deutschland"],
        ),
        match=False,
        reasons={"missing_evidence"},
        note="A common place without a director is not enough.",
    ),
    case(
        "series-and-episode",
        work(
            "08A",
            "Charité",
            date="2017",
            directors=["Beispiel, Anna"],
            work_type="Serial",
        ),
        work(
            "08B",
            "Charité: Wundermittel",
            date="2017",
            directors=["Beispiel, Anna"],
            work_type="Analytic",
        ),
        match=False,
        reasons={"work_type"},
        note="Rule 3 would pair them; the work types rule it out.",
    ),
    # Rule 4: single typo in a long word needs strong evidence
    case(
        "typo-with-director",
        work(
            "09A",
            "Paschtunen (Afghanistan, Badakshan) - Brotbacken",
            issuer="HDF",
            date="1963",
            directors=["Muster, Max"],
            countries=["Deutschland"],
        ),
        work(
            "09B",
            "Paschtunen (Afghanistan, Badakhshan) - Brotbacken",
            issuer="TIB",
            date="1963",
            directors=["Muster, Max"],
            countries=["Deutschland"],
        ),
        match=True,
        reasons={"title_typo", "director"},
    ),
    case(
        "typo-without-evidence",
        work(
            "10A",
            "Paschtunen (Afghanistan, Badakshan) - Brotbacken",
            issuer="HDF",
            date="1963",
        ),
        work(
            "10B",
            "Paschtunen (Afghanistan, Badakhshan) - Brotbacken",
            issuer="TIB",
            date="1963",
        ),
        match=False,
        reasons={"missing_evidence"},
    ),
    # Exclusions
    case(
        "part-number-on-one-side",
        work("11A", "Das Boot", date="1980/1981", directors=[PETERSEN]),
        work("11B", "Das Boot - Teil 5", date="1981", directors=[PETERSEN]),
        match=False,
        reasons={"part_number"},
        note="Exclusion 2: the old phrase match paired these.",
    ),
    case(
        "different-part-numbers",
        work("12A", "Das Boot - Teil 3", date="1981", directors=[PETERSEN]),
        work("12B", "Das Boot - Teil 5", date="1981", directors=[PETERSEN]),
        match=False,
        reasons={"part_number"},
    ),
    case(
        "part-and-whole",
        work(
            "13A",
            "Emden geht nach USA",
            date="1975/1976",
            directors=["Wildenhahn, Klaus"],
        ),
        work(
            "13B",
            "Emden geht nach USA",
            date="1976",
            directors=["Wildenhahn, Klaus"],
            part_of=["21.11155/TEST-13A"],
        ),
        match=False,
        reasons={"part_of"},
    ),
    case(
        "siblings",
        work(
            "14A",
            "Septemberweizen",
            issuer="FMD",
            date="1980",
            directors=["Krieg, Peter"],
            part_of=["21.11155/TEST-14P"],
        ),
        work(
            "14B",
            "SEPTEMBERWEIZEN",
            issuer="FMD",
            date="1980",
            directors=["Krieg, Peter"],
            part_of=["21.11155/TEST-14P"],
        ),
        match=False,
        reasons={"siblings"},
    ),
    case(
        "conflicting-identifiers",
        work(
            "15A",
            "Pilobolus",
            issuer="TIB",
            date="1963",
            directors=["Beispiel, Anna"],
            same_as=[
                ("avefi:EIDRResource", "10.5240/7F4E-DEC8-6ADF-34E7-1F2D-M")
            ],
        ),
        work(
            "15B",
            "Pilobolus",
            issuer="TIB",
            date="1963",
            directors=["Beispiel, Anna"],
            same_as=[
                ("avefi:EIDRResource", "10.5240/923D-EFEB-8F93-4FF3-9ABC-7")
            ],
        ),
        match=False,
        reasons={"conflicting_id"},
        note="Language versions of TIB films carry their own EIDR.",
    ),
    case(
        "trailer-and-film",
        work(
            "16A",
            "Lola rennt",
            date="1998",
            directors=["Tykwer, Tom"],
            form=["Trailer", "Fiction"],
        ),
        work(
            "16B",
            "LOLA RENNT",
            issuer="FMD",
            date="1998",
            directors=["Tykwer, Tom"],
        ),
        match=False,
        reasons={"trailer"},
    ),
    case(
        "remake",
        work(
            "17A",
            "Nosferatu",
            date="1921",
            directors=["Murnau, Friedrich Wilhelm"],
        ),
        work(
            "17B",
            "Nosferatu",
            issuer="FMD",
            date="1978",
            directors=["Herzog, Werner"],
        ),
        match=False,
        reasons={"year"},
    ),
    # Evidence
    case(
        "shared-identifier",
        work(
            "18A",
            "Alle Anderen",
            date="2009",
            same_as=[
                (
                    "avefi:FilmportalResource",
                    "cfc74eb3dd1c42e0abfa2c8185ca7c35",
                )
            ],
        ),
        work(
            "18B",
            "ALLE ANDEREN",
            issuer="FMD",
            date="2009",
            same_as=[
                (
                    "avefi:FilmportalResource",
                    "cfc74eb3dd1c42e0abfa2c8185ca7c35",
                )
            ],
        ),
        match=False,
        reasons={"missing_evidence"},
        note="A shared identifier replaces neither director nor place "
        "(open question 9 in docs/matching.md).",
    ),
    case(
        "no-evidence",
        work("19A", "Hausbau", issuer="HDF", date="1954"),
        work("19B", "Hausbau", issuer="FMD", date="1954"),
        match=False,
        reasons={"missing_evidence"},
        note="Same title and year alone are not enough.",
    ),
    case(
        "film-editor-is-no-criterion",
        work(
            "20A",
            "Allrad e.V.",
            date="1980",
            editors=["Muster, Max"],
            countries=["Deutschland"],
        ),
        work(
            "20B",
            "ALLRAD E.V.",
            issuer="FMD",
            date="1980/1981",
            editors=["Muster, Max"],
            countries=["Deutschland"],
        ),
        match=False,
        reasons={"missing_evidence"},
        note="Editor was dropped, FilmEditor is no criterion.",
    ),
    case(
        "place-without-director",
        work("21A", "Allrad e.V.", date="1980", countries=["Deutschland"]),
        work(
            "21B",
            "ALLRAD E.V.",
            issuer="FMD",
            date="1980/1981",
            countries=["Deutschland"],
        ),
        match=False,
        reasons={"missing_evidence"},
    ),
    case(
        "year-missing",
        work(
            "22A",
            "Amerikareise",
            issuer="HDF",
            directors=["Beispiel, Anna"],
            countries=["Deutschland"],
        ),
        work(
            "22B",
            "Amerikareise",
            date="1964/1965",
            directors=["Beispiel, Anna"],
            countries=["Deutschland"],
        ),
        match=False,
        reasons={"year"},
        note="Both sides need a year, even with director and place.",
    ),
    case(
        "year-missing-without-place",
        work(
            "23A", "Amerikareise", issuer="HDF", directors=["Beispiel, Anna"]
        ),
        work(
            "23B",
            "Amerikareise",
            date="1964/1965",
            directors=["Beispiel, Anna"],
        ),
        match=False,
        reasons={"year"},
    ),
    case(
        "year-one-apart",
        work(
            "24A",
            "Berlin - Ecke Schönhauser",
            date="1957",
            directors=["Klein, Gerhard"],
            countries=["Deutschland"],
        ),
        work(
            "24B",
            "BERLIN - ECKE SCHÖNHAUSER",
            issuer="FMD",
            date="1956",
            directors=["Klein, Gerhard"],
            countries=["Deutschland"],
        ),
        match=True,
        reasons={"title_equal", "director"},
        note="A single year has a tolerance of one year.",
    ),
    # Direction: Creator and Filmmaker count as Director (17.12.2026)
    case(
        "creator-counts-as-director",
        work(
            "25A",
            "Pilobolus",
            issuer="TIB",
            date="1963",
            directors=["Beispiel, Anna"],
            director_type="Creator",
            countries=["Deutschland"],
        ),
        work(
            "25B",
            "PILOBOLUS",
            issuer="FMD",
            date="1963",
            directors=["Beispiel, Anna"],
            countries=["Deutschland"],
        ),
        match=True,
        reasons={"title_equal", "director", "place"},
        note="The TIB records direction as Creator almost always.",
    ),
    case(
        "filmmaker-counts-as-director",
        work(
            "26A",
            "Sommerfrische 1936",
            date="1936",
            directors=["Muster, Max"],
            director_type="Filmmaker",
            countries=["Deutschland"],
        ),
        work(
            "26B",
            "Sommerfrische 1936",
            issuer="FMD",
            date="1936",
            directors=["Muster, Max"],
            director_type="Creator",
            countries=["Deutschland"],
        ),
        match=True,
        reasons={"title_equal", "director", "place"},
        note="Amateur films often name a filmmaker, not a director.",
    ),
    case(
        "director-without-place",
        work("27A", "Hausbau", issuer="HDF", date="1954", directors=[WOLF]),
        work(
            "27B",
            "Hausbau",
            issuer="FMD",
            date="1954",
            directors=[WOLF],
            countries=["Deutschland"],
        ),
        match=False,
        reasons={"missing_evidence"},
        note="No alternative combinations: without a place no match.",
    ),
    case(
        "camera-is-no-criterion",
        work(
            "28A",
            "Hafenrundfahrt",
            date="1960",
            camera=["Muster, Max"],
            countries=["Deutschland"],
        ),
        work(
            "28B",
            "HAFENRUNDFAHRT",
            issuer="FMD",
            date="1960",
            camera=["Muster, Max"],
            countries=["Deutschland"],
        ),
        match=False,
        reasons={"missing_evidence"},
        note="Title, year and camera are not enough (17.12.2026).",
    ),
]

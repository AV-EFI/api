# Matching film works: concept

> **Status:** draft for discussion (package 2a, position 2a.1), including
> the answers of the metadata group of 17.12.2026 (questions 1 to 3 and 5
> to 7, see [Open questions](#open-questions)). Once approved, this page
> becomes the documentation of the implemented criteria.

The matching looks for works (`avefi:WorkVariant`) that describe the same
film, usually from different institutions. The pairs it finds are
candidates for the merge (package 2b). A false match leads to a wrong merge
there. The guiding principle is therefore: **rather miss a match than
report a false one.** This is measured against the gold standard (see
[Evaluation](#evaluation)).

## Current state

This section is based on `app/helpers/matching.py` on `main` and the
Elasticsearch snapshot of 07.12.2026 with 13,626 works from four
institutions.

### How the matcher works today

```mermaid
flowchart TD
    W["Work"] --> Q{"Date, place and<br/>Director/Editor<br/>in the ProductionEvent?"}
    Q -- no --> N["no search"]
    Q -- yes --> S["Elasticsearch query on the lookup index"]
    S --> F["filter: year ± tolerance"]
    F --> M["must: title as a phrase<br/>and person and place"]
    M --> T{"hits ≤ 10?"}
    T -- yes --> R["candidates"]
    T -- no --> X["all discarded"]
```

A search only takes place if a work has **all three** details: production
year, place of production and an activity of type `Director` or `Editor`. A
candidate then has to agree in the title (as a phrase), in one of these
persons and in the place.

### How many works are compared at all

| Institution | Works | with date | with place | with Director/Editor | all three |
|---|---|---|---|---|---|
| TIB | 5,483 | 98.0 % | 45.3 % | 19.4 % | 8.0 % |
| HDF | 3,720 | 80.4 % | 0.0 % | 5.6 % | 0.0 % |
| FMD | 2,230 | 97.0 % | 100 % | 76.9 % | 75.0 % |
| DK | 2,193 | 100 % | 98.1 % | 92.6 % | 92.1 % |
| **total** | 13,626 | 93.4 % | 50.4 % | 36.8 % | **30.3 %** |

**70 % of the works are never compared.** The reasons lie less in missing
data than in the criteria:

- **Direction:** The TIB almost always records it as a `DirectingActivity`
  of type `Creator` (5,428 times, `Director` 48 times). The matcher only
  looks for `Director`.
- **`Editor`** in the schema is the editorial role (`WritingActivity`). The
  film editor is called `FilmEditor` (`EditingActivity`). The intention was
  probably the film editor, in order to cover documentaries without a
  director.
- **Place:** Some of the holdings have no place of production; countries
  appear there only among the subjects. Others name cities instead of
  countries.
- **Alternative titles** of the work being matched are not used (commented
  out in the code).

If `Creator` and `Filmmaker` count as direction, as the metadata group
decided on 17.12.2026, and `Editor` is dropped, the share of works with all
three details rises from 30.3 % to **44.6 %** (TIB from 8.0 % to 43.5 %; DK
and FMD unchanged). The HDF stays at 0 % because it has no place of
production (counted with `abdeckung.py` on the same snapshot).

### What it finds

A full run over the snapshot finds 333 candidate pairs for 383 works:

| Kind | within one institution | across institutions |
|---|---|---|
| Part and whole (`is_part_of`) | 47 | 0 |
| Siblings (shared parent) | 1 | 0 |
| Part and whole, recognisable by the title only ("… Teil 3") | 20 | 0 |
| others | 143 | 122 |

- **False matches caused by the phrase search:** "Das Boot" is a phrase in
  "Das Boot – Teil 5". Series and their episodes thus become candidates.
- **Real duplicates:** The 122 pairs across institutions (all between two
  collections) look correct in the sample and often differ in case only.
  Within one institution there are real double entries and language versions
  (German/English).
- **Shared external identifiers** (Filmportal, EIDR) do not occur across
  institutions so far, but they do within one institution.

## Proposal

The matcher gets two stages: a **candidate search** (blocking) generously
fetches possible partners from Elasticsearch, and an **assessment** in
Python decides by fixed, traceable rules. The assessment can be tested
without Elasticsearch, including against the gold standard.

```mermaid
flowchart LR
    W["Work"] --> B["Candidate search<br/>title + year"]
    B --> V{"Exclusion?<br/>part/whole, siblings,<br/>different part number,<br/>conflicting identifier,<br/>trailer versus film"}
    V -- yes --> N["no match"]
    V -- no --> E["check criteria<br/>direction, place"]
    E --> D{"title + year +<br/>direction + place?"}
    D -- yes --> T["match with reasons"]
    D -- no --> N
```

The criteria stay the same as today: title, year, direction and place.
There are no alternative combinations (such as title, year and camera) for
now (metadata group, 17.12.2026). What changes is **how** the criteria are
compared: the whole title instead of a phrase, direction including
`Creator` and `Filmmaker`, places through equivalence lists, plus fixed
exclusions.

### Candidate search (blocking)

- Only works of the same category, without the work itself.
- **Title:** primary and alternative titles on both sides. The **whole
  normalised title** is compared, not a phrase within it. "Das Boot" thus
  no longer matches "Das Boot – Teil 5".
- **Year:** as before through `year_range_from_dtf` with a tolerance (`~`
  ± 1, `?` ± 5, single year ± 1). Both sides need a year.
- Place and person are **no longer** a condition of the search; they are
  checked in the assessment. Every match can then state what it is based
  on, and every rejection what was missing.
- **Removed items:** Works whose items are all `Removed` are still
  compared, because new items may be assigned to them later (metadata group,
  17.12.2026).

### Normalisation

| Field | Rule |
|---|---|
| Title | Unicode NFKC, lower case, remove punctuation and dashes, collapse whitespace; plus the rules below |
| Persons | treat `Surname, Forename` and `Forename Surname` alike; strip commas and whitespace at the edges |
| Places | same name after normalisation, same authority identifier (GND, TGN, Wikidata) or equal according to an equivalence list from a trusted source; see below |
| Identifiers | `same_as` by authority file (GND, Filmportal, EIDR …) and identifier |

Four more rules apply to the title. They come from an experiment with title
embeddings (see [Why no vector search](#why-no-vector-search)): almost all
real duplicates that only showed up there were spelling variants.

1. **Unify umlauts and accents:** `ß` → `ss`, `ä`/`ae` → `a`, `ö`/`oe` →
   `o`, `ü`/`ue` → `u`, drop accents (like `german_normalization` and
   `asciifolding` in Elasticsearch). Example: "Schloß Vogelöd" and "Schloss
   Vogelöd".
2. **Drop leading articles:** der, die, das, ein, eine, the, a, an, le, la,
   les, il, el. Example: "Stunde Null" and "DIE STUNDE NULL".
3. **Main title without subtitle:** If the whole title of one side precedes
   `: `, ` - ` or `. ` in the title of the other side, the pair is a
   candidate as well. Example: "Schloß Vogelöd" and "Schloss Vogelöd - Die
   Enthüllung eines Geheimnisses". This does not apply if the remainder
   contains a part or episode number (exclusion 2), otherwise "Das Boot"
   would match "Das Boot – Teil 5" again. Caution is needed because this
   also brings a series and its episode together ("Charité" and "Charité:
   Wundermittel"); exclusion 4 covers that case.
4. **Small typos:** If the normalised titles differ by only one letter per
   long word (six letters or more), the pair is a candidate if the years
   fit. Example: "Badakshan" and "Badakhshan".

**Places.** The metadata group did not define a final rule on 17.12.2026.
As a first approach, **equivalence lists from trusted sources** will be
tried out. The following applies:

- Historical names (Deutsches Reich, BRD, DDR, Deutschland) are not equated
  across the board. The list says what is equal, not an assumption in the
  code.
- Details of different precision (city versus country) do **not** count as
  agreement for now. Amateur films with a local connection in particular
  would otherwise be merged too easily.
- Whether GND, TGN and Wikidata reliably provide place types and
  containment (city lies in country) will be checked with the snapshot and
  added here.

### Assessment

**Exclusions** (never a match):

1. One work is part of the other through `is_part_of`, or both have the
   same parent (siblings).

   According to the metadata group (17.12.2026), the special treatment of
   series, part/whole and language versions is outside the scope of this
   work for now. We read this as follows: the matching does not link such
   works as part or version, but it does not report them as duplicates
   either. Exclusions 1 and 2 therefore stay. This reading is still to be
   confirmed (question 8).
2. The titles differ in a part or episode number ("Teil 3" / "Teil 5",
   "Folge 2"), or only one of them has one.
3. Both have an identifier from the same authority file (e.g. Filmportal),
   and the identifiers differ.
4. Different work types that do not fit together (`Serial` versus
   `Analytic`).
5. Only one of the works is a trailer (`has_form` contains `Trailer`). This
   concerns 49 of the 265 candidate pairs without part/whole, such as "Lola
   rennt" or "Das Boot": the Deutsche Kinemathek keeps trailers as works of
   their own with the title of the film.

**Criteria:**

| Criterion | Rule |
|---|---|
| Direction | same person in a `DirectingActivity` of type `Director`, `Creator` or `Filmmaker`; all three count as direction (metadata group, 17.12.2026) |
| Place | same place in the `ProductionEvent` according to the rules under [Normalisation](#normalisation) |
| Persons equal by authority data (GND, Filmportal) | like an equal name, but less ambiguous |

`Editor` (editorial role) no longer counts; it stems from an older matching
logic and is replaced by `Creator`. Film editor (`FilmEditor`) and camera
are no criterion.

A **shared external identifier** of the work (`same_as`, such as
Filmportal) is named as a reason in the match, but replaces neither
direction nor place. Whether it should is open (question 9). It does not
occur across institutions in the snapshot so far.

**Decision:** A pair is a match if

- the normalised title agrees (primary or alternative title) or fits
  according to rule 3 or 4,
- both have a year and the years overlap,
- one person of the direction occurs on both sides,
- the place agrees and
- no exclusion applies.

Every match states what it is based on, every rejection what was missing or
which exclusion applied. This helps with the review in the merge and with
debugging.

**Consequence:** Works without a place or without direction are still not
found. This mainly concerns the HDF, which has no place of production
throughout. This is intended ("rather miss a match") and can be addressed
later through data enrichment or a manual review of similar works in the
editorial system, which the metadata group named as a perspective.

### What changes in the interface

- `POST /rest/v1/matches` stays. The response additionally contains the
  reasons for each match (title rule, direction, place, identifier where
  applicable).
- The limit of ten hits stays as a safeguard: a work with a large number of
  candidates (common titles such as "Interview") is reported, not merged.

### Why no vector search

On 15.12. we tested locally whether comparing titles as vectors yields
additional candidates. A multilingual model
(`paraphrase-multilingual-MiniLM-L12-v2`) embedded the 20,391 primary and
alternative titles of the 13,626 works, and we searched for similar titles.
The effort is small (just over 30 s for the embeddings, 3 s for the
search), and so is the benefit:

- From a similarity of 0.85 there are 24,681 pairs, 24,413 of which the
  current matcher does not find. Of these, 17,580 fail the exclusions
  above, mostly because of the year.
- Among the pairs with clearly different wording that look plausible by
  year and direction (88 from 0.80), only about five turned out to be real
  duplicates on inspection. The rest are episodes and parts of a series,
  exactly the cases the matching is meant to avoid.
- The real additional finds are spelling variants. Rules 1 to 4 above cover
  them.
- Translations (German and English titles of the TIB) only reach a median
  of 0.81 and are lost in the noise. Judging by their separate EIDR
  identifiers, they are works of their own anyway.

Vectors are therefore not part of the matching. For a thematic search
(package 2c) this may look different.

## Evaluation

- **Gold standard:** about 250 pairs from the existing match endpoint,
  confirmed by experts as match or non-match, plus similar non-matches
  (episodes, language versions, remakes).
- **Metrics:** precision (goal: no false matches) and recall, separately
  for each pair of institutions, compared with the current matcher.
- **Regression tests:** The pairs are stored as test data together with the
  required work data. The assessment runs in the CI without Elasticsearch.
- **Report:** result of the evaluation as a separate document (deliverable
  according to the offer).

## Performance

A full run of the current matcher over the snapshot takes about 30 seconds.
The new candidate search yields more candidates, and the assessment runs in
Python. The goal is a full run within a few minutes. The value will be
measured with the snapshot and documented here.

## Open questions

Answered by the metadata group on 17.12.2026 (passed on by Jasper Stratil,
incorporated above):

1. ~~Should `Creator` and `Filmmaker` count as direction?~~ Yes, they are
   treated like the director.
2. ~~Did `Editor` mean the editorial role or the film editor?~~ Neither:
   `Editor` is replaced by `Creator`, and `FilmEditor` is no criterion.
3. ~~Are title, year and another person (e.g. camera) sufficient?~~ No, no
   alternative combinations for now.
5. ~~Language versions: match or variant?~~ Out of scope for now, as are
   series and part/whole (see question 8).
6. ~~Works whose items have all been removed?~~ They are still compared.
7. ~~Unify countries?~~ Try out equivalence lists from trusted sources; no
   final rule.

Still open:

4. Should matches **within** one institution (double entries) be reported,
   or only matches across institutions?
8. Is our reading of question 5 correct: series, parts and language
   versions are not linked, but are still **excluded** as duplicates
   (exclusions 1 and 2)? Without the exclusions, "Das Boot" would match
   "Das Boot – Teil 5" again.
9. May a shared external identifier (Filmportal, EIDR) replace direction or
   place, or is that also an alternative combination that is ruled out for
   now?
10. Which source is considered trusted for the equivalence list of places
    (such as Wikidata, GND, TGN), and who maintains it?

## Next steps

1. Agree on this concept and the open questions.
2. Take over the gold standard and store it as test data.
3. Implementation (2a.2) with tests (2a.4), evaluation (2a.3), then update
   this page to the implemented state (2a.5).

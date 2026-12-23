# Merging film works: data and proposed semantics

> **Status:** draft for discussion (package 2b). It builds on the
> preliminary implementation in `app/helpers/merge.py` (commit `ed8402e`)
> and is meant to settle the merge semantics before the implementation
> continues.

The merge combines two works (`avefi:WorkVariant`) that the matching
(package 2a, draft concept in #4) has recognised as the same work. This
page shows which fields differ in real candidate pairs, proposes a rule for
each field and collects the open questions.

## Data

The analysis covers the 265 candidate pairs from a full run of the current
matcher on the snapshot of 07.12.2026. Pairs of part and whole as well as
siblings have already been removed. This leaves:

- 143 pairs within one institution: 84 at the Deutsche Kinemathek, 55 at
  the TIB (mostly the German and English version of the same educational
  film), 4 at the Filmmuseum Düsseldorf,
- 122 pairs across institutions, all between the Filmmuseum Düsseldorf and
  the Deutsche Kinemathek.

The pairs have not been checked against the gold standard yet. The numbers
show which rules apply to the data, not how many pairs really belong
together.

## What differs within the pairs

| Field | across institutions (122) | within one institution (143) |
|---|---|---|
| Primary title | 108 differ in case only, 5 in punctuation only, 7 different, 2 equal | 93 different (mostly translations), 48 equal |
| Production year | 56 equal, 57 overlapping (e.g. `1973/1974` and `1974`), 9 one year apart | 122 equal, 17 overlapping, 4 one year apart |
| Director | 119 equal, 3 overlapping | 89 equal, 51 empty on both sides, 3 overlapping |
| Country of production | 36 equal, 82 differ in name only, 4 overlapping | 135 equal, 5 overlapping, 3 different |
| Form (`has_form`) | 120 present on one side only | 32 equal, 30 overlapping, 9 conflicting |
| Genre | 43 on one side only, 79 empty on both sides | 56 equal, 28 on one side only, 2 conflicting |
| Identifiers (`same_as`) | never the same category | 58 share an identifier, 24 conflicting |
| `type` | 1 different | 3 different |

The 82 countries that "differ in name only" are almost all the same
country: `Bundesrepublik Deutschland (BRD)` versus `Deutschland` (67
pairs), `Deutschland` versus `Deutschland (Deutsches Reich)` (9), `BRD`
versus `Bundesrepublik Deutschland (BRD)` (3). All but one of the 24
conflicting identifiers are EIDR identifiers of the TIB: the German and the
English version each have an EIDR identifier of their own.

## Proposed rule for each field

| Field | Rule |
|---|---|
| `type`, `variant_type` | Must be equal, otherwise no merge (as in the preliminary implementation). |
| Primary title | If the titles differ in case only, the mixed-case spelling wins. Otherwise the primary title of the target work stays and the other one becomes an alternative title; a `PreferredTitle` takes precedence. This matches the preliminary implementation. |
| Alternative titles | Union; duplicates are detected regardless of case and punctuation. |
| Production year | Union of the periods: `1973/1974` and `1974` become `1973/1974`. If the periods are more than one year apart, there is no automatic merge. Uncertainty markers (`~`, `?`) are kept if one side carries them. |
| Persons per activity | Union per activity (directing, camera …). The same person is recognised by authority data (`same_as`) first, otherwise by the normalised name. |
| Country of production | Equality is determined by authority data (GND, TGN), not by name. If the same country has different names, the more specific one stays (e.g. `Deutschland (Deutsches Reich)`); a vocabulary rule has to define which one that is. |
| Form, genre, subjects | Union. |
| Identifiers (`same_as`) | Union. Two different identifiers of the same category (e.g. two EIDR identifiers) indicate different works: no merge, the pair goes back to the matching. |
| `described_by` | open, see question 1 |

Two findings belong to the matching rather than the merge: different
identifiers of the same category, and `Trailer` on one side only
(`has_form`, 49 of the 265 pairs). Both indicate different works. The
matching concept already excludes conflicting identifiers; the trailer is
added there as an exclusion.

## Notes on the preliminary implementation

Three spots stood out while reading `merge.py`. They may already be known,
since the code is explicitly marked as incomplete:

1. `process_titles` checks `if pick > 1`. However, `compare_and_pick` only
   returns −1, 0 or 1, so a primary title in capitals is never replaced by
   the mixed-case spelling. The intended check is probably `pick > 0`.
2. `events_merge` returns nothing after merging the dates of a
   `ProductionEvent`. `incorporate_event` therefore appends the event as
   well, and the work ends up with two production events.
3. Persons and places within an event are not merged yet. According to the
   table, this mainly concerns the countries.

## Open questions

1. **Merge or link:** Are works of different institutions merged into one
   record, or only linked through `same_as` while each institution keeps
   its own record? This determines who appears in `described_by` and who
   may change the record later.
2. **What happens to the second work?** Does its PID remain as a reference
   to the target work? The manifestations then have to be reattached
   (`is_manifestation_of`).
3. **Which work is the target?** Proposal: the older one, i.e. the one
   whose PID was assigned first.
4. **Who triggers the merge?** Does it run automatically after the
   matching, or only after one of the institutions involved has confirmed
   it?
5. **Undo:** Does a merge have to be reversible? If so, the original state
   of both works has to be stored.
6. **Countries:** Which name applies if two institutions name the same
   country differently?
7. **Language versions:** Are the German and the English version of a TIB
   educational film one work (merge) or two versions (separate works with a
   reference)?

## Next steps

- Settle the questions, then implement the rules in `merge.py`. Each row of
  the table above gets a test.
- Run the pairs of the gold standard through the merge and check samples of
  the result with the institutions.

# Frontend search: current state and proposal

> **Status:** draft (package 2c, search with limited effort). It is the
> basis for the discussion with the metadata group in January. The changes
> in this branch only concern how the search query is built and a new
> analyzer for the search index.

The search behind `POST /rest/v1/frontend/search` translates requests from
instantsearch.js into Elasticsearch queries on the index
`21.11155-denormalised-work` (`app/helpers/frontend_search.py`). This page
describes how it works today, what stands out and what the branch changes.

It is based on the Elasticsearch snapshot of 07.12.2026 with 12,742 works in
the search index, analysed locally.

## How the search works today

```mermaid
flowchart TD
    Q["Search text"] --> A{"in quotes?"}
    A -- yes --> P["phrase in all search fields"]
    A -- no --> O["OR"]
    O --> C["combined_fields:<br/>all words, exact, weight 2"]
    O --> F["multi_match fuzzy:<br/>90 % of the words, typos allowed"]
    C --> R["hits by relevance"]
    F --> R
    P --> R
```

The search covers primary and alternative titles, titles of parent works,
persons (`creators`), subjects, years and production.

## Findings

1. **Years are compared fuzzily.** With one typo, "1960" matches "1965" or
   "1966". "Hamburg 1960" returns 4,048 hits, with films from 1965 and 1966
   at the top. There is no Hamburg film from 1960 in the snapshot.
2. **With two words, one is enough.** 90 % of two words is rounded down to
   one word. "Das Boot" returns 1,332 hits, "Metropolis 1927" 1,715; rank 1
   there is "Privataufnahmen 1926 - 1927", while Metropolis (dated 1925/1926
   in the snapshot) is on rank 2.
3. **Titles of parent works are never found.** The field
   `parents.has_record.has_primary_title.has_name` is part of a `nested`
   document. A plain `multi_match` query does not reach it: "Emden geht nach
   USA" finds 0 works through it, but 4 with a `nested` query. This concerns
   the 164 works that have a parent.
4. **Transcribed umlauts.** The index uses the standard analyzer. "München"
   appears in 23 titles, "Muenchen" and "Munchen" in none. The fuzzy search
   makes up for some of this (see Measurement).
5. **Sorting.** `SearchAdapter.sorting` is defined but not used anywhere.
   The order of hits with equal relevance is undefined.
6. **Search by PID.** A PID or its suffix finds nothing, because `handle`
   is not a search field.
7. **Response time.** The many hits of the fuzzy search take time: a median
   of about 370 ms per query, measured locally (see Measurement).

## What the branch changes

```mermaid
flowchart TD
    Q["Search text"] --> A{"in quotes?"}
    A -- yes --> P["phrase in all search fields"]
    A -- no --> Y["extract years<br/>(1800–2099)"]
    Y --> M["must satisfy one of these"]
    M --> C["combined_fields:<br/>whole text, all words, exact"]
    M --> F["multi_match fuzzy:<br/>text without years,<br/>up to 3 words all, otherwise 80 %"]
    M --> N["nested: titles of the<br/>parent works"]
    Y --> B["raises, not required"]
    B --> T["primary title exactly equal"]
    B --> PH["primary title as a phrase"]
    B --> J["year within the production period"]
```

- **Years:** Four-digit years are not part of the fuzzy search. They raise
  works whose production period (`production_in_year`, including
  uncertainty) contains the year. If the search text consists of a year
  only, the search finds works with this year in the production period or in
  the text. Periods such as "1961-1966" remain text.
- **Words:** Up to three words must all match (typos allowed); with more
  words, 80 %.
- **Parent works:** a separate `nested` query with the previous weight of
  1.5.
- **Title:** If the search text equals the primary title (ignoring case) or
  occurs in it as a phrase, the work moves up.
- **Quotes:** are removed before the phrase search (previously they were
  sent along, which the analyzer happened to compensate for).
- **Analyzer:** The search index gets a default analyzer with
  `german_normalization` and `asciifolding`. "Muenchen", "Munchen" and
  "München" then find the same works. This only takes effect once the search
  index is rebuilt (`rebuild_denormalised_index`). The index used for the
  matching stays unchanged.

## Measurement

`scripts/evaluate_search.py` draws a fixed random sample of 400 works (seed
20261215) and searches for each work with queries built from its data. It
records the rank at which the work appears.

| Variant | Example |
|---|---|
| `title` | primary title |
| `quoted_title` | primary title in quotes |
| `title_year` | title and first year |
| `title_creator` | title and surname of the first person |
| `transcribed_umlauts` | ä → ae etc. (only titles with an umlaut) |
| `plain` | lower case, without accents and punctuation |
| `typo` | two letters swapped in a long word |
| `first_two_words` | only the first two words (titles of four words or more) |

Each cell gives three values: today / proposal / proposal with the new
analyzer (measured on a local copy of the index with this analyzer).

| Variant | Queries | Rank 1 in % | in the top 10 in % | Median hits |
|---|---|---|---|---|
| `title` | 400 | 97.5 / 98.0 / 98.0 | 100.0 / 100.0 / 100.0 | 2 / 2 / 2 |
| `quoted_title` | 400 | 100.0 / 100.0 / 100.0 | 100.0 / 100.0 / 100.0 | 1 / 1 / 1 |
| `title_year` | 400 | 98.8 / 99.2 / 99.2 | 100.0 / 100.0 / 100.0 | 1 / 2 / 2 |
| `title_creator` | 385 | 99.5 / 99.2 / 99.2 | 100.0 / 100.0 / 100.0 | 1 / 1 / 1 |
| `transcribed_umlauts` | 139 | 95.7 / 95.7 / 97.8 | 99.3 / 98.6 / 100.0 | 1 / 1 / 1 |
| `plain` | 302 | 98.0 / 98.7 / 98.7 | 99.7 / 100.0 / 100.0 | 1 / 1 / 1 |
| `typo` | 389 | 97.7 / 97.7 / 97.7 | 100.0 / 100.0 / 100.0 | 1 / 1 / 1 |
| `first_two_words` | 327 | 56.0 / 59.9 / 59.6 | 90.2 / 92.0 / 92.0 | 273 / 4 / 4 |

Across all 2,742 queries:

| | today | proposal | with analyzer |
|---|---|---|---|
| Queries with more than 100 hits | 265 (9.7 %) | 31 (1.1 %) | 33 (1.2 %) |
| Mean hits | 153 | 6 | 7 |
| Median response time | 366 ms | 100 ms | 99 ms |
| Response time, 90 % of the queries below | 710 ms | 169 ms | 174 ms |

The times were measured locally, without the queries in quotes, with each
run alone on the machine. They are suitable for comparison, not as figures
for production.

The sample consists of titles that are in the index. That is why even the
current search finds almost every work on rank 1. The difference lies in the
number of hits, the response time, and in years, transcription and parent
works. Without the new analyzer, the proposal loses one query each for
`title_creator` and `transcribed_umlauts`, because all words now have to
match; with the analyzer, transcription is fully covered. Most of the
remaining misplacements are works with identical titles, such as
"Ödenwaldstetten" or "Stadtmodelle", which are in the index twice. That is a
matter for the merge (package 2b), not for the search.

Individual queries:

| Query | today | proposal |
|---|---|---|
| Metropolis 1927 | 1,715 hits, Metropolis on rank 2 | 5 hits, Metropolis on rank 1 |
| Das Boot | 1,332 | 9 |
| Hamburg 1960 | 4,048, with 1965 and 1966 at the top | 58 |
| Fritz Lang | 251 | 19 |
| Muenchen (title) | 0 | 23 (with the new analyzer) |

The results can be reproduced with a local copy of the index:

```sh
ES_HOST=localhost python -m scripts.evaluate_search --sample 400
```

## Questions for the metadata group

1. **Use cases:** How often do users look for a known work, and how often by
   topic ("Hamburg 1960", "Werbefilm")? This determines how strict the word
   rule should be.
2. **Fields and weights:** Should cast members (`castmembers`), places or
   details from manifestations and items (e.g. shelf marks) be searchable?
3. **Sorting:** Which sort orders does the frontend need? `sorting` can then
   be connected.
4. **PID search:** Should entering a PID lead directly to the work?
5. **Duplicates:** Should works with identical titles be grouped in the
   result list as long as they have not been merged?

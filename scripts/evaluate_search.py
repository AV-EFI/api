"""Known-item evaluation of the frontend search.

Draw a fixed random sample of works from the search index, derive
search strings from each work in several variants (plain title, title
and year, title with a typo, ...) and record on which rank the work
comes back. The queries go through ``SearchAdapter`` itself, so the
numbers describe the endpoint as it is configured.

Run it from the repository root against a local copy of the index::

    ES_HOST=localhost python -m scripts.evaluate_search --sample 400

``--variants`` restricts the run to some variants, ``--out`` names the
JSON file with the summary and every single query.

"""

import argparse
import json
import random
import re
import statistics
import time
import unicodedata

from app.core.config import settings
from app.core.elasticsearch import es_client
from app.helpers.frontend_search import process_search_request
from app.schemas.frontend_search import SearchRequest

SEED = 20261215
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
TOP = 10
UMLAUTS = str.maketrans(
    {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue",
     "ß": "ss"}
)  # fmt: skip


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold().replace("ß", "ss"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\W+", " ", text).strip()


def first_year(doc: dict) -> str | None:
    for value in doc.get("years") or []:
        match = re.search(r"\d{4}", value)
        if match:
            return match.group(0)
    return None


def surname(doc: dict) -> str | None:
    for creator in doc.get("creators") or []:
        name = creator.split(",")[0].strip()
        if len(name) >= 3:
            return name
    return None


def with_typo(title: str, rng: random.Random) -> str | None:
    words = [w for w in title.split() if len(w) >= 6 and w.isalpha()]
    if not words:
        return None
    word = rng.choice(words)
    i = rng.randrange(1, len(word) - 2)
    swapped = word[:i] + word[i + 1] + word[i] + word[i + 2 :]
    return title.replace(word, swapped, 1)


def draw_sample(size: int) -> list[dict]:
    body = {
        "size": size,
        "_source": [
            "handle", "years", "creators",
            "has_record.has_primary_title.has_name",
        ],
        "query": {
            "function_score": {
                "query": {"bool": {"filter": [
                    {"term": {"has_record.category.keyword":
                              "avefi:WorkVariant"}},
                    {"exists": {"field": "years"}},
                ]}},
                "random_score": {"seed": SEED, "field": "_seq_no"},
            }
        },
    }  # fmt: skip
    response = es_client.search(index=settings.ES_INDEX, body=body)
    return [
        hit["_source"]
        for hit in response["hits"]["hits"]
        if hit["_source"]
        .get("has_record", {})
        .get("has_primary_title", {})
        .get("has_name")
    ]


def query_variants(doc: dict, rng: random.Random) -> dict[str, str]:
    title = doc["has_record"]["has_primary_title"]["has_name"]
    year = first_year(doc)
    name = surname(doc)
    variants = {"title": title, "quoted_title": f'"{title}"'}
    if year:
        variants["title_year"] = f"{title} {year}"
    if name:
        variants["title_creator"] = f"{title} {name}"
    transcribed = title.translate(UMLAUTS)
    if transcribed != title:
        variants["transcribed_umlauts"] = transcribed
    plain = normalise(title)
    if plain != title.casefold():
        variants["plain"] = plain
    typo = with_typo(title, rng)
    if typo:
        variants["typo"] = typo
    words = title.split()
    if len(words) >= 4:
        variants["first_two_words"] = " ".join(words[:2])
    return variants


def search(query: str) -> tuple[int, list[tuple[str, str, str | None]]]:
    request = SearchRequest(
        indexName=settings.ES_INDEX,
        params={"query": query, "hitsPerPage": TOP},
    )
    result = process_search_request(request)
    hits = [
        (
            hit["handle"],
            hit["has_record"]["has_primary_title"]["has_name"],
            first_year(hit),
        )
        for hit in result.hits
    ]
    return result.nbHits, hits


def rank_of(doc: dict, hits: list) -> tuple[int | None, int | None]:
    """Return rank of the work and of the first equivalent work.

    An equivalent work has the same normalised title and year, which
    covers duplicates from other institutions.

    """
    title = normalise(doc["has_record"]["has_primary_title"]["has_name"])
    year = first_year(doc)
    exact = equivalent = None
    for rank, (handle, hit_title, hit_year) in enumerate(hits, 1):
        if exact is None and handle == doc["handle"]:
            exact = rank
        if (
            equivalent is None
            and normalise(hit_title) == title
            and hit_year == year
        ):
            equivalent = rank
    return exact, equivalent


def summarise(rows: list[dict]) -> dict:
    summary = {}
    for variant in sorted({row["variant"] for row in rows}):
        selected = [row for row in rows if row["variant"] == variant]

        def share(predicate, selected=selected):
            hits = sum(1 for row in selected if predicate(row))
            return round(100 * hits / len(selected), 1)

        summary[variant] = {
            "queries": len(selected),
            "rank1_pct": share(lambda row: row["rank"] == 1),
            "top10_pct": share(lambda row: row["rank"] is not None),
            "equivalent_rank1_pct": share(
                lambda row: row["equivalent_rank"] == 1
            ),
            "mrr": round(
                statistics.mean(
                    1 / row["rank"] if row["rank"] else 0 for row in selected
                ),
                3,
            ),
            "median_hits": statistics.median(row["hits"] for row in selected),
            "median_ms": statistics.median(row["ms"] for row in selected),
        }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--sample", type=int, default=400)
    parser.add_argument("--variants", help="comma-separated subset")
    parser.add_argument("--out", default="search_evaluation.json")
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="run against an Elasticsearch host other than localhost",
    )
    args = parser.parse_args()
    if settings.ES_HOST not in LOCAL_HOSTS and not args.allow_remote:
        parser.error(
            f"ES_HOST is {settings.ES_HOST}; the evaluation sends a few"
            " thousand queries, so point it at a local copy of the index"
            " or pass --allow-remote"
        )
    wanted = set(args.variants.split(",")) if args.variants else None

    rng = random.Random(SEED)
    rows = []
    sample = draw_sample(args.sample)
    for doc in sample:
        for variant, query in query_variants(doc, rng).items():
            if wanted and variant not in wanted:
                continue
            started = time.monotonic()
            nb_hits, hits = search(query)
            elapsed = (time.monotonic() - started) * 1000
            rank, equivalent_rank = rank_of(doc, hits)
            rows.append(
                {
                    "variant": variant,
                    "query": query,
                    "handle": doc["handle"],
                    "hits": nb_hits,
                    "rank": rank,
                    "equivalent_rank": equivalent_rank,
                    "ms": round(elapsed),
                    "top3": [title for _, title, _ in hits[:3]],
                }
            )
    summary = summarise(rows)
    with open(args.out, "w") as f_out:
        json.dump(
            {
                "index": settings.ES_INDEX,
                "sample": len(sample),
                "seed": SEED,
                "summary": summary,
                "rows": rows,
            },
            f_out,
            ensure_ascii=False,
            indent=1,
        )
    print(f"{len(sample)} works from {settings.ES_INDEX}")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()

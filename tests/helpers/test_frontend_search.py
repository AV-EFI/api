from app.core.config import settings
from app.helpers.frontend_search import process_search_request
from app.schemas.frontend_search import SearchParams, SearchRequest


def test_build_es_query_basic_search():
    request = SearchRequest(
        indexName=settings.ES_INDEX,
        params={
            "query": "test query",
            "hitsPerPage": 20,
            "page": 0,
            "maxValuesPerFacet": 10,
        },
    )

    query = process_search_request.build_es_query(request)

    match_group = query["query"]["bool"]["must"][0]["bool"]
    assert match_group["minimum_should_match"] == 1
    assert match_group["should"][:2] == [
        {
            "combined_fields": {
                "query": "test query",
                "fields": process_search_request.query_fields,
                "zero_terms_query": "all",
                "boost": 2,
                "operator": "and",
            }
        },
        {
            "multi_match": {
                "query": "test query",
                "fields": process_search_request.query_fields,
                "fuzziness": "AUTO",
                "minimum_should_match": "3<80%",
                "tie_breaker": 0.667,
            }
        },
    ]
    # Titles of parents live in nested documents
    parents_clause = match_group["should"][2]["nested"]
    assert parents_clause["path"] == "parents"
    assert not any(
        field.startswith("parents.")
        for field in process_search_request.query_fields
    )
    # Exact and phrase matches on the primary title only add to the score
    ranking = query["query"]["bool"]["should"]
    assert ranking[0]["term"][
        "has_record.has_primary_title.has_name.keyword"
    ] == {"value": "test query", "case_insensitive": True, "boost": 10}
    assert "match_phrase" in ranking[1]
    assert query["size"] == 20
    assert query["from"] == 0


def test_build_es_query_with_facet_filters():
    request = SearchRequest(
        indexName=settings.ES_INDEX,
        params=SearchParams(
            query="test",
            facetFilters=[
                ["creators:Director 1"],
                [
                    "has_format_type:16mmFilm",
                    "has_format_type:35mmFilm",
                ],
            ],
        ),
    )

    query = process_search_request.build_es_query(request)

    match_group = query["query"]["bool"]["must"][0]["bool"]
    assert list(match_group["should"][0].keys()) == ["combined_fields"]
    assert len(query["query"]["bool"]["filter"]) == 2
    assert query["query"]["bool"]["filter"][0] == {
        "terms": {"creators.keyword": ["Director 1"]},
    }
    assert len(query["query"]["bool"]["filter"]) == 2

    # Special checks related to filtering nested documents
    nested_filter_clause = query["query"]["bool"]["filter"][1]["nested"]
    assert "*" in nested_filter_clause["inner_hits"]["highlight"]["fields"]
    nested_filter_clause = nested_filter_clause["query"]["bool"]["filter"][0][
        "nested"
    ]
    assert nested_filter_clause["query"]["bool"]["filter"][0]["terms"][
        "manifestations.items.has_record.has_format.type.keyword"
    ] == ["16mmFilm", "35mmFilm"]

    # Check that nested filters are applied to implicit aggregations
    assert list(query["aggs"]) == ["categories", "manifestations"]
    assert (
        query["aggs"]["manifestations"]["nested"]["path"] == "manifestations"
    )
    assert list(query["aggs"]["manifestations"]["aggs"]) == [
        "filtered_manifestations"
    ]
    filtered_agg = query["aggs"]["manifestations"]["aggs"][
        "filtered_manifestations"
    ]
    agg_nested_filter = filtered_agg["filter"]["bool"]["filter"][0]["nested"]
    assert set(agg_nested_filter["query"]["bool"]["filter"][0]) == set(
        ["terms"]
    )
    assert "inner_hits" not in agg_nested_filter
    assert set(filtered_agg["aggs"]) == set(["handle_count", "items"])


def _main_query(query_string):
    request = SearchRequest(
        indexName=settings.ES_INDEX, params={"query": query_string}
    )
    return process_search_request.build_es_query(request)["query"]["bool"]


def test_build_es_query_takes_years_out_of_fuzzy_part():
    bool_query = _main_query("Metropolis 1927")

    match_group = bool_query["must"][0]["bool"]["should"]
    assert match_group[0]["combined_fields"]["query"] == "Metropolis 1927"
    assert match_group[1]["multi_match"]["query"] == "Metropolis"
    assert {
        "term": {"production_in_year": {"value": 1927, "boost": 3}}
    } in bool_query["should"]


def test_build_es_query_year_only():
    bool_query = _main_query("1927")

    match_group = bool_query["must"][0]["bool"]["should"]
    assert {"term": {"production_in_year": 1927}} in match_group
    assert not any("multi_match" in clause for clause in match_group)


def test_build_es_query_keeps_year_ranges_as_text():
    bool_query = _main_query("Tagebuch 1961-1966")

    match_group = bool_query["must"][0]["bool"]["should"]
    assert match_group[1]["multi_match"]["query"] == "Tagebuch 1961-1966"
    assert not any("term" in clause for clause in bool_query["should"][2:])


def test_build_es_query_quoted_phrase():
    bool_query = _main_query('"Das Boot"')

    clause = bool_query["should"][0]["multi_match"]
    assert clause["type"] == "phrase"
    assert clause["query"] == "Das Boot"


def test_transform_hits():
    mock_hits = [
        {
            "_id": "123",
            "_index": "test-index",
            "_score": 1.0,
            "_source": {
                "handle": "test-handle",
                "has_record": {
                    "has_primary_title": {
                        "has_name": "Test Title",
                        "type": "PreferredTitle",
                    }
                },
                "castmembers": ["Actor 1"],
                "creators": ["Director 1"],
                "subjects": ["Subject 1"],
                "production": ["Country 1"],
                "years": ["2023"],
            },
            "highlight": {
                "has_record.has_primary_title.has_name": [
                    "<em>Test</em> Title"
                ]
            },
        }
    ]
    params = SearchParams(
        query="test query",
        hitsPerPage=20,
        page=0,
        maxValuesPerFacet=10,
    )

    transformed = process_search_request.transform_hits(mock_hits, params)

    assert transformed[0]["objectID"] == "123"
    assert transformed[0]["handle"] == "test-handle"
    assert (
        transformed[0]["_highlightResult"]["has_record"]["has_primary_title"][
            "has_name"
        ][0]["value"]
        == "<em>Test</em> Title"
    )


def test_transform_facets():
    mock_aggregations = {
        "production.keyword": {
            "buckets": [
                {"key": "Germany", "doc_count": 10},
                {"key": "France", "doc_count": 5},
            ]
        }
    }

    transformed = process_search_request.transform_facets(mock_aggregations)

    assert transformed["production"] == {"Germany": 10, "France": 5}

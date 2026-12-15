from collections import defaultdict
from copy import deepcopy
import json
import logging
import re
from urllib import parse

from fastapi import HTTPException

from ..core.config import settings
from ..core.elasticsearch import es_client
from ..schemas import frontend_search as sfs

logger = logging.getLogger(__name__)
AGGREGATION_LIMIT = 1000
# Four-digit years from 1800 to 2099 standing alone in a search string
YEAR_PATTERN = re.compile(r"(?<![\w-])(?:18|19|20)\d{2}(?![\w-])")


class SearchAdapter:
    """Handle search requests from instantsearch.js.

    Implement an endpoint according to the Algolia specification:
    https://www.algolia.com/doc/rest-api/search/#tag/Search/operation/search

    """

    search_attributes = [
        {"field": "has_record.has_primary_title.has_name", "weight": 2},
        {"field": "has_record.has_alternative_title.has_name", "weight": 1},
        {"field": "creators", "weight": 2.5},
        {"field": "subjects", "weight": 1},
        {"field": "years", "weight": 1},
        {"field": "production", "weight": 1},
    ]

    # Fields inside nested documents need a nested query of their own
    nested_search_attributes = [
        {
            "path": "parents",
            "field": "parents.has_record.has_primary_title.has_name",
            "weight": 1.5,
        },
    ]

    result_attributes = [
        "@timestamp",
        "has_record.described_by",
        "has_record.has_primary_title.has_name",
        "has_record.has_alternative_title",
        "has_record.category",
        "has_record.has_form",
        "has_record.is_part_of",
        "subjects",
        "handle",
        "production",
        "creators",
        "castmembers",
        "has_record.has_genre.has_name",
        "years",
        "has_record.has_event.located_in",
        "manifestations.handle",
        "manifestations.has_record.has_duration.has_value",
        "manifestations.has_record.described_by.has_issuer_name",
        "manifestations.items.has_record.has_format.type",
        "manifestations.has_record.has_colour_type",
        "manifestations.has_record.element_type",
        "manifestations.items.has_record.element_type",
        "manifestations.has_record.has_sound_type",
        "manifestations.has_record.in_language.code",
        "manifestations.has_record.is_manifestation_of",
        "manifestations.items",
        "production_in_year.lte",
        "production_in_year.gte",
    ]

    facet_attributes = [
        {
            "attribute": "production_in_year",
            "field": "production_in_year",
            "type": "numeric-refinement",
        },
        {
            "attribute": "has_genre_has_name",
            "field": "has_record.has_genre.has_name.keyword",
            "type": "string",
        },
        {
            "attribute": "subjects",
            "field": "subjects.keyword",
            "type": "string",
        },
        {
            "attribute": "creators",
            "field": "creators.keyword",
            "type": "string",
        },
        {
            "attribute": "castmembers",
            "field": "castmembers.keyword",
            "type": "string",
        },
        {
            "attribute": "production",
            "field": "production.keyword",
            "type": "string",
        },
        {
            "attribute": "located_in_has_name",
            "field": "located_in.has_name.keyword",
            "type": "string",
            "nested_path_segments": ("has_record.has_event",),
        },
        {
            "attribute": "has_form",
            "field": "has_record.has_form.keyword",
            "type": "string",
        },
        {
            "attribute": "manifestation_event_type",
            "field": "type.keyword",
            "type": "string",
            "nested_path_segments": ("manifestations", "has_record.has_event"),
        },
        {
            "attribute": "has_issuer_name",
            "field": "has_record.described_by.has_issuer_name.keyword",
            "type": "string",
            "nested_path_segments": ("manifestations",),
        },
        {
            "attribute": "has_format_type",
            "field": "has_record.has_format.type.keyword",
            "type": "string",
            "nested_path_segments": ("manifestations", "items"),
        },
        {
            "attribute": "has_colour_type",
            "field": "has_record.has_colour_type.keyword",
            "type": "string",
            "nested_path_segments": ("manifestations", "items"),
        },
        {
            "attribute": "has_sound_type",
            "field": "has_record.has_sound_type.keyword",
            "type": "string",
            "nested_path_segments": ("manifestations", "items"),
        },
        {
            "attribute": "in_language_code",
            "field": "has_record.in_language.code.keyword",
            "type": "string",
            "nested_path_segments": ("manifestations", "items"),
        },
        {
            "attribute": "has_duration_has_value",
            "field": "has_record.has_duration.has_value.keyword",
            "type": "string",
            "nested_path_segments": ("manifestations", "items"),
        },
        {
            "attribute": "has_extent_has_value",
            "field": "has_record.has_extent.has_value.keyword",
            "type": "string",
            "nested_path_segments": ("manifestations", "items"),
        },
        {
            "attribute": "item_duration_in_minutes",
            "field": "duration_in_minutes",
            "type": "numeric-refinement",
            "nested_path_segments": ("manifestations", "items"),
        },
        {
            "attribute": "item_element_type",
            "field": "has_record.element_type.keyword",
            "type": "string",
            "nested_path_segments": ("manifestations", "items"),
        },
        {
            "attribute": "has_access_status",
            "field": "has_record.has_access_status.keyword",
            "type": "string",
            "nested_path_segments": ("manifestations", "items"),
        },
    ]

    sorting = {
        "default": [
            {"field": "_score", "order": "desc"},
            {
                "field": "has_record.has_primary_title.has_name.keyword",
                "order": "asc",
            },
        ],
        "_title_asc": {
            "field": "has_record.has_primary_title.has_name",
            "order": "asc",
        },
        "_title_desc": {
            "field": "has_record.has_primary_title.has_name",
            "order": "desc",
        },
        "_year_asc": {"field": "year", "order": "asc"},
        "_year_desc": {"field": "year", "order": "desc"},
        "_creators_asc": {"field": "creators", "order": "asc"},
        "_creators_desc": {"field": "creators", "order": "desc"},
        "_production_asc": {"field": "production", "order": "asc"},
        "_production_desc": {"field": "production", "order": "desc"},
    }

    # Refer to: https://www.algolia.com/doc/guides/building-search-ui/ui-and-ux-patterns/facet-display/js/
    renderingContent = {
        "facetOrdering": {
            "facets": {
                "order": [
                    "has_sound_type",
                    "in_language_code",
                    "has_genre_has_name",
                    "subjects",
                    "creators",
                    "castmembers",
                    "production",
                    "located_in_has_name",
                    "has_duration_has_value",
                    "has_issuer_name",
                    "has_format_type",
                    "manifestation_event_type",
                    "has_colour_type",
                    "item_element_type",
                    "has_form",
                ]
            },
            "values": {
                "has_sound_type": {"sortRemainingBy": "count"},
                "in_language_code": {"sortRemainingBy": "count"},
                "has_genre_has_name": {"sortRemainingBy": "count"},
                "subjects": {"sortRemainingBy": "count"},
                "creators": {"sortRemainingBy": "count"},
                "castmembers": {"sortRemainingBy": "count"},
                "production": {"sortRemainingBy": "count"},
                "located_in_has_name": {"sortRemainingBy": "count"},
                "has_duration_has_value": {"sortRemainingBy": "count"},
                "has_issuer_name": {"sortRemainingBy": "count"},
                "has_format_type": {"sortRemainingBy": "count"},
                "manifestation_event_type": {"sortRemainingBy": "count"},
                "has_colour_type": {"sortRemainingBy": "count"},
                "item_element_type": {"sortRemainingBy": "count"},
                "has_form": {"sortRemainingBy": "count"},
            },
        }
    }

    def __init__(self):
        self.query_fields = [
            f"{qf['field']}^{qf['weight']}" for qf in self.search_attributes
        ]
        self.facet_by_name = {}
        self.facet_by_path = {}
        for attr in self.facet_attributes:
            self.facet_by_name[attr["attribute"]] = attr
            path_segments = tuple(
                [*attr.get("nested_path_segments", ()), attr["field"]]
            )
            field_path = ".".join(path_segments)
            self.facet_by_path[field_path] = attr

    def __call__(self, request: sfs.SearchRequest):
        es_query = self.build_es_query(request)
        try:
            response = es_client.search(index=settings.ES_INDEX, body=es_query)
        except Exception:
            logger.error(f"Elasticsearch query failed: {json.dumps(es_query)}")
            raise
        try:
            return self.transform_es_response(response, request)
        except Exception:
            logger.error(
                f"Error while parsing Elasticsearch response: {response}"
            )
            raise

    def build_es_query(self, request: sfs.SearchRequest) -> dict:
        params = request.params
        query = {
            "query": {"bool": self.get_main_query_clause(params.query)},
            "size": params.hitsPerPage,
            "from": params.page * params.hitsPerPage,
            "highlight": {
                "fields": {
                    "*": {
                        "pre_tags": [params.highlightPreTag],
                        "post_tags": [params.highlightPostTag],
                    }
                }
            },
        }
        nested_filters = self.get_nested_filters(params)
        if nested_filters[()]:
            query["query"]["bool"]["filter"] = nested_filters[()]
        query["aggs"] = self.get_aggs_clause(params, nested_filters)
        return query

    def get_nested_filters(self, params: sfs.SearchParams) -> list[dict]:
        """Build nested filter clause and return pointer dict to levels.

        Return a dict keyed by nested paths (as tuples) and pointing
        into the nested filter clause at the corresponding level. That
        means that the top-level list of filters is associated with
        the key `()`.

        API references:
        https://www.algolia.com/doc/api-reference/api-parameters/facetFilters/
        https://www.algolia.com/doc/api-reference/api-parameters/numericFilters/
        https://www.algolia.com/doc/api-reference/api-parameters/filters/

        """
        filter_dict = {(): []}
        for filter_group in params.facetFilters or []:
            if isinstance(filter_group, list):
                subfilter_dict = defaultdict(list)
                for subfilter in filter_group:
                    try:
                        key, term = subfilter.split(":", maxsplit=1)
                    except ValueError as e:
                        raise HTTPException(
                            status_code=422,
                            detail=f"Cannot handle facet filter: {subfilter}",
                        ) from e
                    subfilter_dict[key].append(term)
                # OR composition of different facet filters is not
                # implemented yet due to nested documents complexity
                # and lack of relevance for the time being
                if len(subfilter_dict) > 1:
                    raise HTTPException(
                        status_code=422,
                        detail=f"OR composition of different facet filters"
                        f" is not supported (yet): {filter_group}",
                    )
                for key, val in subfilter_dict.items():
                    self._es_filter_from_facet(filter_dict, key, val, params)
            else:
                try:
                    key, term = filter_group.split(":", maxsplit=1)
                except ValueError as e:
                    raise HTTPException(
                        status_code=422,
                        detail=f"Cannot handle facet filter: {filter_group}",
                    ) from e
                self._es_filter_from_facet(filter_dict, key, term, params)
        if params.numericRefinements:
            for key, refinement in params.numericRefinements.items():
                range_dict = {
                    {
                        "<": "lt",
                        "<=": "lte",
                        ">=": "gte",
                        ">": "gt",
                    }[k]: v
                    for k, v in refinement.items()
                }
                self._es_filter_from_facet(
                    filter_dict,
                    key,
                    range_dict,
                    params,
                )
        return filter_dict

    def _es_filter_from_facet(
        self,
        filter_dict: dict,
        facet_name: str,
        value,
        params: sfs.SearchParams,
    ):
        try:
            facet_attr = self.facet_by_name[facet_name]
        except KeyError as e:
            raise HTTPException(
                status_code=422, detail=f"Unknown facet filter: {facet_name}"
            ) from e
        nested_path_segments = facet_attr.get("nested_path_segments", ())
        field_path = ".".join([*nested_path_segments, facet_attr["field"]])
        if facet_attr["type"] == "string":
            entry = {"terms": {field_path: value}}
        elif facet_attr["type"] == "numeric-refinement":
            entry = {"range": {field_path: value}}
        else:
            raise ValueError(
                f"Cannot handle facet attribute type: {facet_attr['type']}"
            )
        for i in range(len(nested_path_segments), 0, -1):
            path_segments = nested_path_segments[:i]
            if path_segments not in filter_dict:
                filter_dict[path_segments] = [entry]
            else:
                filter_dict[path_segments].append(entry)
                break
            entry = {
                "nested": {
                    "path": ".".join(path_segments),
                    "query": {"bool": {"filter": filter_dict[path_segments]}},
                    "inner_hits": {
                        "name": path_segments[-1],
                        "size": params.hitsPerPage,
                        "highlight": {
                            "fields": {
                                "*": {
                                    "pre_tags": [
                                        params.highlightPreTag,
                                    ],
                                    "post_tags": [
                                        params.highlightPostTag,
                                    ],
                                }
                            }
                        },
                    },
                }
            }
        else:
            filter_dict[()].append(entry)
        return entry

    def get_main_query_clause(self, query: str) -> dict:
        """Build query for search string against appropriate fields.

        A document matches if the search string matches its own fields
        exactly (``combined_fields``, all terms required), fuzzily
        (``multi_match`` with fuzziness) or the titles of its parents
        (nested ``parents``). Further clauses only influence the
        ranking:

        - the search string equals the primary title (ignoring case)
          or occurs in it as a phrase,
        - a four-digit year in the search string lies within
          ``production_in_year``.

        Years are taken out of the fuzzy part, so that "1960" does
        not match "1965". A search string in double quotes is searched
        as a phrase.

        Parameters
        ----------
        query : str
            String originally entered into search input box.

        Returns
        -------
        dict
            Value part of a bool query.

        """
        if not query or (
            len(query) >= 2 and query[0] == '"' and query[-1] == '"'
        ):
            phrase = query[1:-1] if query else query
            return {
                "minimum_should_match": 1,
                "should": [
                    {
                        "multi_match": {
                            "query": phrase,
                            "fields": self.query_fields,
                            "zero_terms_query": "all",
                            "type": "phrase",
                        }
                    }
                ],
            }

        years = [int(y) for y in YEAR_PATTERN.findall(query)]
        words = YEAR_PATTERN.sub(" ", query).split()
        text = " ".join(words)
        title_field = "has_record.has_primary_title.has_name"
        match_clauses = [
            {
                "combined_fields": {
                    "query": query,
                    "fields": self.query_fields,
                    "zero_terms_query": "all",
                    "boost": 2,
                    "operator": "and",
                }
            },
        ]
        if text:
            match_clauses.append(
                {
                    "multi_match": {
                        "query": text,
                        "fields": self.query_fields,
                        "fuzziness": "AUTO",
                        "minimum_should_match": "3<80%",
                        "tie_breaker": 0.667,
                    }
                }
            )
            for nested_attr in self.nested_search_attributes:
                match_clauses.append(
                    {
                        "nested": {
                            "path": nested_attr["path"],
                            "score_mode": "max",
                            "query": {
                                "match": {
                                    nested_attr["field"]: {
                                        "query": text,
                                        "operator": "and",
                                        "boost": nested_attr["weight"],
                                    }
                                }
                            },
                        }
                    }
                )
        elif years:
            match_clauses.extend(
                {"term": {"production_in_year": year}} for year in years
            )
        ranking_clauses = [
            {
                "term": {
                    f"{title_field}.keyword": {
                        "value": query.strip(),
                        "case_insensitive": True,
                        "boost": 10,
                    }
                }
            },
            {"match_phrase": {title_field: {"query": query, "boost": 3}}},
        ]
        if text and years:
            ranking_clauses.extend(
                {"term": {"production_in_year": {"value": year, "boost": 3}}}
                for year in years
            )
        return {
            "must": [
                {
                    "bool": {
                        "minimum_should_match": 1,
                        "should": match_clauses,
                    }
                }
            ],
            "should": ranking_clauses,
        }

    def get_aggs_clause(
        self,
        params: sfs.SearchParams,
        nested_filters: dict,
    ) -> dict:
        """Build complete aggregations section of the ES query.

        Build aggregations according to requested facets.
        Additionally, aggregate on manifestation and item handles in
        order to determine correct number of distinct manifestations /
        items since a bunch of them have been duplicated due to
        denormalisation.

        """
        # Copy facets and remove them one by one
        if params.facets:
            if isinstance(params.facets, list):
                facets = params.facets.copy()
            else:
                facets = [params.facets]
        else:
            facets = []
        aggs_dict = {
            "categories": {"terms": {"field": "has_record.category.keyword"}},
            "manifestations": {
                "nested": {"path": "manifestations"},
                "aggs": self.add_handle_count_subaggregation(
                    ["manifestations"],
                    {"items": {
                        "nested": {"path": "manifestations.items"},
                        "aggs": self.add_handle_count_subaggregation(
                            ("manifestations", "items"), {},
                        ),
                    }},
                ),
            }
        }  # fmt: skip
        for facet_attr in self.facet_attributes:
            try:
                facets.remove(facet_attr["attribute"])
            except ValueError:
                continue
            self.add_aggregation(aggs_dict, facet_attr)

        if facets:
            raise HTTPException(
                status_code=422,
                detail=f"Request for undefined facet(s): {facets}",
            )

        # Remove "inner_hits" from filters for aggregations
        nested_filters = deepcopy(nested_filters)
        for filter_list in nested_filters.values():
            for query in filter_list:
                query.get("nested", {}).pop("inner_hits", None)
        self.add_filter_aggs(aggs_dict, nested_filters)
        return aggs_dict

    def add_aggregation(self, aggs: dict, facet_attr: dict):
        path_segments = (
            *facet_attr.get("nested_path_segments", ()),
            facet_attr["field"],
        )
        level = 0
        while level < len(path_segments) - 1:
            key = path_segments[level]
            if key not in aggs:
                aggs[key] = {
                    "nested": {"path": ".".join(path_segments[: level + 1])},
                    "aggs": defaultdict(dict),
                }
            elif "aggs" not in aggs[key]:
                raise HTTPException(
                    status_code=422,
                    detail=f"Collision between nested aggregation at"
                    f" {'.'.join(path_segments)} and another at"
                    f" {'.'.join(path_segments[: level + 1])}: {aggs[key]}",
                )
            aggs = aggs[key]["aggs"]
            level += 1

        agg_spec = {
            "field": ".".join(path_segments),
            "size": AGGREGATION_LIMIT,
        }
        if facet_attr["type"] == "numeric-refinement":
            agg_type = "histogram"
            agg_spec.update(
                {
                    "interval": 1,
                    "min_doc_count": 1,
                    "order": {"_key": "desc"},
                }
            )
        else:
            agg_type = "terms"
        aggs[path_segments[-1]] = {
            agg_type: agg_spec,
            "aggs": self.add_handle_count_subaggregation(path_segments),
        }

    def add_handle_count_subaggregation(
        self,
        path_segments: list[str],
        aggs_dict: dict | None = None,
    ) -> dict:
        """Add context related subaggregation counting distinct handles.

        Add cardinality subaggregation returning the number of
        distinct handles of items or manifestations as applicable.

        """
        if aggs_dict is None:
            aggs_dict = dict()
        try:
            i = path_segments.index("items")
        except ValueError:
            try:
                i = path_segments.index("manifestations")
            except ValueError:
                i = -1
        if i >= 0:
            handle_field = ".".join(path_segments[: i + 1]) + ".handle.keyword"
            aggs_dict["handle_count"] = {
                "cardinality": {"field": handle_field}
            }
        return aggs_dict

    def add_filter_aggs(
        self, aggs: dict, nested_filters: dict, root_segments=()
    ):
        for agg_key, agg in aggs.items():
            nested = agg.get("nested")
            if not nested:
                continue
            check_path = (*root_segments, agg_key)
            if check_path in nested_filters:
                agg_filter = {"bool": {"filter": nested_filters[check_path]}}
                subaggs = agg["aggs"]
                agg["aggs"] = {
                    f"filtered_{agg_key}": {
                        "filter": agg_filter,
                        "aggs": subaggs,
                    }
                }
                self.add_filter_aggs(subaggs, nested_filters, check_path)

    def transform_es_response(
        self, response: dict, request: sfs.SearchRequest
    ) -> sfs.SearchResult:
        """Return Algolia like response.

        Transform the ES response into an Algolia like search
        response. See here for reference:
        https://www.algolia.com/doc/api-reference/api-methods/search/

        Note that nbManifestations and nbItems are AVefi specific
        additions. They are determined as the number of nested
        manifestations / items with pairwise distinct handles. This
        way, compilation manifestations appearing as nested documents
        of multiple works are counted just once.

        Parameters
        ----------
        response : dict
            Response from Elasticsearch to be transformed.
        request : sfs.SearchRequest
            Original request received from client.

        Returns
        -------
        sfs.SearchResult
            Algolia compliant search result.

        """
        params = request.params
        hits = self.transform_hits(response["hits"]["hits"], params)
        total_hits = response["hits"]["total"]["value"]
        facets = self.transform_facets(response.get("aggregations", {}))

        # Handle case where hitsPerPage is 0
        hits_per_page = max(1, params.hitsPerPage)
        nb_pages = (total_hits + hits_per_page - 1) // hits_per_page
        result = sfs.SearchResult(
            index=request.indexName,
            hits=hits,
            facets=facets,
            facets_stats={},
            page=params.page,
            nbPages=nb_pages,
            nbHits=total_hits,
            appliedRules=[],
            # "exhaustiveNbHits": True,
            # "exhaustiveFacetsCount": True,
            # "exhaustiveTypo": True,
            exhaustive=sfs.Exhaustive(
                facetsCount=True, nbHits=True, typo=True
            ),
            hitsPerPage=params.hitsPerPage,
            processingTimeMS=response["took"],
            query=params.query,
            params=parse.urlencode(params.model_dump(exclude=None)),
            renderingContent=self.renderingContent,
        )
        categories = response.get("aggregations", {}).get("categories", {})
        if categories:
            nb_works = 0
            for cat in categories["buckets"]:
                if cat["key"] == "avefi:WorkVariant":
                    nb_works = cat["doc_count"]
                    break
            result.nbWorks = nb_works
        manifestations = response.get("aggregations", {}).get(
            "manifestations", {}
        )
        if manifestations:
            manifestations = manifestations.get(
                "filtered_manifestations", manifestations
            )
            nb_manifestations = manifestations.get("handle_count", {}).get(
                "value"
            )
            result.nbManifestations = nb_manifestations
            items = manifestations.get("items", {})
            if items:
                items = items.get("filtered_items", items)
                nb_items = items.get("handle_count", {}).get("value")
                result.nbItems = nb_items
        return result

    def transform_hits(
        self, hits: list[dict], params: sfs.SearchParams
    ) -> list[dict]:
        """Make hits interpretable for instantsearch.

        See the following reference for API specifications with regard
        to highlighting:
        https://www.algolia.com/doc/api-reference/api-parameters/attributesToHighlight/

        """
        pre_pattern = re.escape(params.highlightPreTag)
        post_pattern = re.escape(params.highlightPostTag)
        nb_query_words = len(params.query.split())
        result = []
        for hit in hits:
            self.process_inner_hits(hit)
            t_hit = {
                "objectID": hit["_id"],
                "_index": hit["_index"],
                "_score": hit["_score"],
            }
            t_hit.update(hit["_source"])
            if hit.get("highlight"):
                for field, values in hit["highlight"].items():
                    subdict = t_hit.setdefault("_highlightResult", {})
                    path = field.split(".")
                    if path[-1] == "keyword":
                        del path[-1]
                    for name in path[:-1]:
                        subdict = subdict.setdefault(name, {})
                    value_list = subdict.setdefault(path[-1], [])
                    value_keys = [v["value"] for v in value_list]
                    for value in values:
                        if value in value_keys:
                            continue
                        matched_words = re.findall(
                            f"{pre_pattern}(.*?){post_pattern}", value
                        )
                        if len(matched_words) == nb_query_words:
                            match_level = "full"
                        elif not matched_words:
                            match_level = "none"
                        else:
                            match_level = "partial"
                        fully_highlighted = all(
                            [
                                w.startswith(params.highlightPreTag)
                                and w.endswith(params.highlightPostTag)
                                for w in value.split()
                            ]
                        )
                        value_list.append(
                            {
                                "value": value,
                                "matchedWords": matched_words,
                                "matchLevel": match_level,
                                "fullyHighlighted": fully_highlighted,
                            }
                        )
            result.append(t_hit)
        return result

    def process_inner_hits(self, hit: dict):
        """Check for inner_hits and drop superfluous manifestations and items.

        Make in place adjustments to ``hit``, dropping all
        manifestations and items that are not required by any of the
        inner_hits. Drop the `inner_hits` key with it since the
        offsets will be inaccurate after this operation.

        """
        try:
            inner_hits = hit.pop("inner_hits")
        except KeyError:
            return
        nested = {}
        for m_hit in (
            inner_hits.get("manifestations", {}).get("hits", {}).get("hits")
            or []
        ):
            m_offset = m_hit["_nested"]["offset"]
            try:
                inner_hits = m_hit.pop("inner_hits")
            except KeyError:
                pass
            else:
                nested.setdefault(m_offset, set())
                for i_hit in (
                    inner_hits.get("items", {}).get("hits", {}).get("hits")
                    or []
                ):
                    i_offset = i_hit["_nested"]["_nested"].get("offset")
                    nested[m_offset].add(i_offset)
        if nested:
            manifestations = []
            for m_offset in sorted(nested.keys()):
                manifestation = hit["_source"]["manifestations"][m_offset]
                item_offsets = sorted(nested[m_offset])
                if item_offsets:
                    items = []
                    for i_offset in item_offsets:
                        items.append(manifestation["items"][i_offset])
                    manifestation["items"] = items
                manifestations.append(manifestation)
            hit["_source"]["manifestations"] = manifestations

    def transform_facets(self, es_aggregations: dict) -> dict:
        facets = {}
        nested_path = None
        return self._transform_facets(es_aggregations, facets, nested_path)

    def _transform_facets(self, es_aggregations, facets, nested_path):
        for name, agg in es_aggregations.items():
            if not isinstance(agg, dict):
                continue
            if name.startswith("filtered_"):
                field = nested_path
            elif nested_path:
                field = f"{nested_path}.{name}"
            else:
                field = name
            try:
                buckets = agg["buckets"]
            except KeyError:
                self._transform_facets(agg, facets, field)
            else:
                attr = self.facet_by_path.get(field)
                if not attr:
                    continue
                attr_name = attr["attribute"]
                if attr["type"] == "numeric-refinement":
                    facets[attr_name] = {
                        int(b["key"]): b["doc_count"] for b in buckets
                    }
                else:
                    facets[attr_name] = {
                        b["key"]: (
                            b.get("handle_count", {}).get("value")
                            or b["doc_count"]
                        )
                        for b in buckets
                    }
        return facets


process_search_request = SearchAdapter()

from unittest.mock import patch

from app.helpers import indexing


def test_search_index_folds_umlauts_and_accents():
    with (
        patch.object(indexing, "es_client") as es_client,
        patch.object(indexing, "full_reindex"),
    ):
        indexing.rebuild_denormalised_index()

    kwargs = es_client.indices.create.call_args.kwargs
    analyzer = kwargs["settings"]["analysis"]["analyzer"]["default"]
    assert analyzer["filter"] == [
        "lowercase",
        "german_normalization",
        "asciifolding",
    ]
    assert kwargs["mappings"] is indexing.DENORMALISED_MAPPINGS

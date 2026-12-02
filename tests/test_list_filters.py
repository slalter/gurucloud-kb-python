"""kb.list_entries filters, kb.metadata_facets and the source filter on search
(sync + async) — gurucloud-kb 0.6.0 (kanban b0d20cff)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest
import respx

from gurucloud_kb import AsyncGuruCloudClient, GuruCloudClient
from gurucloud_kb._search import build_expanded_search, build_facet_params, build_list_params

BASE_URL = "https://test.gurucloudai.com"
API_PREFIX = f"{BASE_URL}/api/v1/kb"
API_KEY = "kb_test_key_abc123"
KB_INFO = {"kb_id": "kb-1", "name": "Games", "description": "", "entry_count": 1, "total_queries": 0}
FACETS = {
    "total_entries": 812, "max_values": 25, "truncated_keys": False,
    "facets": [{"key": "created_by", "entry_count": 812, "distinct_count": 4, "has_list_values": False, "has_object_values": False,
                "values": [{"value": "alice", "type": "string", "count": 500, "in_list": False}]}],
    "source": {"entry_count": 812, "distinct_count": 1, "values": [{"value": "api", "type": "string", "count": 812, "in_list": False}]},
}


class TestBuilders:
    def test_bare_list_params_are_the_legacy_request(self) -> None:
        assert build_list_params(limit=50, offset=0) == {"limit": 50, "offset": 0}

    def test_filters_serialize(self) -> None:
        since = datetime(2026, 10, 1, tzinfo=timezone.utc)
        params = build_list_params(limit=10, offset=20, metadata_filters={"created_by": "alice", "tags": ["a"]}, source="api",
                                   created_after=since, created_before="2026-10-13T23:59:59Z")
        assert params["limit"] == 10 and params["offset"] == 20
        assert json.loads(params["metadata_filters"]) == {"created_by": "alice", "tags": ["a"]}
        assert params["source"] == "api"
        assert params["created_after"] == since.isoformat() and params["created_before"] == "2026-10-13T23:59:59Z"
        assert "updated_after" not in params

    def test_empty_metadata_filters_not_sent(self) -> None:
        assert "metadata_filters" not in build_list_params(limit=1, offset=0, metadata_filters={})

    def test_expanded_search_carries_source(self) -> None:
        body = build_expanded_search("td", k=5, threshold=0.2, time_bounds={}, options={"source": "api", "metadata_filters": None})
        assert body == {"query": "td", "k": 5, "threshold": 0.2, "source": "api"}


class TestSync:
    @respx.mock
    def test_list_entries_sends_filters(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        route = respx.get(f"{API_PREFIX}/banks/kb-1/entries").mock(return_value=httpx.Response(200, json={"data": [{"id": "e1"}]}))
        kb = GuruCloudClient(api_key=API_KEY, base_url=BASE_URL).get_kb("kb-1")
        out = kb.list_entries(limit=5, metadata_filters={"created_by": "alice"}, source="api", created_after="2026-10-01")
        assert out == [{"id": "e1"}]
        params = route.calls[0].request.url.params
        assert json.loads(params["metadata_filters"]) == {"created_by": "alice"}
        assert params["source"] == "api" and params["created_after"] == "2026-10-01" and params["limit"] == "5"

    @respx.mock
    def test_list_entries_without_filters_is_unchanged(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        route = respx.get(f"{API_PREFIX}/banks/kb-1/entries").mock(return_value=httpx.Response(200, json={"data": []}))
        GuruCloudClient(api_key=API_KEY, base_url=BASE_URL).get_kb("kb-1").list_entries(limit=25, offset=50)
        assert dict(route.calls[0].request.url.params) == {"limit": "25", "offset": "50"}

    @respx.mock
    def test_metadata_facets(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        route = respx.get(f"{API_PREFIX}/banks/kb-1/metadata-facets").mock(return_value=httpx.Response(200, json={"data": FACETS}))
        # Any: SDK result TypedDicts are total=False and CI pyright flags plain indexing.
        facets: Any = GuruCloudClient(api_key=API_KEY, base_url=BASE_URL).get_kb("kb-1").metadata_facets(max_values=10)
        assert facets["facets"][0]["key"] == "created_by" and facets["source"]["values"][0]["value"] == "api"
        assert dict(route.calls[0].request.url.params) == {"max_values": "10", "max_keys": "200"}, "a plain call sends what 0.25 sent"

    @respx.mock
    def test_metadata_facets_sends_filters_and_aggregate_options(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        route = respx.get(f"{API_PREFIX}/banks/kb-1/metadata-facets").mock(return_value=httpx.Response(200, json={"data": FACETS}))
        GuruCloudClient(api_key=API_KEY, base_url=BASE_URL).get_kb("kb-1").metadata_facets(
            key="customer_no", max_values=1000, values_offset=1000, include_dimensions=True,
            rollup_date_field="observed_at", metadata_filters={"signal_type": "email"}, source="api",
            created_after=datetime(2026, 10, 1, tzinfo=timezone.utc),
            metadata_date_field="observed_at", metadata_date_before="2026-12-01",
        )
        params = dict(route.calls[0].request.url.params)
        assert json.loads(params.pop("metadata_filters")) == {"signal_type": "email"}
        assert params == {
            "max_values": "1000", "max_keys": "200", "values_offset": "1000", "key": "customer_no",
            "include_dimensions": "true", "rollup_date_field": "observed_at", "source": "api",
            "created_after": "2026-10-01T00:00:00+00:00", "metadata_date_field": "observed_at",
            "metadata_date_before": "2026-12-01",
        }

    def test_facet_params_reject_bad_paging_before_any_request(self) -> None:
        with pytest.raises(ValueError, match="values_offset"):
            build_facet_params(max_values=25, max_keys=200, values_offset=-1)
        with pytest.raises(ValueError, match="key"):
            build_facet_params(max_values=25, max_keys=200, key="  ")

    @respx.mock
    def test_search_expanded_sends_source(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        route = respx.post(f"{API_PREFIX}/banks/kb-1/search/expanded").mock(
            return_value=httpx.Response(200, json={"data": {"results": [], "expansion": {"status": "empty"}, "search_request": {}}})
        )
        GuruCloudClient(api_key=API_KEY, base_url=BASE_URL).get_kb("kb-1").search_expanded("td", source="api")
        assert json.loads(route.calls[0].request.content)["source"] == "api"


class TestAsync:
    @pytest.mark.asyncio
    @respx.mock
    async def test_list_entries_and_facets(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        entries = respx.get(f"{API_PREFIX}/banks/kb-1/entries").mock(return_value=httpx.Response(200, json={"data": []}))
        facets = respx.get(f"{API_PREFIX}/banks/kb-1/metadata-facets").mock(return_value=httpx.Response(200, json={"data": FACETS}))
        kb = await AsyncGuruCloudClient(api_key=API_KEY, base_url=BASE_URL).get_kb("kb-1")
        await kb.list_entries(metadata_filters={"tags": ["a"]}, updated_before="2026-10-13")
        out: Any = await kb.metadata_facets()
        await kb.metadata_facets(key="sku", values_offset=100, include_dimensions=True, rollup_date_field="observed_at", metadata_filters={"kind": "signal"})
        paged = dict(facets.calls[1].request.url.params)
        assert json.loads(paged.pop("metadata_filters")) == {"kind": "signal"}
        assert paged == {"max_values": "25", "max_keys": "200", "values_offset": "100", "key": "sku", "include_dimensions": "true", "rollup_date_field": "observed_at"}
        params = entries.calls[0].request.url.params
        assert json.loads(params["metadata_filters"]) == {"tags": ["a"]} and params["updated_before"] == "2026-10-13"
        assert out["total_entries"] == 812 and facets.calls[0].request.url.params["max_values"] == "25"


class TestMetadataDateWindow:
    def test_list_params_carry_the_window(self) -> None:
        since = datetime(2024, 1, 1, tzinfo=timezone.utc)
        params = build_list_params(limit=10, offset=0, metadata_date_field="observed_at", metadata_date_after=since, metadata_date_before="2025-01-01")
        assert params["metadata_date_field"] == "observed_at"
        assert params["metadata_date_after"] == since.isoformat() and params["metadata_date_before"] == "2025-01-01"

    def test_window_absent_by_default(self) -> None:
        assert not any(k.startswith("metadata_date") for k in build_list_params(limit=1, offset=0))

    @respx.mock
    def test_list_entries_sends_the_window(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        route = respx.get(f"{API_PREFIX}/banks/kb-1/entries").mock(return_value=httpx.Response(200, json={"data": []}))
        kb = GuruCloudClient(api_key=API_KEY, base_url=BASE_URL).get_kb("kb-1")
        kb.list_entries(metadata_date_field="observed_at", metadata_date_after="2024-01-01")
        params = route.calls[0].request.url.params
        assert params["metadata_date_field"] == "observed_at" and params["metadata_date_after"] == "2024-01-01"
        assert "metadata_date_before" not in params

    @respx.mock
    def test_search_string_query_sends_the_window(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        route = respx.post(f"{API_PREFIX}/banks/kb-1/search").mock(return_value=httpx.Response(200, json={"data": []}))
        kb = GuruCloudClient(api_key=API_KEY, base_url=BASE_URL).get_kb("kb-1")
        kb.search("late orders", metadata_date_field="observed_at", metadata_date_before=datetime(2024, 12, 31, tzinfo=timezone.utc))
        body = json.loads(route.calls[0].request.content)
        assert body["metadata_date_field"] == "observed_at" and body["metadata_date_before"] == "2024-12-31T00:00:00+00:00"
        assert "metadata_date_after" not in body

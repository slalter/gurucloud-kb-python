"""kb.connect / add_connections / connections / disconnect / list_connections /
connection_stats / graph / backfill_connections and search(collapse=...)
(sync + async), gurucloud-kb 0.8.0 (kanban c0cab0a7)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx

from gurucloud_kb import AsyncGuruCloudClient, GuruCloudClient
from gurucloud_kb._search import apply_collapse, build_string_search

BASE_URL = "https://test.gurucloudai.com"
API_PREFIX = f"{BASE_URL}/api/v1/kb"
API_KEY = "kb_test_key_abc123"
KB_INFO = {"kb_id": "kb-1", "name": "Games", "description": "", "entry_count": 1, "total_queries": 0}
A = "aaaaaaaa-0000-4000-8000-000000000001"
B = "bbbbbbbb-0000-4000-8000-000000000002"
EDGE = {"id": "e1", "from_entry_id": A, "to_entry_id": B, "edge_type": "part_of", "source": "author", "note": None, "evidence": {}}


def _kb():
    respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
    return GuruCloudClient(api_key=API_KEY, base_url=BASE_URL).get_kb("kb-1")


class TestCollapseBuilders:
    def test_string_search_carries_collapse(self) -> None:
        assert "collapse" not in build_string_search("q", 5, 0.5)
        assert build_string_search("q", 5, 0.5, collapse=True)["collapse"] == {}
        assert build_string_search("q", 5, 0.5, collapse={"pool": 30})["collapse"] == {"pool": 30}

    def test_apply_collapse_on_a_dict_query(self) -> None:
        assert apply_collapse({"k": 3}, None) == {"k": 3}
        assert apply_collapse({"k": 3, "collapse": {}}, False) == {"k": 3}
        assert apply_collapse({"k": 3}, True) == {"k": 3, "collapse": {}}
        assert apply_collapse({"k": 3}, {"max_related": 2}) == {"k": 3, "collapse": {"max_related": 2}}


class TestSync:
    @respx.mock
    def test_connect_and_add_connections_body(self) -> None:
        route = respx.post(f"{API_PREFIX}/banks/kb-1/edges").mock(return_value=httpx.Response(201, json={"data": {"created": [EDGE], "existing": [], "errors": []}}))
        out: Any = _kb().connect(A, B, "part_of", note="detail of the hub", evidence={"why": "runbook"}, created_by="me")
        assert out["created"][0]["id"] == "e1"
        assert json.loads(route.calls[0].request.content) == {
            "edges": [{"from_entry_id": A, "to_entry_id": B, "edge_type": "part_of", "note": "detail of the hub", "evidence": {"why": "runbook"}}],
            "source": "author", "created_by": "me",
        }
        _kb().add_connections([{"from_entry_id": B, "to_entry_id": A, "edge_type": "see_also"}], source="import")
        assert json.loads(route.calls[1].request.content) == {"edges": [{"from_entry_id": B, "to_entry_id": A, "edge_type": "see_also"}], "source": "import"}
        with pytest.raises(ValueError, match="must not be empty"):
            _kb().add_connections([])

    @respx.mock
    def test_reads_and_delete(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1/entries/{A}/edges").mock(return_value=httpx.Response(200, json={"data": {"entry_id": A, "outgoing": [], "incoming": []}}))
        graph = respx.get(f"{API_PREFIX}/banks/kb-1/graph").mock(return_value=httpx.Response(200, json={"data": {"root": A, "depth": 2, "nodes": [], "edges": [], "truncated": False}}))
        listed = respx.get(f"{API_PREFIX}/banks/kb-1/edges").mock(return_value=httpx.Response(200, json={"data": {"edges": [EDGE], "limit": 5, "offset": 0}}))
        respx.get(f"{API_PREFIX}/banks/kb-1/edge-stats").mock(return_value=httpx.Response(200, json={"data": {"total": 1, "by_type": {"part_of": 1}, "by_source": {"author": 1}, "entries_with_edges": 2}}))
        deleted = respx.delete(f"{API_PREFIX}/banks/kb-1/edges/e1").mock(return_value=httpx.Response(200, json={"data": {"deleted": True, "edge": EDGE}}))
        kb = _kb()
        conns: Any = kb.connections(A)
        assert conns["entry_id"] == A
        g: Any = kb.graph(A, depth=2, limit=40)
        assert g["root"] == A and dict(graph.calls[0].request.url.params) == {"root": A, "depth": "2", "limit": "40"}
        lst: Any = kb.list_connections(edge_type="part_of", limit=5)
        assert lst["edges"][0]["id"] == "e1"
        assert dict(listed.calls[0].request.url.params) == {"limit": "5", "offset": "0", "edge_type": "part_of"}
        stats: Any = kb.connection_stats()
        assert stats["total"] == 1
        gone: Any = kb.disconnect("e1", reason="wrong")
        assert gone["deleted"] is True and dict(deleted.calls[0].request.url.params) == {"reason": "wrong"}

    @respx.mock
    def test_backfill_params(self) -> None:
        route = respx.post(f"{API_PREFIX}/banks/kb-1/edges/backfill").mock(return_value=httpx.Response(200, json={"data": {"dry_run": False, "created": 374}}))
        out: Any = _kb().backfill_connections(dry_run=False, actor="me")
        assert out["created"] == 374
        assert dict(route.calls[0].request.url.params) == {"dry_run": "false", "max_entries": "50000", "actor": "me"}
        _kb().backfill_connections()
        assert dict(route.calls[1].request.url.params) == {"dry_run": "true", "max_entries": "50000"}

    @respx.mock
    def test_search_collapse_for_string_and_dict_queries(self) -> None:
        route = respx.post(f"{API_PREFIX}/banks/kb-1/search").mock(return_value=httpx.Response(200, json={"data": [{"id": A, "content": "c", "related": [{"id": B, "relation": "part_of"}]}]}))
        out: Any = _kb().search("run locally", k=8, collapse=True)
        assert out[0]["related"][0]["id"] == B
        assert json.loads(route.calls[0].request.content)["collapse"] == {}
        _kb().search({"dimensions": {"content": {"query_text": "x"}}, "k": 3}, collapse={"pool": 30, "max_related": 2})
        assert json.loads(route.calls[1].request.content)["collapse"] == {"pool": 30, "max_related": 2}
        _kb().search("plain")
        assert "collapse" not in json.loads(route.calls[2].request.content)


class TestAsync:
    @pytest.mark.asyncio
    @respx.mock
    async def test_async_round_trip(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        add = respx.post(f"{API_PREFIX}/banks/kb-1/edges").mock(return_value=httpx.Response(201, json={"data": {"created": [EDGE], "existing": [], "errors": []}}))
        respx.get(f"{API_PREFIX}/banks/kb-1/entries/{A}/edges").mock(return_value=httpx.Response(200, json={"data": {"entry_id": A, "outgoing": [EDGE], "incoming": []}}))
        respx.get(f"{API_PREFIX}/banks/kb-1/graph").mock(return_value=httpx.Response(200, json={"data": {"root": A, "nodes": [], "edges": []}}))
        respx.delete(f"{API_PREFIX}/banks/kb-1/edges/e1").mock(return_value=httpx.Response(200, json={"data": {"deleted": True}}))
        search = respx.post(f"{API_PREFIX}/banks/kb-1/search").mock(return_value=httpx.Response(200, json={"data": []}))
        backfill = respx.post(f"{API_PREFIX}/banks/kb-1/edges/backfill").mock(return_value=httpx.Response(200, json={"data": {"dry_run": True}}))
        kb = await AsyncGuruCloudClient(api_key=API_KEY, base_url=BASE_URL).get_kb("kb-1")
        created: Any = await kb.connect(A, B, "part_of")
        assert created["created"][0]["id"] == "e1" and json.loads(add.calls[0].request.content)["source"] == "author"
        conns: Any = await kb.connections(A)
        assert conns["outgoing"][0]["id"] == "e1"
        g: Any = await kb.graph(A)
        assert g["root"] == A
        gone: Any = await kb.disconnect("e1")
        assert gone["deleted"] is True
        await kb.search("q", collapse=True)
        assert json.loads(search.calls[0].request.content)["collapse"] == {}
        report: Any = await kb.backfill_connections()
        assert report["dry_run"] is True and dict(backfill.calls[0].request.url.params)["dry_run"] == "true"
        respx.get(f"{API_PREFIX}/banks/kb-1/edge-stats").mock(return_value=httpx.Response(200, json={"data": {"total": 2}}))
        stats: Any = await kb.connection_stats()
        assert stats["total"] == 2


class TestEdgeRelations:
    """kb.edge_relations / set_edge_relations, gurucloud-kb 0.10.0 (kanban ce8de075)."""

    VOCAB = {"relations": [{"name": "cites", "origin": "builtin"}, {"name": "applies_at", "origin": "declared"}],
             "declared": [{"name": "applies_at"}], "replace_defaults": False, "system_relations": ["see_also", "cites"]}

    @respx.mock
    def test_get_and_set_sync(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1/edge-relations").mock(return_value=httpx.Response(200, json={"data": self.VOCAB}))
        put = respx.put(f"{API_PREFIX}/banks/kb-1/edge-relations").mock(return_value=httpx.Response(200, json={"data": self.VOCAB}))
        kb = _kb()
        vocab: Any = kb.edge_relations()
        assert [r["name"] for r in vocab["relations"]] == ["cites", "applies_at"]
        out: Any = kb.set_edge_relations([{"name": "applies_at", "description": "from applies at step to", "transitive": False}])
        assert out["declared"] == [{"name": "applies_at"}]
        assert json.loads(put.calls[0].request.content) == {
            "relations": [{"name": "applies_at", "description": "from applies at step to", "transitive": False}], "replace_defaults": False,
        }
        kb.set_edge_relations([{"name": "see_also"}, {"name": "cites"}], replace_defaults=True)
        assert json.loads(put.calls[1].request.content)["replace_defaults"] is True

    @respx.mock
    def test_conflict_surfaces_as_an_error(self) -> None:
        from gurucloud_kb import GuruCloudError

        respx.put(f"{API_PREFIX}/banks/kb-1/edge-relations").mock(return_value=httpx.Response(
            409, json={"error": {"code": "edge_types_in_use", "message": "stored connections carry applies_at (2)"}}))
        with pytest.raises(GuruCloudError, match="applies_at"):
            _kb().set_edge_relations([])

    @respx.mock
    @pytest.mark.asyncio
    async def test_async_mirror(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        respx.get(f"{API_PREFIX}/banks/kb-1/edge-relations").mock(return_value=httpx.Response(200, json={"data": self.VOCAB}))
        put = respx.put(f"{API_PREFIX}/banks/kb-1/edge-relations").mock(return_value=httpx.Response(200, json={"data": self.VOCAB}))
        async with AsyncGuruCloudClient(api_key=API_KEY, base_url=BASE_URL) as client:
            kb = await client.get_kb("kb-1")
            vocab: Any = await kb.edge_relations()
            assert vocab["relations"][1]["name"] == "applies_at"
            await kb.set_edge_relations([{"name": "applies_at"}])
        assert json.loads(put.calls[0].request.content) == {"relations": [{"name": "applies_at"}], "replace_defaults": False}

    def test_builtin_constant_matches_the_literal(self) -> None:
        from typing import get_args

        from gurucloud_kb import BUILTIN_EDGE_TYPES, BuiltinEdgeType

        assert BUILTIN_EDGE_TYPES == get_args(BuiltinEdgeType)


class TestGraphLayoutSdk:
    """``kb.graph_layout`` / ``kb.recompute_graph_layout`` over the SDK contract."""

    @respx.mock
    def test_graph_layout_passes_the_space_and_unwraps_positions(self):
        route = respx.get(f"{API_PREFIX}/banks/kb-1/graph/layout").mock(return_value=httpx.Response(200, json={"data": {
            "space": "both", "status": "ready", "stale": False, "connected_entries": 2,
            "run": {"id": "r1", "space": "both", "status": "ready", "method": "tsne", "entry_count": 2},
            "positions": {"aaaa": [0.1, -0.2, 0.3], "bbbb": [1.0, 0.0, -1.0]},
        }}))
        kb = _kb()
        layout: Any = kb.graph_layout(space="both")
        assert route.called and route.calls.last.request.url.params["space"] == "both"
        assert layout["status"] == "ready" and layout["positions"]["bbbb"] == [1.0, 0.0, -1.0] and layout["run"]["method"] == "tsne"

    @respx.mock
    def test_graph_layout_defaults_to_content_and_reports_computing(self):
        route = respx.get(f"{API_PREFIX}/banks/kb-1/graph/layout").mock(return_value=httpx.Response(200, json={"data": {
            "space": "content", "status": "computing", "connected_entries": 40, "computing": {"id": "r2", "space": "content", "status": "computing"}, "positions": {},
        }}))
        layout: Any = _kb().graph_layout()
        assert route.calls.last.request.url.params["space"] == "content"
        assert layout["status"] == "computing" and layout["positions"] == {} and layout["computing"]["id"] == "r2"

    @respx.mock
    def test_recompute_posts_and_a_409_surfaces_as_an_error(self):
        respx.post(f"{API_PREFIX}/banks/kb-1/graph/layout/recompute").mock(return_value=httpx.Response(202, json={"data": {"started": True, "run": {"id": "r3", "space": "content", "status": "computing"}}}))
        out: Any = _kb().recompute_graph_layout(space="content")
        assert out["started"] is True and out["run"]["id"] == "r3"
        respx.post(f"{API_PREFIX}/banks/kb-1/graph/layout/recompute").mock(return_value=httpx.Response(409, json={"error": {"code": "layout_in_flight", "message": "a layout for this space is already being computed"}}))
        with pytest.raises(Exception) as exc:
            _kb().recompute_graph_layout(space="content")
        assert "already being computed" in str(exc.value) or "409" in str(exc.value)

    @pytest.mark.asyncio
    @respx.mock
    async def test_async_graph_layout(self):
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        respx.get(f"{API_PREFIX}/banks/kb-1/graph/layout").mock(return_value=httpx.Response(200, json={"data": {"space": "useful_for", "status": "empty", "positions": {}}}))
        async with AsyncGuruCloudClient(api_key=API_KEY, base_url=BASE_URL) as client:
            kb = await client.get_kb("kb-1")
            layout: Any = await kb.graph_layout(space="useful_for")
        assert layout["status"] == "empty"


class TestLensSdk:
    """``kb.lens_signals`` / ``kb.lens_match`` over the SDK contract (kanban a06df45a)."""

    SIGNALS = {"entry_count": 2, "returned": 2, "truncated": False, "columns": ["id", "created", "updated", "tier", "agent_queries", "agent_last"],
               "rows": [["aaaa", "2026-10-01", "2026-12-01", 1, 12, "2026-12-20"], ["bbbb", "2026-11-01", "2026-11-01", 3, 0, None]],
               "tiers": {"1": 1, "3": 1}, "never_returned": 1, "tier_rule": "inferred"}

    @respx.mock
    def test_lens_signals_unwraps_rows_and_sends_a_limit_only_when_given(self):
        route = respx.get(f"{API_PREFIX}/banks/kb-1/graph/lens-signals").mock(return_value=httpx.Response(200, json={"data": self.SIGNALS}))
        sig: Any = _kb().lens_signals()
        assert "limit" not in route.calls.last.request.url.params
        assert dict(zip(sig["columns"], sig["rows"][1]))["agent_last"] is None and sig["tiers"] == {"1": 1, "3": 1}
        _kb().lens_signals(limit=500)
        assert route.calls.last.request.url.params["limit"] == "500"

    @respx.mock
    def test_lens_match_sends_lens_and_query(self):
        route = respx.get(f"{API_PREFIX}/banks/kb-1/graph/lens-match").mock(return_value=httpx.Response(200, json={"data": {
            "lens": "system", "q": "kanban_tasks", "dimension": "relevant_systems", "total": 1, "truncated": False,
            "by_via": {"tag": 1}, "matches": [{"id": "aaaa", "via": ["tag"]}]}}))
        out: Any = _kb().lens_match("system", "kanban_tasks", limit=50)
        params = route.calls.last.request.url.params
        assert params["lens"] == "system" and params["q"] == "kanban_tasks" and params["limit"] == "50"
        assert out["matches"][0]["via"] == ["tag"]

    @respx.mock
    def test_an_unknown_lens_surfaces_the_service_refusal(self):
        respx.get(f"{API_PREFIX}/banks/kb-1/graph/lens-match").mock(return_value=httpx.Response(422, json={"error": {"code": "validation_error", "message": "lens must be one of system, person"}}))
        with pytest.raises(Exception) as exc:
            _kb().lens_match("causal", "anything")
        assert "lens must be" in str(exc.value) or "422" in str(exc.value)

    @pytest.mark.asyncio
    @respx.mock
    async def test_async_lens_calls(self):
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        respx.get(f"{API_PREFIX}/banks/kb-1/graph/lens-signals").mock(return_value=httpx.Response(200, json={"data": self.SIGNALS}))
        match = respx.get(f"{API_PREFIX}/banks/kb-1/graph/lens-match").mock(return_value=httpx.Response(200, json={"data": {"lens": "person", "q": "kevin", "total": 0, "matches": []}}))
        async with AsyncGuruCloudClient(api_key=API_KEY, base_url=BASE_URL) as client:
            kb = await client.get_kb("kb-1")
            sig: Any = await kb.lens_signals()
            out: Any = await kb.lens_match("person", "kevin")
        assert sig["returned"] == 2 and out["total"] == 0 and match.calls.last.request.url.params["lens"] == "person"



class TestLivingVocabulary:
    """kb.edge_types / propose_edge_relation / set_edge_relations_open / edge_relation_events,
    gurucloud-kb 0.21.0 (kanban 6b4fd3bf)."""

    TYPES = {"open": True, "total_edges": 3, "undeclared": {},
             "relations": [{"name": "cites", "origin": "builtin", "edge_count": 2}, {"name": "blocks", "origin": "coined", "edge_count": 1}]}
    ADDED = {"status": "added", "use": "blocks", "judged": True, "relation": {"name": "blocks", "origin": "coined"}}

    @respx.mock
    def test_sync_methods_send_the_documented_requests(self) -> None:
        types = respx.get(f"{API_PREFIX}/banks/kb-1/edge-types").mock(return_value=httpx.Response(200, json={"data": self.TYPES}))
        propose = respx.post(f"{API_PREFIX}/banks/kb-1/edge-relations/propose").mock(return_value=httpx.Response(200, json={"data": self.ADDED}))
        opened = respx.put(f"{API_PREFIX}/banks/kb-1/edge-relations/open").mock(return_value=httpx.Response(200, json={"data": {"open": True}}))
        events = respx.get(f"{API_PREFIX}/banks/kb-1/edge-relations/events").mock(
            return_value=httpx.Response(200, json={"data": {"events": [{"action": "added", "relation": "blocks"}]}}))
        edges = respx.get(f"{API_PREFIX}/banks/kb-1/edges").mock(return_value=httpx.Response(200, json={"data": {"edges": [], "ends": {}}}))
        kb = _kb()
        out: Any = kb.edge_types()
        assert [r["edge_count"] for r in out["relations"]] == [2, 1] and types.calls[0].request.url.params["samples"] == "true"
        kb.edge_types(samples=False)
        assert types.calls[1].request.url.params["samples"] == "false"
        added: Any = kb.propose_edge_relation(
            "blocks", "from prevents to from proceeding", inverse="is blocked by", reason="requires points the other way",
            example={"from_text": "lock held", "to_text": "deploy step"})
        assert added["use"] == "blocks"
        assert json.loads(propose.calls[0].request.content) == {
            "name": "blocks", "description": "from prevents to from proceeding", "symmetric": False, "inverse": "is blocked by",
            "reason": "requires points the other way", "example": {"from_text": "lock held", "to_text": "deploy step"},
        }
        kb.propose_edge_relation("pairs_with", "the two are used together", symmetric=True)
        assert json.loads(propose.calls[1].request.content) == {"name": "pairs_with", "description": "the two are used together", "symmetric": True}
        vocab: Any = kb.set_edge_relations_open(True, reason="experiment")
        assert vocab["open"] is True and json.loads(opened.calls[0].request.content) == {"open": True, "reason": "experiment"}
        kb.set_edge_relations_open(False)
        assert json.loads(opened.calls[1].request.content) == {"open": False}
        assert kb.edge_relation_events(relation="blocks", limit=5) == [{"action": "added", "relation": "blocks"}]
        assert dict(events.calls[0].request.url.params) == {"limit": "5", "offset": "0", "relation": "blocks"}
        kb.list_connections(edge_type="blocks", include_ends=True)
        assert edges.calls[0].request.url.params["include_ends"] == "true"
        kb.list_connections()
        assert "include_ends" not in edges.calls[1].request.url.params

    @respx.mock
    @pytest.mark.asyncio
    async def test_a_dry_run_proposal_sends_the_flag_and_a_real_one_leaves_it_out(self) -> None:
        """gurucloud-kb 0.29.0 (kanban b50e0e8e)."""
        answer = {**self.ADDED, "dry_run": True, "would_refuse": "edge_relations_closed", "event_id": None}
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        propose = respx.post(f"{API_PREFIX}/banks/kb-1/edge-relations/propose").mock(return_value=httpx.Response(200, json={"data": answer}))
        out: Any = _kb().propose_edge_relation("blocks", "from prevents to from proceeding", dry_run=True)
        assert (out["status"], out["dry_run"], out["would_refuse"]) == ("added", True, "edge_relations_closed")
        _kb().propose_edge_relation("blocks", "from prevents to from proceeding", dry_run=False)
        async with AsyncGuruCloudClient(api_key=API_KEY, base_url=BASE_URL) as client:
            kb = await client.get_kb("kb-1")
            mirrored: Any = await kb.propose_edge_relation("blocks", "from prevents to from proceeding", dry_run=True)
            assert mirrored["dry_run"] is True
        bodies = [json.loads(call.request.content) for call in propose.calls]
        assert [body.get("dry_run") for body in bodies] == [True, None, True]

    @respx.mock
    def test_merge_and_retire_send_the_documented_requests(self) -> None:
        """gurucloud-kb 0.22.0 (kanban 1a2a5590)."""
        from gurucloud_kb import GuruCloudError

        merge = respx.post(f"{API_PREFIX}/banks/kb-1/edge-relations/needed_by/merge").mock(return_value=httpx.Response(
            200, json={"data": {"relation": "needed_by", "into": "requires", "retyped": 2, "duplicates_removed": 1, "removed": True}}))
        retire = respx.post(f"{API_PREFIX}/banks/kb-1/edge-relations/pairs_with/retire").mock(
            return_value=httpx.Response(200, json={"data": {"relation": "pairs_with", "removed": True}}))
        respx.post(f"{API_PREFIX}/banks/kb-1/edge-relations/cites/retire").mock(return_value=httpx.Response(
            409, json={"error": {"code": "relation_not_removable", "message": "'cites' is a built-in relation"}}))
        kb = _kb()
        out: Any = kb.merge_edge_relation("needed_by", "requires", swap_ends=True, reason="same meaning")
        assert (out["retyped"], out["duplicates_removed"], out["removed"]) == (2, 1, True)
        assert json.loads(merge.calls[0].request.content) == {"into": "requires", "swap_ends": True, "dry_run": False, "reason": "same meaning"}
        kb.merge_edge_relation("needed_by", "requires", dry_run=True)
        assert json.loads(merge.calls[1].request.content) == {"into": "requires", "swap_ends": False, "dry_run": True}
        gone: Any = kb.retire_edge_relation("pairs_with")
        assert gone["removed"] is True and json.loads(retire.calls[0].request.content) == {}
        kb.retire_edge_relation("pairs_with", reason="never used")
        assert json.loads(retire.calls[1].request.content) == {"reason": "never used"}
        with pytest.raises(GuruCloudError, match="built-in relation"):
            kb.retire_edge_relation("cites")

    @respx.mock
    @pytest.mark.asyncio
    async def test_merge_and_retire_async_mirror(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        merge = respx.post(f"{API_PREFIX}/banks/kb-1/edge-relations/needed_by/merge").mock(
            return_value=httpx.Response(200, json={"data": {"retyped": 2, "removed": True}}))
        retire = respx.post(f"{API_PREFIX}/banks/kb-1/edge-relations/pairs_with/retire").mock(
            return_value=httpx.Response(200, json={"data": {"removed": True}}))
        async with AsyncGuruCloudClient(api_key=API_KEY, base_url=BASE_URL) as client:
            kb = await client.get_kb("kb-1")
            out: Any = await kb.merge_edge_relation("needed_by", "requires", swap_ends=True, dry_run=True)
            assert out["retyped"] == 2
            assert (await kb.retire_edge_relation("pairs_with", reason="never used"))["removed"] is True
        assert json.loads(merge.calls[0].request.content) == {"into": "requires", "swap_ends": True, "dry_run": True}
        assert json.loads(retire.calls[0].request.content) == {"reason": "never used"}

    @respx.mock
    def test_a_closed_bank_surfaces_as_an_error(self) -> None:
        from gurucloud_kb import GuruCloudError

        respx.post(f"{API_PREFIX}/banks/kb-1/edge-relations/propose").mock(return_value=httpx.Response(
            403, json={"error": {"code": "edge_relations_closed", "message": "this bank's relation vocabulary is closed to agents"}}))
        with pytest.raises(GuruCloudError, match="closed to agents"):
            _kb().propose_edge_relation("blocks", "from prevents to from proceeding")

    @respx.mock
    @pytest.mark.asyncio
    async def test_async_mirror(self) -> None:
        respx.get(f"{API_PREFIX}/banks/kb-1").mock(return_value=httpx.Response(200, json={"data": KB_INFO}))
        respx.get(f"{API_PREFIX}/banks/kb-1/edge-types").mock(return_value=httpx.Response(200, json={"data": self.TYPES}))
        propose = respx.post(f"{API_PREFIX}/banks/kb-1/edge-relations/propose").mock(return_value=httpx.Response(200, json={"data": self.ADDED}))
        opened = respx.put(f"{API_PREFIX}/banks/kb-1/edge-relations/open").mock(return_value=httpx.Response(200, json={"data": {"open": False}}))
        respx.get(f"{API_PREFIX}/banks/kb-1/edge-relations/events").mock(return_value=httpx.Response(200, json={"data": {"events": []}}))
        edges = respx.get(f"{API_PREFIX}/banks/kb-1/edges").mock(return_value=httpx.Response(200, json={"data": {"edges": []}}))
        async with AsyncGuruCloudClient(api_key=API_KEY, base_url=BASE_URL) as client:
            kb = await client.get_kb("kb-1")
            out: Any = await kb.edge_types()
            assert out["relations"][1]["origin"] == "coined"
            added: Any = await kb.propose_edge_relation("blocks", "from prevents to from proceeding", inverse="is blocked by")
            assert added["status"] == "added"
            await kb.set_edge_relations_open(False)
            assert await kb.edge_relation_events() == []
            await kb.list_connections(include_ends=True)
        assert json.loads(propose.calls[0].request.content) == {
            "name": "blocks", "description": "from prevents to from proceeding", "symmetric": False, "inverse": "is blocked by"}
        assert json.loads(opened.calls[0].request.content) == {"open": False}
        assert edges.calls[0].request.url.params["include_ends"] == "true"

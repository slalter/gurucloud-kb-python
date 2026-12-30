"""KnowledgeBank object — the main interface for working with a single KB."""

from __future__ import annotations

import time

from datetime import datetime
from typing import Any, Callable, Literal, Mapping, Optional, Sequence
from urllib.parse import quote

from gurucloud_kb._http import HTTPClient
from gurucloud_kb import _playbooks as _pb
from gurucloud_kb._entries import build_entry_update
from gurucloud_kb._playbooks import qs as _qs
from gurucloud_kb._ask import (
    continue_body as _ask_continue_body,
    execute_body as _ask_execute_body,
    execute_tool as _ask_execute_tool,
    merge_outputs as _ask_merge_outputs,
    split_calls as _ask_split_calls,
    start_body as _ask_start_body,
    tool_output_item as _ask_tool_output_item,
)
from gurucloud_kb._search import (
    apply_collapse,
    build_expanded_search,
    build_facet_params,
    build_list_params,
    build_string_search,
    normalize_pair_scope,
    normalize_search_request,
    pair_refs,
)
from gurucloud_kb.types import (
    ExpandedSearchResult,
    ExpansionSpeed,
    ReasoningEffort,
    BatchIngestResult,
    ClusterAlgorithm,
    ClusteringResult,
    ClusterLabelSample,
    ClusterMemberSample,
    ClusterMethod,
    ClusterOutlierStrategy,
    DeduplicationEvent,
    DeduplicationEventList,
    RecentQueryList,
    DimensionConfig,
    DimensionSchema,
    EntryEventLogList,
    EntryInput,
    EntryResult,
    AddEdgesResult,
    ApplyProposalResult,
    ConnectionBackfillReport,
    ConnectionList,
    DeleteEdgeResult,
    EdgeInput,
    EdgeSource,
    EdgeStats,
    EdgeRelationConfig,
    EdgeRelationEvent,
    EdgeRelationMerge,
    EdgeRelationRetirement,
    EdgeRelationProposal,
    EdgeRelationVocabulary,
    EdgeTypes,
    EdgeType,
    EntryConnections,
    GraphLayout,
    LensMatch,
    LensSignals,
    GraphNeighborhood,
    StartLayout,
    AskConfig,
    AskRun,
    AskExecute,
    AskRunDetail,
    AskRunList,
    AskStep,
    JudgePairsResult,
    MetadataFacets,
    SimilarPairsResult,
    KBInfo,
    MCPServerDefinition,
    SchemaWarning,
    SearchRequest,
    SearchResult,
    Playbook,
    PlaybookDiff,
    PlaybookGenre,
    PlaybookList,
    PlaybookStats,
    PlaybookStatus,
    PlaybookStepInput,
    PlaybookStepPatch,
    PlaybookRun,
    PlaybookVersion,
    PlaybookWriteResult,
    RunList,
    RunState,
)


class KnowledgeBank:
    """Represents a single Knowledge Bank with pre-bound ``kb_id``.

    Do not instantiate directly — use :meth:`GuruCloudClient.get_kb`
    or :meth:`GuruCloudClient.create_kb`.

    Example::

        kb = client.get_kb("my-kb-uuid")
        results = kb.search("how does auth work?")
    """

    def __init__(self, http: HTTPClient, info: KBInfo) -> None:
        self._http = http
        self._info = info

    # ── properties ──────────────────────────────────────────────

    @property
    def id(self) -> str:
        """The KB UUID."""
        return self._info["kb_id"]

    @property
    def name(self) -> str:
        return self._info.get("name", "")

    @property
    def description(self) -> str:
        return self._info.get("description", "")

    @property
    def entry_count(self) -> int:
        return self._info.get("entry_count", 0)

    @property
    def total_queries(self) -> int:
        return self._info.get("total_queries", 0)

    @property
    def info(self) -> KBInfo:
        """Full KB metadata dict."""
        return self._info

    def _path(self, suffix: str = "") -> str:
        return f"/banks/{self.id}{suffix}"

    # ── refresh ─────────────────────────────────────────────────

    def refresh(self) -> KBInfo:
        """Re-fetch KB info from the API."""
        self._info = self._http.get(self._path())
        return self._info

    # ── schema operations ───────────────────────────────────────

    def get_schema(self) -> DimensionSchema:
        """Get the dimension schema for this KB."""
        return self._http.get(self._path("/schema"))

    def update_schema(self, schema: DimensionSchema) -> DimensionSchema:
        """Replace the full dimension schema. Requires ``admin`` scope."""
        return self._http.put(self._path("/schema"), json=schema)

    def validate_schema(self, schema: DimensionSchema) -> list[SchemaWarning]:
        """Validate a schema without applying it. Returns warnings."""
        return self._http.post(self._path("/schema/validate"), json=schema)

    def add_dimension(self, dimension: DimensionConfig) -> dict[str, Any]:
        """Add a single dimension. Requires ``admin`` scope."""
        return self._http.post(self._path("/schema/dimensions"), json=dimension)

    def remove_dimension(self, name: str) -> dict[str, Any]:
        """Remove a dimension by name. Requires ``admin`` scope."""
        return self._http.delete(self._path(f"/schema/dimensions/{name}"))

    def set_allow_updates(self, value: bool) -> dict[str, Any]:
        """Enable/disable dedup updates for this KB. Requires ``write`` scope.

        When ``False`` the KB is accumulate-only: the dedup LLM's
        ``update``/``conflict`` verdicts are downgraded to ``new`` so existing
        entries are never overwritten or deleted (a rollup/synthesis lands as
        its own entry). True duplicates are still skipped via ``redundant``.
        """
        return self._http.patch(self._path(), json={"allow_updates": value})

    def set_response_fields(self, fields: list[str] | None) -> dict[str, Any]:
        """Set which EXTRA keys this KB's MCP tools return. Requires ``write`` scope.

        ``fields`` is an allowlist of result keys surfaced on each MCP result
        beyond the always-present ``id`` + ``content`` (e.g.
        ``["useful_for", "source"]``). Pass ``None`` or ``[]`` to reset to the
        default ``id`` + ``content`` only shape. Allowed values are the standard
        result fields plus this KB's own dimension names; unknown keys are
        rejected by the API.
        """
        return self._http.patch(
            self._path(), json={"mcp_response_fields": fields or None}
        )

    def update(
        self,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> KBInfo:
        """Update this KB's name and/or description in place. Requires ``write`` scope.

        The **description** is the canonical "what is this / when should I use
        it" text for the KB. Setting it here is the in-place way to refresh every
        agent-facing surface derived from it — the MCP handshake
        ``initialize.instructions`` an agent receives on connect AND the
        ``description`` field returned by :meth:`get_mcp_server_definition`. There
        is no separate setter for those. Pass ``description=""`` to clear it.

        At least one of ``name`` / ``description`` must be given. Refreshes the
        cached :attr:`info` and returns it.

        Example::

            kb.update(description="Resolved support tickets. Query before triage.")
        """
        updates: dict[str, str] = {}
        if name is not None:
            updates["name"] = name
        if description is not None:
            updates["description"] = description
        if not updates:
            raise ValueError("update() requires name and/or description")
        self._info = self._http.patch(self._path(), json=updates)
        return self._info

    # ── entry management ────────────────────────────────────────

    def list_entries(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        metadata_filters: Mapping[str, Any] | None = None,
        source: str | None = None,
        created_after: str | datetime | None = None,
        created_before: str | datetime | None = None,
        updated_after: str | datetime | None = None,
        updated_before: str | datetime | None = None,
        event_after: str | datetime | None = None,
        event_before: str | datetime | None = None,
        metadata_date_field: str | None = None,
        metadata_date_after: str | datetime | None = None,
        metadata_date_before: str | datetime | None = None,
    ) -> list[EntryResult]:
        """List entries, newest first, optionally narrowed by hard filters.

        The filters are the same non-semantic levers ``search`` has, applied
        SERVER-side before pagination, so a filter-only browse (no query)
        never depends on which page you happened to load::

            kb.list_entries(metadata_filters={"created_by": "alice"})
            kb.list_entries(metadata_filters={"tags": ["billing"]})   # list CONTAINS
            kb.list_entries(source="mcp_tools", created_after="2026-10-01")

        Use :meth:`metadata_facets` to see which keys and values the bank's
        entries actually carry before choosing a filter.

        Args:
            limit, offset: Page (max 200 per page).
            metadata_filters: JSONB containment on entry metadata: a scalar
                matches exactly, a list value matches entries whose list
                contains it.
            source: Exact match on the entry's ``source``.
            created_after, created_before, updated_after, updated_before,
            event_after, event_before: ISO-8601 or ``datetime`` bounds (UTC).
            metadata_date_field, metadata_date_after, metadata_date_before:
                Range on an ISO-8601 timestamp YOU keep in entry metadata
                (``metadata_date_field="observed_at"``, a dotted path for a
                nested key), for a backfilled corpus whose ``created_at`` is
                only the import date. The field needs at least one bound;
                an entry whose value is missing or not a timestamp is out of
                the window.
        """
        return self._http.get(
            self._path("/entries"),
            params=build_list_params(
                limit=limit,
                offset=offset,
                metadata_filters=metadata_filters,
                source=source,
                created_after=created_after,
                created_before=created_before,
                updated_after=updated_after,
                updated_before=updated_before,
                event_after=event_after,
                event_before=event_before,
                metadata_date_field=metadata_date_field,
                metadata_date_after=metadata_date_after,
                metadata_date_before=metadata_date_before,
            ),
        )

    def metadata_facets(
        self,
        *,
        max_values: int = 25,
        max_keys: int = 200,
        values_offset: int = 0,
        key: str | None = None,
        include_dimensions: bool = False,
        rollup_date_field: str | None = None,
        metadata_filters: Mapping[str, Any] | None = None,
        source: str | None = None,
        created_after: str | datetime | None = None,
        created_before: str | datetime | None = None,
        updated_after: str | datetime | None = None,
        updated_before: str | datetime | None = None,
        event_after: str | datetime | None = None,
        event_before: str | datetime | None = None,
        metadata_date_field: str | None = None,
        metadata_date_after: str | datetime | None = None,
        metadata_date_before: str | datetime | None = None,
    ) -> MetadataFacets:
        """What the bank's entries ACTUALLY carry in ``metadata``, discovered
        from the data: every key with its entry count, distinct-value count
        and most common values (``{value, type, count, in_list}``), plus the
        ``source`` column facet. ``type`` is the JSON type to rebuild the value
        with for a filter (a ``"boolean"`` ``"true"`` is ``True``, not the
        string); ``in_list`` means the value was an element of a list, so the
        filter is ``{key: [value]}``.

        It is also a server-side GROUP BY over a filtered view::

            page = kb.metadata_facets(
                key="customer_no", max_values=1000,          # one key, up to 1000 values
                metadata_filters={"signal_type": "email"},   # counts match list_entries
                rollup_date_field="observed_at",             # latest / earliest per value
                include_dimensions=True,                     # themes, accounts, ...
            )

        Args:
            max_values: Values returned per facet page (default 25). At most
                100 across all keys; up to 1000 when ``key`` names one key
                (a larger number is clamped, see ``max_values`` in the result).
            max_keys: Keys returned (default 200, max 500); ``truncated_keys``
                says when the bank has more.
            values_offset: Skip this many values of every facet. Values are
                ordered by count (descending) then value. Page until a page
                comes back with fewer than ``max_values`` values. A key that
                holds lists can return more rows than ``distinct_count``: a
                value seen both on its own and inside a list is two rows
                (``in_list`` false and true).
            key: Facet only this metadata key.
            include_dimensions: Also return ``dimensions``: one facet per
                list-valued (MULTI) dimension of the bank's schema, each
                ``{name, entry_count, distinct_count, values}``.
            rollup_date_field: A metadata key (dotted path for a nested key)
                holding an ISO-8601 timestamp. Every value then carries
                ``latest`` and ``earliest``: the newest and oldest such date
                (UTC, no offset) among the entries with that value. Entries
                whose date is missing or not a timestamp are still counted.
            metadata_filters, source, created_after, created_before,
            updated_after, updated_before, event_after, event_before,
            metadata_date_field, metadata_date_after, metadata_date_before:
                The :meth:`list_entries` hard filters. Every count is taken
                over the entries they keep, and ``total_entries`` is the
                filtered total.
        """
        return self._http.get(
            self._path("/metadata-facets"),
            params=build_facet_params(
                max_values=max_values,
                max_keys=max_keys,
                values_offset=values_offset,
                key=key,
                include_dimensions=include_dimensions,
                rollup_date_field=rollup_date_field,
                filters={
                    "metadata_filters": metadata_filters,
                    "source": source,
                    "created_after": created_after,
                    "created_before": created_before,
                    "updated_after": updated_after,
                    "updated_before": updated_before,
                    "event_after": event_after,
                    "event_before": event_before,
                    "metadata_date_field": metadata_date_field,
                    "metadata_date_after": metadata_date_after,
                    "metadata_date_before": metadata_date_before,
                },
            ),
        )

    def add_entry(self, entry: EntryInput) -> dict[str, Any]:
        """Add a single entry."""
        return self._http.post(self._path("/entries"), json=entry)

    def get_entry(self, entry_id: str) -> EntryResult:
        """Get a single entry by ID."""
        return self._http.get(self._path(f"/entries/{entry_id}"))

    def update_entry(
        self,
        entry_id: str,
        updates: Optional[Mapping[str, Any]] = None,
        *,
        content: Optional[str] = None,
        useful_for: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
        systems: Optional[list[str]] = None,
        tasks: Optional[list[str]] = None,
        add_systems: Optional[list[str]] = None,
        remove_systems: Optional[list[str]] = None,
        add_tasks: Optional[list[str]] = None,
        remove_tasks: Optional[list[str]] = None,
        dimensions: Optional[Mapping[str, str | list[str]]] = None,
        expected_updated_at: Optional[str] = None,
        expected_content_sha256: Optional[str] = None,
    ) -> EntryResult:
        """Update an entry in place (re-embedding what changed).

        Args:
            entry_id: The entry to change (full id or unique prefix).
            updates: Optional raw body keyed by the server's field names
                (:class:`~gurucloud_kb.types.EntryUpdate`). Unknown keys
                raise ``ValueError`` here; the server rejects them too.
            content: New primary text (``content`` on the default schema,
                the primary dimension on a custom one).
            useful_for: New ``useful_for`` text.
            metadata: Keys to MERGE into the stored metadata (shallow; new
                values override, other keys are kept).
            systems / tasks: Full replacement of ``relevant_systems`` /
                ``relevant_tasks``.
            add_systems / remove_systems / add_tasks / remove_tasks:
                Incremental tag edits.
            dimensions: Replacement values for a custom-schema bank's own
                dimensions, keyed by name: a string for a single dimension,
                a list for a multi one (replaces the whole list). A name the
                bank's schema lacks is a 400 ``unknown_field``. Cannot be
                combined with ``add_*`` / ``remove_*``.
            expected_updated_at / expected_content_sha256: Optional
                stale-edit precondition: the ``updated_at`` (ISO-8601) and/or
                SHA-256 hex digest of ``content`` you read. If the live entry
                changed since, nothing is written and
                :class:`~gurucloud_kb.errors.StaleEditError` is raised with
                its ``current_state``.

        Returns:
            The server's result (``{"success": true, ...}``).

        Raises:
            ValueError: unknown key in ``updates``, a field given both ways,
                a malformed ``dimensions`` map or one combined with an
                ``add_*`` / ``remove_*`` key, or nothing to change.
            StaleEditError: a precondition was given and the entry changed
                since (412 ``stale_edit``); nothing was written.
        """
        body = build_entry_update(
            updates,
            content=content,
            useful_for=useful_for,
            metadata=metadata,
            systems=systems,
            tasks=tasks,
            add_systems=add_systems,
            remove_systems=remove_systems,
            add_tasks=add_tasks,
            remove_tasks=remove_tasks,
            dimensions=dimensions,
            expected_updated_at=expected_updated_at,
            expected_content_sha256=expected_content_sha256,
        )
        return self._http.patch(self._path(f"/entries/{entry_id}"), json=body)

    def delete_entry(self, entry_id: str) -> dict[str, Any]:
        """Delete an entry."""
        return self._http.delete(self._path(f"/entries/{entry_id}"))

    def ingest(
        self,
        entries: list[EntryInput],
        *,
        deduplicate: bool = True,
    ) -> BatchIngestResult:
        """Batch-ingest multiple entries in a single call.

        Args:
            entries: List of entries to add.
            deduplicate: Deprecated and ignored by the server. Every entry
                is inserted as a new entry; this call never deduplicates.
                Kept so existing callers do not break.

        A ``metadata.ingest_pending_entry_id`` on an entry (present when
        entries are copied from another bank with their metadata) is stored
        as ``origin_ingest_pending_entry_id``. Older servers treated it as
        an idempotency key and answered with the id of the existing entry
        that carried the same value, without inserting.

        Returns:
            Summary with counts of ingested/errored entries, plus
            ``entry_ids`` — the created id per input position (``None``
            where that index errored; absent on older servers).
        """
        return self._http.post(
            self._path("/entries/batch"),
            json={"entries": entries, "deduplicate": deduplicate},
        )

    # ── search ──────────────────────────────────────────────────

    def search(
        self,
        query: str | SearchRequest,
        *,
        k: int = 10,
        threshold: float = 0.5,
        created_after: str | datetime | None = None,
        created_before: str | datetime | None = None,
        updated_after: str | datetime | None = None,
        updated_before: str | datetime | None = None,
        event_after: str | datetime | None = None,
        event_before: str | datetime | None = None,
        metadata_date_field: str | None = None,
        metadata_date_after: str | datetime | None = None,
        metadata_date_before: str | datetime | None = None,
        collapse: bool | Mapping[str, Any] | None = None,
        query_source: str | None = None,
    ) -> list[SearchResult]:
        """Semantic search across the KB.

        Pass a **string** for a quick single-dimension search of
        ``content``, or a full :class:`SearchRequest` for multi-dimensional
        weighted search.

        For multi-dimensional search, map each dimension name to a
        :class:`DimensionQuery`. Every dimension is embedded and compared
        independently, then the per-dimension scores are combined using
        ``combination_mode`` and each dimension's ``weight``::

            kb.search({
                "dimensions": {
                    "symptom":  {"query_text": "login loops", "weight": 2.0},
                    "products": {"query_text": "mobile app",  "weight": 0.5},
                },
                "combination_mode": "weighted_sum",
                "metadata_filters": {"status": "resolved"},
                "k": 10,
                "threshold": 0.35,
            })

        The required per-dimension key is ``query_text`` and exact filters
        go under ``metadata_filters``. Legacy ``query`` / ``filters``
        spellings are accepted and normalized for you.

        Args:
            query: A search string, or a full :class:`SearchRequest` dict.
            k: Number of results — applied only to string queries (for a
                dict, set ``k`` inside it).
            threshold: Minimum combined score — applied only to string
                queries (for a dict, set ``threshold`` inside it).
            created_after, created_before, updated_after, updated_before:
                Optional **hard time-window filter** on entry timestamps (UTC).
                Accepts an ISO-8601 string or a ``datetime``. Applied to string
                queries; for a dict query set the same keys inside it. Removes
                out-of-window entries without affecting the ranking.
            event_after, event_before:
                Like the above, but filter on the caller-supplied ``event_at``
                (when the event/observation occurred) instead of ingest time.
            metadata_date_field, metadata_date_after, metadata_date_before:
                Range on an ISO-8601 timestamp YOU keep in entry metadata
                (``metadata_date_field="observed_at"``), for a backfilled
                corpus whose ``created_at`` is only the import date. For a
                dict query set the same keys inside it.
            collapse: Fold results that are connected to each other (see
                :meth:`connect`) into one representative each, with
                ``related`` pointers ``{id, relation, direction, via,
                useful_for, score}`` to the folded entries, and refill the
                freed slots with further topics: same ``k``, more distinct
                topics, every folded id one :meth:`get_entry` away. ``True``
                takes the defaults; a dict sets ``pool`` (candidates fetched,
                default 20), ``guard_top_n`` (top hits never folded, 2) and
                ``max_related`` (pointers per result, 6). Applies to both
                string and dict queries.
            query_source: Who is searching, recorded on the bank's
                query_performance row (``agent_query``, ``sdk_ask``, ...; at
                most 50 characters). Applies to both string and dict queries;
                a dict query's own ``query_source`` key wins.

        Returns:
            List of matching entries with per-dimension and combined scores.
        """
        if isinstance(query, str):
            request = build_string_search(
                query,
                k,
                threshold,
                created_after=created_after,
                created_before=created_before,
                updated_after=updated_after,
                updated_before=updated_before,
                event_after=event_after,
                event_before=event_before,
                metadata_date_field=metadata_date_field,
                metadata_date_after=metadata_date_after,
                metadata_date_before=metadata_date_before,
                collapse=collapse,
                query_source=query_source,
            )
        else:
            request = apply_collapse(normalize_search_request(query), collapse)
            if query_source is not None:
                request.setdefault("query_source", query_source)

        return self._http.post(self._path("/search"), json=request)

    def search_expanded(
        self,
        query: str,
        *,
        k: int = 10,
        threshold: float = 0.25,
        metadata_filters: dict[str, Any] | None = None,
        source: str | None = None,
        speed: ExpansionSpeed | None = None,
        content_weight: float | None = None,
        lexical: bool | None = None,
        model: str | None = None,
        reasoning_effort: ReasoningEffort | None = None,
        timeout_seconds: float | None = None,
        context: str | None = None,
        exclude_dimensions: list[str] | None = None,
        expand: bool | None = None,
        use_cache: bool | None = None,
        explain: bool | None = None,
        created_after: str | datetime | None = None,
        created_before: str | datetime | None = None,
        updated_after: str | datetime | None = None,
        updated_before: str | datetime | None = None,
        event_after: str | datetime | None = None,
        event_before: str | datetime | None = None,
        **options: Any,
    ) -> ExpandedSearchResult:
        """Search with a model-written expansion of ``query``.

        A small model reads this bank's dimension DESCRIPTIONS and writes the
        search text each dimension implies for the query, plus short
        descriptors. The platform then searches the raw query + descriptors
        in the primary content dimension (``content_weight``, default 3.0),
        every filled dimension at its schema weight, and the lexical arm on
        the raw words (so titles and identifiers stay findable). Measured on
        a 47-query truth set: nDCG@10 0.60 (raw) -> 0.81.

        Never worse than :meth:`search`: if the model step cannot run (no
        credential, timeout, provider error) the raw search runs instead and
        ``result["expansion"]["status"]`` says why. The model call is paid by
        your stored credential (``client.credentials``) when you have one,
        otherwise by the platform's own key; ``expansion.credential_source``
        reports which.

        Args:
            query: What the user typed.
            k, threshold: Result count / minimum combined score.
            metadata_filters: Exact JSONB-containment filter on entry metadata.
            speed: ``"fast"`` (default: fast model, no reasoning, 2.5 s limit,
                about 0.8 s) or ``"thorough"`` (cheap model, low reasoning,
                6 s limit, about 3 s). Quality measured equal within noise.
            content_weight: Weight of the primary content dimension (default 3.0).
            lexical: Run the lexical arm on the raw query (default True).
            model: Override the expander model (else your credential's
                ``default_model``, else the preset's model).
            reasoning_effort: Override the preset's reasoning level; the
                platform translates it to what the model family accepts.
            timeout_seconds: Override the preset's time limit; on timeout
                the raw search runs.
            context: Extra guidance for the expander about the corpus or the
                searcher (the bank description is always included).
            exclude_dimensions: Dimension names the model must not fill.
            expand: ``False`` runs the raw search through this endpoint
                (A/B against the expanded one).
            use_cache: Reuse a recent expansion of the same query (default True).
            explain: Include the query plan.
            created_after, ..., event_before: Hard time-window filters, as on
                :meth:`search`.
            **options: Forwarded verbatim (``category_filters``,
                ``combination_mode``, ``lexical_options``, ``query_source``).

        Returns:
            ``{"results": [...], "expansion": {...}, "search_request": {...}}``
            — the ranked entries, what the model did, and the effective
            multi-dimensional request that produced the results.
        """
        given: dict[str, Any] = dict(options)
        given.update(
            metadata_filters=metadata_filters,
            source=source,
            speed=speed,
            reasoning_effort=reasoning_effort,
            content_weight=content_weight,
            lexical=lexical,
            model=model,
            timeout_seconds=timeout_seconds,
            context=context,
            exclude_dimensions=exclude_dimensions,
            expand=expand,
            use_cache=use_cache,
            explain=explain,
        )
        request = build_expanded_search(
            query,
            k=k,
            threshold=threshold,
            time_bounds={
                "created_after": created_after,
                "created_before": created_before,
                "updated_after": updated_after,
                "updated_before": updated_before,
                "event_after": event_after,
                "event_before": event_before,
            },
            options=given,
        )
        return self._http.post(self._path("/search/expanded"), json=request)

    # ── clustering ──────────────────────────────────────────────

    def cluster(
        self,
        *,
        fields: list[str] | None = None,
        method: ClusterMethod = "auto",
        algorithm: ClusterAlgorithm = "auto",
        k: int | None = None,
        target_cluster_size: int | None = None,
        peel_misfits: bool = False,
        min_cluster_size: int = 5,
        max_cluster_size: int | None = None,
        max_cluster_fraction: float | None = None,
        outlier_strategy: ClusterOutlierStrategy = "keep",
        reassign_percentile: float | None = None,
        metric: str = "cosine",
        similarity_threshold: float = 0.85,
        search: SearchRequest | None = None,
        scope: Mapping[str, Any] | None = None,
        scope_limit: int = 2000,
        include_members: bool = True,
        max_members_per_cluster: int = 10,
        member_sample: ClusterMemberSample = "nearest",
        label: bool = False,
        label_sample_size: int | None = None,
        label_sample: ClusterLabelSample | None = None,
    ) -> ClusteringResult:
        """Group the KB's entries by one or more fields.

        Each field is clustered **independently** and returned keyed by field.
        With ``method="auto"`` the engine is chosen per field: a SINGLE
        embedding dimension (e.g. ``"content"``, ``"useful_for"``) clusters by
        **vector** similarity; any other field (``"metadata.customer"``,
        ``"source"``, a ``text_only`` dimension) clusters by **fuzzy** string
        match so near-duplicate values merge.

        Cluster the whole KB by default, or pass ``search`` (same shape as
        :meth:`search`) to cluster only the matching entries.

        Example::

            result = kb.cluster(
                fields=["content", "metadata.customer"],
                algorithm="auto",           # vector fields
                similarity_threshold=0.85,  # fuzzy fields
            )
            for field_result in result["results"]:
                print(field_result["field"], field_result["method"],
                      len(field_result["clusters"]))

        Args:
            fields: Fields to cluster on. Omit to let the server cluster the
                KB's primary embedding dimension (its first required SINGLE
                dimension, else its first SINGLE dimension). A MULTI dimension
                (tags, products, ...) groups entries by its values. Pass
                ``["*"]`` to cluster across ALL embedding dimensions combined
                with the schema's search weights, so two entries are close
                exactly when a multi-dimension search would rank them together.
            method: ``"auto"`` | ``"vector"`` | ``"fuzzy"``.
            algorithm: vector algorithm — ``"auto"`` (HDBSCAN when ``k`` is
                omitted, else KMeans) | ``"kmeans"`` | ``"agglomerative"`` |
                ``"hdbscan"``.
            k: cluster count (required for kmeans/agglomerative).
            min_cluster_size: HDBSCAN minimum cluster size.
            max_cluster_size: maximum entries per cluster (absolute).
                Oversized vector clusters are recursively split server-side
                until every cluster fits; oversized fuzzy groups are split
                into exact-value groups (a single value repeated more than
                the cap cannot be split and is noted). Not applied to
                multi-valued dimension groups.
            max_cluster_fraction: maximum entries per cluster as a fraction
                (0..1] of the entries being clustered — e.g. ``0.25`` means no
                cluster may hold more than a quarter of the scope. When both
                caps are given, the stricter one wins.
            outlier_strategy: what to do with outlier/noise entries after
                vector clustering. ``"keep"`` (default) leaves them
                uncategorized; ``"reassign"`` absorbs each into its nearest
                cluster when it lies within that cluster's own spread;
                ``"subcluster"`` re-clusters the noise into new clusters
                flagged ``from_noise`` so no catch-all bucket remains. Vector
                fields only. Clusters whose spread is an outlier vs their
                peers come back flagged ``low_cohesion`` either way.
            target_cluster_size: entries per cluster the AUTOMATIC cluster
                count aims for when ``k`` is omitted (service default 35, no
                ceiling on the count). Lower = more, tighter clusters whose
                names fit their members better; raise it for a coarser view.
            peel_misfits: pull out entries that sit closer to another cluster
                than their own and hand them to ``outlier_strategy``
                (``"subcluster"`` regroups them and leaves unplaced the ones
                that fit nowhere). Names fit their clusters better; some
                entries end up unplaced (``noise_count``). Off by default.
            reassign_percentile: for ``outlier_strategy="reassign"``, how far
                outside a cluster's core to absorb (50-100): a noise entry
                joins its nearest cluster only within this percentile of the
                cluster's own member-to-centroid distances. Lower = stricter.
                Omit for the server default (99).
            metric: ``"cosine"`` or ``"euclidean"`` (vector).
            similarity_threshold: fuzzy match cutoff 0..1 (1.0 = exact).
            search: optional :class:`SearchRequest` to scope which entries are
                clustered.
            scope: optional hard filters, the same keys as
                :meth:`list_entries` (``metadata_filters``, ``source``, the
                time window, ``metadata_date_field`` + ``metadata_date_after``
                / ``metadata_date_before``), to cluster the newest
                ``scope_limit`` entries passing them WITHOUT a query, e.g.
                ``scope={"metadata_date_field": "observed_at",
                "metadata_date_after": "2024-01-01"}``. Mutually exclusive
                with ``search`` (put the filters inside the search instead).
                The result's ``scope["source"]`` is ``"filtered"``.
            scope_limit: max entries to cluster when no ``search`` is given.
            include_members: include member entries per cluster.
            max_members_per_cluster: cap members returned per cluster.
            member_sample: how members are sampled when a vector cluster
                exceeds ``max_members_per_cluster`` — ``"nearest"`` (default)
                returns the members closest to the centroid; ``"diverse"``
                returns the nearest-centroid anchor plus greedy farthest-point
                picks so fringe sub-themes are represented (useful when
                members feed a namer/summarizer that should see the whole
                cluster); members are always distinct — a zero-spread
                remainder fills nearest-to-centroid. Vector fields only.
            label: generate a short label per cluster (LLM when available, else
                keyword-derived). Off by default — free and deterministic. When
                on, ALL clusters of a field are named in a single batched call
                (fast and mutually distinct), not one call per cluster.
            label_sample_size: when ``label=True``, how many members per
                cluster the namer is shown. Omit for the service default (8).
                No upper bound.
            label_sample: which members the namer is shown — ``"spread"``
                (service default: centre out toward the edge, so the name
                covers the whole cluster) or ``"nearest"`` (only the most
                central members; precise for the core, often wrong for the
                rest). Affects naming only, never the returned members.

        Returns:
            A :class:`ClusteringResult` with one :class:`FieldClusterResult` per
            field in ``results``.
        """
        # Omit "fields" when not given: the server picks the KB's primary
        # embedding dimension, which is schema-aware (custom-schema KBs have
        # no embedded "content" field, so a hardcoded default degrades to
        # meaningless fuzzy grouping over free text).
        body: dict[str, Any] = {
            "method": method,
            "algorithm": algorithm,
            "min_cluster_size": min_cluster_size,
            "metric": metric,
            "similarity_threshold": similarity_threshold,
            "scope_limit": scope_limit,
            "include_members": include_members,
            "max_members_per_cluster": max_members_per_cluster,
            "label": label,
        }
        if fields is not None:
            body["fields"] = list(fields)
        if k is not None:
            body["k"] = k
        if max_cluster_size is not None:
            body["max_cluster_size"] = max_cluster_size
        if max_cluster_fraction is not None:
            body["max_cluster_fraction"] = max_cluster_fraction
        if outlier_strategy != "keep":
            # Omitted when default so older servers stay compatible.
            body["outlier_strategy"] = outlier_strategy
        if reassign_percentile is not None:
            body["reassign_percentile"] = reassign_percentile
        if target_cluster_size is not None:
            body["target_cluster_size"] = target_cluster_size
        if peel_misfits:
            body["peel_misfits"] = True
        if label_sample_size is not None:
            body["label_sample_size"] = label_sample_size
        if label_sample is not None:
            body["label_sample"] = label_sample
        if member_sample != "nearest":
            body["member_sample"] = member_sample
        if search is not None:
            body["search"] = normalize_search_request(search)
        if scope:
            body["scope"] = normalize_pair_scope(scope)
        return self._http.post(self._path("/cluster"), json=body)

    # ── similar pairs (beta) ─────────────────────────────────────

    # ------------------------------------------------------------------
    # Entry connections (knowledge graph)
    # ------------------------------------------------------------------

    def connect(
        self,
        from_entry_id: str,
        to_entry_id: str,
        relation: EdgeType,
        *,
        note: str | None = None,
        evidence: Mapping[str, Any] | None = None,
        source: EdgeSource = "author",
        created_by: str | None = None,
    ) -> AddEdgesResult:
        """Connect two entries with a typed, directed relation.

        Connections are first-class data: ``search(collapse=True)`` folds
        connected results into one representative with pointers, the
        Explorer shows them on the entry, and deleting an entry bridges the
        chains through it (A -> B -> C with B removed becomes A -> C). Write
        one only when you are sure of the relation; similarity alone is not
        a connection::

            kb.connect(detail_id, hub_id, "part_of", note="the runbook step")
            kb.connect(new_id, old_id, "supersedes")

        Returns the stored edge under ``created`` (or ``existing`` when the
        same from/to/relation was already there); an end the bank does not
        hold is an ``errors`` row, never an exception.
        """
        edge: dict[str, Any] = {"from_entry_id": from_entry_id, "to_entry_id": to_entry_id, "edge_type": relation}
        if note:
            edge["note"] = note
        if evidence:
            edge["evidence"] = dict(evidence)
        return self.add_connections([edge], source=source, created_by=created_by)  # type: ignore[arg-type]

    def add_connections(
        self, edges: Sequence[EdgeInput], *, source: EdgeSource = "author", created_by: str | None = None,
    ) -> AddEdgesResult:
        """Write several connections in one call (up to 200); see :meth:`connect`."""
        if not edges:
            raise ValueError("edges must not be empty")
        body: dict[str, Any] = {"edges": [dict(e) for e in edges], "source": source}
        if created_by:
            body["created_by"] = created_by
        return self._http.post(self._path("/edges"), json=body)

    def connections(self, entry_id: str) -> EntryConnections:
        """An entry's connections, both directions, each with the other
        entry's ``useful_for`` and a content snippet."""
        return self._http.get(self._path(f"/entries/{entry_id}/edges"))

    def disconnect(self, edge_id: str, *, reason: str | None = None, actor: str | None = None) -> DeleteEdgeResult:
        """Remove one connection by its id (audited with ``reason``)."""
        params = {k: v for k, v in (("reason", reason), ("actor", actor)) if v}
        return self._http.delete(self._path(f"/edges/{edge_id}"), params=params or None)

    def list_connections(
        self, *, edge_type: EdgeType | None = None, source: EdgeSource | None = None, limit: int = 100, offset: int = 0,
        include_ends: bool = False,
    ) -> ConnectionList:
        """The bank's connections, newest first, optionally by type or source.
        ``include_ends`` adds ``ends``: what each connected entry says, keyed by id."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if edge_type:
            params["edge_type"] = edge_type
        if source:
            params["source"] = source
        if include_ends:
            params["include_ends"] = "true"
        return self._http.get(self._path("/edges"), params=params)

    def edge_relations(self) -> EdgeRelationVocabulary:
        """The relations this bank's edges may carry: the built-ins plus what
        the bank declared (``origin`` says which), or only the declared ones
        when the bank replaced the defaults::

            vocab = kb.edge_relations()
            print([r["name"] for r in vocab["relations"]])
        """
        return self._http.get(self._path("/edge-relations"))

    def set_edge_relations(
        self, relations: Sequence[EdgeRelationConfig], *, replace_defaults: bool = False,
    ) -> EdgeRelationVocabulary:
        """Declare the relations this bank's edges may carry. Requires ``write`` scope.

        ``relations`` extend the built-in vocabulary (declaring a built-in
        name re-describes it); with ``replace_defaults=True`` they ARE the
        vocabulary and must include the system relations ``see_also`` and
        ``cites``. Each relation's flags drive the graph machinery the way
        the built-ins' do: ``transitive`` keeps the type when a deleted entry
        is bridged across, ``representative`` ("from" | "to") says which end
        stands for a connected group when search collapses it::

            kb.set_edge_relations([
                {"name": "applies_at", "description": "from applies at the playbook step to"},
                {"name": "step_of", "description": "from is a step of the procedure to",
                 "transitive": True, "representative": "to"},
            ])
            kb.connect(learning_id, step_entry_id, "applies_at", note="GAS-002")

        The declaration lives on the bank's dimension schema
        (``edge_relations`` / ``edge_relations_replace_defaults``, also
        accepted by ``client.create_kb`` and ``kb.update``). Refused with
        ``edge_types_in_use`` (HTTP 409) when stored connections carry a
        relation the new vocabulary drops; retype or delete them first.
        Returns the effective vocabulary, as ``edge_relations()`` does.
        """
        body: dict[str, Any] = {"relations": [dict(r) for r in relations], "replace_defaults": bool(replace_defaults)}
        return self._http.put(self._path("/edge-relations"), json=body)

    def edge_types(self, *, samples: bool = True) -> EdgeTypes:
        """Every relation of this bank with how many connections use it: the
        vocabulary of ``edge_relations()`` joined to the stored edges, each
        row with its ``origin`` (builtin | declared | coined), ``edge_count``
        and, with ``samples``, the newest connection of that type with both
        ends summarised::

            for r in kb.edge_types()["relations"]:
                print(r["name"], r["edge_count"], r["origin"])

        The connections OF one relation are ``kb.list_connections(edge_type=...)``.
        """
        return self._http.get(self._path("/edge-types"), params={"samples": "true" if samples else "false"})

    def propose_edge_relation(
        self, name: str, description: str, *, inverse: str = "", symmetric: bool = False,
        reason: Optional[str] = None, example: Optional[dict[str, str]] = None, dry_run: bool = False,
    ) -> EdgeRelationProposal:
        """Coin a relation the vocabulary lacks. Requires ``write`` scope and a
        bank whose vocabulary is open (``set_edge_relations_open(True)``).

        A judge checks the proposal against the bank's relations first:
        ``status`` is ``added`` (now part of the vocabulary), ``use_existing``
        (the proposal was mapped to an existing relation that already means
        this; ``reversed`` true means it reads from the other end, so connect
        with the two entries swapped) or ``exists``; ``use`` is the relation
        to connect with::

            out = kb.propose_edge_relation(
                "blocks", "from prevents to from proceeding until from is resolved", inverse="is blocked by")
            kb.connect(lock_entry, deploy_entry, out["use"])

        ``example`` is ``{"from_text", "to_text"}``: what the two entries you
        want to connect say. Refused with ``edge_relations_closed`` (HTTP 403)
        on a closed bank.

        ``dry_run=True`` asks the same judge and writes nothing: no relation,
        no audit event. It answers on a closed bank too, where
        ``would_refuse`` is ``edge_relations_closed``. Each call is a fresh
        judgement: a borderline name can get another verdict next time. Check ``out["dry_run"]``
        is true: a platform older than the flag ignores it and really adds
        the relation when the bank is open::

            out = kb.propose_edge_relation("blocks", "from prevents to from proceeding", dry_run=True)
            print(out["status"], out["use"], out.get("would_refuse"))
        """
        body: dict[str, Any] = {"name": name, "description": description, "symmetric": bool(symmetric)}
        if inverse:
            body["inverse"] = inverse
        if reason:
            body["reason"] = reason
        if example:
            body["example"] = dict(example)
        if dry_run:
            body["dry_run"] = True
        return self._http.post(self._path("/edge-relations/propose"), json=body)

    def set_edge_relations_open(self, open: bool, *, reason: Optional[str] = None) -> EdgeRelationVocabulary:  # noqa: A002
        """Let agents coin relations in this bank (``True``) or stop them.
        Requires ``write`` scope. Relations already coined stay either way."""
        body: dict[str, Any] = {"open": bool(open)}
        if reason:
            body["reason"] = reason
        return self._http.put(self._path("/edge-relations/open"), json=body)

    def edge_relation_events(self, *, relation: Optional[str] = None, limit: int = 50, offset: int = 0) -> list[EdgeRelationEvent]:
        """The vocabulary's audit trail, newest first: every proposal with its
        outcome and the judge's exchange, and each open / close."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if relation:
            params["relation"] = relation
        out = self._http.get(self._path("/edge-relations/events"), params=params)
        return list((out or {}).get("events") or [])

    def merge_edge_relation(
        self, name: str, into: str, *, swap_ends: bool = False, dry_run: bool = False, reason: Optional[str] = None,
    ) -> EdgeRelationMerge:
        """Fold relation ``name`` into ``into``. Requires ``write`` scope and
        manage rights on the bank.

        Every connection typed ``name`` becomes ``into`` (keeping its id, note
        and history), a connection that already exists as ``into`` between the
        same two entries is removed instead of doubled, and ``name`` leaves the
        bank's list. Pass ``swap_ends=True`` when the two read from opposite
        ends (``needed_by`` into ``requires``); ``dry_run=True`` only counts::

            plan = kb.merge_edge_relation("needed_by", "requires", swap_ends=True, dry_run=True)
            print(plan["retyped"], plan["duplicates_removed"])
            kb.merge_edge_relation("needed_by", "requires", swap_ends=True, reason="same meaning")

        Only a relation the bank added (coined or declared) can be merged away:
        a built-in answers ``relation_not_removable`` (HTTP 409), and
        ``swap_ends`` over a connection that points at a playbook step answers
        ``edges_not_swappable`` (HTTP 409) with nothing changed.
        """
        body: dict[str, Any] = {"into": into, "swap_ends": bool(swap_ends), "dry_run": bool(dry_run)}
        if reason:
            body["reason"] = reason
        return self._http.post(self._path(f"/edge-relations/{quote(name, safe='')}/merge"), json=body)

    def retire_edge_relation(self, name: str, *, reason: Optional[str] = None) -> EdgeRelationRetirement:
        """Drop a relation the bank added that no connection carries. While
        connections use it the answer is ``edge_types_in_use`` (HTTP 409):
        merge it into another relation instead."""
        body: dict[str, Any] = {"reason": reason} if reason else {}
        return self._http.post(self._path(f"/edge-relations/{quote(name, safe='')}/retire"), json=body)

    def connection_stats(self) -> EdgeStats:
        """Counts by type and by source, how many entries are connected, and the
        graph shape over entry-to-entry connections (``entry_count``,
        ``entry_to_entry``, ``average_degree``, ``isolated_entries``,
        ``max_degree``). Track ``average_degree`` beside your retrieval hit
        rate: more connections help only while pointers stay relevant."""
        return self._http.get(self._path("/edge-stats"))

    def graph_layout(self, *, space: str = "content") -> GraphLayout:
        """Where the connected entries sit in semantic space: a 3-axis
        projection (UMAP, t-SNE or PCA, see ``run.method``) of their
        embeddings for ``space`` = ``content``, ``useful_for`` or ``both``::

            layout = kb.graph_layout(space="content")
            if layout["status"] == "ready":
                x, y, z = layout["positions"][entry_id]

        The first call on a bank answers ``computing`` and starts the
        projection in the background; poll until ``ready``. A ``stale`` layout
        is still served while a refresh runs.
        """
        return self._http.get(self._path("/graph/layout"), params={"space": space})

    def recompute_graph_layout(self, *, space: str = "content") -> StartLayout:
        """Start a fresh projection for ``space`` (HTTP 409 while one is already running)."""
        return self._http.post(self._path("/graph/layout/recompute"), params={"space": space})

    def lens_signals(self, *, limit: Optional[int] = None) -> LensSignals:
        """Per-entry signals for reading the graph through a lens: the day
        each entry was written and last changed, its authority tier and how
        often agents were given it::

            sig = kb.lens_signals()
            cols = sig["columns"]
            for row in sig["rows"]:
                entry = dict(zip(cols, row))

        The tier is inferred (kind, audit marks, ruling wording, override
        links); no bank records who stands behind an entry. Connected entries
        come first, so a ``truncated`` answer still covers the graph.
        """
        return self._http.get(self._path("/graph/lens-signals"), params={"limit": limit} if limit else None)

    def lens_match(self, lens: str, q: str, *, limit: Optional[int] = None) -> LensMatch:
        """The entries about one system (``lens="system"``: a table, route,
        service or file) or one person (``lens="person"``), each with how it
        matched: its ``tag``, a cited file ``path`` or its ``text``."""
        params: dict[str, Any] = {"lens": lens, "q": q}
        if limit:
            params["limit"] = limit
        return self._http.get(self._path("/graph/lens-match"), params=params)

    def graph(self, root: str, *, depth: int = 1, limit: int = 150) -> GraphNeighborhood:
        """The neighbourhood of ``root`` up to ``depth`` hops (1-3) in either
        direction, at most ``limit`` nodes, for a graph view::

            g = kb.graph(entry_id, depth=2)
            for e in g["edges"]:
                print(e["from_entry_id"][:8], e["edge_type"], e["to_entry_id"][:8])
        """
        return self._http.get(self._path("/graph"), params={"root": root, "depth": depth, "limit": limit})

    # ── ask the bank step by step ──────────────────────────────────

    def ask_config(self) -> AskConfig:
        """What the Ask feature offers on this bank: the models, the limits,
        the agent's tools and whether a model credential is available."""
        return self._http.get(self._path("/ask/config"))

    def ask_step(
        self,
        question: str | None = None,
        *,
        run_id: str | None = None,
        previous_response_id: str | None = None,
        tool_outputs: list[dict[str, Any]] | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        max_steps: int | None = None,
        requested_by: str | None = None,
    ) -> AskStep:
        """One model turn. Start a run with ``question``; continue it with the
        ``run_id``, the previous turn's ``response_id`` as
        ``previous_response_id`` and the ``tool_outputs`` you produced for its
        ``tool_calls`` (see :meth:`ask`, which runs the whole loop)."""
        if run_id:
            body = _ask_continue_body(run_id, previous_response_id or "", tool_outputs or [])
        else:
            body = _ask_start_body(question or "", model=model, reasoning_effort=reasoning_effort, max_steps=max_steps, requested_by=requested_by)
        return self._http.post(self._path("/ask/step"), json=body)

    def ask_execute(self, run_id: str, *, call_ids: list[str] | None = None) -> AskExecute:
        """Run the pending step's tool calls on the bank's MCP mount (the host
        executes them server-side) and get the ``tool_outputs`` the next
        ``ask_step`` takes: ``{run_id, step, mount, outputs}``. ``call_ids``
        runs only the named calls (default: every pending call)."""
        return self._http.post(self._path(f"/ask/runs/{run_id}/execute"), json=_ask_execute_body(call_ids))

    def ask(
        self,
        question: str,
        *,
        model: str | None = None,
        reasoning_effort: str | None = None,
        max_steps: int | None = None,
        requested_by: str | None = None,
        on_step: Callable[[AskStep], None] | None = None,
    ) -> AskStep:
        """Ask the bank a question and let a small model work it step by step
        with the bank's MCP mount tools — it queries, reads entries and
        playbooks, follows pointers — then answers with ``[id]`` / ``[slug]``
        citations::

            final = kb.ask("How does the client quote a rush order?", on_step=print)
            print(final["answer"], final["citations"])

        Mount tools run on the host (:meth:`ask_execute`); the three pre-mount
        tools (search / read / walk) run through this client. ``on_step`` sees
        every turn as it lands (its ``thinking`` and ``tool_calls``); the return
        value is the final turn (``status`` answered | step_limit | failed).
        Every turn is recorded on the service (``list_ask_runs`` / ``get_ask_run``)."""
        step = self.ask_step(question, model=model, reasoning_effort=reasoning_effort, max_steps=max_steps, requested_by=requested_by)
        while True:
            if on_step is not None:
                on_step(step)
            if step.get("status") != "tool_calls":
                return step
            run_id = str(step.get("run_id") or "")
            calls = list(step.get("tool_calls", []))
            mine, mount = _ask_split_calls(calls)
            own: list[dict[str, Any]] = []
            for call in mine:
                started = time.monotonic()
                try:
                    out = _ask_execute_tool(str(call.get("name") or ""), call.get("arguments") or {}, search=self.search, get_entry=self.get_entry,
                                            connections=self.connections, graph=self.graph)
                    own.append(_ask_tool_output_item(call, out, duration_ms=(time.monotonic() - started) * 1000))
                except Exception as exc:  # noqa: BLE001 - the model is told what failed and decides what to do
                    own.append(_ask_tool_output_item(call, error=f"{type(exc).__name__}: {exc}", duration_ms=(time.monotonic() - started) * 1000))
            executed: Any = None
            if mount:
                try:
                    executed = self.ask_execute(run_id, call_ids=[str(c.get("call_id") or "") for c in mount])
                except Exception as exc:  # noqa: BLE001 - every mount call is told why it did not run
                    executed = {"outputs": [_ask_tool_output_item(c, error=f"the mount did not run this call: {type(exc).__name__}: {exc}") for c in mount]}
            step = self.ask_step(run_id=run_id, previous_response_id=step.get("response_id"), tool_outputs=_ask_merge_outputs(calls, own, executed))

    def list_ask_runs(self, *, limit: int = 20, offset: int = 0) -> AskRunList:
        """Recent ask runs of this bank (the audit trail), newest first."""
        return self._http.get(self._path("/ask/runs"), params={"limit": limit, "offset": offset})

    def get_ask_run(self, run_id: str) -> AskRunDetail:
        """One ask run with every recorded turn: the request sent, the raw response, thinking, tool calls."""
        return self._http.get(self._path(f"/ask/runs/{run_id}"))

    def abandon_ask_run(self, run_id: str) -> AskRun:
        """Stop a running ask run (HTTP 409 once it has settled)."""
        return self._http.post(self._path(f"/ask/runs/{run_id}/abandon"))

    def backfill_connections(
        self, *, dry_run: bool = True, max_entries: int = 50000, actor: str | None = None,
    ) -> ConnectionBackfillReport:
        """Write the connections the bank's own entries already imply: in-text
        citations of other entries by id (``cites``) and typed metadata links
        such as ``split_from`` / ``replaces`` / ``recovered_from_entry_id``.
        ``dry_run`` (the default) only plans and reports; re-running is safe,
        existing connections are counted rather than duplicated.
        """
        params: dict[str, Any] = {"dry_run": "true" if dry_run else "false", "max_entries": max_entries}
        if actor:
            params["actor"] = actor
        return self._http.post(self._path("/edges/backfill"), params=params)

    def similar_pairs(
        self,
        *,
        field: str | None = None,
        threshold: float = 0.85,
        neighbors: int = 3,
        limit: int = 100,
        max_entries: int = 2000,
        scope: Mapping[str, Any] | None = None,
    ) -> SimilarPairsResult:
        """The bank's most similar entry pairs (beta): duplicate and conflict
        candidates found from the embeddings, best first, with both entries.

        Every entry in scope (the newest ``max_entries``, optionally narrowed
        by the ``scope`` hard filters) probes its ``neighbors`` nearest
        entries in ``field`` (default: the primary content dimension); pairs
        at or above ``threshold`` cosine similarity are returned::

            out = kb.similar_pairs(threshold=0.9, limit=50)
            for p in out["pairs"]:
                print(round(p["similarity"], 3), p["a"]["id"], p["b"]["id"])

        A whole-bank scan of a large bank takes seconds (16 s for 7.8K
        entries); ``out["stats"]`` reports what was scanned and whether more
        pairs cleared the threshold than ``limit`` returned.

        Args:
            field: A SINGLE embedding dimension name.
            threshold: Minimum cosine similarity (default 0.85).
            neighbors: Nearest entries probed per entry (1-10, default 3).
            limit: Pairs returned (1-500, default 100).
            max_entries: Entries scanned, newest first (default 2000).
            scope: Hard filters on the scanned entries, the same keys as
                :meth:`list_entries` (``metadata_filters``, ``source``,
                ``created_after`` ..., ``metadata_date_field`` +
                ``metadata_date_after`` / ``metadata_date_before``).
        """
        body: dict[str, Any] = {"threshold": threshold, "neighbors": neighbors, "limit": limit, "max_entries": max_entries}
        if field is not None:
            body["field"] = field
        if scope:
            body["scope"] = normalize_pair_scope(scope)
        return self._http.post(self._path("/similar-pairs"), json=body)

    def judge_pairs(
        self,
        pairs: Sequence[tuple[str, str] | Mapping[str, str]],
        *,
        speed: ExpansionSpeed | None = None,
        model: str | None = None,
        reasoning_effort: ReasoningEffort | None = None,
        timeout_seconds: float | None = None,
        context: str | None = None,
        propose: bool = True,
    ) -> JudgePairsResult:
        """Ask a model what each pair IS (beta): ``duplicate`` (same facts
        twice), ``conflicting`` (they disagree on what is true or what to
        do), ``related`` (same topic, both needed) or ``distinct``, each with
        a confidence, a one-line reason and a ``suggested_action`` (``merge``,
        ``keep_both``, ``review_conflict``, ``delete_one``)::

            out = kb.similar_pairs(threshold=0.9, limit=20)
            verdicts = kb.judge_pairs([(p["a"]["id"], p["b"]["id"]) for p in out["pairs"]])
            for j in verdicts["judgements"]:
                print(j["verdict"], j["confidence"], j["reason"])

        One model call per request (at most 25 pairs), paid by your stored
        credential when you have one, otherwise by the platform. Model
        failures are reported in ``status`` (``judged`` | ``unconfigured`` |
        ``timeout`` | ``error``), never raised. Every call is audited on the
        platform.

        Args:
            pairs: ``(a_id, b_id)`` tuples or ``{"a_id", "b_id"}`` dicts.
            speed: ``"fast"`` or ``"thorough"`` (default: the platform's).
            model, reasoning_effort, timeout_seconds: Overrides as on
                :meth:`search_expanded`.
            context: Extra guidance for the judge about the corpus.
            propose: Also return a concrete proposal per pair (``judgement["proposal"]``:
                kind ``merge`` / ``keep_separate`` / ``trim_overlap`` / ``cross_reference`` /
                ``delete_one`` / ``review_conflict``, a rationale and the full proposed text
                of each entry it would change) that :meth:`apply_pair_proposal` can
                execute once a person approves it. Default True; False is faster.
        """
        body: dict[str, Any] = {"pairs": pair_refs(pairs)}
        for key, value in (("speed", speed), ("model", model), ("reasoning_effort", reasoning_effort),
                           ("timeout_seconds", timeout_seconds), ("context", context)):
            if value is not None:
                body[key] = value
        if not propose:
            body["propose"] = False
        return self._http.post(self._path("/similar-pairs/judge"), json=body)

    def apply_pair_proposal(
        self,
        judgement_id: str,
        a_id: str,
        b_id: str,
        proposal: Mapping[str, Any],
        *,
        reason: str | None = None,
        approved_by: str | None = None,
    ) -> ApplyProposalResult:
        """Execute a proposal a person approved (beta): the judge's proposal from
        :meth:`judge_pairs` (or an edited copy) for one pair. Updates re-embed
        through the ordinary entry update, deletions go through the ordinary
        delete (protected entries are skipped), every entry is snapshotted
        before it is touched (``changes[].previous``) and the application is
        audited on the platform::

            verdicts = kb.judge_pairs([(a, b)])
            j = verdicts["judgements"][0]
            if j["proposal"]["kind"] == "merge":
                out = kb.apply_pair_proposal(verdicts["judgement_id"], j["a_id"], j["b_id"], j["proposal"],
                                             reason="reviewed, duplicate confirmed")
                out["status"]   # "applied" | "partial" | "failed" | "nothing_to_apply"

        Args:
            judgement_id: ``judgement_id`` of the judge call the proposal came from.
            a_id, b_id: The pair.
            proposal: ``{"kind", "rationale", "changes": [{"entry_id", "action", "content", "useful_for"}]}``.
            reason, approved_by: Recorded on the audit row.
        """
        body: dict[str, Any] = {"judgement_id": judgement_id, "a_id": a_id, "b_id": b_id, "proposal": dict(proposal)}
        if reason is not None:
            body["reason"] = reason
        if approved_by is not None:
            body["approved_by"] = approved_by
        return self._http.post(self._path("/similar-pairs/apply"), json=body)

    # ── retrieval assertions ────────────────────────────────────

    def add_assertion(
        self,
        entry_id: str,
        query: str | dict[str, Any],
        *,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Add a retrieval assertion: a query that SHOULD return ``entry_id``.

        ``query`` is a string (matched against the ``content`` dimension) or a
        dict of dimensions (``content`` / ``useful_for`` / ``relevant_systems``
        / ``relevant_tasks``). The entry's baseline rank against live search is
        captured immediately, then re-checked by the eval over time.
        """
        body: dict[str, Any] = {"entry_id": entry_id, "query": query}
        if notes is not None:
            body["notes"] = notes
        return self._http.post(self._path("/assertions"), json=body)

    def list_assertions(
        self,
        *,
        entry_id: str | None = None,
        active_only: bool = True,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """List retrieval assertions for this KB (optionally one entry)."""
        params: dict[str, Any] = {
            "limit": limit,
            "offset": offset,
            "active_only": "true" if active_only else "false",
        }
        if entry_id is not None:
            params["entry_id"] = entry_id
        return self._http.get(self._path("/assertions"), params=params)

    def get_assertion(self, assertion_id: str) -> dict[str, Any]:
        """Get a single retrieval assertion by id."""
        return self._http.get(self._path(f"/assertions/{assertion_id}"))

    def delete_assertion(self, assertion_id: str) -> dict[str, Any]:
        """Deactivate a retrieval assertion (soft-delete; history preserved)."""
        return self._http.delete(self._path(f"/assertions/{assertion_id}"))

    # ── retrieval eval ──────────────────────────────────────────

    def run_retrieval_eval(self) -> dict[str, Any]:
        """Run the retrieval-assertion eval for this KB now (blocking).

        Re-scores every active assertion against live search and returns the
        run summary (hit@k, MRR, mean/median rank, per-verdict counts).
        """
        return self._http.post(self._path("/retrieval-eval/run"))

    def list_eval_runs(self, *, limit: int = 25) -> list[dict[str, Any]]:
        """List recent retrieval-eval runs for this KB (newest first)."""
        return self._http.get(self._path("/retrieval-eval/runs"), params={"limit": limit})

    def get_eval_run(self, run_id: str) -> dict[str, Any]:
        """Get one retrieval-eval run with its per-assertion rows."""
        return self._http.get(self._path(f"/retrieval-eval/runs/{run_id}"))

    # ── MCP integration ─────────────────────────────────────────

    # ── Playbooks ──────────────────────────────────────────────

    def list_playbooks(
        self,
        query: str | None = None,
        *,
        status: PlaybookStatus | Literal["all"] = "active",
        limit: int = 25,
        min_score: float = 0.0,
        genre: PlaybookGenre | None = None,
    ) -> PlaybookList:
        """List this bank's playbooks — distinct, named, ordered procedures.

        With ``query`` (describe the task at hand) the rows are ranked by
        cosine similarity of the query to each playbook's ``title`` +
        ``when_to_use`` and carry a ``score``; without it, newest-updated
        first. ``status="all"`` includes drafts and superseded playbooks.
        ``genre="procedure"`` lists agent playbooks only, ``genre="process"``
        the documented client processes only; omitted, both are listed.

        Example::

            hits = kb.list_playbooks("file kanban cards during the PM sweep")
            slug = hits["playbooks"][0]["slug"]
            playbook = kb.get_playbook(slug)      # every step, in order
        """
        return self._http.get(self._path("/playbooks"), params=_pb.list_params(query, status, limit, min_score, genre))

    def search_processes(
        self, query: str, *, mode: Literal["auto", "person", "how"] = "auto", limit: int = 10
    ) -> dict[str, Any]:
        """Reverse search over the documented business processes.

        A person or role (``"Jess"``, ``"the controller"``) returns every
        process they are part of with the steps that are theirs (``roles``:
        does / receives / mentioned); a situation (``"a delivery arrives
        warm"``) returns the whole flows that describe it, matching steps
        marked. ``mode="auto"`` picks person when every word of the query
        names someone in the processes. Each result carries the full
        ``steps`` list, the ``chain`` of people it passes through and the
        ``matched_positions``.
        """
        return self._http.get(self._path("/process-search"), params={"q": query, "mode": mode, "limit": limit})

    def get_playbook_stats(self, *, genre: PlaybookGenre | None = None) -> PlaybookStats:
        """Playbook counts by status (``active`` / ``draft`` / ``superseded``),
        optionally for one ``genre`` only."""
        return self._http.get(self._path("/playbook-stats"), params=_pb.stats_params(genre))

    def get_playbook(
        self,
        slug: str,
        *,
        include_linked_entries: bool = True,
        include_step_knowledge: bool = False,
        related_top_k: int | None = None,
        related_banks: list[str] | None = None,
        related_full: bool = False,
        step_knowledge_budget_chars: int | None = None,
        step_knowledge_entry_chars: int | None = None,
        step_knowledge_max_entries: int | None = None,
    ) -> Playbook:
        """One playbook by slug: every step in order, linked entries inlined.

        ``include_step_knowledge`` adds ``step_knowledge`` (keyed by step key,
        else position): per step the entry it cites, the learnings tied to it
        (edges and ``metadata.applies_at``) with full text and a breadcrumb, and
        ``related_top_k`` semantic matches on the step text per bank (the
        playbook's own bank plus ``related_banks``), summaries only unless
        ``related_full``. Bound the block with ``step_knowledge_budget_chars``
        (the whole block, serialised characters), ``step_knowledge_entry_chars``
        (each body cut to that length, 0 = handles only) and
        ``step_knowledge_max_entries`` (per step); needs a platform image of
        1.16.0 or later. ``knowledge`` says how it was assembled and which
        bodies the size cap dropped (kb-platform >= 1.11.0).
        """
        return self._http.get(
            self._path(f"/playbooks/{slug}"),
            params=_pb.detail_params(
                include_linked_entries,
                include_step_knowledge=include_step_knowledge,
                related_top_k=related_top_k,
                related_banks=related_banks,
                related_full=related_full,
                step_knowledge_budget_chars=step_knowledge_budget_chars,
                step_knowledge_entry_chars=step_knowledge_entry_chars,
                step_knowledge_max_entries=step_knowledge_max_entries,
            ),
        )

    def upsert_playbook(
        self,
        slug: str,
        *,
        title: str | None = None,
        when_to_use: str | None = None,
        steps: list[PlaybookStepInput] | list[dict[str, Any]] | None = None,
        summary: str | None = None,
        status: PlaybookStatus | None = None,
        supersedes_slug: str | None = None,
        metadata: dict[str, Any] | None = None,
        change_note: str = "",
        changed_by: str | None = None,
        force: bool = False,
        genre: PlaybookGenre | None = None,
        metadata_merge: dict[str, Any] | None = None,
        expected_version: int | None = None,
        base_version: int | None = None,
        merge: bool = False,
        patch_steps: list[PlaybookStepPatch] | list[dict[str, Any]] | None = None,
    ) -> PlaybookWriteResult:
        """Create or update the playbook at ``slug`` (versioned).

        ``when_to_use`` is what matching runs on — phrase it the way an agent
        would describe its task. ``title``, ``when_to_use`` and ``summary`` are
        needed to create (``summary`` defaults to empty); left as ``None`` on an
        existing playbook they are kept exactly as stored (the result lists
        them in ``header_kept``), so a step-only edit never resends or
        overwrites the header. ``summary=""`` clears the summary. A create
        without ``title`` or ``when_to_use`` raises an ``APIError`` with code
        ``header_required``. ``steps``, when given, are replaced wholesale;
        positions come from list order. Left as ``None`` on an existing
        playbook they are kept exactly as stored (a metadata- or header-only
        edit; the result says ``steps_kept``), and a create without them
        raises an ``APIError`` with code ``steps_required``. To change one or
        a few steps of an existing playbook pass ``patch_steps`` instead:
        ``[{"key": ..., "title": ..., "body": ..., "body_replace": {"old":
        ..., "new": ...}, "kb_entry_ids": [...]}]`` sets only the given fields
        on the stored step with that key and carries every other step over
        (the result lists ``steps_patched``); an unknown key or a
        ``body_replace`` whose ``old`` does not occur exactly once raises an
        ``APIError`` with code ``step_patch_refused`` and writes nothing. Not
        with ``steps`` or ``merge``. ``status`` and
        ``metadata`` are preserve-on-absent too: left as ``None`` they keep the
        stored values on an existing playbook (a new one defaults to
        ``"active"`` / ``{}``); pass ``metadata={}`` to clear it. To change one key pass ``metadata_merge`` instead: the
        service sets the given keys on top of the stored metadata and deletes
        a key given as ``None`` (not together with ``metadata``). A
        ``metadata`` replace on an existing playbook keeps the reserved keys
        ``verdicts`` and ``derived_from`` unless you set them to ``None``; the
        result's ``metadata_kept`` names what was kept. Every write snapshots
        the full playbook into its version history.

        The bank keeps one playbook per task: a write that would NEWLY overlap
        another ACTIVE playbook raises :class:`PlaybookOverlapError` with the
        candidates. Editing a playbook whose sibling already overlapped it is
        not refused (the result lists it under ``existing_overlaps``). Pass
        ``supersedes_slug`` to retire the old one in the same write, or
        ``force=True`` when the tasks really are distinct.

        ``genre="process"`` writes business process flow DOCUMENTATION instead
        of an agent procedure: every non-end step then carries
        ``process={"actor": ..., "system": ..., "hands_to": ...}`` (the
        service refuses a step without an actor), ``when_to_use`` is what the
        flow is and what starts it, and the row can never be run. Omitted,
        the service keeps the stored genre (``procedure`` for a new row).

        Two writers on one playbook: pass ``expected_version=<the version you
        read>`` and the service refuses with
        :class:`PlaybookVersionConflictError` (``live_version``,
        ``changed_keys``) instead of overwriting a newer version; ``force``
        never bypasses it. Or pass ``base_version=<the version you read>,
        merge=True`` and the service three-way merges your steps onto the live
        ones under its row lock (step key is identity): a step changed on both
        sides raises :class:`PlaybookStepConflictError` (``conflicts``), a
        merge that changes nothing answers ``action="unchanged"`` without a
        write, and a real merge adds ``(merged onto vN)`` to ``change_note``
        and reports what happened under ``merge``. Header fields are written
        as given. Not both.
        """
        body = _pb.upsert_body(
            title=title, when_to_use=when_to_use, steps=steps, summary=summary, status=status,
            supersedes_slug=supersedes_slug, metadata=metadata, change_note=change_note, changed_by=changed_by,
            genre=genre, metadata_merge=metadata_merge, expected_version=expected_version,
            base_version=base_version, merge=merge, patch_steps=patch_steps,
        )
        return self._http.put(self._path(f"/playbooks/{slug}") + _qs(_pb.force_params(force)), json=body)

    def delete_playbook(
        self, slug: str, *, reason: str | None = None, changed_by: str | None = None
    ) -> dict[str, Any]:
        """Hard-delete a playbook. Its version snapshots are retained and a
        tombstone version carrying ``reason`` / ``changed_by`` is appended, so
        :meth:`list_playbook_versions` still shows what was removed and why."""
        return self._http.delete(self._path(f"/playbooks/{slug}") + _pb.qs(_pb.delete_params(reason, changed_by)))

    def list_playbook_versions(self, slug: str) -> list[PlaybookVersion]:
        """Version history for a playbook, newest first (full snapshots)."""
        return self._http.get(self._path(f"/playbooks/{slug}/versions"))

    def playbook_diff(self, slug: str, from_version: int, to_version: int | None = None) -> PlaybookDiff:
        """What changed between two versions of one playbook: header fields,
        steps added / removed / changed (matched by key, per-field before and
        after) and moved. ``to_version`` defaults to the newest version. Show
        it to an approver, or read it after a
        :class:`PlaybookVersionConflictError` to see what moved."""
        return self._http.get(self._path(f"/playbooks/{slug}/diff"), params=_pb.diff_params(from_version, to_version))

    # ── playbook runs ────────────────────────────────────────────────────

    def start_playbook_run(
        self,
        slug: str,
        *,
        subject: str | None = None,
        started_by: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> PlaybookRun:
        """Start a run of the playbook at ``slug`` on a ``subject`` (a well, a
        ticket, a card). The run pins the playbook version it started on and
        returns the first step with the transitions it may take::

            run = kb.start_playbook_run("dec-gas-well-review", subject="well 7")
            run["current_step"]["transitions"]   # what the agent may do next
        """
        body = _pb.start_run_body(subject, started_by, metadata)
        return self._http.post(self._path(f"/playbooks/{slug}/runs"), json=body)

    def advance_playbook_run(
        self,
        run_id: str,
        observation: str,
        *,
        next_key: str | None = None,
        reason: str | None = None,
        verdict: str | None = None,
        evidence: dict[str, Any] | None = None,
        abandon: bool = False,
        abandon_reason: str | None = None,
        changed_by: str | None = None,
    ) -> PlaybookRun:
        """Record ``observation`` on the current step and move along a legal
        transition. A linear step needs no ``next_key``; a decision step needs
        one; an end step (or the last linear step) completes the run.
        ``abandon=True`` ends the run without finishing it. ``verdict`` (a short
        result such as ``pass`` / ``flagged``) and ``evidence`` (a JSON object:
        tools called, data references, figures) are stored on the trail row.

        An illegal move raises :class:`PlaybookRunError` with ``code`` in
        ``illegal_transition`` / ``loop_limit`` / ``run_not_running`` /
        ``ambiguous_next`` and ``legal`` listing the transitions allowed now.
        """
        body = _pb.advance_run_body(observation, next_key, reason, abandon, abandon_reason, changed_by, verdict, evidence)
        return self._http.post(self._path(f"/playbook-runs/{run_id}/advance"), json=body)

    def get_playbook_run(self, run_id: str) -> PlaybookRun:
        """A run: state, current step with its legal transitions, full trail."""
        return self._http.get(self._path(f"/playbook-runs/{run_id}"))

    def list_playbook_runs(
        self,
        slug: str | None = None,
        *,
        state: RunState | Literal["all"] | None = None,
        subject: str | None = None,
        limit: int = 25,
    ) -> RunList:
        """Runs, newest first (``state`` defaults to all). With ``slug``: one
        playbook's runs. Without it: runs across the bank's playbooks, usually
        with ``subject`` (every run on one well, ticket or request)."""
        return self._http.get(self._path(_pb.run_list_path(slug)), params=_pb.run_list_params(state, subject, limit))

    def get_mcp_config(self) -> dict[str, Any]:
        """Get the ``.mcp.json`` snippet for this KB."""
        return self._http.get(self._path("/mcp-config"))

    def get_mcp_tools(self) -> dict[str, Any]:
        """Get MCP tool definitions generated for this KB's schema."""
        return self._http.get(self._path("/mcp-tools"))

    def get_mcp_server_definition(self) -> MCPServerDefinition:
        """Get the MCP server definition for agent injection.

        Returns the MCP URL, server name, ``kb_id`` / ``kb_name``, and
        ``available_tools`` — exactly the tools the bank's MCP server serves
        on ``tools/list`` (KB tools plus playbook tools, minus whatever the
        server's own read-only / allow / block config hides). The
        ``description`` field is the KB's own description (falling back to its
        name if unset) — the same text agents receive as
        ``initialize.instructions``. Change it in place with :meth:`update`.

        Use your KB API key as the Bearer token for MCP requests,
        or generate a PAT via :meth:`generate_pat`.

        Example::

            mcp_def = kb.get_mcp_server_definition()
            # Use your API key directly:
            # {
            #   "type": "http",
            #   "url": mcp_def["url"],
            #   "headers": {"Authorization": f"Bearer {api_key}"}
            # }
        """
        return self._http.post(self._path("/mcp-server-definition"))

    def generate_pat(self, token_name: str = "SDK Token") -> dict:
        """Generate a Personal Access Token for this KB's MCP server.

        Creates a PAT for MCP authentication. The token expires 90 days
        after it is made: call this again before ``expires_at`` to get the
        next one. Requires ``admin`` scope on your API key.

        Args:
            token_name: Human-readable label for the token.

        Returns:
            Dict with ``token``, ``server_url``, ``token_name``,
            ``expires_at`` (UTC, ISO 8601), ``expires_in_days`` and ``note``.
        """
        return self._http.post(
            self._path("/generate-pat"),
            json={"token_name": token_name},
        )

    # ── deduplication events ───────────────────────────────────

    def list_events(
        self,
        *,
        action: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> DeduplicationEventList:
        """List deduplication events for this KB.

        Args:
            action: Optional filter — ``"new"``, ``"redundant"``,
                ``"update"``, ``"conflict"``, or ``"error"``.
            limit: Max events to return (max 200).
            offset: Pagination offset.

        Returns:
            Dict with ``events``, ``total``, ``action_counts``, etc.
        """
        params: dict[str, str | int] = {"limit": limit, "offset": offset}
        if action is not None:
            params["action"] = action
        return self._http.get(self._path("/events"), params=params)

    def get_event(self, event_id: str) -> DeduplicationEvent:
        """Get full details of a specific deduplication event.

        Args:
            event_id: Event UUID.

        Returns:
            Full event dict with reasoning, merged content, etc.
        """
        return self._http.get(self._path(f"/events/{event_id}"))

    # ── entry event logs ───────────────────────────────────────

    def list_event_logs(
        self,
        *,
        event_type: str | None = None,
        entry_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> EntryEventLogList:
        """List entry processing event logs for this KB.

        Args:
            event_type: Optional filter — ``"lifecycle"``, ``"hash_check"``,
                ``"dedup"``, or ``"action"``.
            entry_id: Optional pending entry UUID to filter by.
            limit: Max logs to return (max 200).
            offset: Pagination offset.

        Returns:
            Dict with ``logs``, ``total``, pagination info.
        """
        params: dict[str, str | int] = {"limit": limit, "offset": offset}
        if event_type is not None:
            params["event_type"] = event_type
        if entry_id is not None:
            params["entry_id"] = entry_id
        return self._http.get(self._path("/event-logs"), params=params)

    # ── stats / history ─────────────────────────────────────────

    def get_stats(self) -> dict[str, Any]:
        """Get performance statistics."""
        return self._http.get(self._path("/stats"))

    def list_recent_queries(self, *, limit: int = 50) -> RecentQueryList:
        """The most recent searches run against this bank, newest first.

        Every semantic query — from agents' MCP tools, the SDK, or the explorer
        — is logged with its duration, result count, filters and source.

        Args:
            limit: Max queries to return (default 50, max 200).

        Returns:
            Dict with ``queries`` (list of :class:`RecentQuery`) and ``limit``.
        """
        return self._http.get(self._path("/queries"), params={"limit": limit})

    # ── dunder ──────────────────────────────────────────────────

    def __repr__(self) -> str:
        return f"KnowledgeBank(id={self.id!r}, name={self.name!r})"

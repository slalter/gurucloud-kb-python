"""Type definitions for the GuruCloud KB SDK.

All types use TypedDict for zero-dependency, static-typing-friendly contracts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional, TypedDict


# ── Enumerated value types (self-documenting) ───────────────────


DimensionType = Literal["single", "multi", "text_only"]
"""How a dimension is stored and searched.

- ``"single"``    — one embedding per entry (e.g. ``content``, ``useful_for``).
- ``"multi"``     — many values per entry, each embedded, aggregated at search
  time (e.g. ``relevant_systems = ["flask", "jwt"]``). Matches ANY value.
- ``"text_only"`` — stored (in entry metadata) but NOT embedded; used for
  non-semantic **exact-match** filtering of IDs / tags / enums. Supplying a
  ``text_only`` dimension in a search applies an exact-match filter
  (equivalent to a ``metadata_filters`` entry) rather than semantic ranking,
  so it never contributes to the score. A search must therefore include at
  least one ``single``/``multi`` dimension as well; a search of only
  ``text_only`` dimensions is rejected. Set ``searchable=False`` to store the
  value without exposing it as a search filter.
"""

Aggregation = Literal["max", "avg", "min", "top_k_avg", "sum", "count"]
"""How multiple matches inside one MULTI dimension collapse to a single
dimension score. ``"top_k_avg"`` averages the best ``top_k`` matches."""

CombinationMode = Literal[
    "weighted_sum", "weighted_product", "max", "min", "custom"
]
"""How per-dimension scores combine into the final ranking score.
``"custom"`` requires a ``custom_formula`` SQL expression that references
each dimension's score as ``<dimension_name>_score``."""


# ── Knowledge Bank ──────────────────────────────────────────────


class _KBInfoBase(TypedDict):
    """Fields always present on a Knowledge Bank."""

    kb_id: str


class KBInfo(_KBInfoBase, total=False):
    """Knowledge Bank metadata returned by the API."""

    name: str
    description: str
    entry_count: int
    total_queries: int
    embedding_model: str
    embedding_dimensions: int
    created_at: str | None
    last_accessed_at: str | None
    is_active: bool
    mcp_url: str
    mcp_config: dict[str, Any]
    explore_url: str
    # list_kbs() only: "owner" for your own banks, "granted" for banks another
    # user owns that you may use through an MCP-server access grant.
    access: str


# ── Dimension Schema ────────────────────────────────────────────


class DimensionConfig(TypedDict, total=False):
    """Configuration for a single search dimension."""

    name: str
    display_name: str
    description: str
    dimension_type: DimensionType
    required: bool
    default_weight: float
    aggregation: Aggregation
    top_k: int
    max_items: int
    searchable: bool


class CategoryConfig(TypedDict, total=False):
    """Configuration for a category (e.g. examples, gotchas)."""

    tag: str
    display_name: str
    description: str
    default_count: int
    requires_proof: bool
    proof_field: str
    context_field: str


class DimensionSchema(TypedDict, total=False):
    """Full dimension schema for a Knowledge Bank."""

    version: int
    dimensions: list[DimensionConfig]
    categories: list[CategoryConfig]
    combination_mode: CombinationMode
    allow_updates: bool
    """Dedup policy. When ``False`` the KB never UPDATE/CONFLICT-merges — the
    dedup verdict is downgraded to ``new`` so the KB only accumulates (true
    duplicates are still skipped via ``redundant``). Defaults to ``True``."""
    mcp_response_fields: list[str]
    """Per-KB allowlist of EXTRA keys the MCP tools (``query_knowledge_bank``,
    ``narrate``) return on each result, beyond the always-present ``id`` +
    ``content``. ``None``/empty (the default) returns ``id`` + ``content`` only.
    Allowed values: the standard result fields (``useful_for``,
    ``relevant_systems``, ``relevant_tasks``, ``relevant_file_paths``,
    ``source``, ``metadata``, ``combined_score``, ``dimension_scores``,
    ``similarity``, ``dimension_similarities``, ``created_at``,
    ``updated_at``) plus the KB's own dimension names. Only affects the MCP
    response shape; the REST API and stored data are unchanged."""
    edge_relations: list[EdgeRelationConfig]
    """The edge relations this bank declares beyond the built-ins (see
    ``kb.set_edge_relations``)."""
    edge_relations_replace_defaults: bool
    """When ``True`` the declared ``edge_relations`` are the bank's whole
    vocabulary (the system relations ``see_also`` and ``cites`` must then be
    declared)."""


class SchemaWarning(TypedDict, total=False):
    """Warning returned by schema validation."""

    code: str
    level: str  # "info" | "warning" | "error"
    message: str
    suggestion: str
    affected_dimensions: list[str]


# ── Entries ─────────────────────────────────────────────────────


class EntryUpdate(TypedDict, total=False):
    """Body of an in-place entry update, keyed by the server's field names.

    Built for you by ``kb.update_entry(entry_id, content=..., metadata=...)``;
    pass it directly as ``updates`` only when you already speak the server's
    vocabulary. Any other key is refused (``ValueError`` client-side, 400
    ``unknown_field`` / ``validation_error`` server-side).
    """

    update_content: str
    """Replace the entry's primary text (``content`` on the default schema,
    the schema's primary dimension on a custom one); re-embedded."""
    update_useful_for: str
    """Replace ``useful_for``; re-embedded where the schema defines it."""
    update_metadata: dict[str, Any]
    """Shallow-merge into the stored metadata (new keys win, others kept)."""
    replace_systems: list[str]
    replace_tasks: list[str]
    add_systems: list[str]
    remove_systems: list[str]
    add_tasks: list[str]
    remove_tasks: list[str]
    update_dimensions: dict[str, str | list[str]]
    """Replace any of a custom-schema bank's own dimensions, keyed by name: a
    string for a single dimension, a list for a multi one (replaces the whole
    list). Cannot be combined with ``add_*`` / ``remove_*``."""
    expected_updated_at: str
    """Stale-edit precondition: the ``updated_at`` (ISO-8601) you read. A
    mismatch with the live entry is a 412 ``stale_edit`` and nothing is
    written. Not a change on its own."""
    expected_content_sha256: str
    """Stale-edit precondition: SHA-256 hex digest of the ``content`` you read."""


class EntryInput(TypedDict, total=False):
    """Input for adding a KB entry."""

    dimensions: dict[str, str | list[str]]
    metadata: dict[str, Any]
    source: str
    relevant_file_paths: list[str]
    event_at: str
    """When the underlying event/observation occurred (e.g. an email's sent
    date), as an ISO-8601 UTC string — distinct from the ingest timestamp.
    Enables event-time range filtering via ``event_after`` / ``event_before``
    at search time. Stored as naive UTC server-side; ``created_at`` remains the
    honest ingest time."""


class EntryResult(TypedDict, total=False):
    """A KB entry returned by the API."""

    id: str
    content: str
    useful_for: str
    relevant_systems: list[str]
    relevant_tasks: list[str]
    relevant_file_paths: list[str]
    # Values of every non-default embedded dimension in the KB's schema,
    # keyed by dimension name (SINGLE → str, MULTI → list[str]). Empty for
    # default-schema KBs; TEXT_ONLY dimension values live in ``metadata``.
    dimensions: dict[str, str | list[str]]
    metadata: dict[str, Any]
    source: str
    # Relative ranking score in [0, 1]: weighted (1+cos)/2 dimension scores
    # plus a lexical boost, clamped at 1.0. The top hit often reads 1.0 and
    # values are not comparable across queries: never a similarity test.
    combined_score: float
    # Absolute similarity in [-1, 1]: weight-averaged cosine over the dense
    # dimensions the entry matched; comparable across queries.
    similarity: float
    dimension_similarities: dict[str, float]  # cosine per matched dimension
    dimension_scores: dict[str, float]  # raw (1+cos)/2 per searched dimension
    created_at: str
    updated_at: str
    event_at: str  # caller-supplied event time (ISO-8601), null when unset
    # Connected entries folded into this result by ``search(collapse=...)``;
    # absent / empty on a plain search or an entry fetch.
    related: list["RelatedPointer"]
    related_truncated: int  # pointers beyond ``max_related`` that were not listed


class RelatedPointer(TypedDict, total=False):
    """A connected entry folded into a search result's representative."""

    id: str
    relation: str  # edge type on the last hop from the representative (or "connected")
    direction: str  # "outgoing" (representative/via -> this entry) or "incoming"
    via: str | None  # the previous node when the entry is not a direct neighbour
    text: str  # what the pointer says about the entry (useful_for by default; see collapse pointer_text)
    score: float
    kind: str  # "folded" (was in the pool, folded into this result) or "neighbor" (one hop off the results)
    note: str | None  # the edge's note: how the pointed-at entry pertains to this one


# Search results have the same shape as entries (with scores populated)
SearchResult = EntryResult


# ── Metadata facets ─────────────────────────────────────────────


FacetValueType = Literal["string", "number", "boolean"]


class MetadataFacetValue(TypedDict, total=False):
    """One observed value of a metadata key (``kb.metadata_facets()``)."""

    value: str  # the value as text
    type: FacetValueType  # rebuild the typed JSON value with this for a filter
    count: int  # entries carrying this value
    in_list: bool  # the value was an element of a list; filter with {key: [value]}
    # Only with rollup_date_field, and only when an entry with this value has a date:
    latest: str  # newest rollup date among the entries with this value (ISO-8601, UTC)
    earliest: str  # oldest such date


class MetadataFacet(TypedDict, total=False):
    """One ``metadata`` key as the bank's entries carry it."""

    key: str
    entry_count: int  # entries that carry the key at all
    distinct_count: int  # distinct scalar values (list elements counted individually)
    has_list_values: bool
    has_object_values: bool  # object values are listed as keys only (not filterable)
    values: list[MetadataFacetValue]  # most common first, capped by max_values


class SourceFacet(TypedDict, total=False):
    """The ``source`` column as a facet (entries with no source are not counted)."""

    entry_count: int
    distinct_count: int
    values: list[MetadataFacetValue]


class DimensionFacet(TypedDict, total=False):
    """One list-valued (MULTI) schema dimension as a facet
    (``kb.metadata_facets(include_dimensions=True)``)."""

    name: str
    entry_count: int  # entries (within the filters) carrying at least one value
    distinct_count: int  # distinct values; page with values_offset
    values: list[MetadataFacetValue]


class MetadataFacets(TypedDict, total=False):
    """``kb.metadata_facets()`` response."""

    total_entries: int  # entries counted: the filtered total when filters are set
    max_values: int  # the page size actually applied (after the server's clamp)
    values_offset: int
    facets: list[MetadataFacet]
    source: SourceFacet
    dimensions: list[DimensionFacet]  # empty unless include_dimensions
    truncated_keys: bool  # the bank has more keys than max_keys
    rollup_date_field: str  # echoed when a rollup was asked for


# ── Search ──────────────────────────────────────────────────────


class DimensionQuery(TypedDict, total=False):
    """Query parameters for a single search dimension.

    ``query_text`` is the text embedded and compared (cosine) against this
    dimension's vectors — this is the field the API requires, **not**
    ``query``. ``weight`` scales this dimension's contribution to the
    combined score (falls back to the dimension's schema weight when
    omitted). The remaining fields override the dimension's defaults for
    this one query.
    """

    query_text: str
    weight: float
    aggregation: Aggregation
    top_k: int
    min_threshold: float


class LexicalOptions(TypedDict, total=False):
    """Opt-in lexical (full-text) arm for :class:`SearchRequest`.

    Rare tokens from the dimension query texts are phrase-matched against
    entry content and an IDF-weighted lexical score is ADDED to the combined
    score (``boost`` per full match), so a query naming an exact identifier
    surfaces the entry that literally contains it. Pass ``{}`` for the
    service defaults; omit the key entirely for purely dense retrieval.
    """

    boost: float
    max_df_ratio: float
    max_tokens: int
    query_text: str


class CategoryFilter(TypedDict, total=False):
    """Bucket results by a metadata tag, each with its own cap/threshold."""

    tag: str
    max_results: int
    min_score: float


class SearchRequest(TypedDict, total=False):
    """Multi-dimensional weighted semantic search request.

    Map each dimension name to a :class:`DimensionQuery`; their scores are
    combined per ``combination_mode`` using each dimension's ``weight``.
    ``metadata_filters`` is an exact JSONB-containment filter on entry
    metadata (e.g. ``{"status": "resolved"}``) — note the field name is
    ``metadata_filters``, not ``filters``.

    The ``created_after`` / ``created_before`` / ``updated_after`` /
    ``updated_before`` keys add a **hard time-window filter** on entry
    timestamps (UTC). ``event_after`` / ``event_before`` filter on the
    caller-supplied ``event_at`` (when the event/observation occurred) instead
    of the ingest time. ``metadata_date_field`` + ``metadata_date_after`` /
    ``metadata_date_before`` range on an ISO-8601 timestamp you keep under
    that metadata key (or dotted path), for a backfilled corpus whose
    ``created_at`` is only the import date. Each bound accepts an ISO-8601
    string or a ``datetime`` (serialized for you) and removes out-of-window
    rows without affecting the ranking.

    Example::

        {
            "dimensions": {
                "content": {"query_text": "login loops", "weight": 2.0},
                "products": {"query_text": "mobile app", "weight": 0.5},
            },
            "combination_mode": "weighted_sum",
            "metadata_filters": {"status": "resolved"},
            "created_after": "2026-05-01T00:00:00Z",
            "k": 10,
            "threshold": 0.35,
        }
    """

    dimensions: dict[str, DimensionQuery]
    k: int
    threshold: float
    """Minimum RAW combined score: a relative ranking cutoff, not a similarity."""
    min_similarity: float
    """Absolute cosine cutoff (-1..1) on each result's ``similarity``, applied
    after ranking (a query can return fewer than ``k``). Use this, not
    ``threshold``, for near-duplicate tests."""
    combination_mode: CombinationMode
    custom_formula: str
    metadata_filters: dict[str, Any]
    category_filters: list[CategoryFilter]
    created_after: str | datetime
    created_before: str | datetime
    updated_after: str | datetime
    updated_before: str | datetime
    event_after: str | datetime
    event_before: str | datetime
    metadata_date_field: str
    metadata_date_after: str | datetime
    metadata_date_before: str | datetime
    lexical: LexicalOptions
    query_source: str
    """Who is searching, recorded on the bank's query_performance row
    (``agent_query``, ``sdk_ask``, ...; at most 50 characters)."""


# ── Clustering ──────────────────────────────────────────────────


ClusterMethod = Literal["auto", "vector", "fuzzy"]
"""How to group a field's values. ``"auto"`` picks by field type: a SINGLE
embedding dimension → ``"vector"``; anything else → ``"fuzzy"``."""

ClusterAlgorithm = Literal["auto", "kmeans", "agglomerative", "hdbscan"]
"""Vector-clustering algorithm. ``"auto"`` → HDBSCAN when ``k`` is omitted,
else KMeans."""

ClusterOutlierStrategy = Literal["keep", "reassign", "subcluster"]
"""What to do with outlier/noise entries after vector clustering.
``"keep"`` leaves them uncategorized (default); ``"reassign"`` absorbs each
into its nearest cluster when it lies within that cluster's own spread;
``"subcluster"`` re-clusters the noise into new clusters flagged
``from_noise`` so no catch-all bucket remains."""

ClusterLabelSample = Literal["spread", "nearest"]
"""Which members of a vector cluster the LLM namer is shown when ``label=True``.
``"spread"`` (service default) samples from the centroid out toward the edge so
the name covers the whole cluster; ``"nearest"`` shows only the most central
members (the behaviour before 0.2.3)."""

ClusterMemberSample = Literal["nearest", "diverse"]
"""How a vector cluster's returned members are sampled past
``max_members_per_cluster``. ``"nearest"`` (default) returns the members
closest to the centroid; ``"diverse"`` returns the nearest-centroid anchor
plus greedy farthest-point picks so fringe sub-themes are represented."""


class ClusterMember(TypedDict, total=False):
    """One entry within a cluster."""

    id: str
    value: str | None  # the field value (fuzzy)
    content: str | None  # short content snippet (vector)
    distance: float | None  # distance to centroid (vector)


class ClusterGroup(TypedDict, total=False):
    """A single cluster of entries."""

    cluster_id: int
    size: int
    label: str | None
    description: str | None  # one sentence on what the cluster holds (label=True only)
    key: str | None  # representative value (fuzzy)
    keywords: list[str]
    representative_entry_ids: list[str]
    values: list[str]  # distinct values in the group (fuzzy)
    members: list[ClusterMember]
    from_noise: bool  # formed from former noise by outlier_strategy="subcluster"
    low_cohesion: bool  # mean member distance is an outlier vs peers (likely catch-all)
    mean_member_distance: float | None  # vector only; cohesion measure


class FieldClusterResult(TypedDict, total=False):
    """Clustering result for one field."""

    field: str
    method: ClusterMethod
    algorithm: ClusterAlgorithm | None  # vector only (resolved)
    similarity_threshold: float | None  # fuzzy only
    cluster_count: int
    clustered_count: int
    noise_count: int
    silhouette_score: float | None  # vector only
    clusters: list[ClusterGroup]


class ClusterScope(TypedDict, total=False):
    """Which entries were clustered."""

    source: str  # "all" | "filtered" (hard filters, no query) | "search"
    entry_count: int
    truncated: bool


class ClusteringResult(TypedDict, total=False):
    """Per-field clustering of a KB's entries (returned by :meth:`cluster`)."""

    kb_id: str | None
    scope: ClusterScope
    results: list[FieldClusterResult]


# ── MCP Server Definition ──────────────────────────────────────


# ── Similar pairs (beta) ────────────────────────────────────────


PairVerdict = Literal["duplicate", "conflicting", "related", "distinct"]
PairSuggestedAction = Literal["merge", "keep_both", "review_conflict", "delete_one"]
JudgeStatus = Literal["judged", "unconfigured", "timeout", "error"]


class PairEntry(TypedDict, total=False):
    """One side of a similar pair."""

    id: str
    content: str
    useful_for: str
    source: str | None
    metadata: dict[str, Any]
    created_at: str | None


ProposalKind = Literal["merge", "keep_separate", "trim_overlap", "cross_reference", "delete_one", "review_conflict"]
ChangeAction = Literal["update", "delete", "none"]


class ProposedEdit(TypedDict, total=False):
    """One minimal edit: replace the exact ``find`` passage with ``replace``;
    an empty ``find`` appends ``replace`` as a new paragraph."""

    find: str
    replace: str


class ProposedChange(TypedDict, total=False):
    """One entry a proposal would touch."""

    entry_id: str
    action: ChangeAction
    edits: list[ProposedEdit]  # the minimal edits the judge wrote (update)
    edits_apply_cleanly: bool  # False when an edit no longer matches the entry; then `content` is absent
    edit_errors: list[str]
    content: str | None  # the resulting full content, computed by the platform from the edits (update)
    useful_for: str | None  # full replacement useful_for (update), when it changes


class ProposedEdge(TypedDict, total=False):
    """A typed connection the judge proposes between the pair's two entries.
    ``edge_type`` is one of the bank's edge relations (built-ins plus any it
    declares); a symmetric relation is written both ways on apply."""

    from_entry_id: str
    to_entry_id: str
    edge_type: str
    note: str


class PairProposal(TypedDict, total=False):
    """The concrete change the judge proposes for a pair; a person approves it."""

    kind: ProposalKind
    rationale: str
    changes: list[ProposedChange]
    edges: list[ProposedEdge]  # typed connections to write between the pair (platform >= this release)


class PairJudgement(TypedDict, total=False):
    """What a model made of one pair (``kb.judge_pairs``)."""

    a_id: str
    b_id: str
    verdict: PairVerdict
    confidence: float  # 0-1
    reason: str
    suggested_action: PairSuggestedAction
    proposal: PairProposal | None  # present when judged with propose=True


ChangeStatus = Literal["applied", "skipped", "failed"]
ApplyStatus = Literal["applied", "partial", "failed", "nothing_to_apply"]


class AppliedChange(TypedDict, total=False):
    entry_id: str
    action: ChangeAction
    status: ChangeStatus
    error: str | None
    previous: dict[str, Any] | None  # the entry before the change, for recovery


class ApplyProposalResult(TypedDict, total=False):
    """``kb.apply_pair_proposal(...)`` response."""

    status: ApplyStatus
    kind: ProposalKind
    changes: list[AppliedChange]
    application_id: str | None  # audit row id on the platform
    connections_created: int  # typed edges written for the proposal's edges
    connection_errors: list[str]  # proposed edges that were not written, and why


class SimilarPair(TypedDict, total=False):
    a: PairEntry
    b: PairEntry
    similarity: float  # cosine, 0-1
    judgement: PairJudgement | None


class SimilarPairsStats(TypedDict, total=False):
    entries_scanned: int
    neighbors: int
    pairs_above_threshold: int
    truncated: bool  # more pairs cleared the threshold than `limit` returned
    duration_ms: float


class SimilarPairsResult(TypedDict, total=False):
    """``kb.similar_pairs(...)`` response."""

    kb_id: str
    field: str
    threshold: float
    pairs: list[SimilarPair]  # best first
    stats: SimilarPairsStats
    judge_models: dict[str, str]  # the platform's default judge model per speed ("fast" / "thorough")


class JudgePairsResult(TypedDict, total=False):
    """``kb.judge_pairs(...)`` response."""

    status: JudgeStatus
    judgements: list[PairJudgement]
    model: str | None
    credential_source: str | None
    duration_ms: float
    input_tokens: int
    output_tokens: int
    error: str | None
    judgement_id: str | None  # audit row id on the platform


class MCPServerAuth(TypedDict, total=False):
    """How to authenticate against a KB's MCP server.

    The definition is read-scoped: it never mints or returns a token. Use your
    KB API key (``kb_...``) as the Bearer token, or mint a 90-day PAT
    via ``generate_pat`` / ``generate_pat_for_server``.
    """

    type: str  # always "bearer"
    note: str


class MCPServerDefinition(TypedDict, total=False):
    """Everything needed to inject a KB's MCP server into an agent.

    Returned by ``get_mcp_server_definition``. This is read-scoped *connection
    metadata only* — it deliberately does NOT contain a ``token`` (or any OAuth
    discovery fields); PAT minting moved to the separate admin-scoped
    ``generate_pat`` endpoint. Authenticate via :attr:`auth`.
    """

    kb_id: str
    """The bank's id — the SDK's addressing key. Present so a consumer that
    addressed the bank by *name* gets the id back without a ``list_kbs()``
    sweep (hosted API of 2026-09-08+, platform image >= 1.2.1)."""
    kb_name: str
    """The bank's canonical name (also accepted wherever ``kb_id`` is)."""
    server_name: str
    type: str  # always "http"
    url: str
    description: str
    """The KB's own description (falls back to the KB name if unset) — the same
    text agents receive at the MCP handshake as ``initialize.instructions``. Set
    it in place via ``client.update_kb(kb_id, description=...)`` or
    ``kb.update(description=...)``."""
    auth: MCPServerAuth
    available_tools: list[str]
    """Exactly what the bank's MCP server serves on ``tools/list``: the KB
    tools (``query_knowledge_bank``, ``report_learning``, ``get_kb_entry``,
    ``edit_kb_entry``, ``delete_kb_entry``) plus the playbook tools
    (``list_playbooks``, ``get_playbook``, ``upsert_playbook``), minus anything
    the server's own read-only / allow / block configuration hides. A gateway
    can pass the definition through without hard-coding tool names."""


# ── API Keys ────────────────────────────────────────────────────


class APIKeyInfo(TypedDict, total=False):
    """API key metadata (key value is only returned at creation)."""

    id: str
    name: str
    key: str  # only present on creation
    key_prefix: str
    scopes: list[str]
    is_active: bool
    expires_at: str | None
    rate_limit_per_hour: int
    last_used_at: str | None
    total_requests: int
    created_at: str | None


# ── Batch Ingestion ─────────────────────────────────────────────


class BatchIngestResult(TypedDict, total=False):
    """Result of a batch entry ingestion.

    ``entry_ids`` is positional: one created entry id per input entry, with
    ``None`` at indexes whose entry errored. Servers older than the
    entry-id-returning API omit the key entirely.
    """

    ingested: int
    errors: list[dict[str, Any]]
    entry_ids: list[Optional[str]]


# ── Deduplication Events ───────────────────────────────────────


class DeduplicationEventSummary(TypedDict, total=False):
    """Summary of a deduplication event (list view)."""

    id: str
    kb_id: str
    source: str
    content_preview: str
    max_similarity_score: float
    llm_invoked: bool
    action: str  # "new" | "redundant" | "update" | "conflict" | "error"
    created_at: str | None


class DeduplicationEvent(TypedDict, total=False):
    """Full deduplication event details."""

    id: str
    kb_id: str
    source: str
    new_entry_content: str
    new_entry_useful_for: str
    new_entry_metadata: dict[str, Any] | None
    similar_entries: list[dict[str, Any]]
    max_similarity_score: float
    llm_invoked: bool
    action: str  # "new" | "redundant" | "update" | "conflict" | "error"
    reasoning: str | None
    merged_content: str | None
    merged_useful_for: str | None
    merged_additional_dimensions: dict[str, Any] | None
    execution_status: str | None
    execution_error: str | None
    result_entry_id: str | None
    target_entry_id: str | None
    deleted_entry_ids: list[str]
    content_hash: str | None
    created_at: str | None


class DeduplicationEventList(TypedDict, total=False):
    """Paginated list of deduplication events."""

    events: list[DeduplicationEventSummary]
    total: int
    limit: int
    offset: int
    action_counts: dict[str, int]


# ── Entry Event Logs ───────────────────────────────────────────


class EntryEventLog(TypedDict, total=False):
    """A single event in entry processing lifecycle."""

    id: str
    pending_entry_id: str | None
    kb_id: str
    result_entry_id: str | None
    event_type: str  # "lifecycle" | "hash_check" | "dedup" | "action"
    event_name: str
    success: bool | None
    duration_ms: int | None
    detail: str | None
    detail_json: dict[str, Any] | None
    error_message: str | None
    created_at: str | None


class EntryEventLogList(TypedDict, total=False):
    """Paginated list of entry event logs."""

    logs: list[EntryEventLog]
    total: int
    limit: int
    offset: int


class RecentQuery(TypedDict, total=False):
    """One logged search against the bank (newest first in a list)."""

    query_text: str
    duration_ms: float
    result_count: int
    filters_used: dict[str, Any]
    query_source: str | None  # e.g. "agent_query", "playbook_match", "explorer"
    created_at: str | None


class RecentQueryList(TypedDict, total=False):
    """``list_recent_queries()`` response."""

    queries: list[RecentQuery]
    limit: int


# ── Playbooks ──────────────────────────────────────────────────

PlaybookStatus = Literal["draft", "active", "superseded"]
"""Lifecycle of a playbook. Only ``active`` playbooks are matched and take
part in the overlap guard; ``superseded`` ones are kept for the audit trail."""


StepKind = Literal["action", "decision", "end"]
"""What a step is in the workflow graph: ``action`` (do, then continue; at most
one transition), ``decision`` (two or more conditional transitions) or ``end``."""


PlaybookGenre = Literal["procedure", "process"]
"""What a stored playbook row IS. ``procedure`` (the default) is the agent's own
ordered procedure, walkable as a run. ``process`` is business process flow
documentation: how the client's people and systems move one kind of order,
request or exception from trigger to outcome; it is read to understand and can
never be started as a run. Business banks serve processes through
``list_processes`` / ``get_process`` / ``document_process``."""


class ProcessStepDetail(TypedDict, total=False):
    """The documentation fields of one hand-off of a ``process``: who does it on
    the client side (``actor``, required on every non-end step), in which
    ``system`` or record, what it ``needs``, who it ``hands_to``, the known
    ``exceptions`` and the ``source`` (who told us, when). ``observed_as`` says
    where the step shows up in recorded work (``<product>:<screen>#<action>``
    bindings separated by ``;``) or ``unrecorded: <where>``."""

    actor: str
    system: str
    needs: str
    hands_to: str
    exceptions: str
    source: str
    observed_as: str


class StepTransition(TypedDict, total=False):
    """One outgoing edge of a step: go ``to`` that step key ``when`` the
    plain-language condition holds; ``limit`` caps a transition back to an
    earlier step."""

    to: str
    when: str
    limit: int


class PlaybookStepInput(TypedDict, total=False):
    """One ordered step as written by the caller (positions come from list order)."""

    title: str
    body: str
    kb_entry_id: str
    """Legacy single link; mirrors the first of ``kb_entry_ids``."""
    kb_entry_ids: list[str]
    """Entry ids whose facts this step relies on, in reading order (at most
    10); ``get_playbook`` lists them under ``linked_entries`` instead of
    duplicating the facts."""
    key: str
    """Stable id of the step inside the playbook (e.g. ``GAS-002``)."""
    kind: StepKind
    next: list[StepTransition]
    """Outgoing transitions; omitted on a linear step (it flows to the next position)."""
    process: ProcessStepDetail
    """Hand-off documentation; only on steps of a ``genre="process"`` row."""


class GraphEdge(TypedDict, total=False):
    """One edge of a playbook's workflow graph as returned by ``get_playbook``."""

    from_: str
    to: str
    when: str | None
    limit: int | None
    implicit: bool


class PlaybookGraph(TypedDict, total=False):
    """Start node and every edge of a branching playbook (``edges`` use the
    JSON key ``from``; read them as dicts)."""

    start: str
    edges: list[dict[str, Any]]
    branching: bool


class PlaybookStep(PlaybookStepInput, total=False):
    """A stored step: the input fields plus its 1-based ``position``."""

    position: int


class PlaybookSummary(TypedDict, total=False):
    """Compact index row returned by ``list_playbooks``."""

    id: str
    slug: str
    title: str
    when_to_use: str
    summary: str
    status: PlaybookStatus
    genre: PlaybookGenre
    version: int
    step_count: int
    updated_at: str | None
    score: float | None
    """Cosine similarity to the query when one was given, else ``None``."""


class PlaybookList(TypedDict, total=False):
    playbooks: list[PlaybookSummary]
    total_active: int
    query: str | None


class LinkedEntry(TypedDict, total=False):
    """A KB entry a step cites via ``kb_entry_ids``: ``brief`` always, the body
    (``content`` / ``useful_for``) when the read asked for
    ``linked_entries_detail="full"`` (the REST default)."""

    id: str
    brief: str | None
    content: str | None
    useful_for: str | None
    missing: bool


class StepKnowledgeEntry(TypedDict, total=False):
    """One entry shown under a step by ``get_playbook(include_step_knowledge=True)``."""

    id: str
    bank: str
    """Name of the Knowledge Bank the entry lives in."""
    bank_id: str
    relation: str
    """``kb_entry_id``, an edge type (``cites`` ...), ``applies_at`` or ``related``."""
    breadcrumb: str
    """``<playbook slug> > <step key or position> > <entry title>``."""
    how_linked: str
    content: str | None
    """Full text for ``linked`` / ``cited_by``; None on ``related`` unless ``related_full``, or when the size budget dropped it."""
    useful_for: str | None
    summary: str | None
    score: float | None
    note: str | None
    missing: bool
    excerpt: bool
    """True when ``content`` is the start of a longer body (``step_knowledge_entry_chars``)."""
    content_chars: int | None
    """Length of the whole body when it was cut or dropped."""


class StepKnowledge(TypedDict, total=False):
    """What the bank(s) know at one step, in three arms."""

    linked: list[StepKnowledgeEntry]
    cited_by: list[StepKnowledgeEntry]
    related: list[StepKnowledgeEntry]
    omitted_ids: list[str]
    """Entries the per-step limit or the size budget left out of this step."""
    shown_at: dict[str, str]
    """Entries tied to this step that the answer carries under another step: entry id -> that step."""


class PlaybookKnowledge(TypedDict, total=False):
    """How ``step_knowledge`` was assembled."""

    banks: list[str]
    related_top_k: int
    related_full: bool
    max_chars: int
    entry_max_chars: int | None
    max_entries_per_step: int | None
    chars: int
    truncated: bool
    truncated_ids: list[str]
    excerpted: int
    repeated: int
    omitted: int
    search_failures: list[str]


class Playbook(TypedDict, total=False):
    """The whole playbook — every step, in order."""

    id: str
    slug: str
    title: str
    when_to_use: str
    summary: str
    status: PlaybookStatus
    genre: PlaybookGenre
    """``procedure`` (a playbook) or ``process`` (documentation of the client's flow)."""
    version: int
    supersedes_id: str | None
    created_by: str | None
    metadata: dict[str, Any]
    created_at: str | None
    updated_at: str | None
    steps: list[PlaybookStep]
    linked_entries: list[LinkedEntry]
    graph: PlaybookGraph | None
    """Present on a branching playbook: start node and every edge."""
    step_knowledge: dict[str, StepKnowledge]
    """Per step (key, else position) when read with ``include_step_knowledge``."""
    knowledge: PlaybookKnowledge | None


class PlaybookOverlapCandidate(TypedDict, total=False):
    """Another active playbook that scores near the one being written."""

    id: str
    slug: str
    title: str
    when_to_use: str
    similarity: float
    prior_similarity: float | None
    """Score against the embedding the slug held before this write; None on a create."""
    already_overlapping: bool
    """True when the overlap predates this write (it never blocks an update)."""


class PlaybookMergeReport(TypedDict, total=False):
    """What a ``base_version`` merge did (on the write result)."""

    base_version: int
    live_version: int
    action: Literal["proposed", "merged", "unchanged"]
    """proposed: nothing changed upstream, your list was written as given; merged: disjoint edits combined; unchanged: nothing written."""
    touched_local: list[str]
    """Step keys you changed, added or removed against ``base_version``."""
    touched_upstream: list[str]
    removed_local: list[str]
    """Step keys at ``base_version`` that your ``steps`` omitted. ``steps`` is the complete
    list (a merge is not a patch), so these were deleted on a ``proposed`` or ``merged`` write."""


class PlaybookStepBodyReplace(TypedDict):
    old: str
    """Text in the stored body, copied exactly; must occur exactly once."""
    new: str


class PlaybookStepPatch(TypedDict, total=False):
    """One ``patch_steps`` item: a change to the stored step with this ``key``
    (``key`` is always required; the other fields are what to change)."""

    key: str
    title: str
    body: str
    body_replace: PlaybookStepBodyReplace
    kb_entry_ids: list[str]


class PlaybookWriteResult(TypedDict, total=False):
    action: Literal["created", "updated", "unchanged"]
    """``unchanged``: a ``base_version`` merge found nothing to write (no version bump)."""
    playbook: Playbook
    metadata_kept: list[str]
    """Reserved metadata keys (verdicts, derived_from) a replace omitted and the service kept."""
    existing_overlaps: list[PlaybookOverlapCandidate]
    """Active siblings that already overlapped this playbook before the write."""
    merge: PlaybookMergeReport | None
    """Present on a ``base_version`` merge write."""
    steps_kept: bool
    """True when the request omitted ``steps`` and the stored steps were carried into this version."""
    steps_patched: list[str]
    """Keys of the steps a ``patch_steps`` write changed (servers that support it)."""
    header_kept: list[Literal["title", "when_to_use", "summary"]]
    """Header fields the request omitted that were kept as stored (servers that support it)."""


class PlaybookFieldChange(TypedDict, total=False):
    before: Any
    after: Any


class PlaybookStepChange(TypedDict, total=False):
    key: str
    changes: dict[str, PlaybookFieldChange]


class PlaybookStepMove(TypedDict, total=False):
    key: str
    before: int
    after: int


class PlaybookDiff(TypedDict, total=False):
    """What changed between two versions of one playbook (``playbook_diff``)."""

    slug: str
    from_version: int
    to_version: int
    header: dict[str, PlaybookFieldChange]
    added: list[dict[str, Any]]
    removed: list[dict[str, Any]]
    changed: list[PlaybookStepChange]
    moved: list[PlaybookStepMove]
    unchanged: list[str]
    identical: bool


class PlaybookVersion(TypedDict, total=False):
    """One snapshot from the playbook's version history (newest first)."""

    version: int
    change_note: str
    changed_by: str | None
    created_at: str | None
    snapshot: dict[str, Any]


class PlaybookStats(TypedDict, total=False):
    active: int
    draft: int
    superseded: int


RunState = Literal["running", "completed", "abandoned"]
"""Lifecycle of a playbook run. ``running`` advances along legal transitions;
``completed`` and ``abandoned`` are terminal."""


RunAdvanceErrorCode = Literal[
    "illegal_transition", "loop_limit", "run_not_running", "ambiguous_next", "verdict_required", "invalid_verdict"
]
"""Why an advance was refused (``PlaybookRunError.code``)."""


class RunTransition(TypedDict, total=False):
    """A transition the current step may take now: ``to`` a step key (or
    position), ``when`` the condition holds; ``limit`` and ``taken`` show a
    bounded loop's budget; ``implicit`` marks the linear next-position edge."""

    to: str
    when: str | None
    limit: int | None
    taken: int
    implicit: bool


class RunStepView(TypedDict, total=False):
    """The run's current step with the transitions it may take."""

    key: str
    position: int
    kind: StepKind
    title: str
    body: str
    kb_entry_id: str | None
    kb_entry_ids: list[str]
    transitions: list[RunTransition]
    verdicts: list[str]


class RunStepRecord(TypedDict, total=False):
    """One row of the trail: what was observed on a step and where the run went."""

    seq: int
    step_key: str
    observation: str
    chosen_next: str | None
    reason: str | None
    verdict: str | None
    evidence: dict[str, Any] | None
    outcome: Literal["advanced", "completed", "abandoned"]
    changed_by: str | None
    created_at: str | None


class PlaybookRun(TypedDict, total=False):
    """A run of a playbook on a subject, pinned to the playbook version it started on."""

    id: str
    playbook_id: str
    slug: str
    version: int
    subject: str | None
    state: RunState
    current_key: str | None
    current_step: RunStepView | None
    started_by: str | None
    metadata: dict[str, Any]
    abandon_reason: str | None
    started_at: str | None
    updated_at: str | None
    completed_at: str | None
    trail: list[RunStepRecord]


class RunSummary(TypedDict, total=False):
    """Compact row returned by ``list_playbook_runs``."""

    id: str
    slug: str
    version: int
    subject: str | None
    state: RunState
    current_key: str | None
    steps_taken: int
    started_by: str | None
    started_at: str | None
    updated_at: str | None
    completed_at: str | None


class RunList(TypedDict, total=False):
    runs: list[RunSummary]
    total: int


class OverlapCandidate(TypedDict, total=False):
    """An existing active playbook that blocked an upsert."""

    id: str
    slug: str
    title: str
    when_to_use: str
    similarity: float


# ── Expanded search + client credentials (0.3.0) ────────────────


CredentialProvider = Literal["openai", "azure_openai"]
"""Model-provider API family a client credential belongs to. Both speak the
OpenAI-compatible chat API; ``"azure_openai"`` needs a ``base_url`` of the form
``https://<resource>.openai.azure.com/openai/v1`` and uses deployment names as
models."""

CredentialSource = Literal["bank", "owner", "platform", "env"]
"""Which credential paid for a model call: a bank-scoped credential of yours,
your owner-wide credential, the platform-wide credential (self-hosted), or the
platform's own environment key (``env`` — the platform paid)."""

ExpansionSpeed = Literal["fast", "thorough"]
"""Expanded-search preset. ``"fast"`` (default): the platform's fast model,
no reasoning, 2.5 s limit (about 0.8 s typical). ``"thorough"``: the cheap
model with low reasoning, 6 s limit (about 3 s typical). Quality measured
equal within noise on the platform's truth set."""

ReasoningEffort = Literal["none", "minimal", "low", "medium", "high"]

ExpansionStatus = Literal[
    "expanded", "cached", "empty", "disabled", "unconfigured", "timeout", "error"
]
"""What the expansion step did. Everything but ``expanded`` / ``cached``
means the results came from the raw single-dimension search:
``empty`` (the model found nothing to add), ``disabled`` (``expand=False``),
``unconfigured`` (no credential and no platform key), ``timeout``, ``error``."""


class ClientCredentialInfo(TypedDict, total=False):
    """A stored client credential — never carries the key itself."""

    id: str
    owner_scope: str
    kb_id: str | None
    provider: CredentialProvider
    label: str | None
    base_url: str | None
    default_model: str | None
    key_fingerprint: str  # sha256 prefix of the key: "is this the key I think it is"
    key_hint: str  # "...abcd" — last four characters
    created_at: str
    updated_at: str
    last_used_at: str | None


class CredentialStoreStatus(TypedDict, total=False):
    """``client.credentials.status()``."""

    configured: bool
    key_fingerprint: str | None


class ExpansionInfo(TypedDict, total=False):
    """How the model expanded one search (``ExpandedSearchResult["expansion"]``)."""

    status: ExpansionStatus
    speed: ExpansionSpeed | None
    model: str | None
    reasoning_effort: str | None  # the reasoning value actually sent, if any
    credential_source: CredentialSource | None
    dimensions: dict[str, str]  # dimension name -> text the model searched there
    descriptors: list[str]
    content_query: str  # the text searched in the primary content dimension
    content_dimension: str
    duration_ms: float
    input_tokens: int
    output_tokens: int
    error: str | None
    expansion_id: str | None  # audit row id on the platform


class ExpandedSearchResult(TypedDict, total=False):
    """``kb.search_expanded(...)`` response."""

    results: list[SearchResult]
    expansion: ExpansionInfo
    search_request: dict[str, Any]  # the effective multi-dimensional request that ran


# ── Entry connections (knowledge graph) ─────────────────────────


BuiltinEdgeType = Literal[
    "cites", "see_also", "part_of", "supersedes", "split_from", "derived_from",
    "corrects", "clarifies", "conflicts_with", "precedes", "requires", "produces", "owned_by",
]
"""The relations every bank speaks."""

BUILTIN_EDGE_TYPES: tuple[str, ...] = (
    "cites", "see_also", "part_of", "supersedes", "split_from", "derived_from",
    "corrects", "clarifies", "conflicts_with", "precedes", "requires", "produces", "owned_by",
)

EdgeType = str
"""A relation between two entries (``kb.connect(...)``): one of
``BUILTIN_EDGE_TYPES`` or a relation the bank declared with
``kb.set_edge_relations``; ``kb.edge_relations()`` lists the bank's effective
vocabulary. A relation the bank does not hold is refused with
``unknown_edge_type`` (HTTP 400) naming the allowed ones."""


class EdgeRelationConfig(TypedDict, total=False):
    """One relation a bank declares (``kb.set_edge_relations([...])``)."""

    name: str  # slug: lowercase letters, digits, underscores, 2-32 chars (required)
    description: str  # how it reads from the from-side; shown to agents in tool descriptions
    transitive: bool  # A -r-> B -r-> C implies A -r-> C (bridging a deleted entry keeps the type)
    symmetric: bool  # reads the same from both ends
    representative: Literal["from", "to"] | None  # which end stands for a connected group when search collapses
    inverse: str  # how it reads from the to-side ("is blocked by")
    coined_by: str | None  # set when an agent coined it (kb.propose_edge_relation)
    coined_at: str | None  # UTC ISO-8601


class EdgeRelation(EdgeRelationConfig, total=False):
    """One relation of a bank's effective vocabulary (``kb.edge_relations()``)."""

    origin: Literal["builtin", "declared", "coined"]
    system: bool  # written by the service itself (bridging, backfill, approved similar pairs)


class EdgeTypeSample(TypedDict, total=False):
    """The newest connection of a relation, with what each end says."""

    edge: dict[str, Any]
    from_end: dict[str, Any] | None
    to_end: dict[str, Any] | None


class EdgeTypeRow(EdgeRelation, total=False):
    """One relation in ``kb.edge_types()``."""

    edge_count: int
    sample: EdgeTypeSample | None


class EdgeTypes(TypedDict, total=False):
    """``kb.edge_types()``: the vocabulary joined to the stored connections."""

    open: bool  # agents may coin relations in this bank
    total_edges: int
    relations: list[EdgeTypeRow]
    undeclared: dict[str, int]  # stored relations the vocabulary no longer declares


class EdgeRelationProposal(TypedDict, total=False):
    """``kb.propose_edge_relation(...)``: what happened and the relation to use."""

    status: Literal["added", "exists", "use_existing"]
    use: str  # the relation name to connect with
    reversed: bool  # with use_existing: connect with from and to swapped
    relation: EdgeRelation
    judged: bool  # False when it was added without a duplicate check
    message: str
    judgement: dict[str, Any] | None
    event_id: str | None  # None on a dry run
    dry_run: bool  # True: ``status`` is what would happen, nothing was written
    would_refuse: Literal["edge_relations_closed"] | None  # on a dry run: the error a real call would answer


class EdgeRelationEvent(TypedDict, total=False):
    """One row of the vocabulary's audit trail (``kb.edge_relation_events()``)."""

    id: str
    action: str  # added | use_existing | exists | refused_closed | opened | closed | merged | retired
    relation: str | None
    resolved_relation: str | None
    actor: str | None
    reason: str | None
    payload: dict[str, Any]
    created_at: str | None


class EdgeRelationMerge(TypedDict, total=False):
    """``kb.merge_edge_relation(...)``: what folding one relation into another did."""

    relation: str  # the relation that was merged away
    into: str  # the relation its connections now carry
    swap_ends: bool
    dry_run: bool  # True: these are the counts of what would happen, nothing changed
    edges: int  # connections that carried ``relation``
    retyped: int
    duplicates_removed: int  # already existed as ``into`` between the same two entries
    removed: bool  # ``relation`` is no longer in the bank's list
    left_behind: list[str]  # step connections written mid-merge that could not be swapped
    event_id: str | None
    message: str


class EdgeRelationRetirement(TypedDict, total=False):
    """``kb.retire_edge_relation(...)``."""

    relation: str
    removed: bool
    event_id: str | None
    message: str


class EdgeRelationVocabulary(TypedDict, total=False):
    """``kb.edge_relations()``: everything the bank's edges may be typed as."""

    relations: list[EdgeRelation]  # effective vocabulary, built-ins first then declared
    declared: list[EdgeRelationConfig]  # exactly what the bank declared
    replace_defaults: bool
    open: bool  # agents may coin relations (kb.set_edge_relations_open)
    system_relations: list[str]  # relations a replacing vocabulary must keep

EdgeSource = Literal["author", "judge", "backfill_citation", "backfill_metadata", "bridged", "import"]
"""Who or what wrote a connection."""


class EdgeInput(TypedDict, total=False):
    """One connection to write (``kb.add_connections([...])``)."""

    from_entry_id: str  # full id or unique prefix
    to_entry_id: str
    edge_type: EdgeType
    note: str
    evidence: dict[str, Any]


class EntryEdge(TypedDict, total=False):
    """A stored connection."""

    id: str
    from_entry_id: str
    to_entry_id: str
    edge_type: EdgeType
    source: EdgeSource
    note: str | None
    evidence: dict[str, Any]
    created_by: str | None
    created_at: str


class EdgeEnd(TypedDict, total=False):
    """The other entry of a connection, enough to decide whether to fetch it."""

    id: str
    useful_for: str
    snippet: str


class ConnectedEdge(EntryEdge, total=False):
    direction: Literal["outgoing", "incoming"]
    other: EdgeEnd


class EntryConnections(TypedDict, total=False):
    """``kb.connections(entry_id)``: both directions."""

    entry_id: str
    outgoing: list[ConnectedEdge]
    incoming: list[ConnectedEdge]


class EdgeError(TypedDict, total=False):
    from_entry_id: str
    to_entry_id: str
    edge_type: str
    error: str


class AddEdgesResult(TypedDict, total=False):
    """``kb.connect`` / ``kb.add_connections``: what was written."""

    created: list[EntryEdge]
    existing: list[EntryEdge]  # already there, left untouched
    errors: list[EdgeError]  # an end the bank does not hold


class DeleteEdgeResult(TypedDict, total=False):
    deleted: bool
    edge: EntryEdge | None


class ConnectionList(TypedDict, total=False):
    edges: list[EntryEdge]
    limit: int
    offset: int
    ends: dict[str, dict[str, Any]]  # with include_ends: what each connected entry says, by id


class EdgeStats(TypedDict, total=False):
    total: int
    by_type: dict[str, int]
    by_source: dict[str, int]
    entries_with_edges: int
    # Graph shape, entry -> entry connections only (a playbook-step link is
    # not a hop between entries). Absent on a service older than this field set.
    entry_count: int
    entry_to_entry: int
    #: Mean entry connections per entry: 2 * entry_to_entry / entry_count.
    average_degree: float
    #: Entries with no connection to another entry.
    isolated_entries: int
    max_degree: int


class GraphNode(TypedDict, total=False):
    id: str
    useful_for: str
    snippet: str
    depth: int  # hops from the root


class GraphNeighborhood(TypedDict, total=False):
    """``kb.graph(root, depth=...)``: nodes and edges around one entry."""

    root: str
    depth: int
    nodes: list[GraphNode]
    edges: list[EntryEdge]
    truncated: bool  # the node cap cut the walk short


class LayoutRun(TypedDict, total=False):
    """One semantic-layout projection run (``computing`` -> ``ready`` | ``failed``)."""

    id: str
    space: str
    status: str
    method: str  # umap | tsne | pca
    params: dict[str, Any]
    entry_count: int
    started_at: str
    finished_at: str
    duration_ms: float
    error: str
    requested_by: str


class GraphLayout(TypedDict, total=False):
    """``kb.graph_layout(space=...)``: where each connected entry sits in a
    3-axis projection of its embeddings (each coordinate in [-1, 1])."""

    space: str  # content | useful_for | both
    status: str  # ready | computing | failed | unavailable | empty
    stale: bool  # a refresh is due (and has been started) while these positions are served
    connected_entries: int
    run: LayoutRun
    computing: LayoutRun  # a projection in flight
    positions: dict[str, list[float]]
    reason: str


class StartLayout(TypedDict, total=False):
    """``kb.recompute_graph_layout(space=...)``."""

    started: bool
    run: LayoutRun
    reason: str


class LensSignals(TypedDict, total=False):
    """``kb.lens_signals()``: one positional row per entry for the graph
    lenses. ``columns`` names the positions: id, created day, last-changed
    day, authority tier (1 ruling, 2 verified, 3 note, 4 overridden; inferred),
    times an agent was given the entry, the day of the last time (or None)."""

    generated_at: str
    entry_count: int
    returned: int
    truncated: bool
    columns: list[str]
    rows: list[list[Any]]
    tiers: dict[str, int]
    never_returned: int
    tier_rule: str


class LensMatchItem(TypedDict, total=False):
    id: str
    via: list[str]  # tag | path | text


class LensMatch(TypedDict, total=False):
    """``kb.lens_match(lens, q)``: the entries about one system or person."""

    lens: str  # system | person
    q: str
    dimension: Optional[str]  # the tag dimension read; None when the bank has none
    total: int
    truncated: bool
    by_via: dict[str, int]
    matches: list[LensMatchItem]


class AskToolCall(TypedDict, total=False):
    """One tool the model asked for in an ask step."""

    call_id: str
    name: str  # a mount tool (query_knowledge_bank, get_kb_entry, get_playbook, ...) or a legacy one (search_knowledge_bank | read_entry | walk_graph)
    arguments: dict[str, Any]
    raw_arguments: str
    known: bool  # False when the model named a tool it was not given


class AskToolOutput(TypedDict, total=False):
    """One tool result: what ``kb.ask_execute`` returns per call and what the next ``ask_step`` takes in ``tool_outputs``."""

    call_id: str
    name: str
    output: Any  # None when the call failed
    error: str
    duration_ms: float


class AskExecute(TypedDict, total=False):
    """``kb.ask_execute(run_id)``: the pending step's tool calls, run on the bank's MCP mount."""

    run_id: str
    step: int
    mount: dict[str, Any]  # {kind: hosted | native | legacy, label, tool_names, server_id?, url?}
    outputs: list[AskToolOutput]


class AskUsage(TypedDict, total=False):
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    cached_tokens: int


class AskStep(TypedDict, total=False):
    """``kb.ask_step(...)``: one model turn of an ask run."""

    run_id: str
    step: int
    max_steps: int
    status: str  # tool_calls | answered | step_limit | failed
    run_status: str  # running | answered | step_limit | failed | abandoned
    response_id: str  # pass back as previous_response_id with the tool outputs
    model: str
    reasoning_effort: str
    credential_source: str
    thinking: list[str]  # what the model said before acting (narration, reasoning summaries)
    tool_calls: list[AskToolCall]
    answer: str
    citations: list[str]  # entry ids the answer references
    usage: AskUsage
    run_usage: AskUsage
    duration_ms: float
    error: str


class AskRun(TypedDict, total=False):
    """One recorded ask run (the audit trail's header row)."""

    id: str
    question: str
    model: str
    reasoning_effort: str
    status: str
    steps: int
    max_steps: int
    started_at: str
    finished_at: str
    answer: str
    citations: list[str]
    usage: AskUsage
    requested_by: str
    credential_source: str
    error: str


class AskStepRecord(TypedDict, total=False):
    """One recorded model turn: the request sent, the raw response, the parsed thinking and tool calls."""

    id: str
    run_id: str
    step_no: int
    status: str
    previous_response_id: str
    response_id: str
    request: dict[str, Any]
    response: dict[str, Any]
    thinking: list[str]
    tool_calls: list[AskToolCall]
    usage: AskUsage
    duration_ms: float
    error: str
    created_at: str


class AskRunDetail(TypedDict, total=False):
    """``kb.get_ask_run(run_id)``."""

    run: AskRun
    steps: list[AskStepRecord]


class AskRunList(TypedDict, total=False):
    """``kb.list_ask_runs(...)``."""

    runs: list[AskRun]
    limit: int
    offset: int


class AskConfig(TypedDict, total=False):
    """``kb.ask_config()``: what the Ask feature offers on this bank."""

    available: bool
    unavailable_reason: str
    credential_source: str
    models: list[str]
    default_model: str
    reasoning_efforts: list[str]
    default_reasoning_effort: str
    max_steps_default: int
    max_steps_max: int
    tools: list[dict[str, str]]  # the mount's read tools: [{name, description}]
    mount: dict[str, Any]  # where they come from: {kind: hosted | native | legacy, label, tool_names, ...}


class ConnectionBackfillReport(TypedDict, total=False):
    """``kb.backfill_connections(...)``: what the bank's own text and metadata implied."""

    dry_run: bool
    entries_scanned: int
    citation_candidates: int
    metadata_candidates: int
    created: int
    existing: int
    unresolved: int  # a cited id no entry carries (deleted long ago)
    ambiguous: int  # an 8-char prefix shared by several entries
    self_references: int
    errors: int
    by_type: dict[str, int]
    samples: list[dict[str, Any]]
    duration_ms: float

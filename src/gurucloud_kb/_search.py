"""Build & normalize Knowledge Bank search request bodies.

Centralizes the search wire contract so the sync (:mod:`gurucloud_kb.kb`)
and async (:mod:`gurucloud_kb.async_kb`) ``search()`` methods stay in
lock-step.

The KB search endpoint expects each dimension as
``{"query_text": ..., "weight": ...}`` and exact filters under
``metadata_filters``. For ergonomics (and to stay compatible with older
example code) these helpers also accept the friendlier spellings ``query``
(per dimension) and ``filters`` (top level) and rewrite them to the
canonical names before they go on the wire.

Time-window filtering is a hard filter on entry timestamps, expressed as the
top-level keys ``created_after`` / ``created_before`` / ``updated_after`` /
``updated_before`` (ISO-8601 UTC). ``datetime`` values are serialized to
ISO-8601 for you.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Optional, Union

# Top-level hard-filter keys for the time window (entry timestamps, UTC).
# created_/updated_ target the ingest/modify time; event_ targets the
# caller-supplied event_at (when the event/observation occurred);
# metadata_date_after/_before range on the ISO-8601 timestamp kept under the
# metadata key named by ``metadata_date_field`` (passed through as a string).
TIME_FILTER_KEYS = (
    "created_after",
    "created_before",
    "updated_after",
    "updated_before",
    "event_after",
    "event_before",
    "metadata_date_after",
    "metadata_date_before",
)

# A time bound may be given as an ISO-8601 string or a datetime.
DateInput = Union[str, datetime]


def _iso(value: Optional[DateInput]) -> Optional[str]:
    """Serialize a ``datetime`` to ISO-8601; pass strings and ``None`` through."""
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def build_string_search(
    query: str,
    k: int,
    threshold: float,
    *,
    created_after: Optional[DateInput] = None,
    created_before: Optional[DateInput] = None,
    updated_after: Optional[DateInput] = None,
    updated_before: Optional[DateInput] = None,
    event_after: Optional[DateInput] = None,
    event_before: Optional[DateInput] = None,
    metadata_date_field: Optional[str] = None,
    metadata_date_after: Optional[DateInput] = None,
    metadata_date_before: Optional[DateInput] = None,
    collapse: "bool | Mapping[str, Any] | None" = None,
    query_source: Optional[str] = None,
) -> dict[str, Any]:
    """Build a request body for a simple single-string query.

    Searches the ``content`` dimension, which is present in every default
    Knowledge Bank. Any supplied time bound adds a hard filter on entry
    timestamps; ``datetime`` values are serialized to ISO-8601. ``event_*``
    bounds filter on the caller-supplied ``event_at`` instead of ingest time;
    ``metadata_date_*`` bounds range on the timestamp kept under the metadata
    key ``metadata_date_field``. ``query_source`` labels the bank's
    query_performance row with who searched (e.g. ``sdk_ask``).
    """
    req: dict[str, Any] = {
        "dimensions": {"content": {"query_text": query, "weight": 1.0}},
        "k": k,
        "threshold": threshold,
    }
    if query_source is not None:
        req["query_source"] = query_source
    if metadata_date_field is not None:
        req["metadata_date_field"] = metadata_date_field
    bounds = {
        "created_after": created_after,
        "created_before": created_before,
        "updated_after": updated_after,
        "updated_before": updated_before,
        "event_after": event_after,
        "event_before": event_before,
        "metadata_date_after": metadata_date_after,
        "metadata_date_before": metadata_date_before,
    }
    for key, val in bounds.items():
        iso = _iso(val)
        if iso is not None:
            req[key] = iso
    return apply_collapse(req, collapse)


def apply_collapse(request: dict[str, Any], collapse: "bool | Mapping[str, Any] | None") -> dict[str, Any]:
    """Add the ``collapse`` option to a request body: ``True`` takes the
    server defaults (``{}``), a mapping passes ``pool`` / ``guard_top_n`` /
    ``max_related`` through, ``False`` removes it, ``None`` leaves the body
    as it is."""
    if collapse is None:
        return request
    if collapse is False:
        request.pop("collapse", None)
    elif collapse is True:
        request["collapse"] = {}
    else:
        request["collapse"] = dict(collapse)
    return request


def normalize_search_request(request: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy of ``request`` in the exact shape the API expects.

    Rewrites convenience/legacy spellings:

    - a bare string for a dimension -> ``{"query_text": <str>}``
    - a per-dimension ``query`` key  -> ``query_text``
    - a top-level ``filters`` key (including the legacy nested
      ``{"metadata": {...}}`` form) -> ``metadata_filters``

    Also serializes any ``datetime`` time-window bounds (``created_after``
    etc.) to ISO-8601. Anything already using the canonical names / string
    timestamps is passed through untouched.
    """
    req: dict[str, Any] = dict(request)

    dims = req.get("dimensions")
    if isinstance(dims, Mapping):
        normalized: dict[str, Any] = {}
        for name, cfg in dims.items():
            if isinstance(cfg, str):
                normalized[name] = {"query_text": cfg}
            elif isinstance(cfg, Mapping):
                cfg_copy: dict[str, Any] = dict(cfg)
                if "query" in cfg_copy and "query_text" not in cfg_copy:
                    cfg_copy["query_text"] = cfg_copy.pop("query")
                normalized[name] = cfg_copy
            else:
                normalized[name] = cfg
        req["dimensions"] = normalized

    if "filters" in req:
        legacy = req.pop("filters")
        # Canonical metadata_filters always wins; a stray legacy "filters"
        # key is dropped so it never reaches the wire (the API ignores it).
        if "metadata_filters" not in req:
            if (
                isinstance(legacy, Mapping)
                and list(legacy.keys()) == ["metadata"]
                and isinstance(legacy["metadata"], Mapping)
            ):
                req["metadata_filters"] = dict(legacy["metadata"])
            elif isinstance(legacy, Mapping):
                req["metadata_filters"] = dict(legacy)

    # Serialize datetime time-window bounds to the ISO-8601 wire format.
    for key in TIME_FILTER_KEYS:
        if key in req and isinstance(req[key], datetime):
            req[key] = req[key].isoformat()

    return req


# ── expanded search ─────────────────────────────────────────────

EXPANDED_SEARCH_OPTION_KEYS = (
    "metadata_filters",
    "source",
    "category_filters",
    "combination_mode",
    "explain",
    "query_source",
    "content_weight",
    "lexical",
    "lexical_options",
    "speed",
    "model",
    "reasoning_effort",
    "timeout_seconds",
    "use_cache",
    "context",
    "exclude_dimensions",
    "expand",
)


def build_expanded_search(
    query: str,
    *,
    k: int,
    threshold: float,
    time_bounds: Mapping[str, Optional[DateInput]],
    options: Mapping[str, Any],
) -> dict[str, Any]:
    """Body of ``POST /banks/{kb}/search/expanded``.

    Only options that were actually given go on the wire, so the platform's
    defaults (content weight 3.0, lexical arm on, 2.5 s model timeout, cache
    on) apply unless overridden. ``datetime`` bounds serialize to ISO-8601.
    """
    if not query or not query.strip():
        raise ValueError("query must not be blank")
    req: dict[str, Any] = {"query": query.strip(), "k": k, "threshold": threshold}
    for key, val in time_bounds.items():
        iso = _iso(val)
        if iso is not None:
            req[key] = iso
    for key in EXPANDED_SEARCH_OPTION_KEYS:
        if key in options and options[key] is not None:
            req[key] = options[key]
    return req


# ── entries list ────────────────────────────────────────────────


def build_list_params(
    *,
    limit: int,
    offset: int,
    metadata_filters: Optional[Mapping[str, Any]] = None,
    source: Optional[str] = None,
    created_after: Optional[DateInput] = None,
    created_before: Optional[DateInput] = None,
    updated_after: Optional[DateInput] = None,
    updated_before: Optional[DateInput] = None,
    event_after: Optional[DateInput] = None,
    event_before: Optional[DateInput] = None,
    metadata_date_field: Optional[str] = None,
    metadata_date_after: Optional[DateInput] = None,
    metadata_date_before: Optional[DateInput] = None,
) -> dict[str, Any]:
    """Query parameters of ``GET /banks/{kb}/entries``.

    ``metadata_filters`` goes on the wire as a compact JSON object (the same
    containment semantics as the search bodies); ``source``, the time bounds
    and the metadata-date window as plain strings. Unset filters are left out
    so an unfiltered call is byte-for-byte what older SDKs sent.
    """
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    params.update(
        _filter_params(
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
        )
    )
    return params


def _filter_params(
    *,
    metadata_filters: Optional[Mapping[str, Any]] = None,
    source: Optional[str] = None,
    created_after: Optional[DateInput] = None,
    created_before: Optional[DateInput] = None,
    updated_after: Optional[DateInput] = None,
    updated_before: Optional[DateInput] = None,
    event_after: Optional[DateInput] = None,
    event_before: Optional[DateInput] = None,
    metadata_date_field: Optional[str] = None,
    metadata_date_after: Optional[DateInput] = None,
    metadata_date_before: Optional[DateInput] = None,
) -> dict[str, Any]:
    """The hard-filter query parameters shared by ``GET /banks/{kb}/entries``
    and ``GET /banks/{kb}/metadata-facets`` (only the ones that are set)."""
    import json

    params: dict[str, Any] = {}
    if metadata_filters:
        params["metadata_filters"] = json.dumps(dict(metadata_filters), separators=(",", ":"))
    if source is not None:
        params["source"] = source
    if metadata_date_field is not None:
        params["metadata_date_field"] = metadata_date_field
    bounds = {
        "created_after": created_after,
        "created_before": created_before,
        "updated_after": updated_after,
        "updated_before": updated_before,
        "event_after": event_after,
        "event_before": event_before,
        "metadata_date_after": metadata_date_after,
        "metadata_date_before": metadata_date_before,
    }
    for key, val in bounds.items():
        iso = _iso(val)
        if iso is not None:
            params[key] = iso
    return params


def build_facet_params(
    *,
    max_values: int,
    max_keys: int,
    values_offset: int = 0,
    key: Optional[str] = None,
    include_dimensions: bool = False,
    rollup_date_field: Optional[str] = None,
    filters: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """Query parameters of ``GET /banks/{kb}/metadata-facets``.

    ``filters`` are the :func:`build_list_params` filter keyword arguments.
    Options left at their defaults stay off the wire, so a plain call is
    byte-for-byte what 0.25 and earlier sent.
    """
    if values_offset < 0:
        raise ValueError("values_offset must not be negative")
    params: dict[str, Any] = {"max_values": max_values, "max_keys": max_keys}
    if values_offset:
        params["values_offset"] = values_offset
    if key is not None:
        if not key.strip():
            raise ValueError("key must not be blank")
        params["key"] = key
    if include_dimensions:
        params["include_dimensions"] = "true"
    if rollup_date_field is not None:
        params["rollup_date_field"] = rollup_date_field
    params.update(_filter_params(**dict(filters or {})))
    return params


# ── similar pairs (beta) ──────────────────────────────────────


def normalize_pair_scope(scope: Mapping[str, Any]) -> dict[str, Any]:
    """The ``scope`` block of ``POST /banks/{kb}/similar-pairs`` and
    ``POST /banks/{kb}/cluster``: the list filters (``metadata_filters``,
    ``source``, time bounds, the ``metadata_date_field`` window) with
    ``datetime`` bounds serialized to ISO-8601."""
    out: dict[str, Any] = {}
    for key, val in scope.items():
        if key in TIME_FILTER_KEYS:
            iso = _iso(val)
            if iso is not None:
                out[key] = iso
        elif val is not None:
            out[key] = val
    return out


def pair_refs(pairs: Any) -> list[dict[str, str]]:
    """``[(a, b), ...]`` or ``[{"a_id": a, "b_id": b}, ...]`` -> the wire list."""
    refs: list[dict[str, str]] = []
    for item in pairs:
        if isinstance(item, Mapping):
            a, b = item.get("a_id"), item.get("b_id")
        else:
            a, b = tuple(item)
        if not a or not b:
            raise ValueError("each pair needs two entry ids (a_id, b_id)")
        refs.append({"a_id": str(a), "b_id": str(b)})
    if not refs:
        raise ValueError("pairs must not be empty")
    return refs

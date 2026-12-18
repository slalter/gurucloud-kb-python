"""Build the body of an in-place entry update (``PATCH .../entries/{id}``).

Shared by :meth:`KnowledgeBank.update_entry` and
:meth:`AsyncKnowledgeBank.update_entry`. The server's request model
(``UpdateDimensionsRequest`` on the KB service) accepts exactly the keys in
:data:`UPDATE_ENTRY_FIELDS` and, since hosted kanban 2c8a61f5 (kb-platform images
after 1.6.0), REJECTS any other key. Before that it silently ignored unknown keys
and still answered success, so ``kb.update_entry(eid, {"metadata": {...}})``
looked like a no-op for weeks. This module refuses such a body client-side
with a :class:`ValueError` carrying the same wording the server uses.

On top of those fields the server takes the optional stale-edit precondition
keys in :data:`EDIT_PRECONDITION_FIELDS` (hosted kanban 16cb0225): a mismatch
with the live entry is a 412 ``stale_edit``, raised as
:class:`~gurucloud_kb.errors.StaleEditError`.

A bank with its own dimension schema changes any of its dimensions with
:data:`CUSTOM_DIMENSIONS_FIELD` (``update_dimensions``, the ``dimensions=``
keyword; hosted kanban 47a4c5e0, SDK and self-hosted kanban 08a1297d). The
server routes such an update through its schema-aware edit route, so it cannot
be combined with the incremental ``add_*`` / ``remove_*`` keys; this module
refuses that combination client-side with the server's wording.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

from gurucloud_kb.types import EntryUpdate

#: Every key the server accepts in an entry update, in its declaration order.
UPDATE_ENTRY_FIELDS: tuple[str, ...] = (
    "update_content",
    "update_useful_for",
    "add_systems",
    "remove_systems",
    "add_tasks",
    "remove_tasks",
    "replace_systems",
    "replace_tasks",
    "update_metadata",
)

#: Custom-dimension replacement map: ``{"<dimension>": "text" | ["item", ...]}``.
#: Servers older than this key (hosted before kanban 47a4c5e0, self-hosted
#: kb-platform before kanban 08a1297d) answer it with 400 ``unknown_field`` /
#: ``validation_error``.
CUSTOM_DIMENSIONS_FIELD = "update_dimensions"

#: Incremental tag edits the server refuses alongside ``update_dimensions``.
INCREMENTAL_UPDATE_FIELDS: tuple[str, ...] = ("add_systems", "remove_systems", "add_tasks", "remove_tasks")

#: Optional stale-edit precondition keys (hosted kanban 16cb0225): the state the
#: caller edited from. The server compares them with the live entry and answers
#: 412 ``stale_edit`` (:class:`~gurucloud_kb.errors.StaleEditError`) on a
#: mismatch, writing nothing. They never count as a change on their own.
EDIT_PRECONDITION_FIELDS: tuple[str, ...] = ("expected_updated_at", "expected_content_sha256")

#: Every key accepted in an entry update body, in the order error messages list them.
_ALLOWED_FIELDS: tuple[str, ...] = UPDATE_ENTRY_FIELDS + (CUSTOM_DIMENSIONS_FIELD,) + EDIT_PRECONDITION_FIELDS

#: Keyword argument of ``update_entry`` -> server field it maps to.
_KWARG_TO_FIELD: dict[str, str] = {
    "content": "update_content",
    "useful_for": "update_useful_for",
    "metadata": "update_metadata",
    "systems": "replace_systems",
    "tasks": "replace_tasks",
    "add_systems": "add_systems",
    "remove_systems": "remove_systems",
    "add_tasks": "add_tasks",
    "remove_tasks": "remove_tasks",
    "dimensions": CUSTOM_DIMENSIONS_FIELD,
    "expected_updated_at": "expected_updated_at",
    "expected_content_sha256": "expected_content_sha256",
}


def unknown_update_fields(updates: Mapping[str, Any]) -> list[str]:
    """The keys of ``updates`` the server does not accept."""
    allowed = set(_ALLOWED_FIELDS)
    return sorted(str(key) for key in updates if key not in allowed)


def unknown_update_fields_message(unknown: list[str]) -> str:
    """Same wording as the server's rejection."""
    return (
        f"Unknown field(s) for an entry update: {', '.join(unknown)}. "
        f"Allowed fields: {', '.join(_ALLOWED_FIELDS)}."
    )


def _checked_dimensions(value: Any) -> dict[str, Any]:
    """A copy of a ``dimensions=`` / ``update_dimensions`` map, shape-checked."""
    if not isinstance(value, Mapping) or not value:
        raise ValueError("update_dimensions must be a non-empty mapping of dimension name -> value")
    checked: dict[str, Any] = {}
    for name, dim_value in value.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Every update_dimensions key must be a dimension name")
        if isinstance(dim_value, str):
            checked[name] = dim_value
        elif isinstance(dim_value, (list, tuple)) and all(isinstance(item, str) for item in dim_value):
            checked[name] = list(dim_value)
        else:
            raise ValueError(
                f"update_dimensions.{name} must be a string (single dimension) "
                "or a list of strings (multi dimension)"
            )
    return checked


def build_entry_update(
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
) -> EntryUpdate:
    """Map the typed keyword arguments (and/or a raw ``updates`` body) to the
    server's field names, refusing anything the server would reject.

    Raises:
        ValueError: ``updates`` carries a key outside
            :data:`UPDATE_ENTRY_FIELDS`, :data:`CUSTOM_DIMENSIONS_FIELD` and
            :data:`EDIT_PRECONDITION_FIELDS`; a field is given both as a
            keyword and in ``updates``; ``dimensions`` is not a non-empty
            mapping of name -> string or list of strings, or is combined with
            an ``add_*`` / ``remove_*`` key; or nothing at all was given to
            change.
    """
    if updates is not None and not isinstance(updates, Mapping):
        raise ValueError("updates must be a mapping of server field name -> value")

    body: dict[str, Any] = {}
    if updates:
        unknown = unknown_update_fields(updates)
        if unknown:
            raise ValueError(unknown_update_fields_message(unknown))
        body.update(updates)

    kwargs: dict[str, Any] = {
        "content": content,
        "useful_for": useful_for,
        "metadata": metadata,
        "systems": systems,
        "tasks": tasks,
        "add_systems": add_systems,
        "remove_systems": remove_systems,
        "add_tasks": add_tasks,
        "remove_tasks": remove_tasks,
        "dimensions": dimensions,
        "expected_updated_at": expected_updated_at,
        "expected_content_sha256": expected_content_sha256,
    }
    for name, value in kwargs.items():
        if value is None:
            continue
        field = _KWARG_TO_FIELD[name]
        if field in body:
            raise ValueError(
                f"{name}= and updates[{field!r}] both set the same field; pass one of them"
            )
        body[field] = dict(value) if name == "metadata" else value

    if CUSTOM_DIMENSIONS_FIELD in body:
        body[CUSTOM_DIMENSIONS_FIELD] = _checked_dimensions(body[CUSTOM_DIMENSIONS_FIELD])
        incompatible = [field for field in INCREMENTAL_UPDATE_FIELDS if body.get(field)]
        if incompatible:
            raise ValueError(
                f"update_dimensions cannot be combined with {', '.join(incompatible)}: send the full "
                "replacement list instead (replace_systems / replace_tasks, or the dimension in update_dimensions)."
            )

    if not any(field not in EDIT_PRECONDITION_FIELDS for field in body):
        raise ValueError(
            "Nothing to update: pass content=, useful_for=, metadata=, systems=, tasks=, "
            "add_/remove_systems=, add_/remove_tasks=, dimensions= or an updates mapping "
            "(expected_updated_at / expected_content_sha256 alone change nothing)."
        )
    return body  # type: ignore[return-value]  # keys validated against the allow-lists above

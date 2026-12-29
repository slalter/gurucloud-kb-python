"""Request-building helpers shared by the sync and async KnowledgeBank playbook
methods, so both clients send byte-identical wire shapes."""
from __future__ import annotations

from typing import Any, Mapping, Sequence
from urllib.parse import urlencode

from gurucloud_kb.types import PlaybookGenre, PlaybookStatus, PlaybookStepInput, RunState


def list_params(
    query: str | None,
    status: PlaybookStatus | str,
    limit: int,
    min_score: float,
    genre: PlaybookGenre | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {"status": status, "limit": limit}
    if query:
        params["query"] = query
    if min_score:
        params["min_score"] = min_score
    if genre:
        params["genre"] = genre
    return params


def stats_params(genre: PlaybookGenre | None) -> dict[str, Any] | None:
    """Query for GET /playbook-stats: only a genre filter, only when given."""
    return {"genre": genre} if genre else None


def upsert_body(
    *,
    title: str | None,
    when_to_use: str | None,
    steps: list[PlaybookStepInput] | list[dict[str, Any]] | None,
    summary: str | None,
    status: PlaybookStatus | None,
    supersedes_slug: str | None,
    metadata: dict[str, Any] | None,
    change_note: str,
    changed_by: str | None,
    genre: PlaybookGenre | None = None,
    metadata_merge: dict[str, Any] | None = None,
    expected_version: int | None = None,
    base_version: int | None = None,
    merge: bool = False,
    patch_steps: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Wire body for PUT /playbooks/{slug}.

    ``patch_steps`` travels only when given: the service applies each patch
    to the stored step with that key and carries every other step over
    (``steps_patched`` on the result); it refuses it together with ``steps``.

    ``status`` / ``metadata`` are sent ONLY when given: the service keeps the
    stored values for an existing slug when they are absent (and defaults a
    new playbook to ``active`` / ``{}``). Sending ``{}`` clears metadata.
    ``metadata_merge`` is the patch form (set keys, null deletes) and is sent
    only when given; the service refuses it together with ``metadata``.
    ``genre`` is sent only when given (the service defaults a new row to
    ``procedure``); a step's ``process`` detail travels inside the step dict.
    ``expected_version`` (compare-and-set) and ``base_version`` + ``merge``
    (server-side three-way merge) travel only when given; the service refuses
    the two together. In both modes ``steps`` is the COMPLETE list: a merge
    keeps upstream edits to steps you did not touch, it never fills in steps
    you left out, and an omitted step is a deletion. ``steps=None`` leaves the
    key off the wire: the service keeps the stored steps of an existing slug
    (``steps_kept`` on the result) and refuses a create with ``steps_required``.
    ``title`` / ``when_to_use`` / ``summary`` follow the same rule: ``None``
    leaves the key off the wire and the service keeps the stored value of an
    existing slug (``header_kept`` on the result), refusing a create that lacks
    title or when_to_use with ``header_required``. ``summary=""`` clears it.
    """
    body: dict[str, Any] = {"change_note": change_note}
    for key, value in (("title", title), ("when_to_use", when_to_use), ("summary", summary)):
        if value is not None:
            body[key] = value
    if steps is not None:
        body["steps"] = [dict(step) for step in steps]
    if patch_steps is not None:
        body["patch_steps"] = [dict(patch) for patch in patch_steps]
    if genre:
        body["genre"] = genre
    if status is not None:
        body["status"] = status
    if metadata is not None:
        body["metadata"] = dict(metadata)
    if metadata_merge is not None:
        body["metadata_merge"] = dict(metadata_merge)
    if supersedes_slug:
        body["supersedes_slug"] = supersedes_slug
    if changed_by:
        body["changed_by"] = changed_by
    if expected_version is not None:
        body["expected_version"] = int(expected_version)
    if base_version is not None:
        body["base_version"] = int(base_version)
    if merge:
        body["merge"] = True
    return body


def diff_params(from_version: int, to_version: int | None) -> dict[str, Any]:
    """Query for GET /playbooks/{slug}/diff (``to`` defaults to the newest version server-side)."""
    params: dict[str, Any] = {"from": int(from_version)}
    if to_version is not None:
        params["to"] = int(to_version)
    return params


def force_params(force: bool) -> dict[str, Any]:
    return {"force": "true" if force else "false"}


def delete_params(reason: str | None, changed_by: str | None) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if reason:
        params["reason"] = reason
    if changed_by:
        params["changed_by"] = changed_by
    return params


def linked_params(include_linked_entries: bool) -> dict[str, Any]:
    return {"include_linked_entries": "true" if include_linked_entries else "false"}


def detail_params(
    include_linked_entries: bool,
    *,
    include_step_knowledge: bool = False,
    related_top_k: int | None = None,
    related_banks: list[str] | None = None,
    related_full: bool = False,
    step_knowledge_budget_chars: int | None = None,
    step_knowledge_entry_chars: int | None = None,
    step_knowledge_max_entries: int | None = None,
) -> dict[str, Any]:
    """Query for GET /playbooks/{slug}. The step-knowledge params travel only
    when ``include_step_knowledge`` is on, so a plain read keeps its wire shape."""
    params = linked_params(include_linked_entries)
    if not include_step_knowledge:
        return params
    params["include_step_knowledge"] = "true"
    if related_top_k is not None:
        params["related_top_k"] = related_top_k
    if related_banks:
        params["related_banks"] = ",".join(b.strip() for b in related_banks if b.strip())
    if related_full:
        params["related_full"] = "true"
    limits = {
        "step_knowledge_budget_chars": step_knowledge_budget_chars,
        "step_knowledge_entry_chars": step_knowledge_entry_chars,
        "step_knowledge_max_entries": step_knowledge_max_entries,
    }
    params.update({name: value for name, value in limits.items() if value is not None})
    return params


def start_run_body(
    subject: str | None, started_by: str | None, metadata: dict[str, Any] | None
) -> dict[str, Any]:
    """Wire body for POST /playbooks/{slug}/runs (only what was given)."""
    body: dict[str, Any] = {}
    if subject:
        body["subject"] = subject
    if started_by:
        body["started_by"] = started_by
    if metadata is not None:
        body["metadata"] = dict(metadata)
    return body


def advance_run_body(
    observation: str,
    next_key: str | None,
    reason: str | None,
    abandon: bool,
    abandon_reason: str | None,
    changed_by: str | None,
    verdict: str | None = None,
    evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Wire body for POST /playbook-runs/{run_id}/advance."""
    body: dict[str, Any] = {"observation": observation}
    if verdict:
        body["verdict"] = verdict
    if evidence is not None:
        body["evidence"] = dict(evidence)
    if next_key:
        body["next_key"] = next_key
    if reason:
        body["reason"] = reason
    if abandon:
        body["abandon"] = True
        if abandon_reason:
            body["abandon_reason"] = abandon_reason
    if changed_by:
        body["changed_by"] = changed_by
    return body


def run_list_params(state: RunState | str | None, subject: str | None, limit: int) -> dict[str, Any]:
    params: dict[str, Any] = {"limit": limit}
    if state:
        params["state"] = state
    if subject:
        params["subject"] = subject
    return params


def run_list_path(slug: str | None) -> str:
    """One playbook's runs live under the playbook; without a slug the listing spans the bank."""
    return f"/playbooks/{slug}/runs" if slug else "/playbook-runs"


def qs(params: dict[str, Any]) -> str:
    """Query string (with leading ``?``) for methods whose HTTP verb helper
    takes no ``params`` argument (PUT)."""
    return "?" + urlencode(params) if params else ""

# GuruCloud KB SDK

Python SDK for the GuruCloud Knowledge Bank API — a multi-dimensional,
**semantic** vector store. Every Knowledge Bank has a configurable *dimension
schema*: each dimension is its own embedding space, and search is a weighted
combination across the dimensions you choose.

```bash
pip install gurucloud-kb
```

## Authenticate

```python
from gurucloud_kb import GuruCloudClient

client = GuruCloudClient(api_key="kb_your_api_key")   # keys start with "kb_"
```

API keys carry scopes: `read` (search, list), `write` (add/update entries),
`admin` (create/delete KBs, change the schema).

---

## Mental model (read this first)

A Knowledge Bank is **not** a single vector index. It is a set of named
**dimensions**, each of which is embedded separately:

| Concept | What it is |
|---|---|
| **Dimension** | A named field that gets its own embedding(s). The default KB has `content`, `useful_for`, `relevant_systems`, `relevant_tasks`. |
| **`single` dimension** | One vector per entry (e.g. `content`). |
| **`multi` dimension** | A list of values, each embedded; matches ANY value (e.g. `relevant_systems`). |
| **`text_only` dimension** | Stored (in entry metadata) but NOT embedded; non-semantic **exact-match** filtering of IDs / tags / enums. Searching it applies an exact-match filter rather than ranking. |
| **Weighted search** | You query several dimensions at once; each has a `weight`; scores combine into one ranked result. |
| **`metadata_filters`** | Exact (non-semantic) JSONB filtering layered on top of the semantic ranking. |

You can use the 4 default dimensions, or define **your own** semantic
dimensions when you create a KB.

---

## Create a KB with custom semantic dimensions

Pass a `dimension_schema` to `create_kb`. Each dimension becomes its own
embedding space and is automatically searchable.

```python
kb = client.create_kb(
    name="support-kb",
    description="Resolved support tickets",
    dimension_schema={
        "version": 1,
        "combination_mode": "weighted_sum",
        "dimensions": [
            # one vector per entry, required
            {"name": "symptom", "display_name": "Symptom",
             "description": "What the user reported",
             "dimension_type": "single", "required": True, "default_weight": 1.5},

            {"name": "resolution", "display_name": "Resolution",
             "description": "How it was fixed",
             "dimension_type": "single", "required": True},

            # a list field — each value embedded, matches ANY
            {"name": "products", "display_name": "Products",
             "description": "Affected products",
             "dimension_type": "multi", "max_items": 8},

            # stored but NOT embedded — exact-match filter only (e.g. region code)
            {"name": "region", "display_name": "Region",
             "description": "Data-center region (exact match)",
             "dimension_type": "text_only"},
        ],
    },
)
print(kb.id, kb.name)
```

If you omit `dimension_schema`, you get the default 4-dimension schema
(`content`, `useful_for`, `relevant_systems`, `relevant_tasks`).

> **Embedding model.** Every dimension in a KB shares one model
> (`text-embedding-3-small`, 1536-dim). The model is not currently
> selectable through the SDK.

### Update the name / description (and the agent-facing instructions)

A KB's **description** is its canonical "what is this / when should I use it"
text. It is not just metadata: it's the text agents receive at the MCP handshake
as `initialize.instructions`, and it's the `description` field returned by
`get_mcp_server_definition()`. Update it in place — there is no separate setter
for those agent-facing surfaces, and they refresh from this one field:

```python
kb.update(description="Resolved support tickets. Query before triage; cite ticket IDs.")
kb.update(name="Support KB", description="...")     # both at once (write scope)
client.update_kb(kb.id, description="...")          # equivalent, by id
```

After an update, the next agent that connects sees the new text as
`initialize.instructions`, and `get_mcp_server_definition()["description"]`
returns it too. Pass `description=""` to clear it (the server-def description
then falls back to the KB name).

> **REST API.** `PATCH /api/v1/kb/banks/{id}` with `{"description": "..."}`.

### Accumulate-only KBs (never overwrite or delete)

By default, deduplication may **merge** a near-duplicate into an existing entry
(`update`) or merge-and-replace conflicting entries (`conflict`). For an
*observation* / "connect-the-dots" KB — where every signal should be kept and a
later rollup should **coexist** with the entries it summarizes — set
`allow_updates=False`:

```python
kb = client.create_kb("signals", allow_updates=False)   # at creation
kb.set_allow_updates(False)                              # or toggle later (write scope)
```

With `allow_updates=False` the dedup LLM's `update`/`conflict` verdicts are
**downgraded to `new`**, so existing entries are never overwritten or deleted —
the KB only accumulates. Exact duplicates are still skipped (`redundant`). The
flag lives on the KB's schema (round-trips through `get_schema()`/`update_schema()`);
the default is `True`, which preserves the historical merge behavior.

> **REST API.** The same control is available without the SDK:
> `POST /api/v1/kb/banks` accepts `"allow_updates": false`, and
> `PATCH /api/v1/kb/banks/{id}` with `{"allow_updates": false}` toggles it.

### Choose which fields the MCP tools return (`response_fields`)

By default a KB's MCP tools (`query_knowledge_bank`, `narrate`) return only
**`id` + `content`** per result, to keep agent context lean. Opt a KB into
returning extra keys on every result:

```python
kb = client.create_kb("curated", response_fields=["useful_for", "source"])  # at creation
kb.set_response_fields(["useful_for", "relevant_systems", "source"])         # or set later (write scope)
kb.set_response_fields(None)                                                 # reset to id + content only
```

`response_fields` is **additive**: `id` + `content` are always present and the
listed keys are added when an entry carries them. Allowed values are the
standard result fields (`useful_for`, `relevant_systems`, `relevant_tasks`,
`relevant_file_paths`, `source`, `metadata`, `combined_score`, `created_at`,
`updated_at`) plus the KB's own dimension names; unknown keys are rejected. The
list lives on the KB's schema and only affects the **MCP** response shape — the
REST API and stored data always carry every field.

> **REST API.** `POST /api/v1/kb/banks` accepts `"mcp_response_fields": [...]`,
> and `PATCH /api/v1/kb/banks/{id}` with `{"mcp_response_fields": [...]}` (or
> `null` to reset) toggles it.

### Evolve the schema later (admin scope)

```python
kb.get_schema()                       # current KBDimensionSchema
kb.validate_schema(new_schema)        # returns warnings, applies nothing
kb.update_schema(new_schema)          # replace the whole schema
kb.add_dimension({"name": "severity_notes", "display_name": "Severity",
                  "description": "Severity context", "dimension_type": "single"})
kb.remove_dimension("severity_notes")
```

---

## Add entries

Provide a value for each dimension. `single` dimensions take a string;
`multi` dimensions take a list of strings.

```python
kb.add_entry({
    "dimensions": {
        "symptom": "Login loops back to the sign-in page after SSO",
        "resolution": "Cleared the stale SAML session cookie on the gateway",
        "products": ["web app", "mobile app"],
        "region": "us-east-1",   # text_only — stored in metadata, exact-match only
    },
    "metadata": {"status": "resolved", "severity": "high"},
})

# Batch ingest (always inserts; `deduplicate` is ignored by the server)
kb.ingest([{ "dimensions": {...} }, { "dimensions": {...} }])
```

`add_entry` / `ingest` are **synchronous** — they return the stored entry (or
raise on failure), so the call itself tells you the write landed. This differs
from the agent-facing MCP `report_learning` tool, which **queues** the write
(it becomes searchable shortly after). An optional `check_learning_status` tool
to confirm a queued write landed is configurable per deployment (off by
default).

### List entries by what they carry

`list_entries` pages newest-first and takes the same non-semantic filters
`search` has, applied **server-side** before pagination, so a filter-only
browse never depends on which page you loaded:

```python
kb.list_entries(metadata_filters={"created_by": "alice"})      # exact match
kb.list_entries(metadata_filters={"tags": ["billing"]})        # list CONTAINS
kb.list_entries(source="mcp_tools", created_after="2026-10-01", limit=200)
```

Which keys and values exist is not a guess: `metadata_facets()` reports every
`metadata` key the bank's entries actually carry, with entry counts, distinct
counts and the most common values, plus the `source` column facet.

```python
facets = kb.metadata_facets(max_values=25)
for f in facets["facets"]:
    print(f["key"], f["entry_count"], f["distinct_count"], f["values"][:3])
# created_by 812 4 [{'value': 'alice', 'type': 'string', 'count': 500, 'in_list': False}, …]
facets["source"]["values"]            # [{'value': 'mcp_tools', 'count': 3916, …}, …]
```

Each value carries its JSON `type` (`"string"`, `"number"`, `"boolean"`) so you
rebuild the typed filter (`{"is_gotcha": True}`, not `"true"`), and `in_list`
when the value was an element of a list (`{"tags": ["billing"]}`). Keys whose
values are objects are listed without values; they cannot be filtered on.
The same `source=` filter is accepted by `search_expanded` and, as the
`"source"` key, by a dict `search` request.

`metadata_facets()` is also a server-side GROUP BY. It takes every
`list_entries` filter, so the counts describe the filtered view, and
`total_entries` is then the filtered total:

```python
view = kb.metadata_facets(
    key="customer_no",                          # one key: up to 1000 values a page
    max_values=1000,
    metadata_filters={"signal_type": "email"},  # same filters as list_entries
    metadata_date_field="observed_at", metadata_date_after="2026-10-01",
    rollup_date_field="observed_at",            # adds latest / earliest per value
    include_dimensions=True,                    # adds the list-valued dimensions
)
facet = view["facets"][0]
facet["distinct_count"]                         # how many values exist in all
facet["values"][0]  # {'value': '10442', 'type': 'string', 'count': 37, 'in_list': False,
                    #  'latest': '2026-11-30T22:59:30', 'earliest': '2026-10-02T14:05:00'}
for dim in view["dimensions"]:                  # themes, accounts, ...
    print(dim["name"], dim["entry_count"], dim["distinct_count"], dim["values"][:3])
```

- Without `key`, a page holds at most 100 values per key. Page further with
  `values_offset` (values are ordered by count, then value). The last page is
  the one with fewer than `max_values` values.
- A key that holds lists can return more rows than `distinct_count`. A value
  seen both on its own and inside a list is two rows, `in_list` false and true.
- `values_offset` applies to every facet in the response: metadata keys,
  `source` and `dimensions`.
- `latest` and `earliest` are UTC without an offset. A value has neither when
  none of its entries holds a timestamp under `rollup_date_field`.
- A dimension value counts each entry once, however often the entry repeats it.

### Update an entry in place

`update_entry` changes an existing entry and re-embeds what changed, so there
is no need to delete and re-add. Pass the typed keyword arguments:

```python
kb.update_entry(
    entry_id,
    content="Login loops back to the sign-in page after SSO (Okta tenants only)",
    metadata={"status": "dismissed"},        # merged: other keys are kept
    systems=["gateway", "okta"],             # full replacement of relevant_systems
)
kb.update_entry(entry_id, add_tasks=["sso-triage"], remove_tasks=["onboarding"])
```

`content=` lands in the schema's primary dimension (`content` on the default
schema, e.g. `observation` on a custom one). `metadata=` is a shallow merge.
`systems=` / `tasks=` replace the whole tag list; `add_*` / `remove_*` edit it.
A raw `updates` mapping keyed by the server's field names (`update_content`,
`update_useful_for`, `update_metadata`, `replace_systems`, `replace_tasks`,
`add_systems`, `remove_systems`, `add_tasks`, `remove_tasks`) is still
accepted. Any other key raises `ValueError` before the request is sent, and
the server rejects it as well (400 `unknown_field`); until 0.5.6 such keys
were silently ignored while the call still returned success.

To avoid overwriting a change that landed after you read the entry (a dedup
merge, another agent's edit), pass the state you edited from. If the live entry
no longer matches, nothing is written and `StaleEditError` is raised:

```python
from gurucloud_kb import StaleEditError

entry = kb.get_entry(entry_id)
try:
    kb.update_entry(entry_id, content=new_text, expected_updated_at=entry["updated_at"])
except StaleEditError as exc:
    live = exc.current_state          # the live entry: re-apply your edit to it
    print(exc.mismatched)             # ["updated_at"] and/or ["content_sha256"]
```

`expected_content_sha256` (SHA-256 hex digest of the `content` you read) works
the same way. On their own the two keys change nothing.

A bank with its own dimension schema changes any of its dimensions in place
with `dimensions=`, keyed by the schema's names. The entry keeps its id, edges
and assertions, so there is no need to delete and re-add it:

```python
kb.update_entry(
    entry_id,
    dimensions={"significance": "Blocks every Okta tenant", "accounts": ["acme", "globex"]},
)
```

A string sets a single dimension. A list replaces a multi dimension's whole
list (an empty list clears it). A name the schema lacks is a 400
`unknown_field`. `dimensions=` combines with `content=`, `useful_for=`,
`metadata=`, `systems=`, `tasks=` and the stale-edit keys, but not with
`add_*` / `remove_*`: those raise `ValueError` before the request is sent.
The raw key is `update_dimensions`. Servers older than 0.27.0's change answer
it with 400 `unknown_field` / `validation_error`.

---

## Search

### Simple — one string against `content`

```python
results = kb.search("how does authentication work?")
```

### Multi-dimensional weighted search

Map each dimension to a query. The required per-dimension key is
**`query_text`**, and `weight` scales that dimension's contribution. Scores
are combined per `combination_mode`.

```python
results = kb.search({
    "dimensions": {
        "symptom":  {"query_text": "login loops after SSO", "weight": 2.0},
        "products": {"query_text": "mobile app",            "weight": 0.5},
    },
    "combination_mode": "weighted_sum",
    "metadata_filters": {"status": "resolved"},   # exact, non-semantic
    "k": 10,
    "threshold": 0.35,
})

for r in results:
    print(r["combined_score"], r["dimensions"] if "dimensions" in r else r)
```

Per-dimension you can also override `aggregation`, `top_k`, and
`min_threshold`:

```python
"products": {"query_text": "mobile", "weight": 1.0,
             "aggregation": "max", "min_threshold": 0.2}
```

### Exact-match filtering with `text_only` dimensions

A `text_only` dimension is matched **exactly**, not ranked. Pass it alongside
at least one semantic (`single`/`multi`) dimension; its `query_text` folds into
an exact-match filter (equivalent to a `metadata_filters` entry) and never
contributes to the score:

```python
results = kb.search({
    "dimensions": {
        "symptom": {"query_text": "login loops after SSO"},
        "region":  {"query_text": "us-east-1"},   # text_only → exact match
    },
})
```

A search containing **only** `text_only` dimensions is rejected (there is
nothing to rank) — add a semantic (`single`/`multi`) dimension. The same is
true of `metadata_filters` (below): it is an exact post-filter layered on the
ranking, so every search still needs at least one semantic dimension. A
`text_only` dimension defined with `searchable=False` is stored but cannot be
used as a search filter.

### Exact filtering with `metadata_filters`

`metadata_filters` is an exact (non-semantic) JSONB-containment filter applied
**on top of** the semantic ranking — only entries whose `metadata` contains all
the given key/values survive. Pair it with at least one semantic dimension:

```python
results = kb.search({
    "dimensions": {"observation": {"query_text": "late delivery"}},
    "metadata_filters": {"order_id": "SO-1234", "type": "quality_issue"},
})
```

It narrows the ranked results; it does not rank on its own. To gather *every*
entry for a key regardless of relevance, widen `k` and pass a broad semantic
query alongside the filter.

### Filter by time

Restrict results to a time window with a **hard filter** on entry timestamps
(UTC) — it removes out-of-window entries without affecting the ranking. Bounds
accept an ISO-8601 string or a `datetime`. For a **string** query they're
keyword args:

```python
from datetime import datetime, timedelta, timezone

# Only knowledge created in the last 30 days
recent = kb.search(
    "deployment pipeline",
    created_after=datetime.now(timezone.utc) - timedelta(days=30),
)
```

For a **dict** query, set the same keys inline:

```python
results = kb.search({
    "dimensions": {"content": {"query_text": "deployment pipeline"}},
    "created_after": "2026-05-01T00:00:00Z",
    "created_before": "2026-06-01",          # bare date == 00:00:00Z
    "k": 10,
})
```

Available bounds: `created_after`, `created_before`, `updated_after`,
`updated_before`. Each result includes `created_at` / `updated_at` so you can
verify the window and sort by recency client-side.

### Search request reference

| Field | Type | Notes |
|---|---|---|
| `dimensions` | `{name: {query_text, weight, aggregation?, top_k?, min_threshold?}}` | At least one **searchable** dimension required. A `text_only` dimension here folds into an exact-match filter (and needs a `single`/`multi` dimension alongside it). |
| `combination_mode` | `weighted_sum` \| `weighted_product` \| `max` \| `min` \| `custom` | How dimension scores combine. |
| `custom_formula` | `str` | Required when `combination_mode="custom"`; SQL over `<dim>_score`. |
| `metadata_filters` | `dict` | Exact JSONB containment, e.g. `{"status": "resolved"}`. |
| `category_filters` | `[{tag, max_results, min_score}]` | Bucket results by metadata tag. |
| `created_after` / `created_before` | `str` \| `datetime` | Hard filter on entry creation time (UTC, ISO-8601). |
| `updated_after` / `updated_before` | `str` \| `datetime` | Hard filter on entry last-modified time (UTC, ISO-8601). |
| `k`, `threshold` | `int`, `float` | Result count / minimum combined score. |

`aggregation` (for `multi` dimensions): `max`, `avg`, `min`, `top_k_avg`,
`sum`, `count`.

The SDK also accepts the older spellings `query` (per dimension) and
`filters` (top level) and rewrites them to `query_text` / `metadata_filters`
for you — but prefer the canonical names above.

### Expanded search — let a model fill the bank's dimensions

`kb.search_expanded(query)` has a small model read the bank's dimension
**descriptions** and write the search text each dimension implies for the
query, plus short descriptors. The platform then searches the raw query +
descriptors in the primary content dimension (weight 3.0), every filled
dimension at its schema weight, and the lexical arm on the raw words (so
titles and identifiers stay findable). On a 47-query product-search truth
set this took nDCG@10 from 0.60 (raw) to 0.81.

```python
out = kb.search_expanded("td", k=10, metadata_filters={"published": True})

out["results"]                    # ranked entries, same shape as kb.search()
out["expansion"]["status"]        # "expanded" | "cached" | "empty" | "disabled" | "unconfigured" | "timeout" | "error"
out["expansion"]["dimensions"]    # {"genre": "tower defense", "mechanics": "place towers, ..."}
out["expansion"]["content_query"] # "td. tower defense, place towers along a path"
out["expansion"]["credential_source"]  # "bank" | "owner" | "platform" | "env" — who paid for the model call
out["search_request"]             # the effective multi-dimensional request that ran
```

It is never worse than `kb.search()`: when the model step cannot run (no
credential, the time limit exceeded, provider error) the raw search runs
and `expansion.status` says why.

`speed` picks a preset. Quality was equal within noise on the platform's
53-query truth set; they differ in time:

| `speed` | Model | Reasoning | Limit | Typical |
|---|---|---|---|---|
| `"fast"` (default) | platform fast model (gpt-5.4-nano) | none | 2.5 s | ~0.8 s |
| `"thorough"` | platform cheap model (gpt-6-luna) | low | 6 s | ~3 s |

Other options: `content_weight` (3.0), `lexical` (True), `model`,
`reasoning_effort` and `timeout_seconds` (override the preset), `context` (extra guidance
about the corpus or the searcher), `exclude_dimensions`, `use_cache`,
`expand=False` (raw search through the same endpoint, for A/B), plus the
time-window bounds of `search()`. The dimension descriptions are what the
model reads — write them in the vocabulary you want searched.

The model call is billed to **your** provider account when you have stored
a credential (below), otherwise to the platform.

### Client credentials — pay for model calls with your own key

```python
client.credentials.set("openai", api_key="sk-...", default_model="gpt-5.4-mini")

# Azure OpenAI: base_url is required; default_model is the deployment name
client.credentials.set(
    "azure_openai", api_key="...",
    base_url="https://my-resource.openai.azure.com/openai/v1",
    default_model="gpt-5.5",
    kb="Games",            # optional: only for this bank (overrides the owner-wide one)
)

client.credentials.list()          # never returns the key: fingerprint + last four chars
client.credentials.delete("openai")
client.credentials.status()        # {"configured": True, ...} — the platform can store keys
```

Keys are encrypted at rest on the platform and sent once over TLS. Storing a
credential needs `admin` scope on the hosted API; on a self-hosted platform
the operator must set `KB_CREDENTIALS_ENCRYPTION_KEY` (otherwise `set()`
raises `APIError` 503 `credential_store_unconfigured`). Resolution order when
a search runs: the bank-scoped credential, your owner-wide credential, the
platform's own key.

---

## Connect entries (knowledge graph)

Entries can be connected with typed, directed relations. A connection is
first-class data in the bank: it has foreign keys to both entries, a source
(who wrote it), a note and evidence, and every write or delete is audited.
Search can fold connected results, the Explorer shows connections on each
entry, and deleting an entry bridges the chains through it.

```python
# detail -> hub, newer -> older
kb.connect(detail_id, hub_id, "part_of", note="the port and env recipe")
kb.connect(new_id, old_id, "supersedes")

# what an entry is connected to, both directions
conns = kb.connections(hub_id)
for e in conns["incoming"]:
    print(e["edge_type"], e["other"]["id"][:8], e["other"]["useful_for"])

# a neighbourhood for a graph view (1-3 hops)
g = kb.graph(hub_id, depth=2)

# remove one (audited)
kb.disconnect(edge_id, reason="wrong direction")
```

Relations: `cites`, `see_also`, `part_of`, `supersedes`, `split_from`,
`derived_from`, `corrects`, `clarifies`, `conflicts_with`, `precedes`,
`requires`, `produces`, `owned_by`. Write one only when you are sure of it;
similarity alone is never a connection (the Explorer's Similar tab proposes
cross-references, and an approved one becomes a `see_also` pair).

### Declare the relations a bank allows

Every bank speaks the built-in relations above. A bank can declare its own
on top of them, or replace them outright. Writes, retypes, the edge filter on
`list_connections` and the `connections` parameter the bank's MCP tools
advertise all follow the bank's vocabulary; a relation the bank does not hold
is refused with `unknown_edge_type` (HTTP 400), naming the allowed ones.

```python
kb.set_edge_relations([
    {"name": "applies_at", "description": "from applies at the playbook step to"},
    {"name": "step_of", "description": "from is a step of the procedure to",
     "transitive": True,         # bridging a deleted entry keeps the type
     "representative": "to"},    # the procedure stands for the group when search collapses
])
kb.connect(learning_id, step_entry_id, "applies_at", note="GAS-002")

vocab = kb.edge_relations()      # built-ins first (origin "builtin"), then declared
print([r["name"] for r in vocab["relations"]])

# a closed vocabulary: only these, plus the two the service itself writes
kb.set_edge_relations(
    [{"name": "applies_at"}, {"name": "see_also"}, {"name": "cites"}],
    replace_defaults=True,
)
```

Names are slugs (lowercase letters, digits and underscores, 2 to 32
characters). Declaring a built-in name re-describes it rather than adding a
second one. With `replace_defaults=True` the list must include `see_also` and
`cites`, because bridging, approved similar pairs and the citation backfill
write them. Dropping a relation that stored connections still carry is
refused with `edge_types_in_use` (HTTP 409); retype or delete those first.
The declaration lives on the dimension schema (`edge_relations`,
`edge_relations_replace_defaults`), so `client.create_kb(...)` and
`kb.update(...)` accept it too. Requires `write` scope.

### A relation list that grows with the bank

A bank can let its agents add the relations they find missing, so the list
follows what the bank's subject needs instead of being fixed up front:

```python
kb.set_edge_relations_open(True)             # agents may now coin relations

out = kb.propose_edge_relation(
    "blocks", "from prevents to from proceeding until from is resolved",
    inverse="is blocked by",
    example={"from_text": "the migration lock is held", "to_text": "the deploy runs migrations"},
)
out["status"]   # "added" | "use_existing" | "exists"
out["use"]      # the relation to connect with
if out.get("reversed"):                      # mapped to a relation that reads from the other end
    lock_id, deploy_id = deploy_id, lock_id
kb.connect(lock_id, deploy_id, out["use"])

for r in kb.edge_types()["relations"]:       # the whole list, with usage
    print(r["name"], r["origin"], r["edge_count"])
kb.list_connections(edge_type="blocks", include_ends=True)   # the connections of one relation
kb.edge_relation_events(relation="blocks")   # who proposed it, and what the judge said
```

Every proposal goes through a judge that reads the bank's whole list first.
A relation the bank already has under another name is mapped to it: the
answer is `use_existing` with the name to use, and `reversed: true` when the
match reads from the other end (`needed_by` is `requires` with the two
entries swapped). Only a relation that says something new is `added`, with
`origin: "coined"`, who coined it and when. Without a model credential the
relation is added unchecked and the answer says so (`judged: false`). There
is no cap on how many relations agents add; a closed bank answers
`edge_relations_closed` (HTTP 403). Agents on the hosted MCP server get the
same thing through `get_edge_types` and `link_kb_entries` with a
`relation_description`: there a mapped relation is connected in the same
call and the result says "X was automatically mapped to Y".

To ask without adding anything, pass `dry_run=True`:

```python
out = kb.propose_edge_relation("blocks", "from prevents to from proceeding", dry_run=True)
assert out["dry_run"]                        # an older platform ignores the flag, see below
out["status"], out["use"]                    # the judge's verdict on this call
out["would_refuse"]                          # "edge_relations_closed" when the bank is closed, else None
```

The same judge answers, on an open or a closed bank, and neither a relation
nor an audit event is written. The judge call is paid by the same credential
as a real proposal. Every call is a fresh judgement, so a borderline name can
be mapped on one call and added on the next: ask a few times when you count
names. It needs a hosted API or kb-platform image that knows the
flag (kb-platform after `1.21.0`). An older one ignores it: on an open bank
it really adds the relation, so check the platform version first.

Two relations that turn out to mean the same are folded together afterwards,
and one nobody uses is dropped:

```python
plan = kb.merge_edge_relation("needed_by", "requires", swap_ends=True, dry_run=True)
plan["retyped"], plan["duplicates_removed"]  # what would change; nothing has yet
kb.merge_edge_relation("needed_by", "requires", swap_ends=True, reason="same meaning")
kb.retire_edge_relation("pairs_with")        # only when no connection carries it
```

A merge retypes every connection of the first relation to the second, keeping
each connection's id, note and history (`evidence.retyped_from`), removes a
connection that already exists under the second relation, and takes the first
off the list. `swap_ends=True` turns each connection around, for two relations
that read from opposite ends. Only a relation the bank added can go: a
built-in answers `relation_not_removable` (HTTP 409). Both calls need `write`
scope and manage rights on the bank, and both land in
`kb.edge_relation_events()` as `merged` / `retired` with the removed
definition.

### Backfill the connections a bank already implies

Entries that cite another entry by id in their text (`kb:3f7a0db1`, `entry
3f7a0db1`, a full UUID) and the typed metadata curation leaves behind
(`split_from`, `replaces`, `recovered_from_entry_id` ...) are connections
nobody wrote down as such. `backfill_connections` finds them:

```python
report = kb.backfill_connections()               # dry run: plan and count
print(report["by_type"], report["unresolved"], report["ambiguous"])
report = kb.backfill_connections(dry_run=False)  # write them (re-running is safe)
```

### Collapse connected results in search

`search(..., collapse=True)` fetches a wider pool, folds entries connected to
each other into one representative each and refills the freed slots with
further topics, so the same `k` covers more distinct topics. Each
representative carries `related` pointers to what was folded into it:

```python
for r in kb.search("run the service locally", k=8, collapse=True):
    print(r["id"][:8], r["content"][:60])
    for p in r.get("related", []):
        print("   ", p["relation"], p["direction"], p["id"][:8], p["text"], p.get("note"))
```

The top two hits are never folded into anything, `supersedes` / `corrects`
make the newer entry the representative and `part_of` / `split_from` make the
hub or parent the representative. Each result also lists its direct
connections that the search did not return as pointers of `kind`
`"neighbor"` (at most `max_neighbors`, note-carrying edges first); every
pointer carries the edge's `note`, the writer's sentence on how that entry
pertains, so a reader can decide whether to hop. A dict tunes it:
`collapse={"pool": 30, "guard_top_n": 2, "max_related": 6, "max_neighbors": 3,
"pointer_text": "summary"}`. `pointer_text` is what a pointer says about the
entry it points at: `summary` (default; the entry's `metadata.summary`, one
sentence on what it says, written by the service when an entry is added or
edited, useful_for until then), `useful_for`, `snippet` or `none`.

## Cluster entries

Group a KB's entries by any field. Each field is clustered **independently** and
returned keyed by field, so one call can group "by topic" and "by customer" at
once. The engine is chosen per field (`method="auto"`):

- **Single embedding dimensions** (`content`, `observation`, …) → **vector**
  clustering (KMeans / Agglomerative / HDBSCAN over the stored vectors). When
  `algorithm="auto"` and no `k` is given, HDBSCAN runs first; if it degenerates
  (fewer than 3 clusters or >40% noise — common on single-domain KBs) the
  engine automatically re-runs KMeans with a heuristic k and says so in the
  field's `note`.
- **Multi-valued dimensions** (tags, products, accounts, …) → entries are
  grouped **by their values**; an entry carrying two tags appears in both
  groups. Near-duplicate values merge per `similarity_threshold`.
- **Anything else** (`metadata.customer`, `source`, a `text_only` dimension) →
  **fuzzy** string grouping, so near-duplicate values ("Acme Inc" ≈ "Acme,
  Inc.") merge. **Exception:** values that look like codes or IDs
  (`WHITE12`, `SKU-4471`) are grouped **exactly** and labeled by their dominant
  value — fuzzy-matching identifiers would merge distinct codes. Pass an
  explicit `similarity_threshold` to override.

Omit `fields` to cluster the KB's **primary embedding dimension** (its first
required single dimension) — the right default for custom-schema KBs, whose
`content` column has no embedding.

```python
result = kb.cluster(
    fields=["observation", "themes", "metadata.customer_no"],
    method="auto",              # vector / value-grouping / fuzzy per field
    algorithm="auto",           # vector: HDBSCAN, KMeans fallback on collapse
    similarity_threshold=0.85,  # fuzzy cutoff (1.0 = exact grouping)
    label=True,                 # opt-in names; one batched LLM call per field
    label_sample_size=5,        # representatives per cluster fed to the namer
)

for field_result in result["results"]:
    print(field_result["field"], field_result["method"], field_result["cluster_count"])
    if field_result.get("note"):
        print("  note:", field_result["note"])   # engine advisories land here
    for group in field_result["clusters"]:
        print("  ", group.get("label") or group.get("key"), "→", group["size"])
```

Labeling: the **30 largest** clusters of a field are named in a single batched
LLM call; smaller clusters fall back to their dominant value (fuzzy) or keyword
terms (vector). The tokens spent are reported per field in
`field_result["label_usage"]` (`model`, `input_tokens`, `output_tokens`) so
labeling cost is always visible. ID-like fields skip the LLM entirely.

Cap how large any one cluster may grow with `max_cluster_size` (absolute entry
count) and/or `max_cluster_fraction` (share of the clustered scope, `0..1]`) —
when both are given the stricter cap wins. Oversized vector clusters are
recursively split server-side (KMeans within the cluster) until every cluster
fits; oversized fuzzy groups split into exact-value groups (a single value
repeated past the cap cannot be split — the field's `note` says so); groups of
a multi-valued dimension are never split, since their size is the value's usage
count. Fields in one call are clustered **concurrently** server-side, so one
three-field request beats three single-field requests on wall-clock.

```python
result = kb.cluster(
    fields=["observation"],
    algorithm="kmeans", k=8,
    max_cluster_size=50,        # no cluster larger than 50 entries…
    max_cluster_fraction=0.2,   # …or 20% of the scope, whichever is stricter
)
```

Outliers (HDBSCAN noise) don't have to stay a catch-all. `outlier_strategy`
controls what happens to them on vector fields: `"keep"` (default) leaves them
uncategorized; `"reassign"` absorbs each noise entry into its nearest cluster
when it lies within that cluster's own spread; `"subcluster"` re-clusters the
noise into new clusters flagged `from_noise` so nothing is left uncategorized.
Every vector cluster also reports `mean_member_distance` and a `low_cohesion`
flag marking clusters whose spread is an outlier vs their peers — likely
catch-alls worth a follow-up `subcluster` pass.

```python
result = kb.cluster(fields=["observation"], outlier_strategy="subcluster")
for group in result["results"][0]["clusters"]:
    if group.get("from_noise") or group.get("low_cohesion"):
        print("refined:", group["size"], group.get("keywords"))
```

By default a cluster's returned `members` are its most central entries.
Pass `member_sample="diverse"` to get the nearest-centroid anchor plus greedy
farthest-point picks instead, so fringe sub-themes reach the sample — useful
when members feed a namer or summarizer that should see the whole cluster,
not just its dense core (vector fields only):

```python
result = kb.cluster(
    fields=["observation"],
    max_members_per_cluster=12,
    member_sample="diverse",
)
```

Cluster only the results of a search by passing the same shape as `kb.search`:

```python
result = kb.cluster(
    fields=["observation"],
    search={"dimensions": {"observation": {"query_text": "billing error"}}, "k": 500},
)
```

### Cluster request reference

| Field | Type | Notes |
|---|---|---|
| `fields` | `[str]` | Fields to cluster. Omit → the KB's primary embedding dimension. `metadata.<key>` reads a metadata value; a bare name resolves to a dimension or metadata key. |
| `method` | `auto` \| `vector` \| `fuzzy` | `auto` picks by field type (single embedding dim → vector, multi dim → value grouping, else fuzzy). `vector` on a non-embedding or multi field is a 400. |
| `algorithm` | `auto` \| `kmeans` \| `agglomerative` \| `hdbscan` | Vector only. `kmeans`/`agglomerative` require `k`. `auto` without `k` = HDBSCAN with automatic KMeans fallback on degenerate results; explicit `hdbscan` never falls back. |
| `k` | `int` | Cluster count for kmeans/agglomerative. Omit for `auto`/`hdbscan`. |
| `min_cluster_size` | `int` | HDBSCAN minimum cluster size (default 5). Low values fragment single-domain KBs into many tiny clusters. |
| `metric` | `cosine` \| `euclidean` | Vector distance (default `cosine`). |
| `similarity_threshold` | `float` | Fuzzy cutoff 0..1 (default 0.85; `1.0` = exact). ID-like values force exact grouping unless you pass this explicitly. |
| `search` | `SearchRequest` | Optional — cluster only matching entries. |
| `scope_limit` | `int` | Max entries clustered when no `search` (default 2000). |
| `include_members` / `max_members_per_cluster` | `bool` / `int` | Per-cluster member output. |
| `label` | `bool` | Generate a short label per cluster (off by default — free & deterministic). When on, the 30 largest clusters of a field are named in ONE batched LLM call; the tail gets dominant-value/keyword labels. |
| `label_sample_size` | `int` | When `label=True`, representatives per cluster fed to the namer — nearest-centroid for vector, most-distinct values for fuzzy (default 5). |

Each result is a `FieldClusterResult` with `clusters: [ClusterGroup]`, plus:
`note` (engine advisories: algorithm fallback, exact ID grouping, un-embedded
field warnings), `label_usage` (LLM token accounting when labeling ran),
`silhouette_score` (vector), and each fuzzy group's `key` (dominant value) and
distinct `values`.

---

## Similar pairs — find duplicates and conflicts (beta)

`similar_pairs()` returns the entries that sit closest to each other in one
embedding dimension, best first, with both entries' text: every entry in
scope probes its nearest neighbours in the index, so a whole bank is checked
in one call (16 s for 7,800 entries; the newest 2,000 in about 3 s).

```python
out = kb.similar_pairs(threshold=0.9, limit=50)            # newest 2,000 entries, 3 neighbours each
for p in out["pairs"]:
    print(round(p["similarity"], 3), p["a"]["id"], "|", p["b"]["id"])
out["stats"]   # {"entries_scanned": 2000, "pairs_above_threshold": 12, "truncated": False, "duration_ms": 3300, ...}

kb.similar_pairs(max_entries=20000)                           # the whole bank
kb.similar_pairs(scope={"metadata_filters": {"kind": "rule"}}) # only rules probe; neighbours may be any entry
```

`judge_pairs()` asks a model what each pair IS: `duplicate` (the same facts
twice), `conflicting` (they disagree on what is true or what to do),
`related` (same topic, both needed) or `distinct`, with a confidence, a
one-line reason and a suggested action (`merge`, `keep_both`,
`review_conflict`, `delete_one`). One model call per request, at most 25
pairs, paid by your stored credential when you have one; every call is
audited on the platform. Model failures come back in `status`, never raised.

```python
verdicts = kb.judge_pairs([(p["a"]["id"], p["b"]["id"]) for p in out["pairs"][:20]], speed="thorough")
for j in verdicts["judgements"]:
    print(j["verdict"], round(j["confidence"], 2), j["suggested_action"], "-", j["reason"])
```

With `propose=True` (the default) every judgement also carries a concrete
**proposal** the judge wrote under the bank's rules (one durable fact per
entry, corrections-only lossless merges, companions stay separate with a
pointer, pure subsets go, conflicts are reviewed): `kind` is `merge`,
`keep_separate`, `trim_overlap`, `cross_reference`, `delete_one` or
`review_conflict`, with a rationale and, per entry it would change, the
minimal `edits` the judge wrote (`{"find": "<exact passage>", "replace":
"<new text>"}`; an empty `find` appends a paragraph) plus the resulting
`content` the platform computed from them (`edits_apply_cleanly` is False
when an edit no longer matches the entry). Pairs are judged concurrently, one
model call each; `judge_models` on the scan result names the default judge
model per speed. Once a person approves a proposal, `apply_pair_proposal()` executes
it through the ordinary update (re-embed) and delete paths, skips protected
entries, snapshots each entry first and audits the application:

```python
j = verdicts["judgements"][0]
if j["proposal"]["kind"] in ("merge", "delete_one"):
    out = kb.apply_pair_proposal(verdicts["judgement_id"], j["a_id"], j["b_id"], j["proposal"], reason="duplicate confirmed")
    out["status"], [c["status"] for c in out["changes"]]     # "applied", ["applied", "applied"]
```

The Explorer's **Similar** tab shows the same pairs side by side, judges them
on demand and shows each proposal (current vs proposed text) with
**Approve & apply** and **Dismiss**.

## Retrieval assertions (search-quality regression tests)

Pin queries that MUST retrieve a given entry, then re-check them any time —
your KB's retrieval quality becomes testable instead of vibes:

```python
# "This query should find this entry" — baseline rank/score captured now.
kb.add_assertion(entry_id=entry["id"], query="how do we handle refunds?",
                 notes="core support flow")

kb.list_assertions()                  # all assertions + their baselines
report = kb.run_retrieval_eval()      # re-run every assertion against live search
# → per-assertion current rank/score vs baseline, pass/fail, regressions

kb.get_assertion(assertion_id)        # one assertion's detail
kb.delete_assertion(assertion_id)     # retire it
```

`query` accepts a plain string (searches the primary dimension) or the same
per-dimension shape as `kb.search`. Run the eval after schema changes, bulk
ingests, or dedup sweeps to catch retrieval regressions. Requires `write`
scope to create/delete; `read` to list and evaluate.

---

## Playbooks (procedures returned whole)

Entries are atomic facts found by semantic top-k. A **playbook** is the other
contract: a distinct, named, ordered procedure that is matched as a whole on
its `title` + `when_to_use` and then returned **complete** — every step, in
order — so an agent never runs a runbook with a step missing. A bank keeps one
playbook per task.

```python
# Discover: rank the bank's playbooks by fit to the task at hand
hits = kb.list_playbooks("file kanban cards during the hourly PM sweep")
slug = hits["playbooks"][0]["slug"]

# Fetch the whole procedure (steps in order; cited entries inlined)
playbook = kb.get_playbook(slug)
for step in playbook["steps"]:
    print(step["position"], step["title"], step["body"])

# Write / replace (versioned; every write is snapshotted)
kb.upsert_playbook(
    "pm-hourly-sweep-filing",
    title="PM hourly sweep: filing cards under workstreams",
    when_to_use="Running the hourly PM sweep on a board and deciding which "
                "workstream and milestone each unfiled card belongs to",
    steps=[
        {"title": "List unfiled cards", "body": "kanban_search_tasks(unfiled=true)"},
        {"title": "Assign each card", "body": "kanban_assign_task_to_phase …",
         "kb_entry_id": "<entry holding the filing rule>"},   # optional citation
    ],
    change_note="initial version",
)

kb.list_playbook_versions("pm-hourly-sweep-filing")   # newest first, full snapshots
kb.get_playbook_stats()                                # {"active": n, "draft": n, "superseded": n}
kb.delete_playbook("pm-hourly-sweep-filing")           # snapshots are retained
```

**Branching.** A step may carry a stable `key`, a `kind` (`action`, `decision`
or `end`) and `next`, a list of transitions `{"to": <key>, "when": <condition>,
"limit": <n>}`. A step without `next` flows to the next one. The bank checks
the graph on write (every target resolves, a decision has two or more distinct
conditions, every step is reachable, a loop back needs a `limit`) and
`get_playbook` returns it under `graph`.

```python
kb.upsert_playbook(
    "well-review",
    title="Daily well review",
    when_to_use="Working a flagged well: which checks apply and how to disposition it",
    steps=[
        {"key": "W-001", "title": "Identify the issue", "body": "..."},
        {"key": "W-002", "kind": "decision", "title": "Well test or meter?", "body": "...",
         "next": [{"to": "W-WT", "when": "measured by well test"},
                  {"to": "W-MTR", "when": "has its own meter"}]},
        {"key": "W-WT", "title": "Well test review", "body": "...", "next": [{"to": "W-END"}]},
        {"key": "W-MTR", "title": "Meter trend review", "body": "...", "next": [{"to": "W-END"}]},
        {"key": "W-END", "kind": "end", "title": "Disposition", "body": "..."},
    ],
)
```

**Runs.** A run walks a playbook on a subject and keeps the trail. It is pinned
to the playbook version it started on and only accepts legal transitions.

```python
from gurucloud_kb import PlaybookRunError

run = kb.start_playbook_run("well-review", subject="well 7")
run = kb.advance_playbook_run(run["id"], "Gas down 40% over three days")   # linear step
try:
    run = kb.advance_playbook_run(run["id"], "Has an EFM meter", next_key="W-MTR", reason="metered")
except PlaybookRunError as e:      # illegal_transition | loop_limit | run_not_running | ambiguous_next
    print(e.code, [t["to"] for t in e.legal])

kb.get_playbook_run(run["id"])["trail"]                 # every observation and branch taken
kb.list_playbook_runs("well-review", state="running")
kb.list_playbook_runs(subject="WELL-7")          # every run on one subject, across playbooks
kb.advance_playbook_run(run["id"], "Last test is 5 months old",
                        verdict="flagged", evidence={"last_test": "2026-05-02"})
kb.advance_playbook_run(run["id"], "Well sold", abandon=True, abandon_reason="no longer needed")
```

**Overlap guard.** An `upsert_playbook` whose `when_to_use` scores at or above
the bank's threshold (default 0.82 cosine) against another *active* playbook
raises `PlaybookOverlapError` with `.candidates`. Extend the existing slug
instead, give yours a genuinely different trigger, retire the old one with
`supersedes_slug="old-slug"`, or pass `force=True` when the tasks really are
distinct.

Slugs are kebab-case (2–80 chars). Step `position`s are assigned from list
order. The same three operations are exposed to agents as the MCP tools
`list_playbooks` / `get_playbook` / `upsert_playbook`, and `query_knowledge_bank`
names matching playbooks under `matched_playbooks`.

---

## Explore a KB in the browser

The SDK ships the Knowledge Bank Explorer — the same UI the hosted app serves
at `/knowledgebank/<kb_id>/explore` — and can serve it locally:

```bash
export GURUCLOUD_KB_API_KEY=kb_...
gurucloud-kb ui --kb "My KB"          # opens http://127.0.0.1:8765/?kb=My%20KB
gurucloud-kb ui                       # no --kb: pick from the banks your key can see
```

or from Python:

```python
client.serve_ui("My KB")              # blocks until Ctrl-C; open_browser=False to stay headless
```

A small stdlib server serves the bundled HTML/JS from this package and proxies
the UI's calls through this client, so the API key never reaches the browser
and nothing is installed beyond `gurucloud-kb`. It works against the hosted API
and against a self-hosted platform (`--base-url https://<platform>` with the
service token as the key). The self-hosted platform image also serves the same
UI itself at `/ui`.

Tabs: **Entries** (weighted multi-dimension search, a **Filters** panel built
from `metadata_facets()`: the metadata keys the entries really carry, their
top values, the `source` and a created-date range, applied to browsing, plain
search and LLM-powered search; exact-match selects for text-only dimensions
such as a business bank's `kind`; add / edit / delete; "Promote to playbook"), **Map** (cluster the bank's embeddings with
`kb.cluster()` and see every entry placed by similarity, with playbooks drawn
as step chains linked to the entries they cite), **Playbooks**, **Schema**,
**Quality** (assertions, retrieval-eval runs), **History** (recent queries,
deduplication events, entry event log) and **Connect** (MCP config, server
definition, generated tools).

```python
kb.list_recent_queries(limit=20)   # {"queries": [{query_text, duration_ms, result_count, filters_used, query_source, created_at}, …], "limit": 20}
```

## Agent <-> KB bindings (`gurucloud_kb.agents`)

When several agents share several banks, `gurucloud_kb.agents` keeps who
mounts what, with which access, in one contract, and turns it into the Claude
Agent SDK options at turn time. Prompts, models and schedules stay in your app;
only bindings live here.

```python
import os

from claude_agent_sdk import ClaudeAgentOptions
from gurucloud_kb.agents import (
    AgentSpec, AgentTopologyService, BankRef, Binding, InMemoryBindingStore,
)

banks = [
    BankRef("ops", "Ops KB", "https://kb.example.com/kb/ops/mcp", auth_ref="OPS_KB_TOKEN"),
    BankRef("playbooks", "Playbooks", "https://kb.example.com/kb/play/mcp", kind="playbook"),
]
agents = [
    AgentSpec("base", "Base", baseline=(Binding("base", "playbooks", "read"),)),
    AgentSpec("triage", "Triage", parent_id="base",
              baseline=(Binding("triage", "ops", "capture"),)),
]
service = AgentTopologyService(agents, banks, InMemoryBindingStore())

plan = service.mount_plan("triage", headers_for=lambda b: {"Authorization": f"Bearer {os.environ[b.auth_ref]}"})
options = ClaudeAgentOptions(mcp_servers=plan.mcp_servers, disallowed_tools=list(plan.disallowed_tools))
```

- **Access** per agent and bank: `read` (write tools denied), `read_write`,
  `capture` (write tools denied; `plan.capture_banks` tells you which mounts to
  wrap with your own held-write server) and `removed` (not mounted). An
  optional `allowed_tools` list narrows a binding further; pass
  `available_tools={bank_id: available_tools_from_definition(kb.get_mcp_server_definition())}`
  so the allowlist can deny every other tool the bank serves.
- **Inheritance**: an agent with `parent_id` inherits the parent's code
  baseline; its own bindings win per bank. Overrides never inherit.
- **Overrides** are stored deviations from the baseline. Implement the
  `BindingStore` protocol over your own database (`list_overrides`,
  `get_override`, `write_override`, `delete_override`, `list_events`; write the
  override and its event in one transaction). `AgentTopologyService` owns the
  rules: unknown agents or banks are refused, every change names its actor and
  writes a `BindingOverrideEvent`, and setting the baseline value clears the
  row. If the store cannot be read, mounts fall back to the baseline and the
  plan says so (`overrides_applied=False`, `store_error`).
- **Without the service**: `resolve_mounts(agent, banks, overrides, agents=...)`
  is the same resolution as a pure function, and `build_topology(...)` returns
  the graph document.

**The Agents view.** The bundled UI has an Agents page: a Cytoscape graph of
agents, banks and inheritance, a side panel with each agent's mount plan and
denied tools, and per-binding access edits with a reason and the change
history. Locally:

```bash
gurucloud-kb ui --agents agents.json    # Agents view at http://127.0.0.1:8765/agents
```

`agents.json` is `{"v": 1, "banks": [...], "agents": [...], "overrides": [...]}`
in the `to_dict()` shapes (see `gurucloud_kb.agents.registry`); overrides made
in the local view live in memory. A host serves the same page (`agents.html`,
filled by `ui_server.render_agents_page`) and the same routes by passing each
request to `handle_agent_topology_request(service, method, path, query=...,
body=..., actor=<signed-in user>)`:

| Route | Does |
|---|---|
| `GET /api/agent-topology` | the graph document |
| `GET /api/agent-topology/events?agent=&bank=&limit=` | override history, newest first |
| `GET /api/agent-topology/agents/<agent>/mounts` | one agent's mount plan (headers masked) |
| `PUT /api/agent-topology/overrides` | `{agent_id, bank_id, access, allowed_tools?, reason?}` |
| `DELETE /api/agent-topology/overrides/<agent>/<bank>?reason=` | back to the baseline |

## Manage KBs and API keys (client scope)

```python
client.list_kbs()                     # every KB your key can reach → [KBInfo]
kb = client.get_kb("kb-uuid")         # bind a handle (fetches info)
kb = client.get_kb("Support KB")      # ...or by exact bank name (409 if ambiguous)
client.update_kb("kb-uuid", name="Support KB", description="...")
client.delete_kb("kb-uuid")           # admin scope — irreversible

# API keys (admin scope): mint scoped keys for services / teammates.
key = client.create_api_key(name="reporting-bot", scopes=["read"])
client.list_api_keys()
client.delete_api_key(key["id"])

client.get_mcp_server_definition("kb-uuid")   # same payload as kb.get_mcp_server_definition()
client.get_mcp_server_definition("Support KB")   # by name; the payload carries kb_id + kb_name
client.close()                        # or use `with GuruCloudClient(...) as client:`
```

---

## Use the KB as an MCP server (agent injection)

```python
mcp_def = kb.get_mcp_server_definition()
agent_config = {
    "mcpServers": {
        mcp_def["server_name"]: {
            "type": mcp_def["type"],
            "url": mcp_def["url"],
            "headers": {"Authorization": f"Bearer {api_key}"},
        }
    }
}
# Or mint a dedicated token (admin scope). It expires after 90 days:
pat = kb.generate_pat(token_name="My Agent")
```

`mcp_def["available_tools"]` is exactly what the server serves on
`tools/list`: `query_knowledge_bank`, `report_learning`, `get_kb_entry`,
`edit_kb_entry`, `delete_kb_entry`, `list_playbooks`, `get_playbook`,
`upsert_playbook` — minus whatever the server's own read-only / allow / block
configuration hides — so a gateway can pass the definition through without
hard-coding tool names. The definition also carries `kb_id` and `kb_name`.
`query_knowledge_bank` and `report_learning` are generated from your schema —
every searchable dimension becomes a `<dimension>_query` parameter
automatically.

### Self-hosted platform

A licensed in-tenant deployment of the Knowledge Bank platform (the
`kb-platform` container image, >= 1.1.0) serves the same API and the same
per-bank MCP servers itself. Point the client at it with the platform's
service token — no `kb_` key is involved:

```python
client = GuruCloudClient(
    api_key=platform_service_token,
    base_url="https://kb-platform.<your-container-apps-domain>",
)
kb = client.get_kb("spog-desk-prod-tx")          # bank NAME or UUID
mcp_def = kb.get_mcp_server_definition()         # url = <platform>/kb/<id>/mcp
```

The definition is the platform's own MCP server for that bank: mount it as
is (the Bearer token is the same service token). Its `available_tools` is
exactly what the server's `tools/list` returns — `query_knowledge_bank`,
`report_learning`, `get_kb_entry`, `edit_kb_entry`, `delete_kb_entry`,
generated from the bank's schema — so a gateway that passes the definition
through never needs to hard-code tool names. Platform images >= 1.2.0 also
serve `list_playbooks` / `get_playbook` / `upsert_playbook`.

For a consumer that keeps one server attached and picks the bank per call,
`client.get_platform_mcp_server_definition()` returns the bank-addressed
server (`<platform>/mcp`; every tool takes `kb` = bank name or UUID, plus
`list_knowledge_banks` / `get_knowledge_bank_info`).

Not available on a self-hosted platform (the call raises `APIError` 501):
`generate_pat()`, API-key management, retrieval assertions / evaluation runs,
and deduplication events.

---

## Async

The async client mirrors the sync API exactly — every method is awaitable.

```python
from gurucloud_kb import AsyncGuruCloudClient

async with AsyncGuruCloudClient(api_key="kb_...") as client:
    kb = await client.get_kb("your-kb-uuid")
    results = await kb.search({
        "dimensions": {"content": {"query_text": "JWT", "weight": 1.0}},
        "k": 5,
    })
```

---

## Typed contracts

All request/response shapes are exported as `TypedDict`s / `Literal`s for
editor + agent autocompletion:

```python
from gurucloud_kb import (
    DimensionConfig, DimensionSchema, DimensionType,
    DimensionQuery, SearchRequest, CombinationMode, Aggregation,
    CategoryFilter, EntryInput, EntryResult, KBInfo,
)
```

---

## Module registry harness (`gurucloud_kb.modreg`)

The per-repository **module registry** automation keeps one Knowledge Bank
entry per canonical shared module and retires duplicates only after proving
the replacement equivalent (recorded calls → byte-for-byte replay →
differential fuzzing → production shadow-compare). Its deterministic harness
ships in this package so the automation can run in any repository:

```bash
pip install "gurucloud-kb[modreg]"          # psycopg2 (ledger) + hypothesis (fuzz)
python -m gurucloud_kb.modreg --help        # scan, purity, replay, fuzz, corpus-stats, corpus-to-test, ledger …
python -m gurucloud_kb.modreg scan --root . --json
python -m pytest -p gurucloud_kb.modreg.trace_plugin ...   # harvest a call corpus from your own tests
```

`scan`, `purity`, `replay`, `corpus-stats` and `corpus-to-test` need only the
standard library; `ledger` needs the `modreg` extra's psycopg2 and `fuzz` its
Hypothesis. The canonical source lives in the gurucloudai monorepo under
`services/module_registry/` and is mirrored here byte for byte; agents do not
edit the harness, they file a card.

---

## Writing checks for client-facing text (`gurucloud_kb.client_text`)

Checks and lays out text an application or an agent sends to a person: one idea
per sentence, short bullets, short lists, a short subject. Pure functions, no
network and no API key.

```bash
pip install "gurucloud-kb[client-text]"
python -m gurucloud_kb.client_text body.md --subject "Invoice 1001 is ready"   # exit 0 clean, 3 reword, 2 unreadable
```

```python
from gurucloud_kb.client_text import Budget, lint_text, note_faults, note_html, plain_layout, short_subject

report = lint_text(body, subject=subject)            # structure, subject, wording, filler
if not report.ok:
    print("\n".join(hit.as_line() for hit in report.hits))

# An email the application writes on its own (often model-written text):
tag = f"[{ref}] "
subject = tag + short_subject(title, Budget().subject_chars - len(tag))
faults = note_faults(note)                           # hand these back to the model so it rewrites
text_part, html_part = plain_layout(note), note_html(note)   # last attempt: keep the text, fix the shape
```

| Call | What it does |
|---|---|
| `lint_text(body, subject=, budget=, wording=, filler=, patterns=)` | every fault in one email, as a `LintReport` |
| `structure_hits` / `subject_hits` / `wording_hits` / `filler_hits` | one rule family, as `Hit`s (line, measured, limit, excerpt, fix) |
| `note_hits` / `note_faults` | the shape of a note: 120 words, 6 bullets, no paragraphs, no markdown marks |
| `short_subject(title, limit=60)` | a title cut to its lead clause |
| `plain_layout(text)` / `note_html(text)` | the plain-text and HTML parts of a note |
| `render_email_html(markdown)` | markdown to email-safe HTML with real lists |

Limits are inclusive and live on `Budget` / `NoteBudget`; pass your own to
change them. `patterns` replaces the wording list with your own. The canonical
source is the gurucloudai monorepo (`services/client_text_structure/`); it is
mirrored here byte for byte, so propose a rule change there.

---

## Changelog

### 0.30.3

- **`modreg ledger decide` works on a file the scan never listed.** A duplicate
  that few files import has no ledger row, and deciding it ended in a
  `KeyError` traceback. The command now adds the row, decides it in the same
  transaction and prints `row_added: true`. Run it from the repository root, or
  pass `--root`.
- A path the scanner can never register (missing, excluded, no exports) is
  refused with one line, and nothing is stored.

### 0.30.2

- **`kb.generate_pat()` tokens now expire after 90 days.** They used to never
  expire. The answer carries `expires_at` and `expires_in_days`. Call
  `generate_pat()` again before that date to get the next token.
- Tokens made before this change keep working. Nothing in your code needs to
  change unless you rely on a token lasting longer than 90 days.
- This is a server change. The client only documents it.

### 0.30.1

- **`kb.ingest(deduplicate=...)` is documented as what it is: ignored.** The
  batch route has never deduplicated. Every entry is inserted as a new entry.
  The argument stays so existing callers do not break.
- **A copied `metadata.ingest_pending_entry_id` no longer swallows an add**
  (gurucloudai kanban 19f4a1bc). The server stores it as
  `origin_ingest_pending_entry_id`. Before, an add carrying a value an
  existing entry already had answered with that entry's id and wrote nothing.
  This is a server change: no client upgrade is needed.

### 0.30.0

- **Graph lenses in the Explorer** (gurucloudai kanban a06df45a). The Graph
  tab gets a lens switch: plain, time, authority, contradiction, system, usage,
  and person on banks with a `stakeholders` dimension. A lens repaints the
  same graph and fills a ranked list beside it. It never changes search.
- **`kb.lens_signals(limit=None)`** returns one positional row per entry:
  id, created day, last-changed day, authority tier, times an agent was given
  the entry, and the day of the last time. `columns` names the positions.
  The tier is inferred from kind, audit marks, ruling wording and override
  links (1 ruling, 2 verified, 3 note, 4 overridden).
- **`kb.lens_match(lens, q, limit=None)`** returns the entries about one
  system (`lens="system"`) or one person (`lens="person"`), each with how it
  matched: `tag`, `path` or `text`.
- Both calls are on `AsyncKnowledgeBank` too. They need a KB service that
  serves `GET /graph/lens-signals` and `GET /graph/lens-match`; against an
  older service the Explorer keeps the plain picture and says so.

### 0.29.0

- `kb.propose_edge_relation(..., dry_run=True)` (sync and async) answers whether a
  relation would be added or mapped to one the bank has, and writes no relation and no
  audit event. It also answers on a closed bank, where `would_refuse` is
  `edge_relations_closed`. Needs a hosted API or kb-platform image after `1.21.0`: an
  older one ignores the flag and really adds the relation on an open bank.

### 0.28.3

- **modreg `ledger sync-scan` counts and names the decided rows it re-opens**
  (gurucloudai kanban 3043a55e). Two new output keys:
  `reopened_candidates` (count) and `reopened_candidate_paths` (sorted list).
  They cover `cataloged` / `duplicate_of` rows whose file changed and
  `not_a_module` rows whose export list changed, when the file is still a
  scan candidate. Before, such a row went back to `pending` while the output
  said `new_pending 0` and `reopened_paths []`.
  - Every existing key is unchanged. `new_pending` still counts first-seen
    rows only. `reopened_non_candidates` / `reopened_paths` still cover rows
    that left the candidate set. The two reopened counts never name the same
    row, so their sum is every decided row the call re-opened.
  - The counts are per call: a row still `pending` is not reported again by
    a later `sync-scan`.
- `Ledger.sync_crawl_item(...)` returns `"new"`, `"reopened"` or
  `"unchanged"`. `Ledger.upsert_crawl_item(...)` keeps its bool return
  (`True` when the row is new) and does the same write.

### 0.28.2

- **modreg: a re-opened row always prints the file's current export list**
  (gurucloudai kanban b91e7cb2). `ledger sync-scan` re-opens a decided
  (`cataloged` / `duplicate_of`) row whose file changed after it left the scan
  candidate set. It wrote the new `blob_sha` and kept the export list of the
  last scan that saw the file as a candidate, so `ledger pending` printed a
  stale `exports` array for that row. The re-open now stores the list read
  from the file.
- A row re-opened by an earlier sync-scan and still undecided is kept current
  too: when its file changes again, or when only its stored list is stale
  (a row re-opened by an older version), `blob_sha` and `exports` are
  brought up to date. The `sync-scan` result reports these rows as
  `refreshed_pending` / `refreshed_paths`. A file deleted while its row waits
  is left for the run to retire.
- New in `gurucloud_kb.modreg.scan`: `file_exports(path)` (the export list of
  one file, with no candidacy test, exclude pattern or size cap; `None` when
  it cannot be read) and `source_exports(rel, source)`.
  `Ledger.refresh_decided_non_candidates` takes an optional `exports_of`
  reader and returns a third list, `refreshed`.

### 0.28.1

- **Playbook header is kept when omitted** (gurucloudai kanban be19b9a9):
  `upsert_playbook` (sync and async) no longer requires `title` and
  `when_to_use` on an existing playbook. `title`, `when_to_use` and `summary`
  default to `None`, stay off the request and are kept as stored. The result
  lists them in `header_kept`. A step-only edit sends `patch_steps` and nothing
  else.
- **Behaviour change**: an omitted `summary` used to be sent as `""` and
  blanked the stored summary. It is now kept. Pass `summary=""` to clear it.
- A create without `title` or `when_to_use` raises an `APIError` with code
  `header_required` and writes nothing. A service older than this change
  answers a 422 validation error for a call without them.

### 0.28.0

- **Writing checks for client-facing text** (gurucloudai kanban 5e849bbd): new
  `gurucloud_kb.client_text` package with the `client-text` extra. Checks an
  email body and subject, names the faults in a note, cuts a subject, lays a
  note out and renders it as HTML. Nothing else in the SDK imports it, so the
  base install keeps its one dependency.

### 0.27.2

- **Step-level playbook edits** (gurucloudai kanban 2ff884ae): `upsert_playbook`
  (sync and async) takes `patch_steps=[{"key": ..., "title": ..., "body": ...,
  "body_replace": {"old": ..., "new": ...}, "kb_entry_ids": [...]}]`. Each item
  sets only the given fields on the stored step with that key; every other
  step is carried into the new version unchanged and the result lists
  `steps_patched`.
  - An unknown key, or a `body_replace.old` that does not occur exactly once,
    raises an `APIError` with code `step_patch_refused` and writes nothing.
  - Not together with `steps` or `merge`; pair it with `expected_version`.
  - Needs a service that has the change; an older one ignores the key and
    answers `steps_kept: true`, so check `steps_patched` on the result.
  - `PlaybookStepPatch` and `PlaybookWriteResult.steps_patched` typed.

### 0.27.1

- **modreg `scan` lists annotated constants and CamelCase aliases as exports.**
  A Python file's export list now includes module-level annotated assignments
  that bind a value (`LIMITS: dict[str, int] = {...}`) and plain assignments
  whose name starts with an upper-case letter (`CancelPath = Literal[...]`),
  plus `type X = ...` statements.
  - Still left out: underscore names, a bare annotation with no value,
    lower-case plain assignments and TypeVar / ParamSpec bindings.
  - The first `ledger sync-scan` after upgrading re-opens every `not_a_module`
    row whose export list changed, once.

### 0.27.0

- `kb.update_entry(entry_id, dimensions={...})` (sync and async) changes a
  custom-schema bank's own dimensions in place, sent as `update_dimensions`.
  A string sets a single dimension, a list replaces a multi one.
  - Combining it with `add_*` / `remove_*` raises `ValueError` client-side
    (the server answers 400 `incompatible_fields`).
  - A malformed map (empty, or a value that is not a string or list of
    strings) raises `ValueError` before any request.
  - Self-hosted kb-platform serves it from the release carrying this change;
    an older server refuses the key.

### 0.26.0

- `kb.metadata_facets()` (sync and async) is now a server-side GROUP BY over a
  filtered view. All additions are optional, so existing calls are unchanged.
  - It accepts every `list_entries` filter: `metadata_filters`, `source`, the
    `created_` / `updated_` / `event_` bounds and the `metadata_date_field` window.
    Counts and `total_entries` then describe the filtered entries.
  - `values_offset` pages the values of every facet. `key` facets one metadata key
    and lifts the page size from 100 to 1000.
  - `include_dimensions=True` adds `dimensions`: one facet per list-valued (MULTI)
    schema dimension.
  - `rollup_date_field` adds `latest` and `earliest` to every value, read from an
    ISO-8601 timestamp you keep in entry metadata.
- Needs a hosted API or kb-platform image that serves these parameters on
  `GET /banks/{kb}/metadata-facets`. An older server ignores them and returns the
  whole-bank facets.

### 0.25.0

- Explorer (`gurucloud-kb ui` and every host of the bundle): a business bank's client
  terms show in place on a process. Entries of `kind` `term` (metadata `term` = the
  abbreviation as the client writes it, content opening with what it stands for) are
  underlined wherever the process modal uses them, plurals included. Hover shows the
  meaning; a tap or Enter opens it in a popover above the modal. The modal ends with
  a "Terms on this page" list. A bank with no term entries, or a failed read, shows
  the process unchanged. No SDK API change.
- The kind picker offers the current business vocabulary (workflow, role, system,
  rule, gap, example, term) instead of the generation-1 list.

### 0.24.0

- `kb.get_playbook(..., include_step_knowledge=True)` takes three size limits for the
  step-knowledge block (kb-platform >= 1.16.0; an older platform ignores them):
  `step_knowledge_budget_chars` (the whole block, in serialised characters, never above
  the platform ceiling of 60 000), `step_knowledge_entry_chars` (every body cut to that
  length and marked `excerpt` with `content_chars`; `0` returns handles only) and
  `step_knowledge_max_entries` (entries kept per step; the rest are listed in the
  step's `omitted_ids`). Over the budget, an entry shown under several steps keeps its
  place under one and the other steps list it in `shown_at` (entry id -> that step); further bodies drop to handles
  listed in `knowledge["truncated_ids"]`. `knowledge` reports `max_chars`, `chars`,
  `excerpted`, `repeated` and `omitted`. Read any cut entry with `get_entry`. Sync and
  async. Pass `include_linked_entries=False` with step knowledge, or the linked entries
  travel twice.

### 0.23.0

- `kb.update_entry(..., expected_updated_at=..., expected_content_sha256=...)` sends the
  stale-edit precondition: when the entry changed after you read it (for example a
  dedup merge landed), nothing is written and `StaleEditError` (412 `stale_edit`) is
  raised with the live entry in `current_state`. The keys are also accepted in a raw
  `updates` mapping; on their own they change nothing.

### 0.22.1

- KB Explorer Map: a playbook step that cites several entries now draws one edge to
  each of them that is on the map, not only to the first; its tooltip says how many
  of its cited entries are on the map.

### 0.22.0

- `kb.merge_edge_relation(name, into, swap_ends=False, dry_run=False)` folds a relation
  the bank added into another: its connections are retyped in place, duplicates are
  removed and the relation leaves the list. `kb.retire_edge_relation(name)` drops one
  no connection carries. Both are audited (`merged` / `retired` in
  `kb.edge_relation_events()`).
- Explorer: Merge and Remove on the Relations tab for a relation the bank added, with
  a preview of what a merge would change.

### 0.21.1

- `kb.propose_edge_relation(...)` answers `reversed` with `use_existing`: the proposal
  was mapped to an existing relation that reads from the other end, so connect with
  the two entries swapped. The 40-relation cap on coined relations is gone.

### 0.21.0

- Living relation vocabulary. `kb.edge_types()` lists every relation with its origin
  (`builtin`, `declared`, `coined`), connection count and a sample connection.
  `kb.propose_edge_relation(name, description, inverse=...)` coins a relation on a bank
  opened with `kb.set_edge_relations_open(True)`: a judge first checks that no existing
  relation means the same, and the answer names the relation to use.
  `kb.edge_relation_events()` reads the vocabulary's audit trail.
- Explorer: a Relations tab (colour, meaning, origin and count per relation, the
  connections of the selected one) and a relation legend on the Graph tab that
  filters the picture by relation.
- `kb.list_connections(..., include_ends=True)` returns what each end says under `ends`.

### 0.20.2

- **modreg `ledger decide` refuses a truncated `--kb-entry-id`** (gurucloudai
  kanban 8eee397f): the id must be the full 36-character UUID. A prefix
  (which `get_kb_entry` resolves, hiding the mistake) now exits non-zero
  with nothing stored instead of printing `{"ok": true}`. `ledger close`
  returns `short_kb_ids` and records a carry-forward `short_kb_entry_id`
  finding for each cataloged row stored with a short id by an older version.

### 0.20.1

- **modreg `ledger decide` keeps the stored reason** (gurucloudai kanban
  46252b79): a decide without `--reason` keeps the reason the earlier
  decision recorded, like `--purity` and `--kb-entry-id`, instead of
  writing NULL. `duplicate_of` is kept on a `duplicate_of` re-decide that
  omits it and cleared by any other decision.

### 0.20.0

- **Agent <-> KB bindings** (gurucloudai kanban 5e79423b): new
  `gurucloud_kb.agents` with the v1 binding contract (`BankRef`, `AgentSpec`,
  `Binding`, `BindingOverride`, `BindingOverrideEvent`), `resolve_mounts()`
  (Agent SDK `mcp_servers` + `disallowed_tools`), `build_topology()`, the
  `BindingStore` protocol with an in-memory store, `AgentTopologyService` and
  the host-neutral `handle_agent_topology_request()` route function.
- **Agents view** in the UI bundle (`agents.html`, `js/agents.js`, pure
  `js/agents_model.js`): graph of agents and banks, mount plans, access edits
  with history. `gurucloud-kb ui --agents FILE` serves it at `/agents`; the
  bank picker links to it when the host sets `data-agents-url`
  (`render_index(agents_url=...)`).

### 0.19.5

- **Ask tab: citation provenance and per-call detail** (gurucloudai kanban
  3f60a3d3). Each citation chip in the answer says how the model reached the
  entry (`retrieved`, `walked`, `read`, `pointer`, `unseen`) with a tooltip
  such as "cited · walked, 2 hops from 1c4aaa2c @ step 3", and a footer counts
  the citations reached only by walking the graph. Node tooltips and the
  Selected card list every role an entry played, with its step. Every tool call
  has a "Call details" panel (arguments as sent, timing, counts, raw in/out);
  walks list every node and edge behind "Show all"; steps show their token
  usage. Pure helpers in `ask_model.js`: `citationProvenance`, `provenanceLine`,
  `traceLine`, `callDetail`, `usageText`, `walkByDepth`, `originKind`.

### 0.19.4

- **Metadata-only playbook writes** (gurucloudai kanban d3559de4): `steps` is
  optional on `upsert_playbook` (sync and async). Left as `None` on an existing
  slug the service keeps the stored steps (and their genre) in the new version
  and the result carries `steps_kept: true`; a given list still replaces the
  whole step list, and a create without steps raises an `APIError` with code
  `steps_required`. `PlaybookWriteResult.steps_kept` typed.

### 0.19.3

- **Explorer chrome for human readers** (gurucloudai kanban 39aa973f): the
  header shows the bank description's first sentence, with the full
  description (the bank's MCP charter for agents) behind a "For agents"
  disclosure. When the host's `/info` sends `viewer: {access, can_edit}` and
  `can_edit` is false, the stat tiles, the bank id chip, the Playbooks tab's
  New button and a playbook's Versions / Edit / Delete are hidden; hosts that
  do not send `viewer` behave as before. A process's detail no longer shows
  the agent-facing "not a procedure" banner (the MCP read keeps it), collapses
  the step cards under the hand-off table, and omits an unknown "Created by".

### 0.19.2

- **Similar pairs propose typed edges** (gurucloudai kanban 5567fc2d):
  `PairProposal.edges` lists the connections the judge proposes between the
  pair (`ProposedEdge`: `from_entry_id`, `to_entry_id`, `edge_type`, `note`),
  drawn from the bank's own edge vocabulary (built-ins plus its declared
  `edge_relations`; replace-mode banks only their own). The judge sees the
  edges the pair already has and does not re-propose them.
  `apply_pair_proposal` writes them (source `judge`, symmetric relations both
  ways) and reports `connections_created` / `connection_errors`. Older
  platform images ignore `edges`.

### 0.19.1

- **`PlaybookMergeReport.removed_local`** (gurucloudai kanban d6a3598f, DEC
  request 1931d941): the step keys at `base_version` that your `steps` omitted.
  `upsert_playbook(base_version=..., merge=True)` takes your COMPLETE step
  list, never a patch: a step you leave out is deleted whether or not the
  playbook moved on upstream, and `touched_local` had lumped those deletions in
  with your edits. The new field (and the MCP tool's `merge_hint`) names them.
  Docstrings on `upsert_playbook` and `PlaybookVersionConflictError` say the
  same. Needs a platform image >= 1.14.0 for the field; older images leave it
  absent.

### 0.19.0

- **Concurrency control on `upsert_playbook`** (gurucloudai kanban 25f2c388,
  DEC request 5f5bd33c). `expected_version=<the version you read>` is a
  compare-and-set: the service refuses with `PlaybookVersionConflictError`
  (`live_version`, `changed_keys`) instead of overwriting a newer version;
  `force` never bypasses it. `base_version=<the version you read>, merge=True`
  asks the service to three-way merge your steps onto the live ones under its
  row lock (step key is identity): a step changed on both sides raises
  `PlaybookStepConflictError` (`conflicts`), a merge that changes nothing
  answers `action="unchanged"` with no write, and a real merge reports what it
  did under `merge` (`PlaybookMergeReport`). Needs a platform image >= 1.13.0.
- **`playbook_diff(slug, from_version, to_version=None)`** (sync + async)
  returns the `PlaybookDiff` between two versions of one playbook: header
  changes, steps added / removed / changed (per field) and moved.

### 0.18.0

- **Entries render as markdown** (gurucloudai kanban 22519ae5). The Explorer's
  entry detail renders `content` and `useful_for` through the new escape-first
  `js/markdown_model.js` (headings, lists, fenced code, tables, blockquotes,
  safe-scheme links; literal tags stay visible text) instead of a pre-wrapped
  wall of text, and list cards, similar-pair cards and playbook step links
  show a syntax-stripped preview. `report_learning` / `edit_kb_entry` now ask
  agents to write markdown, so new learnings arrive structured.

### 0.17.1

- **Every search says who searched** (gurucloudai kanban b6ecacba). The
  Explorer stamps `query_source` on each `POST /search`: `explorer` from the
  Entries tab's search box, `explorer_graph` from the Graph tab's query box,
  `explorer_ask` from the Ask tab's `search_knowledge_bank` tool. `kb.search()`
  / `await kb.search()` take `query_source=` (a dict query's own key wins), and
  `kb.ask()` labels its searches `sdk_ask`. Before this the bank's
  `query_performance` rows from these callers landed with a NULL source and
  could not be attributed.

### 0.17.0

- **The Ask agent's tools are the bank's MCP mount tools** (gurucloudai
  kanban 38e21d4d). A run's tools are what an agent on the bank's MCP mount
  sees (`query_knowledge_bank` with its collapse pointers and matched
  playbooks, `get_kb_entry`, `list_playbooks` / `get_playbook`, the process
  tools on a business bank; write tools never), and the Ask tab follows the
  mount as it changes. The host runs those calls server-side: new
  `kb.ask_execute(run_id, call_ids=None)` (`POST
  /banks/{kb}/ask/runs/{id}/execute`) returns `{run_id, step, mount, outputs}`
  and `kb.ask` posts the outputs on with the next step. The three pre-mount
  tools (`search_knowledge_bank` / `read_entry` / `walk_graph`) still run
  through the client, so runs recorded before the mount replay unchanged.
  `ask_config()` reports the mount's `tools` and a `mount` descriptor;
  `get_ask_run` carries the run's `tools` and `mount`. Citations may be
  playbook slugs (`[door-refusal]`) as well as entry ids. Explorer: the Ask
  tab paints `query_knowledge_bank` results as hits with their pointers,
  `get_kb_entry` as read with its connections, a `get_playbook` read lists the
  steps and lights the entries they cite, `get_kb_graph` as a walk; the
  legend names the mount's tools. New types `AskExecute`, `AskToolOutput`.

### 0.16.3

- **Graph tab: the whole-bank picture draws every edge** (gurucloudai kanban
  095e85e4). `MAX_BANK_EDGES` rises from 3,000 to 20,000, so a bank with
  3,630 connections is no longer truncated, and `loadBankEdges` fetches the
  `GET /edges` pages four at a time (kept in offset order, an edge repeated
  by a shifting offset kept once) instead of one after another.

### 0.16.2

- **Ask tab: short bracketed citations become chips** (gurucloudai kanban
  82418401). `citationSegments` now resolves a bracketed id prefix of 4 or
  more characters (`[1585b1c]`) when it matches exactly one known entry; it
  needed 8 before, so an answer whose model drifted to 7-character ids showed
  no chips. Bare hex words still need 8+ characters and a digit. The KB
  service's `extract_citations` applies the same rule, so the run's audit
  row records those citations too.

### 0.16.1

- **Explorer controls carry stable user-action names** (gurucloudai kanban
  812c0da2). Every button, tab, select, checkbox, date and search control in
  the Explorer bundle now has a `data-action` name (`tab_<panel>`,
  `<panel>_<verb>[_<object>]`), the ids it acts on as `data-target-*`
  (`entry_id`, `slug`, `version`, ...) and the value it records as
  `data-record-value`, so a host that loads the Guru user-action recorder
  (the hosted app's `/knowledgebank/<kb>/explore`) records one audit row per
  action with a stable name. The Process search tab also records one
  `psearch_run {mode, query}` row per search the person ran (Enter included)
  through the new `js/record.js` bridge, which is a no-op on the SDK's local
  server and the self-hosted platform `/ui`, where no recorder is loaded.
  Node coverage: `tests/test_kb_explorer_recorder_names.js`.

### 0.16.0

- **modreg scan: src-layout repositories resolve Python imports** (kanban
  3b9f5150). `gurucloud_kb.modreg.scan` indexed module names relative to
  `--root` only, so a package under `src/` imported as `pkg.mod` matched
  nothing, every file had fan-in 0 and `ledger sync-scan --root .` returned
  zero candidates. New `python_source_roots(root)` detects the source roots
  (pyproject `[tool.setuptools.packages.find] where`, `package-dir`, poetry
  `packages[].from`, hatch wheel `packages`, pytest `pythonpath`; setup.cfg
  `package_dir` / `options.packages.find` / `tool:pytest`; pytest.ini and
  tox.ini `pythonpath`; or a top-level `src/` holding packages) and
  `scan_repository` indexes every Python file under each root as well as under
  the repository root (root-relative names win a collision). Emitted paths stay
  repo-relative, so ledger rows keep their keys; `scan_repository(...,
  source_roots=[...])` overrides detection. Run `sync-scan --root .` as before.

### 0.15.0

- **`get_playbook(..., include_step_knowledge=True)`** (kb-platform >= 1.11.0,
  kanban 8d7ecf49). The playbook comes back with `step_knowledge`, keyed by
  step key (else position): per step `linked` (the entry the step cites),
  `cited_by` (learnings whose edge or `metadata.applies_at` names the step)
  with full text and a breadcrumb `"<slug> > <step> > <entry title>"`, and
  `related` semantic matches on the step text, `related_top_k` per bank
  (default 3, 0 disables) over the playbook's own bank plus `related_banks`
  (bank names), summaries only unless `related_full=True`. `knowledge` says
  which banks were searched and which bodies the size cap dropped
  (`truncated_ids`; fetch them with `get_entry`). New TypedDicts
  `StepKnowledgeEntry`, `StepKnowledge`, `PlaybookKnowledge`. Sync and async.

### 0.14.2

- **Playground mode polish.** In `data-mode="playground"` the bundle hides the
  bank description (the host page carries its own intro), leaves the page's
  `<title>` alone, and hides the Ask tab's model / thinking / max-steps knobs
  (`mode_model.js`: `showsBankDescription`, `ownsDocumentTitle`,
  `showsModelKnobs`). Other hosts unchanged.

### 0.14.1

- **Explorer: the Process search tab shows again.** 0.14.0 landed beside the
  host-mode panel list that the playground introduced, and the tab was not in
  that list, so no host rendered it. A tab hash may also carry its own state
  (`#process-search?q=Jess`) and still open that tab.

### 0.14.0

- **Process search.** `kb.search_processes(query, mode="auto"|"person"|"how")`
  searches the documented business processes from the other end: a person or
  role returns every process they are part of and which steps are theirs; a
  situation returns the whole flows that describe it, with `matched_total`,
  each hit's `cast` (distinct people with step counts) and `matched_positions`.
  The Explorer has a matching **Process search** tab: one answer line per
  process ("Does steps 1–3, 6 · receives 4"), the people in the flow (click
  one to pivot), and the process detail opening with the matching hand-offs
  highlighted; the search lives in the URL hash so Back returns to it. Needs
  a KB service that serves `GET /process-search`.

### 0.13.4

- **Ask: a failed step names its cause.** When `POST /ask/step` fails, the
  Ask tab shows the HTTP status the service answered (when the message does
  not already carry it) and, for a non-JSON upstream error page, the page's
  text under a **Details** toggle (`stepFailure` in `ui/js/ask_model.js`,
  pure and Node-tested). The kb service now answers every ask-step crash as
  JSON `{error: ask_step_failed, message, run_id}` and marks the run failed.

### 0.13.3

- **Explorer host mode `playground`.** `#kbx-root` with `data-mode="playground"`
  shows only the Ask and Graph tabs, starts on Ask, labels the host "Public
  playground" and has no Knowledge Banks back link (`ui/js/mode_model.js`,
  pure and Node-tested). Backs the hosted app's public `/playground/ask` page on
  one demo bank. Every other host is unchanged.

### 0.13.2

- **Ask: the model sees every search row.** `search_knowledge_bank` outputs
  (Explorer Ask tab and `gurucloud_kb._ask.search_output`) cut each row's
  `content` to 800 characters (`read_entry` still returns the full text), so
  a k=10 search with its pointers and collapse summary fits the service's
  search cap instead of being cut after 4 to 6 rows. Replaying a run reads
  the whole outputs the service now records beside the capped strings the
  model saw; runs recorded earlier still replay from those strings.

### 0.13.1

- **Explorer Graph tab: the camera stops bouncing.** Clicking an entry flies
  to it along the direction you are already looking from and stays there;
  the engine restart a selection causes no longer triggers a zoom-to-fit.
  The picture is framed once per real change (a search, a picture knob,
  "Whole bank"); a background layout refresh leaves a camera you have moved
  alone; "Show its connections" frames the entry and its neighbours.

### 0.13.0

- **Ask the bank, step by step.** `kb.ask(question, on_step=...)` lets a small
  model (the platform's cheap model, gpt-6-luna by default) work a question
  against the bank the way an agent does: it searches, reads entries, follows
  the pointers retrieval attaches and walks the connection graph through this
  client, then answers with `[id]` citations. Each turn is one
  `kb.ask_step(...)` (`POST /banks/{kb}/ask/step`, the OpenAI Responses API
  behind it); the client executes the returned `tool_calls`
  (`search_knowledge_bank`, `read_entry`, `walk_graph`) and posts the outputs
  back, so a script sees every search and every entry the model touched.
  Runs are recorded per bank: `kb.list_ask_runs()`, `kb.get_ask_run(run_id)`
  (every turn's request, raw response, thinking and tool calls),
  `kb.abandon_ask_run(run_id)`; `kb.ask_config()` says which models are
  offered and whether a model credential exists. Async mirrors on
  `AsyncKnowledgeBank`. New types `AskConfig`, `AskStep`, `AskToolCall`,
  `AskUsage`, `AskRun`, `AskStepRecord`, `AskRunDetail`, `AskRunList`.
- **Explorer Ask tab.** The same loop in the browser: the model's own words
  before each step, every tool call with what came back, and the answer with
  clickable citations on the left; the Graph tab's 3D scene on the right with
  everything the model touched lit up (searched, pointed-at, read, walked,
  cited). Run without stopping or step through with "Next step"; click a step
  to see the bank as it looked then; replay any past run from the audit trail.

### 0.12.0

- **Range-filter on your own event date.** `metadata_date_field` with
  `metadata_date_after` / `metadata_date_before` on `kb.search(...)`,
  `kb.list_entries(...)`, the `scope` of `kb.similar_pairs(...)` and the
  search / expanded-search bodies ranges on an ISO-8601 timestamp you keep
  under that metadata key (or dotted path, e.g. `email.sent_at`), for a
  backfilled corpus whose `created_at` is only the import date. The service
  parses the value: an offset is converted to UTC, a naive value is UTC, a
  bare date is midnight UTC, anything else is out of the window. The field
  needs at least one bound.
- **`kb.cluster(scope=...)`**: cluster the newest `scope_limit` entries that
  pass the list filters (`metadata_filters`, `source`, the time window, the
  metadata-date window) without a query; the result's `scope["source"]` is
  `"filtered"`. Mutually exclusive with `search`.

### 0.11.0

- **Explorer Graph tab in 3D.** The tab now draws the bank with a three.js
  force graph: the answer to a query lights up inside the whole bank and the
  rest shrinks (or hides, or only dims), particles travel along the edges the
  agent was told about, and any node flies into view on click. A Layout
  control places entries by meaning instead of by edges, using a 3-axis
  projection of their embeddings computed by the service.
- **`kb.graph_layout(space=...)`** and **`kb.recompute_graph_layout(space=...)`**
  (`GET/POST /banks/{kb}/graph/layout[/recompute]`): positions in [-1, 1] for
  the connected entries in the `content`, `useful_for` or `both` embedding
  space (UMAP when installed, else t-SNE over PCA, else PCA; `run.method`
  says which). The first call answers `computing` and starts the projection;
  a `stale` layout is served while it refreshes.

### 0.10.0

- **Per-bank edge relations.** `kb.edge_relations()` returns the bank's
  effective relation vocabulary and `kb.set_edge_relations([...],
  replace_defaults=False)` declares it (async mirrors on `AsyncKnowledgeBank`).
  New types `EdgeRelationConfig`, `EdgeRelation`, `EdgeRelationVocabulary`,
  `BuiltinEdgeType` and `BUILTIN_EDGE_TYPES`. `EdgeType` widens from a
  `Literal` to `str`, so a declared relation type-checks in `kb.connect`.
  The Explorer's connect form lists the bank's own relations. Needs a
  platform that serves `/edge-relations` (hosted GuruCloud, or kb-platform
  1.8.0 and later); older platforms answer 404 and the Explorer falls back to
  the built-ins.

### 0.9.0

- **Explorer Graph tab.** Search the bank the way an agent does (top-K,
  collapse on/off, neighbors per result) and see the answer twice: as the
  agent reads it (ranked results, `related` pointers with relation, kind,
  text and note, the collapse summary, raw JSON on demand) and as a graph
  (retrieved entries, the entries the pointers name, the edges between them,
  optionally every other connection of the results, one-hop expansion from
  any node). With no query the tab draws the whole bank as constellations:
  every `entry_edges` row, laid out component by component with no
  overlapping nodes. UI bundle only; no SDK API change.

### 0.8.0

- **Entry connections (knowledge graph).** `kb.connect(from, to, relation)`,
  `kb.add_connections([...])`, `kb.connections(entry_id)`, `kb.disconnect(edge_id)`,
  `kb.list_connections(...)`, `kb.connection_stats()`, `kb.graph(root, depth=...)`
  and `kb.backfill_connections(dry_run=...)` over the new per-bank
  `entry_edges` table (typed, directed, foreign keys to both entries, audited).
  Deleting an entry bridges A -> B -> C to A -> C.
- **`search(..., collapse=True)`** folds connected results into one
  representative each with `related` pointers and refills the freed slots.
  Every pointer carries the edge's `note` (how that entry pertains) and a
  `kind`: `folded` (was in the pool) or `neighbor` (one hop off the results,
  not fetched; `max_neighbors` per result, default 3). The hosted
  `query_knowledge_bank` tool collapses by default.
- **Explorer:** connections on the entry detail (add, remove, open the other
  entry) and a graph view of an entry's neighbourhood.

### 0.7.2

- **Explorer: collapsible Filters panel.** The Entries tab's Filters card starts
  collapsed (it is tall), its header line says how many metadata keys the bank
  has and how many filters are active, and a click expands it; the choice is
  remembered per bank. Active filters stay visible as removable chips above the
  list either way.

### 0.7.1

- **Explorer: multi-select and bulk actions.** Every entry card has a checkbox
  and the Entries tab a bulk bar: *Select all shown*, *Set metadata…* (one key
  and a typed value merged into every selected entry through the per-entry
  update) and *Delete…* (confirmed, then one audited delete per entry).
- **Explorer: key finder.** The Filters panel gets a *Find a key* input (type
  part of a metadata key to get its select) and a *Who acted on it* row listing
  the bank's `*_by` / reviewer / owner keys, so a bank with hundreds of keys
  still filters by the person who approved, decided or filed an entry.
- No SDK API change; the bundle is served by `gurucloud-kb ui` and by the
  platform image, whose `/ui` modules now revalidate on every load.

### 0.7.0

- **Similar pairs (beta).** Judgements carry a concrete `proposal` (kind, rationale,
  minimal find/replace `edits` per changed entry with the resulting `content`) written under the bank's rules, judged one pair per concurrent model call; `kb.apply_pair_proposal(judgement_id, a_id, b_id, proposal, reason=)` executes an approved one (audited, protected entries skipped, snapshots returned).
- **Similar pairs (beta).** `kb.similar_pairs(field=, threshold=, neighbors=,
  limit=, max_entries=, scope=)` (sync and async) returns the bank's most
  similar entry pairs from the embeddings with both entries' text and scan
  stats; `kb.judge_pairs(pairs, speed=, model=, reasoning_effort=,
  timeout_seconds=, context=)` has a model classify each pair as duplicate /
  conflicting / related / distinct with a reason and a suggested action
  (audited on the platform; failures reported in `status`). New types
  `SimilarPairsResult`, `SimilarPair`, `PairEntry`, `PairJudgement`,
  `JudgePairsResult`. The Explorer gains a **Similar** tab. Needs a hosted API
  or kb-platform image that serves `POST /banks/{kb}/similar-pairs`.

### 0.6.0

- **Filter entries by what they actually carry.** `kb.list_entries(...)` (sync
  and async) takes `metadata_filters=` (JSONB containment; a list value means
  "contains"), `source=` and the `created_/updated_/event_` time bounds, applied
  server-side before pagination. New `kb.metadata_facets(max_values=,
  max_keys=)` returns every metadata key the bank's entries carry with entry
  counts, distinct counts and the most common typed values, plus the `source`
  facet (types `MetadataFacets`, `MetadataFacet`, `MetadataFacetValue`,
  `SourceFacet`). `search_expanded(..., source=)` and a `"source"` key in a
  dict `search` request filter on the source column. The Explorer's Entries
  tab gains a Filters panel built from the facets. Needs a hosted API or a
  kb-platform image that serves `GET /banks/{kb}/metadata-facets`.

### 0.5.6

- **`update_entry` has typed keyword arguments and refuses unknown fields.**
  `kb.update_entry(entry_id, content=..., useful_for=..., metadata=...,
  systems=..., tasks=..., add_systems=..., remove_systems=..., add_tasks=...,
  remove_tasks=...)` (sync and async) maps to the server's update fields;
  `metadata=` merges. The raw `updates` mapping is still accepted, but a key
  outside the server's vocabulary now raises `ValueError` client-side, as does
  giving a field both ways or giving nothing to change. New `EntryUpdate`
  type. Matches the hosted API and kb-platform images built after 1.6.0, which
  now reject unknown update fields (400 `unknown_field` / `validation_error`) instead of
  ignoring them and answering success.

### 0.5.5

- **Playbook metadata patching and a guard that refuses only new overlaps**
  (matches kb-platform 1.6.0). `upsert_playbook(metadata_merge={...})` sets
  the given metadata keys on top of the stored object and deletes a key given
  as `None`, without a prior read; it is refused together with `metadata`. A
  `metadata` replace on an existing playbook now keeps the reserved keys
  `verdicts` and `derived_from` unless they are set to `None`, and the result
  reports them under `metadata_kept`. The overlap guard refuses a write only
  when it would newly overlap another active playbook: editing a playbook
  whose sibling already overlapped it no longer raises `PlaybookOverlapError`,
  and the result lists that sibling under `existing_overlaps`
  (`PlaybookOverlapCandidate`, with `prior_similarity` and
  `already_overlapping`). Older services ignore `metadata_merge`; pass
  `metadata` with the full object against them.

### 0.5.4

- **Processes beside playbooks.** A stored row has a `genre`: `procedure` (a
  playbook, the agent's own ordered procedure, walkable as a run) or `process`
  (business process flow documentation: how the client's people and systems
  move an order, request or exception from trigger to outcome). `list_playbooks(genre=...)`,
  `get_playbook_stats(genre=...)` and `upsert_playbook(genre="process", ...)`
  pass it through; a process step carries `process={"actor", "system", "needs",
  "hands_to", "exceptions", "source"}` (`ProcessStepDetail`; the service refuses
  a non-end step without an actor) and a process can never be started as a run.
  Business banks expose processes through the MCP tools `list_processes`,
  `get_process`, `document_process`, `list_process_versions` and
  `retire_process`. The Explorer's Playbooks tab gains a genre filter, a
  hand-off table on process detail and process fields in the editor.

### 0.5.3

- **modreg: `ledger summary` bootstrap flag.** `bootstrap_complete` is now the
  `bootstrap_complete_at` watermark (the same authority as `pr_budget` and the
  run mode), so a repository with nothing to register no longer reports
  `bootstrap_complete: false` beside `pr_budget.bootstrap_complete: true`.
  The crawl-side fact is reported separately as `crawl_drained` (no pending
  crawl items).

### 0.5.2

- **Verdict vocabulary.** A playbook may declare the verdicts its steps are
  recorded with: `metadata={"verdicts": ["pass", "flagged", "not_applicable"]}`.
  A run of that playbook then refuses a step recorded without one of them:
  `PlaybookRunError` with `code` `verdict_required` or `invalid_verdict` and
  `allowed_verdicts`. The run's `current_step` carries `verdicts`. Playbooks
  without a list accept any verdict, as before.

### 0.5.1

- **Runs on a subject.** `list_playbook_runs()` no longer needs a slug:
  `kb.list_playbook_runs(subject="WELL-7")` returns every run on that subject
  across the bank's playbooks (each row names its `slug`).
- **Verdict and evidence per step.** `advance_playbook_run(..., verdict="flagged",
  evidence={...})` stores a short structured result and the evidence behind it
  on the trail row; both come back on `RunStepRecord`.

### 0.5.0

- **Branching playbooks.** Steps carry a stable `key`, a `kind`
  (`action` | `decision` | `end`) and `next` transitions (`to`, `when`,
  `limit`); a playbook read returns its `graph`. New types `StepKind`,
  `StepTransition`, `PlaybookGraph`. Linear playbooks are unchanged.
- **Playbook runs.** `start_playbook_run`, `advance_playbook_run`,
  `get_playbook_run` and `list_playbook_runs` on `KB` and `AsyncKB` walk a
  playbook on a subject and keep the trail. A refused advance raises
  `PlaybookRunError` (`illegal_transition`, `loop_limit`, `run_not_running`,
  `ambiguous_next`) carrying the legal next steps.
- **Explorer.** The playbook page draws the branch graph and lists runs with
  their trails.

### 0.4.0

- **Module registry harness.** New `gurucloud_kb.modreg` package (the
  `module_registry` automation's scan / purity / tracer / replay / fuzz /
  shadow / ledger tools) with the `modreg` optional-dependency group, so the
  automation runs in repositories other than the platform monorepo:
  `pip install "gurucloud-kb[modreg]"` then `python -m gurucloud_kb.modreg`.
  No change to the KB client API.

### 0.3.0

- **Expanded search speed presets.** `speed="fast"` (default, ~0.8 s) or
  `"thorough"` (~3 s), plus `reasoning_effort` and `timeout_seconds`
  overrides; `expansion.speed` / `expansion.reasoning_effort` report what ran.
- **Expanded search.** `kb.search_expanded(query, ...)` (sync + async): a
  small model reads the bank's dimension descriptions and fills one query per
  dimension; the platform searches the raw query + descriptors in the content
  dimension (weight 3.0), every filled dimension at its schema weight, and the
  lexical arm on the raw words. Returns `{"results", "expansion",
  "search_request"}`; `expansion.status` reports fallbacks, so it is never
  worse than `search()`. Needs kb-platform >= 1.4.0 self-hosted.
- **Client credentials.** `client.credentials.set / list / delete / status`
  (sync + async) store your own OpenAI or Azure OpenAI key, encrypted on the
  platform, so expanded search bills your account; optional per-bank scope
  (`kb=`). Listings carry a fingerprint and hint, never the key.
- **Explorer: "LLM-powered search" toggle.** The Entries search card has an
  off-by-default checkbox, remembered per bank. When it is on, one query box
  goes to `/search/expanded`, and a panel shows what the model searched in each
  dimension, which key paid, and why it fell back to the plain search when it
  did. Works on every host: `gurucloud-kb ui`, the hosted Explorer, and the
  self-hosted platform `/ui`.
- New typed contracts: `ExpandedSearchResult`, `ExpansionInfo`,
  `ExpansionStatus`, `ClientCredentialInfo`, `CredentialProvider`,
  `CredentialSource`, `CredentialStoreStatus`.

### 0.2.6

- **Map: entries are visible inside their clusters.** Cluster and outlier boxes
  now draw with a light fill. They were painted solid, which hid the entry dots
  (Cytoscape ignores the alpha in an `rgba()` colour and uses
  `background-opacity`).
- **Map: "Set aside misfits" toggle.** The option was always on with no control
  in the toolbar, so entries that fit no cluster were left off the map. Uncheck
  it to place every entry. The choice is remembered per bank.

### 0.2.5

- **Live stats in the Knowledge Banks table on every host.** `gurucloud-kb ui`
  and the self-hosted platform `/ui` now feed the table's playbooks, 7d / 24h
  query volume, no-hit rate and recency columns: the SDK server proxies the new
  hosted `GET /api/v1/kb/bank-stats`, and the platform maps
  `/api/kb-explorer-bank-stats` onto its own `GET /api/v1/kb/bank-stats`
  (`/kb/stats-summary`). The bundle reads the feed from `data-stats-url`
  and accepts both the bare and the `{"data": ...}` envelope.

### 0.2.4

- **Knowledge Banks table: access + row actions.** Bank rows carry an
  `access` value (`owner` / `granted` / `admin`) when the host's bank list
  provides one; a granted bank shows a "granted" chip and no Clear / Delete.
  Hosted-app extras switched on by `data-create-url`, `data-api-keys-url` and
  `data-tier-url` on `#kbx-root`: header buttons, a plan badge, and per-row
  Connect / Clear / Delete actions with confirmation dialogs. The SDK server
  and the platform `/ui` are unchanged (no attributes, no actions).

### 0.2.3

Cluster naming and sizing, changed after a measured evaluation on a 2,000-entry
bank (an LLM judge scoring names against members the namer never saw): names
fit 30% of a cluster's unseen members before, 48% after; the core of a cluster
41% before, 63% after.

- **Behaviour change (service-side, affects every client on upgrade of the
  platform, not of this package):** with `algorithm="auto"` and no `k`, the
  automatic cluster count is no longer capped at 10. It is
  `max(sqrt(n/2), n / target_cluster_size)` with `target_cluster_size`
  defaulting to 35, so 2,000 entries give about 57 clusters instead of 10.
  **Pass `k=` (or a larger `target_cluster_size`) to keep a coarse view.** If
  you cache cluster titles keyed on member sets, expect one re-naming pass.
- **`kb.cluster(target_cluster_size=...)`** — entries per cluster the automatic
  count aims for.
- **`kb.cluster(label_sample="spread" | "nearest")`** — which members the namer
  sees. The service default is now `"spread"` (centre out toward the edge) with
  8 samples; `"nearest"` restores the old core-only sample.
  `label_sample_size` is now sent only when you pass it (it used to force 5).
- **`kb.cluster(fields=["*"])`** — cluster across every embedding dimension,
  combined with the schema's search weights (the weighted-sum search score is
  exactly the cosine of the weighted concatenation, so "close" means the same
  thing it means in a query). Limited to 20,000 entries per call.
- **Cluster descriptions.** With `label=True` each cluster now also carries a
  one-sentence `description`. This was the largest measured gain: a name alone
  fit 40% of a cluster's members, name plus description 55-58%. The namer also
  reads each sampled entry's `useful_for` when it has one. `batch` size for
  naming is 20 clusters per call.
- **`kb.cluster(peel_misfits=True)`** — sets aside entries that sit closer to
  another cluster than their own (negative silhouette); with
  `outlier_strategy="subcluster"` they are regrouped and the ones that fit
  nowhere are left unplaced. Measured: names fit 51% of unseen members against
  39%, with 22% of entries unplaced. Opt-in; the Explorer Map turns it on.
- Cluster `keywords` are now distinctive terms (class-based TF-IDF across the
  clusters, up to 8, unigrams and bigrams) instead of raw word counts.
- Limits removed: `max_members_per_cluster` and `label_sample_size` have no
  upper bound; every cluster is LLM-named (the 2,000-cluster ceiling is now an
  optional operator setting); label length trim 60 → 120 characters.
- More robust naming: labels are keyed by cluster number, so a model miscount
  costs one cluster its name instead of a whole 40-cluster batch.

### 0.2.2

- **Knowledge Banks table.** The explorer's bank picker (`gurucloud-kb ui`
  with no `--kb`, the platform `/ui`, and the hosted app) is now a sortable
  table instead of a card grid: filter by name / description / id, sort any
  column (unknown values sink to the bottom), a totals row, and banks with no
  entries and no playbooks hidden behind a "Show empty banks" toggle. When
  the host offers a per-bank live-stats feed (`data-stats-url`; the hosted
  app's `/api/kb-explorer/banks/stats`, backed by the KB service's
  `GET /kb/stats-summary`) the table also shows playbooks, 7d / 24h query
  volume, no-hit rate and last query / last entry recency; without one it
  stands on the bank list's own columns.

### 0.2.1

- **Explorer header counts.** The "Total queries" tile is the bank's lifetime
  query count (from `/info`); the latency tiles are labelled as the KB
  service's last-hour window ("Avg query (1h)", "P95 query (1h)") and read
  "—" when nothing ran in that window instead of a misleading `0.0 ms`. The
  Entries tab caption adds the bank's live total ("… · 4,110 in bank") when
  more entries exist than are loaded. Pure view-model in `ui/js/stats_view.js`.

### 0.2.0

- **Bundled Knowledge Bank Explorer.** The package now ships the explorer UI
  (`gurucloud_kb/ui`) and serves it locally: `gurucloud-kb ui [--kb ID_OR_NAME]`
  (new console script; also `python -m gurucloud_kb ui`) or
  `client.serve_ui(kb)`. A stdlib server proxies the UI's calls through the
  SDK transport so the API key stays server-side. New public helpers
  `serve_ui()` / `start_ui_server()` (the latter binds without blocking, for
  embedding and tests). Works against the hosted API and self-hosted
  platforms; vendored Cytoscape/dagre make the Map tab work offline.
- **`kb.list_recent_queries(limit=50)`** (sync + async) — the bank's most
  recent searches with duration, result count, filters and `query_source`, via
  the new `GET /banks/{kb}/queries` endpoint. Typed as `RecentQueryList`.
- Transport: `post/put/patch/delete` accept `params=` (used by the UI proxy).

### 0.1.19

- **Non-destructive playbook edits** — `upsert_playbook()` now leaves
  `status` and `metadata` out of the request when they are `None` (the new
  default for `status`, previously `"active"`). The service keeps the stored
  values for an existing slug and defaults a new playbook to `active` / `{}`,
  so a read → change-one-step → write round-trip no longer publishes a draft
  or wipes metadata. Pass `metadata={}` to clear it, or `status=...` to change
  it. Requires a platform serving the same contract (hosted, or self-hosted
  image ≥ 1.3.0); older services still treat the absent fields as before.
- **`delete_playbook(slug, reason=..., changed_by=...)`** — optional audit
  fields forwarded as query params; the service appends a tombstone version
  (`deleted: true`, `delete_reason`) so `list_playbook_versions()` still shows
  what was removed and why. The response gains `tombstone_version`.

### 0.1.18

- **`available_tools` is the served surface** — the hosted
  `get_mcp_server_definition()` now lists every tool the bank's MCP server
  serves on `tools/list` (`query_knowledge_bank`, `report_learning`,
  `get_kb_entry`, `edit_kb_entry`, `delete_kb_entry`, `list_playbooks`,
  `get_playbook`, `upsert_playbook`), honouring the server's own read-only /
  allow / block configuration, instead of a hard-coded two-tool list. A
  gateway can pass the definition through without hard-coding tool names.
- **Address a bank by name** — every hosted `/banks/{kb}/...` route (and so
  `client.get_kb(...)`, `client.get_mcp_server_definition(...)` and every
  `KnowledgeBank` method) accepts the bank's exact name as well as its
  `kb_id`, matching the self-hosted platform contract. An ambiguous name is
  a 409 `ambiguous_bank_name` (`APIError`) listing the candidate ids.
- **`kb_id` + `kb_name` on the definition** — `MCPServerDefinition` carries
  both identifiers (hosted and self-hosted, platform image >= 1.2.1), so a
  registry keyed on names recovers the id from the definition itself.
  Requires the hosted API of 2026-09-08 or later.

### 0.1.17

- **Playbooks** — `kb.list_playbooks(query=None, status="active", limit=25,
  min_score=0.0)`, `kb.get_playbook(slug)`, `kb.upsert_playbook(slug, title=,
  when_to_use=, steps=, …)`, `kb.delete_playbook(slug)`,
  `kb.list_playbook_versions(slug)`, `kb.get_playbook_stats()` (sync + async).
  A playbook is a distinct, named, ordered procedure stored beside a bank's
  entries and returned whole; `upsert_playbook` is versioned and raises the
  new `PlaybookOverlapError` (409 `playbook_overlap`, `.candidates`) when it
  collides with another active playbook. New typed contracts: `Playbook`,
  `PlaybookList`, `PlaybookSummary`, `PlaybookStep`, `PlaybookStepInput`,
  `PlaybookWriteResult`, `PlaybookVersion`, `PlaybookStats`, `LinkedEntry`,
  `OverlapCandidate`, `PlaybookStatus`. Requires the hosted API of 2026-09-08
  or a self-hosted platform image >= 1.2.0.

### 0.1.16

- **Self-hosted platform support** — `GuruCloudClient(base_url=<your
  platform>, api_key=<platform service token>)` works against a licensed
  in-tenant Knowledge Bank platform (kb-platform image >= 1.1.0). The
  `kb_` key-prefix rule now applies only to the hosted `base_url`; a
  self-hosted deployment authenticates with its own service token.
  `kb.get_mcp_server_definition()` returns the platform's own MCP server
  URL for the bank (`<platform>/kb/{kb_id}/mcp`), and the new
  `client.get_platform_mcp_server_definition()` returns the bank-addressed
  server (`<platform>/mcp`, tools take `kb`). See "Self-hosted platform".

### 0.1.15

- **Tunable reassign radius** — `cluster()` (sync + async) accepts
  `reassign_percentile` (50-100) controlling how far outside a cluster's
  core `outlier_strategy="reassign"` will absorb noise (a noise entry joins
  its nearest cluster only within that percentile of the cluster's own
  member-to-centroid distances). The server default also moved from p90 to
  p99, measured to absorb most genuinely-belonging noise while staying shy
  on corpora whose noise is truly off-topic. Omitted from the request when
  not set, so older servers keep working.

### 0.1.14

- **Diverse member sampling** — `cluster()` (sync + async) accepts
  `member_sample` (`"nearest"` | `"diverse"`). `"diverse"` returns the
  nearest-centroid anchor plus greedy farthest-point picks so fringe
  sub-themes reach the member sample instead of only the cluster core.
  Requires the 2026-09-01 server deploy; omitted from the request at its
  default, so older servers keep working.

### 0.1.13

- **Outlier refinement** — `cluster()` (sync + async) accepts
  `outlier_strategy` (`"keep"` | `"reassign"` | `"subcluster"`) so vector
  noise can be absorbed into nearby clusters or re-clustered into its own
  `from_noise` clusters instead of staying a catch-all. Vector clusters also
  report `mean_member_distance` and a `low_cohesion` flag marking likely
  catch-all clusters. Requires the 2026-09-01 server deploy; the parameter is
  omitted from the request at its default, so older servers keep working.

### 0.1.12

- **Cluster-size caps** — `cluster()` (sync + async) accepts
  `max_cluster_size` (absolute entries per cluster) and
  `max_cluster_fraction` (share of the clustered scope, `0..1]`; stricter
  wins). Oversized vector clusters are recursively split server-side so the
  caps always hold; fuzzy groups split into exact-value groups; multi-valued
  dimension groups are exempt (noted). Requires the 2026-08-31 server deploy.
- Multiple `fields` in one `cluster()` call are now clustered concurrently
  server-side — one three-field request beats three single-field requests.
- `__version__` re-synced with `pyproject.toml` (had been stuck at 0.1.8).

### 0.1.11

- **Batch ingest returns created entry ids** — `ingest()` responses carry
  `entry_ids`: one created id per input position (`None` for rows that
  errored), so callers can map inputs to created entries. Typing/docs only on
  the client; requires the 2026-08-24 server deploy (PR #3402).

### 0.1.10

- **Entry reads now carry custom dimension values and timestamps** — the API's
  `list_entries()`, `get_entry()`, and `search()` results include a
  `dimensions` object with every non-default embedded dimension's value(s)
  (SINGLE → str, MULTI → list[str]; empty `{}` on default-schema KBs), and
  `created_at` / `updated_at` are populated on list/get responses (previously
  null). `EntryResult` documents the new key. No client behavior change —
  typing/docs only; requires the 2026-07-03 server deploy or later.

### 0.1.9

- **`kb.cluster()` / `await kb.cluster()` omit `fields` when not given** — the
  server now picks the KB's primary embedding dimension (first required SINGLE
  dimension), so custom-schema KBs no longer degrade to fuzzy grouping over a
  raw `content` column that has no embedding. Server-side improvements shipped
  alongside: MULTI dimensions (tags, products, ...) are now clusterable (entries
  grouped by their values), degenerate auto-HDBSCAN results fall back to KMeans
  with a heuristic k, ID-like values are grouped exactly with dominant-value
  labels, and each field result carries an optional `note` plus `label_usage`
  token accounting.

### 0.1.8

- **Removed `DimensionConfig.show_in_results`** — the deprecated, inert
  per-dimension flag (deprecated in 0.1.3) has been removed. It never controlled
  MCP output; use `response_fields` (`mcp_response_fields`) to choose the keys
  the MCP tools return. Stored schemas that still carry the key keep parsing —
  the unknown field is ignored.

### 0.1.7

- **`label_sample_size` on `kb.cluster()` / `await kb.cluster()`** — when
  `label=True`, how many representative entries per cluster are sent to the
  labeler (default 5). Server-side, cluster naming became one batched LLM call
  per field instead of one call per cluster, so labeled clustering no longer
  slows linearly with cluster count and names come out mutually distinct.

### 0.1.6

- **`kb.update()` / `await kb.update()`** — update a KB's name and/or
  description in place (`write` scope; also `client.update_kb(kb_id, ...)`).
  The description drives both the agent-facing `initialize.instructions` and
  the `description` returned by `get_mcp_server_definition()` (see *Update the
  name / description* above) — there is no separate setter for those surfaces.
- Corrected stale docstrings that claimed KB-management methods "return a
  token".

### 0.1.5

- Restore the `py.typed` marker (PEP 561) so type checkers pick up the SDK's
  inline types. It was inadvertently dropped in 0.1.2–0.1.4; the `Typing ::
  Typed` classifier had been advertised without it. No API changes.

### 0.1.4

- **`kb.cluster()` / `await kb.cluster()`** — group a KB's entries by any
  field. Embedding dimensions cluster by vector similarity (KMeans /
  Agglomerative / HDBSCAN); metadata/text fields cluster by fuzzy string match.
  Cluster the whole KB or a search result set; results are returned keyed per
  field. New typed contracts: `ClusteringResult`, `FieldClusterResult`,
  `ClusterGroup`, `ClusterMember`, `ClusterScope`, `ClusterMethod`,
  `ClusterAlgorithm`. Backed by `POST /api/v1/kb/banks/{id}/cluster`.

### 0.1.3

- **`response_fields` / `kb.set_response_fields()`** — choose which extra keys a
  KB's MCP tools return beyond `id` + `content` (see *Choose which fields the
  MCP tools return* above). Set on `create_kb(...)` or later via
  `kb.set_response_fields([...])`; needs `write` scope. Backed by
  `mcp_response_fields` on `DimensionSchema`.
- **`allow_updates` / `kb.set_allow_updates()`** — accumulate-only KBs (dedup
  never merges/overwrites).
- **Deprecated `DimensionConfig.show_in_results`** — this per-dimension flag is
  not enforced and never controlled MCP output; use `response_fields`
  (`mcp_response_fields`) instead. The field is kept only for backward
  compatibility of stored schemas.

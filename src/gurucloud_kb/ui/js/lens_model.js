/* Graph lenses — pure logic (no DOM, no WebGL, no fetch).

   A lens is a named way to read the same knowledge graph: which entries
   count, which relations count, what ranks first. The Graph tab keeps one
   picture of the bank and a lens repaints it (kanban a06df45a; the dig that
   chose these lenses is KB entry dc9c1272, owner review 329cd853).

   A lens is a VIEW. It never changes what search returns: measured on real
   agent queries, no lens beat the plain ranking.

   Inputs the tab holds or fetches:
     • the bank's edges (GET /edges, already loaded for the picture);
     • per-entry signals (GET /graph/lens-signals: created day, last-changed
       day, inferred authority tier, agent deliveries);
     • for the system and person lenses, a match (GET /graph/lens-match).

   lensView() turns those into what graph.js draws: the edges that count,
   a colour and a role per entry, the entries to light up, a ranked list, a
   legend and a caption. Deterministic, so Node tests it
   (tests/test_kb_explorer_lens_model.js). */

import { dimsOf } from './schema_utils.js';

/** Relations where the FROM entry wins over the TO entry. */
export const OVERRIDE_RELATIONS = Object.freeze(['supersedes', 'corrects']);
export const CONTRADICTION_RELATIONS = Object.freeze([...OVERRIDE_RELATIONS, 'conflicts_with']);
export const PERSON_DIMENSION = 'stakeholders';
export const TIME_WINDOW_DAYS = 30;
export const RANK_LIMIT = 12;

/* Colours: three categorical sets and one ordinal ramp, each checked against
   the stage background (#0f1719) for colour-vision separation and contrast.
   Grey is context, never a category. Every colour also has a legend label,
   a tooltip role and a line in the ranked list, so none stands alone. */
const AQUA = '#00a888';
const YELLOW = '#d28e05';
const VIOLET = '#9887ef';
const ORANGE = '#e76624';
const BLUE = '#338ced';
const CONTEXT = '#8fa6aa';
const FAINT = '#55666a';
export const USAGE_RAMP = Object.freeze(['#1757ac', '#338ced', '#9dc8f7']);

export const TIERS = Object.freeze({
  1: { label: 'Ruling or standard', color: YELLOW },
  2: { label: 'Verified or audited', color: AQUA },
  3: { label: 'Agent note', color: CONTEXT },
  4: { label: 'Overridden or outdated', color: VIOLET },
});

const ROLES = Object.freeze({
  new: { label: 'New in the window', color: AQUA },
  edited: { label: 'Edited in the window', color: YELLOW },
  later: { label: 'Changed after the date', color: VIOLET },
  overridden: { label: 'Overridden', color: VIOLET },
  wins: { label: 'Overrides another entry', color: AQUA },
  conflict: { label: 'Marked as conflicting', color: YELLOW },
  tag: { label: 'Tagged with it', color: AQUA },
  path: { label: 'Cites a file path that names it', color: ORANGE },
  text: { label: 'Names it in the text', color: BLUE },
  never: { label: 'Never given to an agent', color: FAINT },
  low: { label: 'Given 1 to 4 times', color: USAGE_RAMP[0] },
  mid: { label: 'Given 5 to 19 times', color: USAGE_RAMP[1] },
  high: { label: 'Given 20 times or more', color: USAGE_RAMP[2] },
});

/** One spec per lens: what counts, which relations, what ranks first, and
    the limit a reader must know. `needs` says what the tab has to fetch. */
export const LENSES = Object.freeze([
  { key: 'plain', name: 'Plain', needs: null,
    counts: 'Every entry that has a connection.', relations: 'All of them.', ranks: 'Nothing is ranked.', limit: '' },
  { key: 'time', name: 'Time', needs: 'signals',
    counts: 'Entries and links that existed on the chosen date.', relations: 'All, created on or before the date.',
    ranks: `What changed in the ${TIME_WINDOW_DAYS} days before the date, newest first.`,
    limit: 'Entries are edited in place and the earlier text is not kept. This shows what existed on a date, not what it said then.' },
  { key: 'authority', name: 'Authority', needs: 'signals',
    counts: 'Every entry, coloured by how far to trust its source.', relations: 'All of them.',
    ranks: 'Rulings and standards, then verified entries, most used first.',
    limit: 'The tier is inferred from the entry kind, audit marks, ruling wording and override links. No field records who stands behind an entry.' },
  { key: 'contradiction', name: 'Contradiction', needs: null,
    counts: 'Entries that override another entry, and the entries they override.', relations: 'supersedes, corrects, conflicts with.',
    ranks: 'Override links, newest first.',
    limit: 'Only linked pairs show. Two entries that disagree with no link between them are not found here.' },
  { key: 'system', name: 'System', needs: 'match',
    counts: 'Entries about one table, route, service or file.', relations: 'All links between those entries.',
    ranks: 'Tagged entries first, then cited file paths, then text matches.',
    limit: 'System tags are free text, so the match also reads cited file paths and the entry text.' },
  { key: 'usage', name: 'Usage', needs: 'signals',
    counts: 'Every entry, sized by how often agents were given it.', relations: 'All of them.',
    ranks: 'Most often given to agents first.',
    limit: 'The count says an agent was given the entry in its top results. It does not say the agent used it.' },
  { key: 'person', name: 'Person', needs: 'match',
    counts: 'Entries where one person is a stakeholder or is named.', relations: 'All links between those entries.',
    ranks: 'Entries tagged with the person first, then text matches.',
    limit: 'A person can be stored under several spellings. The match is by text, so a name also finds its longer forms.' },
]);

const LENS_BY_KEY = new Map(LENSES.map((l) => [l.key, l]));
const DAY_RE = /^\d{4}-\d{2}-\d{2}$/;
const MAX_QUERY = 200;
const MIN_QUERY = 2;

export function lensSpec(key) { return LENS_BY_KEY.get(key) || LENS_BY_KEY.get('plain'); }

/** The lenses a bank can show: the person lens needs a stakeholder tag dimension. */
export function availableLenses(schema) {
  const hasPeople = dimsOf(schema).some((d) => d && d.name === PERSON_DIMENSION && d.dimension_type === 'multi');
  return LENSES.filter((l) => l.key !== 'person' || hasPeople);
}

/** Normalise the stored lens settings; an unknown or unavailable lens falls back to plain. */
export function lensOptions(o = {}, schema = null) {
  const keys = new Set(availableLenses(schema).map((l) => l.key));
  const text = (v) => String(v || '').replace(/\s+/g, ' ').trim().slice(0, MAX_QUERY);
  return {
    lens: keys.has(o.lens) ? o.lens : 'plain',
    date: DAY_RE.test(String(o.date || '')) ? String(o.date) : '',
    system: text(o.system),
    person: text(o.person),
  };
}

/** Whether a system / person query is long enough to send. */
export function queryReady(q) { const n = String(q || '').trim().length; return n >= MIN_QUERY && n <= MAX_QUERY; }

function dayOf(value) { const s = String(value || '').slice(0, 10); return DAY_RE.test(s) ? s : ''; }

/** `day` shifted by `n` days (UTC), as YYYY-MM-DD. */
export function addDays(day, n) {
  const d = new Date(`${day}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return '';
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

/** GET /graph/lens-signals as a lookup. Rows are positional; `columns` names
    them, so a service that adds a column later does not break the tab. */
export function indexSignals(body) {
  const cols = body && Array.isArray(body.columns) ? body.columns : [];
  const at = (name) => cols.indexOf(name);
  const [iId, iCreated, iUpdated, iTier, iQueries, iLast] = ['id', 'created', 'updated', 'tier', 'agent_queries', 'agent_last'].map(at);
  const byId = new Map();
  let minDay = '';
  let maxDay = '';
  ((body && body.rows) || []).forEach((r) => {
    if (!Array.isArray(r) || iId < 0 || !r[iId]) return;
    const created = dayOf(r[iCreated]);
    const updated = dayOf(r[iUpdated]) || created;
    byId.set(String(r[iId]), {
      id: String(r[iId]), created, updated, tier: TIERS[r[iTier]] ? Number(r[iTier]) : 3,
      agentQueries: Math.max(0, Number(r[iQueries]) || 0), agentLast: dayOf(r[iLast]),
    });
    if (created && (!minDay || created < minDay)) minDay = created;
    if (updated && updated > maxDay) maxDay = updated;
  });
  return {
    byId, minDay, maxDay,
    entryCount: Number(body && body.entry_count) || byId.size,
    returned: byId.size,
    truncated: Boolean(body && body.truncated),
  };
}

function entryEdges(edges) { return (edges || []).filter((e) => e && e.from_entry_id && e.to_entry_id); }
function endpoints(edges) { const ids = new Set(); edges.forEach((e) => { ids.add(e.from_entry_id); ids.add(e.to_entry_id); }); return ids; }
function plural(n, one, many) { return `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`; }
function legendOf(counts, keys) { return keys.map((k) => ({ key: k, color: ROLES[k].color, label: ROLES[k].label, count: counts[k] || 0 })); }
function short(id) { return String(id).slice(0, 8); }

function blank(key, edges, extra = {}) {
  return { key, state: 'ready', edges, paint: new Map(), val: null, lit: null, ranked: [], rankTitle: '', legend: [], caption: '', ...extra };
}

/** The latest day anything in the bank carries: an entry's last change or a link's creation. */
export function latestDay(signals, edges) {
  let day = (signals && signals.maxDay) || '';
  (edges || []).forEach((e) => { const c = dayOf(e && e.created_at); if (c > day) day = c; });
  return day;
}

function timeView(edges, signals, date) {
  const D = date || latestDay(signals, edges);
  if (!D) return blank('time', edges, { state: 'empty', caption: 'No dated entries.' });
  const from = addDays(D, -TIME_WINDOW_DAYS);
  const existed = (id) => { const s = signals.byId.get(id); return !s || !s.created || s.created <= D; };
  const kept = edges.filter((e) => { const c = dayOf(e.created_at); return (!c || c <= D) && existed(e.from_entry_id) && existed(e.to_entry_id); });
  const roleOf = (s) => {
    if (!s.created || s.created > D) return null;
    if (s.created > from) return 'new';
    if (s.updated > s.created && s.updated > from && s.updated <= D) return 'edited';
    return s.updated > D ? 'later' : null;
  };
  const describe = (s, role) => (role === 'new' ? `new on ${s.created}` : role === 'edited' ? `edited on ${s.updated} (first written ${s.created})` : `changed again on ${s.updated}`);
  const drawn = endpoints(kept);
  const paint = new Map();
  const counts = { new: 0, edited: 0, later: 0 };
  const changes = [];
  let existing = 0;
  signals.byId.forEach((s) => {
    if (!s.created || s.created > D) return;
    existing += 1;
    const role = roleOf(s);
    if (s.updated > D) counts.later += 1;
    if (role === 'new' || role === 'edited') { counts[role] += 1; changes.push({ id: s.id, why: describe(s, role), day: role === 'new' ? s.created : s.updated }); }
    if (role && drawn.has(s.id)) paint.set(s.id, { color: ROLES[role].color, role: describe(s, role) });
  });
  kept.forEach((e) => {
    const c = dayOf(e.created_at);
    if (OVERRIDE_RELATIONS.includes(e.edge_type) && c > from && c <= D) changes.push({ id: e.from_entry_id, why: `${e.edge_type} ${short(e.to_entry_id)} on ${c}`, day: c });
  });
  changes.sort((a, b) => (a.day < b.day ? 1 : a.day > b.day ? -1 : a.id.localeCompare(b.id)));
  return blank('time', kept, {
    date: D, paint, legend: legendOf(counts, ['new', 'edited', 'later']),
    ranked: changes.slice(0, RANK_LIMIT).map(({ id, why }) => ({ id, why })),
    rankTitle: `Changed in the ${TIME_WINDOW_DAYS} days before ${D}`,
    caption: `${plural(existing, 'entry', 'entries')} existed on ${D} · ${plural(counts.later, 'was', 'were')} changed later`,
  });
}

function authorityView(edges, signals) {
  const drawn = endpoints(edges);
  const paint = new Map();
  const counts = { 1: 0, 2: 0, 3: 0, 4: 0 };
  const top = [];
  signals.byId.forEach((s) => {
    counts[s.tier] += 1;
    if (drawn.has(s.id)) paint.set(s.id, { color: TIERS[s.tier].color, role: TIERS[s.tier].label });
    if (s.tier <= 2) top.push(s);
  });
  top.sort((a, b) => a.tier - b.tier || b.agentQueries - a.agentQueries || a.id.localeCompare(b.id));
  return blank('authority', edges, {
    paint,
    legend: [1, 2, 3, 4].map((t) => ({ key: `tier-${t}`, color: TIERS[t].color, label: TIERS[t].label, count: counts[t] })),
    ranked: top.slice(0, RANK_LIMIT).map((s) => ({ id: s.id, why: `${TIERS[s.tier].label} · given to agents ${plural(s.agentQueries, 'time', 'times')}` })),
    rankTitle: 'Highest authority first',
    caption: `${plural(counts[1], 'ruling or standard', 'rulings or standards')} · ${plural(counts[4], 'entry', 'entries')} overridden or outdated`,
  });
}

function contradictionView(edges) {
  const kept = edges.filter((e) => CONTRADICTION_RELATIONS.includes(e.edge_type));
  if (!kept.length) return blank('contradiction', kept, { state: 'empty', caption: 'No override or conflict links in this bank.' });
  const overridden = new Set();
  const winners = new Set();
  const conflicted = new Set();
  kept.forEach((e) => {
    if (OVERRIDE_RELATIONS.includes(e.edge_type)) { winners.add(e.from_entry_id); overridden.add(e.to_entry_id); }
    else { conflicted.add(e.from_entry_id); conflicted.add(e.to_entry_id); }
  });
  const paint = new Map();
  const counts = { overridden: 0, wins: 0, conflict: 0 };
  endpoints(kept).forEach((id) => {
    const role = overridden.has(id) ? 'overridden' : winners.has(id) ? 'wins' : 'conflict';
    counts[role] += 1;
    paint.set(id, { color: ROLES[role].color, role: ROLES[role].label });
  });
  const pairs = [...kept].sort((a, b) => { const x = String(a.created_at || ''); const y = String(b.created_at || ''); return x < y ? 1 : x > y ? -1 : String(a.id).localeCompare(String(b.id)); });
  const links = kept.filter((e) => OVERRIDE_RELATIONS.includes(e.edge_type)).length;
  return blank('contradiction', kept, {
    paint, legend: legendOf(counts, ['overridden', 'wins', 'conflict']),
    ranked: pairs.slice(0, RANK_LIMIT).map((e) => {
      const day = dayOf(e.created_at);
      return { id: e.from_entry_id, other: e.to_entry_id, why: `${String(e.edge_type).replace(/_/g, ' ')} ${short(e.to_entry_id)}${day ? ` on ${day}` : ''}${e.note ? `: ${e.note}` : ''}` };
    }),
    rankTitle: 'Override links, newest first',
    caption: `${plural(links, 'override link', 'override links')} · ${plural(counts.overridden, 'overridden entry', 'overridden entries')} · ${plural(kept.length - links, 'conflict link', 'conflict links')}`,
  });
}

const VIA_ORDER = { tag: 0, path: 1, text: 2 };

function matchView(key, edges, signals, query, match) {
  const noun = key === 'person' ? 'a person' : 'a table, route, service or file';
  if (!queryReady(query)) return blank(key, edges, { state: 'needs-query', caption: `Type the name of ${noun}.` });
  if (!match) return blank(key, edges, { state: 'loading', caption: `Looking for entries about “${query}”…` });
  const rows = (match.matches || []).filter((m) => m && m.id).map((m) => {
    const vias = (Array.isArray(m.via) ? m.via : []).filter((v) => VIA_ORDER[v] !== undefined).sort((a, b) => VIA_ORDER[a] - VIA_ORDER[b]);
    const s = signals ? signals.byId.get(m.id) : null;
    return { id: String(m.id), via: vias[0] || 'text', vias, agentQueries: s ? s.agentQueries : 0 };
  });
  if (!rows.length) return blank(key, edges, { state: 'empty', caption: `No entry is about “${query}”.` });
  rows.sort((a, b) => VIA_ORDER[a.via] - VIA_ORDER[b.via] || b.agentQueries - a.agentQueries || a.id.localeCompare(b.id));
  const drawn = endpoints(edges);
  const paint = new Map();
  const counts = { tag: 0, path: 0, text: 0 };
  rows.forEach((r) => { counts[r.via] += 1; paint.set(r.id, { color: ROLES[r.via].color, role: ROLES[r.via].label }); });
  const total = Number(match.total) || rows.length;
  const connected = rows.filter((r) => drawn.has(r.id)).length;
  return blank(key, edges, {
    paint, lit: rows.map((r) => r.id),
    legend: legendOf(counts, key === 'person' ? ['tag', 'text'] : ['tag', 'path', 'text']),
    ranked: rows.slice(0, RANK_LIMIT).map((r) => ({ id: r.id, why: `${r.vias.map((v) => ROLES[v].label.toLowerCase()).join(', ')}${signals ? ` · given to agents ${plural(r.agentQueries, 'time', 'times')}` : ''}` })),
    rankTitle: `Entries about “${query}”`,
    caption: `${plural(total, 'entry', 'entries')} about “${query}”${match.truncated ? ` (first ${rows.length.toLocaleString('en-US')} shown)` : ''} · ${plural(connected, 'has', 'have')} a connection`,
  });
}

export function usageBucket(n) { return n <= 0 ? 'never' : n < 5 ? 'low' : n < 20 ? 'mid' : 'high'; }

function usageView(edges, signals) {
  const drawn = endpoints(edges);
  const paint = new Map();
  const val = new Map();
  const counts = { never: 0, low: 0, mid: 0, high: 0 };
  const all = [];
  signals.byId.forEach((s) => {
    const bucket = usageBucket(s.agentQueries);
    counts[bucket] += 1;
    if (drawn.has(s.id)) {
      paint.set(s.id, { color: ROLES[bucket].color, role: s.agentQueries ? `given to agents ${plural(s.agentQueries, 'time', 'times')}` : ROLES.never.label.toLowerCase() });
      val.set(s.id, 1 + 2 * Math.log2(1 + s.agentQueries));
    }
    if (s.agentQueries > 0) all.push(s);
  });
  all.sort((a, b) => b.agentQueries - a.agentQueries || a.id.localeCompare(b.id));
  return blank('usage', edges, {
    paint, val, legend: legendOf(counts, ['never', 'low', 'mid', 'high']),
    ranked: all.slice(0, RANK_LIMIT).map((s) => ({ id: s.id, why: `given to agents ${plural(s.agentQueries, 'time', 'times')}${s.agentLast ? `, last on ${s.agentLast}` : ''}` })),
    rankTitle: 'Most often given to agents',
    caption: `${plural(counts.never, 'entry was', 'entries were')} never given to an agent, of ${signals.returned.toLocaleString('en-US')}`,
  });
}

/** What the Graph tab draws for one lens.

    `edges` are the bank's edges after the relation filter; `signals` is
    indexSignals(...) or null while it loads; `date` is the time lens's day;
    `query` and `match` belong to the system and person lenses.

    Returns { key, state, edges, paint, val, lit, ranked, rankTitle, legend,
    caption }: `state` is ready | needs-signals | needs-query | loading |
    empty; `paint` maps an entry id to { color, role }; `val` (usage only)
    maps an id to a node size; `lit` is the entries the lens singles out, or
    null when it keeps the whole picture. */
export function lensView(key, { edges = [], signals = null, date = '', query = '', match = null } = {}) {
  const spec = lensSpec(key);
  const all = entryEdges(edges);
  if (spec.key === 'plain') return blank('plain', all);
  if (spec.key === 'contradiction') return contradictionView(all);
  if (spec.needs === 'match') return matchView(spec.key, all, signals, String(query || '').trim(), match);
  if (!signals) return blank(spec.key, all, { state: 'needs-signals', caption: 'Loading entry signals…' });
  if (spec.key === 'time') return timeView(all, signals, date);
  if (spec.key === 'authority') return authorityView(all, signals);
  return usageView(all, signals);
}

/** The lens's entries as a search-style answer for graph_model.scene(), so
    the tab's focus modes (shrink, only, dim) work on a lens the way they do
    on a query. Entries without a connection are added by scene(). */
export function lensAnswer(view, labelOf = () => '') {
  if (!view || !Array.isArray(view.lit)) return null;
  return {
    nodes: view.lit.map((id) => ({ data: { id, kind: 'lens', rank: 0, label: '', text: labelOf(id) || '', note: (view.paint.get(id) || {}).role || '' }, classes: 'lens' })),
    edges: [],
  };
}

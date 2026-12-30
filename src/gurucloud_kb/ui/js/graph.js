/* Graph tab — the bank's knowledge graph in 3D, searched the way an agent searches it.

   One three.js force graph (3d-force-graph, loaded on first use from the
   bundle's vendor/) shows every entry-to-entry connection in the bank. A
   query runs the bank's real search with the agent's knobs (top-K, collapse
   on/off, neighbors per result) and paints the answer onto that picture:
   retrieved entries and the entries the pointers name light up, particles
   travel along the edges the agent was told about, and everything else
   shrinks to dust (default), hides, or merely dims. The right-hand panel
   shows the answer as the agent reads it (ranked results, `related`
   pointers with relation, kind, text and note, the collapse summary, raw
   request + response JSON).

   Layout is the graph's own forces, or semantic: the service's
   GET /graph/layout projects the connected entries' embeddings to three
   axes (kb_service/graph_layout.py) so distance means meaning and the edges
   show where the graph cuts across it. The first request starts the
   projection in the background; the tab polls until it is ready.

   A lens (kanban a06df45a) reads the same picture another way: by time,
   authority, contradiction, system, usage or person. It filters the edges
   that count, colours the entries and fills a ranked list in the side
   panel. It never changes what a search returns. Specs and all of the
   logic are in lens_model.js; the signals come from the service's
   GET /graph/lens-signals and GET /graph/lens-match.

   Pure logic lives in graph_model.js and lens_model.js (Node-tested); this
   file is DOM/WebGL. */

import { h, mount, clear, toast, skeleton, esc, num } from './dom.js';
import { openEntryDetail } from './entry_detail.js';
import {
  DEFAULTS, MAX_BANK_EDGES, RELATION_COLORS, agentView, fitPlan, flyTarget, labelFor, layoutCaption, neighbourhood, normalizeOptions,
  pictureOptions, pinPositions, pointerLine, resultsOf, scene, searchGraph, searchPayload, settingsKey,
} from './graph_model.js';
import { ensureForceGraph3D as ensureLib, loadBankEdges } from './graph3d.js';
import { availableLenses, indexSignals, latestDay, lensAnswer, lensOptions, lensSpec, lensView, queryReady } from './lens_model.js';
import { relationColor, relationLegend, toggleHidden, visibleEdges } from './relations_model.js';

const COLORS = { hit: '#5ee0c8', folded: '#f2b23a', neighbor: '#b7c4c6', ctx: '#8fa6aa', bank: '#72a6ab', bankDim: '#2d4448', dust: '#3a5054', bg: '#0f1719', selected: '#ffffff' };
const SEM_SCALE = 420;
const POLL_MS = 4000;
const POLL_MAX = 40;
const THICK_LINK_MAX = 1500;   // above this many links a cylinder per link costs too much; they stay 1px lines


export function createGraphView(ctx) {
  const { api } = ctx;
  const el = h('div', {});
  let fg = null;
  let loaded = false;
  let bankEdges = null;          // every entry-to-entry edge in the bank (paged GET /edges)
  let extraEdges = [];           // edges revealed by "Show its connections"
  const bankEnds = {};           // id -> entry-like, for labels
  let lastAnswer = null;         // { payload, data, results, connections }
  const layouts = {};            // space -> GET /graph/layout body
  let pollTimer = null;
  let pollCount = 0;
  let vocabulary = null;         // GET /edge-types: gives every relation, coined ones included, its colour
  let hiddenRelations = [];      // relation names the legend has switched off
  let thinLinkWidth = 0;         // unlit links: a visible width on small pictures so the relation colour reads, a 1px line on big ones
  let busy = false;
  let selectedId = null;
  let pendingFit = null;         // what the next engine stop frames (fitPlan); consumed once
  let userMoved = false;         // the user rotated/zoomed since the last picture change
  // lens (pure logic in lens_model.js)
  let lensOpts = lensOptions({});  // { lens, date, system, person }
  let signals = null;            // indexSignals(GET /graph/lens-signals)
  let signalsState = 'idle';     // idle | loading | ready | failed
  let signalsError = '';
  const matches = {};            // `${lens}:${query}` -> GET /graph/lens-match body, or { error }
  let view = lensView('plain');  // what the current lens draws
  const labelTried = new Set();  // entry ids whose label was fetched for the ranked list

  // ── controls ───────────────────────────────────────────────────────────────
  const queryInput = h('input', { class: 'kbx-input', type: 'search', placeholder: 'Ask the bank the way an agent would…', dataset: { role: 'graph-query', action: 'graph_query', recordValue: 'query' } });
  const kInput = h('input', { class: 'kbx-input', type: 'number', min: '1', max: '20', value: String(DEFAULTS.k), title: 'Results returned (top-K)', dataset: { role: 'graph-k', action: 'graph_k', recordValue: 'k' } });
  const collapseCb = h('input', { type: 'checkbox', checked: DEFAULTS.collapse, dataset: { role: 'graph-collapse', action: 'graph_collapse_toggle', recordValue: 'collapse' } });
  const neighborsSel = h('select', { class: 'kbx-select', dataset: { role: 'graph-neighbors', action: 'graph_neighbors', recordValue: 'neighbors' } }, ...[0, 1, 2, 3, 4, 5, 6].map((n) => h('option', { value: String(n), selected: n === DEFAULTS.maxNeighbors ? true : undefined }, `${n} per result`)));
  const contextCb = h('input', { type: 'checkbox', dataset: { role: 'graph-context', action: 'graph_context_toggle', recordValue: 'context' } });
  const focusSel = h('select', { class: 'kbx-select', dataset: { role: 'graph-focus', action: 'graph_focus', recordValue: 'focus' }, title: 'What happens to everything that is not part of the answer' },
    h('option', { value: 'shrink' }, 'shrink the rest'), h('option', { value: 'only' }, 'answer only'), h('option', { value: 'dim' }, 'dim the rest'));
  const layoutSel = h('select', { class: 'kbx-select', dataset: { role: 'graph-layout', action: 'graph_layout', recordValue: 'layout' }, title: 'Where entries sit: pulled by their connections, or placed by a projection of their embeddings so distance means meaning' },
    h('option', { value: 'force' }, 'by connections (force)'), h('option', { value: 'content' }, 'by meaning: content'), h('option', { value: 'useful_for' }, 'by meaning: useful_for'), h('option', { value: 'both' }, 'by meaning: both'));
  const backfillCb = h('input', { type: 'checkbox', checked: true, dataset: { role: 'graph-hide-backfill', action: 'graph_hide_backfill_toggle', recordValue: 'hide_backfill' } });
  const searchBtn = h('button', { class: 'kbx-btn kbx-btn-primary', type: 'button', dataset: { role: 'graph-search', action: 'graph_search', outcome: 'request' }, onClick: runSearch }, h('i', { class: 'bi bi-search' }), 'Search');
  const clearBtn = h('button', { class: 'kbx-btn kbx-btn-ghost', type: 'button', dataset: { role: 'graph-clear', action: 'graph_whole_bank' }, onClick: () => { queryInput.value = ''; lastAnswer = null; render('picture'); } }, 'Whole bank');
  queryInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') runSearch(); });
  collapseCb.addEventListener('change', () => { neighborsSel.disabled = !collapseCb.checked; });
  [kInput, collapseCb, neighborsSel].forEach((i) => i.addEventListener('change', saveSettings));
  [contextCb, focusSel, backfillCb].forEach((i) => i.addEventListener('change', () => { saveSettings(); render('picture'); }));
  layoutSel.addEventListener('change', () => { saveSettings(); render('picture'); });
  const lensBar = h('div', { class: 'kbx-graph-lenses', role: 'group', 'aria-label': 'Lens', dataset: { role: 'graph-lenses' } });
  const lensDate = h('input', { class: 'kbx-input', type: 'date', title: 'Show the bank as it stood on this date', dataset: { role: 'graph-lens-date', action: 'graph_lens_date', recordValue: 'date' } });
  const lensQuery = h('input', { class: 'kbx-input', type: 'search', dataset: { role: 'graph-lens-query', action: 'graph_lens_query', recordValue: 'query' } });
  const lensShow = h('button', { class: 'kbx-btn kbx-btn-ghost', type: 'button', dataset: { role: 'graph-lens-show', action: 'graph_lens_show', outcome: 'request' }, onClick: () => submitLensQuery() }, 'Show');
  const lensDateField = h('div', { class: 'kbx-field', style: { display: 'none' } }, h('label', {}, 'As of'), lensDate);
  const lensQueryLabel = h('label', {}, 'System');
  const lensQueryField = h('div', { class: 'kbx-field', style: { display: 'none', flex: '0 1 360px' } }, lensQueryLabel, h('div', { class: 'kbx-row', style: { gap: '6px' } }, lensQuery, lensShow));
  lensDate.addEventListener('change', () => { lensOpts = lensOptions({ ...lensOpts, date: lensDate.value }, ctx.getSchema()); saveSettings(); render('picture'); });
  lensQuery.addEventListener('keydown', (e) => { if (e.key === 'Enter') submitLensQuery(); });

  const toolbar = h('div', { class: 'kbx-card' },
    h('div', { class: 'kbx-card-head' },
      h('div', {}, h('h3', { class: 'kbx-card-title' }, 'Graph'), h('div', { class: 'kbx-card-sub' }, 'Search the bank the way an agent does and see both what comes back and how it hangs together. Drag to rotate, wheel to zoom, click a node to fly to it.')),
      h('div', { class: 'kbx-row', style: { gap: '6px' } }, clearBtn, searchBtn)),
    h('div', { class: 'kbx-map-toolbar' },
      h('div', { class: 'kbx-field', style: { flex: '1 1 320px' } }, h('label', {}, 'Query (what the agent asks)'), queryInput),
      field('Top-K', kInput),
      h('div', { class: 'kbx-field' }, h('label', {}, ' '), h('label', { class: 'kbx-check', title: 'Fold connected results into one representative with related pointers (the default every agent gets)' }, collapseCb, 'Collapse (pointers)')),
      field('Neighbors', neighborsSel),
      h('div', { class: 'kbx-field' }, h('label', {}, ' '), h('label', { class: 'kbx-check', title: 'Also light up every other connection of the retrieved entries, not only the ones the agent is told about' }, contextCb, 'Other connections')),
      field('Rest of the bank', focusSel),
      field('Layout', layoutSel),
      h('div', { class: 'kbx-field' }, h('label', {}, ' '), h('label', { class: 'kbx-check', title: 'Hide the note-less split_from edges the metadata backfill wrote; they turn every picture into a hairball' }, backfillCb, 'Hide backfill siblings'))),
    h('div', { class: 'kbx-map-toolbar kbx-graph-lensrow' },
      h('div', { class: 'kbx-field' }, h('label', { title: 'A lens reads the same graph another way. It never changes what a search returns.' }, 'Lens'), lensBar),
      lensDateField, lensQueryField));
  function field(label, input) { return h('div', { class: 'kbx-field' }, h('label', {}, label), input); }

  // ── stage ──────────────────────────────────────────────────────────────────
  const canvas = h('div', { class: 'kbx-map-canvas kbx-graph3d', dataset: { role: 'graph-canvas' } });
  const overlay = h('div', { class: 'kbx-map-overlay', style: { display: 'none' } });
  const caption = h('span', { class: 'kbx-chip muted', dataset: { role: 'graph-caption' } }, '…');
  const layoutChip = h('span', { class: 'kbx-chip muted', dataset: { role: 'graph-layout-chip' }, style: { display: 'none' } }, '');
  const recomputeBtn = h('button', { class: 'kbx-btn kbx-btn-ghost kbx-btn-sm', type: 'button', title: 'Recompute the semantic layout now', dataset: { role: 'graph-recompute', action: 'graph_recompute_layout' }, style: { display: 'none' }, onClick: recompute }, h('i', { class: 'bi bi-arrow-repeat' }));
  const hud = h('div', { class: 'kbx-map-hud' },
    caption, layoutChip, recomputeBtn,
    h('button', { class: 'kbx-btn kbx-btn-ghost kbx-btn-sm', type: 'button', title: 'Fit', dataset: { role: 'graph-fit', action: 'graph_fit' }, onClick: () => fitView() }, h('i', { class: 'bi bi-arrows-fullscreen' })));
  const legend = h('div', { class: 'kbx-map-legend kbx-graph-legend' },
    h('span', {}, h('i', { class: 'g-hit' }), 'retrieved (#rank)'),
    h('span', {}, h('i', { class: 'g-folded' }), 'pointer: folded into a result'),
    h('span', {}, h('i', { class: 'g-neighbor' }), 'pointer: one hop off the results'),
    h('span', {}, h('i', { class: 'g-ctx' }), 'other connection'),
    h('span', {}, h('i', { class: 'g-edge' }), 'edge the agent is told about (particles)'));
  // One swatch per relation that has a drawn edge; click shows only that
  // relation, shift/ctrl-click toggles it (relations_model.toggleHidden).
  const relationBar = h('div', { class: 'kbx-graph-relations', dataset: { role: 'graph-relations' }, style: { display: 'none' } });
  const canvasWrap = h('div', { class: 'kbx-map-canvas-wrap kbx-graph3d-wrap' }, canvas, hud, relationBar, legend, overlay);

  const answerHost = h('div', { dataset: { role: 'graph-answer' } });
  const selectedHost = h('div', { dataset: { role: 'graph-selected' } }, h('div', { class: 'kbx-hint' }, 'Click a node to see the entry and its connections.'));
  const lensTitle = h('div', { class: 'kbx-side-title' }, 'Lens');
  const lensHost = h('div', { dataset: { role: 'graph-lens-panel' } });
  const lensCard = h('div', { class: 'kbx-side-card', style: { display: 'none' }, dataset: { role: 'graph-lens-card' } }, lensTitle, lensHost);
  const side = h('div', { class: 'kbx-map-side' },
    lensCard,
    h('div', { class: 'kbx-side-card' }, h('div', { class: 'kbx-side-title' }, 'What the agent gets back'), answerHost),
    h('div', { class: 'kbx-side-card' }, h('div', { class: 'kbx-side-title' }, 'Selected'), selectedHost));
  mount(el, toolbar, h('div', { class: 'kbx-map-stage' }, canvasWrap, side));
  renderLensBar();

  function showOverlay(node) { mount(overlay, node); overlay.style.display = 'flex'; }
  function hideOverlay() { overlay.style.display = 'none'; }

  // ── settings (per bank, per viewer) ───────────────────────────────────────
  const storeKey = settingsKey(api.kbId);
  function options() { return normalizeOptions({ k: kInput.value, collapse: collapseCb.checked, maxNeighbors: neighborsSel.value, context: contextCb.checked }); }
  function picture() { return pictureOptions({ focus: focusSel.value, layout: layoutSel.value, hideBackfill: backfillCb.checked }); }
  function saveSettings() { try { localStorage.setItem(storeKey, JSON.stringify({ ...options(), ...picture(), hiddenRelations, lens: lensOpts })); } catch { /* ignore */ } }
  function loadSettings() {
    let s = null;
    try { s = JSON.parse(localStorage.getItem(storeKey) || 'null'); } catch { s = null; }
    if (!s) return;
    hiddenRelations = Array.isArray(s.hiddenRelations) ? s.hiddenRelations.filter((x) => typeof x === 'string') : [];
    lensOpts = lensOptions(s.lens && typeof s.lens === 'object' ? s.lens : {}, ctx.getSchema());
    const o = normalizeOptions(s); const p = pictureOptions(s);
    kInput.value = String(o.k); collapseCb.checked = o.collapse; neighborsSel.value = String(o.maxNeighbors); contextCb.checked = o.context;
    neighborsSel.disabled = !o.collapse; focusSel.value = p.focus; layoutSel.value = p.layout; backfillCb.checked = p.hideBackfill;
  }

  // ── data ───────────────────────────────────────────────────────────────────
  async function fetchBankEdges() {
    if (bankEdges) return bankEdges;
    bankEdges = await loadBankEdges(api, MAX_BANK_EDGES);
    return bankEdges;
  }

  async function fetchLayout(space) {
    try { layouts[space] = await api.graphLayout({ space }); }
    catch (e) { layouts[space] = { space, status: 'unavailable', reason: e.message }; }
    return layouts[space];
  }

  function stopPolling() { if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; } pollCount = 0; }
  function pollLayout(space) {
    stopPolling();
    const tick = async () => {
      pollCount += 1;
      const body = await fetchLayout(space);
      if (body.status === 'computing' && pollCount < POLL_MAX && picture().layout === space) { pollTimer = setTimeout(tick, POLL_MS); return; }
      pollTimer = null;
      if (picture().layout === space) render('auto');
    };
    pollTimer = setTimeout(tick, POLL_MS);
  }

  async function recompute() {
    const space = picture().layout;
    if (space === 'force') return;
    try { await api.recomputeGraphLayout({ space }); toast('Recomputing the semantic layout…', 'info'); layouts[space] = { ...(layouts[space] || { space }), status: layouts[space] && layouts[space].status === 'ready' ? 'ready' : 'computing', stale: true }; pollLayout(space); updateLayoutChip(); }
    catch (e) { toast(`Could not start the layout: ${e.message}`, e.status === 409 ? 'info' : 'error'); }
  }

  // ── lens ───────────────────────────────────────────────────────────────────
  function lensQueryOf() { return lensOpts.lens === 'person' ? lensOpts.person : lensOpts.lens === 'system' ? lensOpts.system : ''; }
  function matchKey() { return `${lensOpts.lens}:${lensQueryOf().toLowerCase()}`; }

  function currentView() {
    const m = matches[matchKey()];
    return lensView(lensOpts.lens, {
      edges: visibleEdges([...(bankEdges || []), ...extraEdges], hiddenRelations), signals,
      date: lensOpts.date, query: lensQueryOf(), match: m && !m.error ? m : null,
    });
  }

  function renderLensBar() {
    const spec = lensSpec(lensOpts.lens);
    mount(lensBar, ...availableLenses(ctx.getSchema()).map((l) => h('button', {
      class: `kbx-graph-lens${l.key === spec.key ? ' is-on' : ''}`, type: 'button', value: l.key, title: l.counts,
      'aria-pressed': l.key === spec.key ? 'true' : 'false',
      dataset: { role: 'graph-lens', lens: l.key, action: 'graph_lens_select', recordValue: 'lens' },
      onClick: () => selectLens(l.key),
    }, l.name)));
    lensDateField.style.display = spec.key === 'time' ? '' : 'none';
    lensQueryField.style.display = spec.needs === 'match' ? '' : 'none';
    if (spec.needs === 'match') {
      lensQueryLabel.textContent = spec.key === 'person' ? 'Person' : 'System';
      lensQuery.placeholder = spec.key === 'person' ? 'A person’s name' : 'A table, route, service or file';
      lensQuery.value = lensQueryOf();
    }
    const lastDay = latestDay(signals, bankEdges);
    if (signals && signals.minDay) { lensDate.min = signals.minDay; lensDate.max = lastDay; }
    if (spec.key === 'time') lensDate.value = lensOpts.date || lastDay;
  }

  async function selectLens(key) {
    lensOpts = lensOptions({ ...lensOpts, lens: key }, ctx.getSchema());
    saveSettings();
    renderLensBar();
    await ensureLensData();
    renderLensBar();
    await render('picture');
  }

  async function submitLensQuery() {
    const field = lensOpts.lens === 'person' ? 'person' : 'system';
    lensOpts = lensOptions({ ...lensOpts, [field]: lensQuery.value }, ctx.getSchema());
    saveSettings();
    if (!queryReady(lensQueryOf())) { toast('Type at least two characters.', 'warning'); lensQuery.focus(); }
    await ensureLensData();
    await render('picture');
  }

  /** Fetch what the current lens needs and does not hold yet. A match lens
      also takes the signals, for the agent counts in its ranked list. */
  async function ensureLensData() {
    const spec = lensSpec(lensOpts.lens);
    const jobs = [];
    if (spec.needs && signalsState === 'idle') jobs.push(loadSignals());
    const key = matchKey();
    if (spec.needs === 'match' && queryReady(lensQueryOf()) && !matches[key]) jobs.push(loadMatch(spec.key, lensQueryOf(), key));
    if (!jobs.length) return;
    renderLensPanel(currentView());
    await Promise.all(jobs);
  }

  async function loadSignals() {
    signalsState = 'loading';
    try { signals = indexSignals(await api.lensSignals()); signalsState = 'ready'; }
    catch (e) { signals = null; signalsState = 'failed'; signalsError = e.message; }
  }

  async function loadMatch(lens, q, key) {
    try { matches[key] = await api.lensMatch({ lens, q }); }
    catch (e) { matches[key] = { error: e.message }; }
  }

  /** The ranked list names entries the tab may never have loaded. */
  async function ensureLabels(ids) {
    const missing = [...new Set(ids)].filter((id) => !labelTried.has(id) && !(bankEnds[id] && labelFor(bankEnds[id]) !== String(id).slice(0, 8)));
    if (!missing.length) return;
    missing.forEach((id) => labelTried.add(id));
    const lens = lensOpts.lens;
    const queue = [...missing];
    const worker = async () => { while (queue.length) { const id = queue.shift(); try { const e = await api.getEntry(id); if (e && e.id) bankEnds[id] = e; } catch { /* the row keeps its id */ } } };
    await Promise.all(Array.from({ length: Math.min(4, queue.length) }, worker));
    if (lens === lensOpts.lens) renderLensPanel(view);
  }

  function openRanked(id) {
    const n = fg ? fg.graphData().nodes.find((x) => x.id === id) : null;
    if (n) selectNode(n); else openEntryDetail(ctx, id);
  }

  function renderLensPanel(v) {
    const spec = lensSpec(lensOpts.lens);
    lensCard.style.display = spec.key === 'plain' ? 'none' : '';
    if (spec.key === 'plain') { clear(lensHost); return; }
    lensTitle.textContent = `${spec.name} lens`;
    const m = matches[matchKey()];
    const problem = spec.needs === 'signals' && signalsState === 'failed' ? `Could not load the entry signals: ${signalsError}. The plain picture is unchanged.`
      : m && m.error ? `Could not load the match: ${m.error}` : '';
    const line = (label, text) => h('div', {}, h('b', {}, `${label}: `), text);
    const rows = v.ranked.map((r) => {
      const p = v.paint.get(r.id);
      const label = labelFor(bankEnds[r.id]);
      return h('div', { class: 'kbx-graph-result', title: r.id, dataset: { role: 'graph-lens-ranked', entryId: r.id, action: 'graph_lens_ranked_open', targetEntryId: r.id }, onClick: () => openRanked(r.id) },
        h('div', { class: 'kbx-row', style: { gap: '6px', alignItems: 'center' } }, p ? h('i', { class: 'kbx-graph-lens-dot', style: { background: p.color } }) : null, h('span', { class: 'kbx-mono kbx-muted', style: { fontSize: '11px' } }, String(r.id).slice(0, 8))),
        label && label !== String(r.id).slice(0, 8) ? h('div', { class: 'kbx-graph-result-text' }, label) : null,
        h('div', { class: 'kbx-muted', style: { fontSize: '12px', marginTop: '3px' } }, r.why));
    });
    mount(lensHost,
      h('div', { class: 'kbx-graph-lens-spec', dataset: { role: 'graph-lens-spec' } }, line('Counts', spec.counts), line('Relations', spec.relations), line('Ranked', spec.ranks)),
      spec.limit ? h('div', { class: 'kbx-graph-lens-limit', dataset: { role: 'graph-lens-limit' } }, spec.limit) : null,
      problem ? h('div', { class: 'kbx-alert danger', dataset: { role: 'graph-lens-error' } }, problem) : null,
      !problem && v.caption ? h('div', { class: 'kbx-graph-lens-caption', dataset: { role: 'graph-lens-caption' } }, v.caption) : null,
      spec.needs === 'signals' && signals && signals.truncated ? h('div', { class: 'kbx-hint' }, `Signals cover the first ${num(signals.returned)} of ${num(signals.entryCount)} entries.`) : null,
      lastAnswer ? h('div', { class: 'kbx-hint' }, 'A search answer is painted on top. Press Whole bank to see the lens alone.') : null,
      v.legend.length ? h('div', { class: 'kbx-graph-lens-legend', dataset: { role: 'graph-lens-legend' } }, ...v.legend.map((l) => h('span', {}, h('i', { class: 'kbx-graph-lens-dot', style: { background: l.color } }), l.label, h('b', {}, num(l.count))))) : null,
      rows.length ? h('div', { class: 'kbx-side-title', style: { marginTop: '12px' } }, v.rankTitle) : null,
      rows.length ? h('div', { class: 'kbx-graph-answer', dataset: { role: 'graph-lens-ranked-list' } }, ...rows) : null);
  }

  // ── drawing ────────────────────────────────────────────────────────────────
  function nodeColor(n) {
    if (n.id === selectedId) return COLORS.selected;
    if (n.kind === 'hit') return COLORS.hit;
    if (n.kind === 'folded') return COLORS.folded;
    if (n.kind === 'neighbor') return COLORS.neighbor;
    if (n.kind === 'ctx') return COLORS.ctx;
    const p = view.paint.get(n.id);
    if (p && (n.kind === 'lens' || !lastAnswer || picture().focus === 'dim')) return p.color;
    if (n.kind === 'lens') return COLORS.hit;
    if (lastAnswer || view.lit) return picture().focus === 'shrink' ? COLORS.dust : COLORS.bankDim;
    return view.paint.size ? COLORS.bankDim : COLORS.bank;   // under a painting lens the unpainted recede
  }
  function nodeTip(n) {
    const parts = [];
    if (n.kind === 'hit') parts.push(`<b>retrieved #${n.rank}</b>`);
    else if (n.kind === 'folded' || n.kind === 'neighbor') parts.push(`<b>${n.kind} pointer</b>`);
    else if (n.kind === 'ctx') parts.push('<b>other connection</b>');
    const p = view.paint.get(n.id);
    if (p && (n.kind === 'lens' || n.kind === 'bank')) parts.push(`<b>${esc(p.role)}</b>`);
    const text = n.text || labelFor(bankEnds[n.id]) || String(n.id).slice(0, 8);
    parts.push(esc(text));
    if (n.note) parts.push(`<i>${esc(n.note)}</i>`);
    parts.push(`<span style="opacity:.7">${n.degree || 0} connection${n.degree === 1 ? '' : 's'}</span>`);
    return `<div class="kbx kbx-graph-tip">${parts.join('<br>')}</div>`;
  }
  function linkColor(l) {
    if (l.pointer) return COLORS.folded;
    return l.relation && l.relation !== 'connected' ? relationColor(l.relation, vocabulary) : RELATION_COLORS.connected;
  }

  function renderRelationBar() {
    const items = relationLegend([...(bankEdges || []), ...extraEdges], vocabulary, hiddenRelations);
    if (!items.length) { relationBar.style.display = 'none'; return; }
    const names = items.map((i) => i.name);
    relationBar.style.display = '';
    mount(relationBar,
      h('div', { class: 'kbx-graph-relations-head' }, 'Relations',
        hiddenRelations.length ? h('button', { class: 'kbx-graph-relations-all', type: 'button', dataset: { role: 'graph-relations-all', action: 'graph_relations_show_all' }, onClick: () => { hiddenRelations = []; saveSettings(); render('picture'); } }, 'show all') : null),
      ...items.map((i) => h('button', {
        class: `kbx-graph-relation${i.hidden ? ' is-off' : ''}`, type: 'button', title: 'Click: only this relation. Shift-click: hide or show it.',
        dataset: { role: 'graph-relation', relation: i.name, hidden: i.hidden ? '1' : '0', action: 'graph_relation_filter', targetRelation: i.name },
        onClick: (e) => { hiddenRelations = toggleHidden(hiddenRelations, i.name, names, { additive: e.shiftKey || e.ctrlKey || e.metaKey }); saveSettings(); render('picture'); },
      }, h('i', { style: { background: i.color } }), h('span', {}, i.label), h('b', {}, num(i.count)))));
  }

  /** Redraw; `fit` is the camera intent once the engine settles (see fitPlan). */
  async function render(fit = 'picture') {
    if (!bankEdges) return;
    if (fit !== 'auto') userMoved = false;
    pendingFit = fit;
    const o = options(); const p = picture();
    view = currentView();
    const spec = lensSpec(lensOpts.lens);
    // a search answer is painted on top of any lens; without one, a lens that singles entries out lights them the same way
    const answer = lastAnswer ? searchGraph(lastAnswer.results, lastAnswer.connections, { context: o.context }) : lensAnswer(view, (id) => labelFor(bankEnds[id]));
    renderRelationBar();
    renderLensPanel(view);
    ensureLabels(view.ranked.map((r) => r.id));
    const sc = scene(view.edges, answer, { focus: p.focus, hideBackfill: p.hideBackfill });
    if (view.val && !lastAnswer) sc.nodes.forEach((n) => { if (view.val.has(n.id)) n.val = view.val.get(n.id); });
    sc.nodes.forEach((n) => { if (!n.text && bankEnds[n.id]) n.text = labelFor(bankEnds[n.id]); });
    // semantic layout: pin to the service's positions when ready, poll while computing
    let pinned = null;
    if (p.layout !== 'force') {
      const body = layouts[p.layout] || await fetchLayout(p.layout);
      if (body.status === 'ready') pinned = pinPositions(sc.nodes, body.positions, SEM_SCALE);
      else pinPositions(sc.nodes, null);
      if (body.status === 'computing' && !pollTimer) pollLayout(p.layout);
      if (body.status === 'ready' && body.stale && !pollTimer) pollLayout(p.layout);
    } else {
      pinPositions(sc.nodes, null);
      stopPolling();
    }
    updateLayoutChip(pinned);
    if (!sc.nodes.length) {
      if (fg) fg.graphData({ nodes: [], links: [] });
      const lensEmpty = !lastAnswer && spec.key !== 'plain' && bankEdges.length > 0;
      caption.textContent = lastAnswer ? 'no results' : lensEmpty ? `${spec.name} lens · nothing to draw` : 'no connections yet';
      showOverlay(h('div', { class: 'kbx-empty' }, h('i', { class: 'bi bi-share' }), h('h4', {}, lastAnswer ? 'Nothing above the threshold' : lensEmpty ? `Nothing to draw through the ${spec.name.toLowerCase()} lens` : 'No connections yet'),
        h('div', {}, lastAnswer ? 'Try another wording or a lower threshold.' : lensEmpty ? (view.caption || 'Pick another lens.') : 'Agents add them with report_learning connections; the backfill reads citations and typed metadata.')));
      return;
    }
    hideOverlay();
    if (!fg) return;
    const sem = p.layout !== 'force' && pinned;
    fg.cooldownTicks(sem ? 20 : 160).warmupTicks(sem ? 0 : 30);
    fg.d3Force('charge').strength(sem ? -3 : -40);
    thinLinkWidth = sc.links.length <= THICK_LINK_MAX ? 0.5 : 0;
    fg.graphData({ nodes: sc.nodes, links: sc.links });
    const lensLabel = spec.key === 'plain' ? '' : `${spec.name} lens · `;
    caption.textContent = lastAnswer
      ? `${lensLabel}${sc.stats.hits} retrieved · ${Math.max(0, sc.stats.lit - sc.stats.hits)} pointed at · ${sc.stats.links} edges shown${sc.stats.added ? ` · ${sc.stats.added} without connections yet` : ''}`
      : `${lensLabel}${num(sc.stats.nodes)} entries · ${num(sc.stats.links)} connections${p.hideBackfill && sc.stats.hiddenBackfill ? ` · ${num(sc.stats.hiddenBackfill)} backfill siblings hidden` : ''}${bankEdges.total > MAX_BANK_EDGES ? ` · first ${num(MAX_BANK_EDGES)} of ${num(bankEdges.total)} edges` : ''}`;
  }

  function updateLayoutChip(pinned) {
    const p = picture();
    if (p.layout === 'force') { layoutChip.style.display = 'none'; recomputeBtn.style.display = 'none'; return; }
    const body = layouts[p.layout];
    layoutChip.textContent = layoutCaption(body) + (pinned && pinned.missing ? ` · ${pinned.missing} placed beside the answer` : '');
    layoutChip.style.display = '';
    recomputeBtn.style.display = body && (body.status === 'ready' || body.status === 'failed') ? '' : 'none';
  }

  /** Frame the picture: the lit answer when there is one, else everything. */
  function fitView() {
    if (!fg) return;
    const lit = lastAnswer || view.lit ? fg.graphData().nodes.filter((n) => n.lit) : [];
    if (lit.length) fg.zoomToFit(600, 80, (n) => n.lit); else fg.zoomToFit(600, 40);
  }

  /** Engine settled. Any accessor change (a selection recolour) restarts the
      engine without new data, so only a pending render intent moves the camera. */
  function onSettled() {
    if (!fg) return;
    const { nodes, links } = fg.graphData();
    const plan = fitPlan({ pending: pendingFit, userMoved, selectedPresent: nodes.some((n) => n.id === selectedId), litCount: lastAnswer || view.lit ? nodes.filter((n) => n.lit).length : 0 });
    pendingFit = null;
    if (plan === 'selection') { const ids = neighbourhood(selectedId, links); fg.zoomToFit(600, 80, (n) => ids.has(n.id)); }
    else if (plan !== 'none') fitView();
  }

  function flyTo(n) {
    if (!fg || n.x === undefined) return;
    fg.cameraPosition(flyTarget(n, fg.camera().position, 110), n, 700);
  }

  async function initGraph() {
    try { await ensureLib(); }
    catch (e) { showOverlay(h('div', { class: 'kbx-alert danger' }, `3D graph library not available: ${e.message}`)); return false; }
    try {
      fg = window.ForceGraph3D()(canvas)
        .width(canvas.clientWidth || 800).height(canvas.clientHeight || 560)
        .backgroundColor(COLORS.bg)
        .nodeVal((n) => n.val || 1).nodeColor(nodeColor).nodeOpacity(0.95)
        .nodeLabel(nodeTip)
        .linkColor(linkColor).linkOpacity(0.6).linkWidth((l) => (l.lit ? 1.4 : thinLinkWidth))
        .linkDirectionalParticles((l) => (l.pointer ? 3 : 0)).linkDirectionalParticleWidth(1.8).linkDirectionalParticleColor(() => COLORS.folded)
        .onNodeClick((n) => selectNode(n))
        .onNodeHover((n) => { canvas.style.cursor = n ? 'pointer' : 'default'; })
        .onEngineStop(() => onSettled())
        .enableNodeDrag(false);
    } catch (e) {
      showOverlay(h('div', { class: 'kbx-alert danger' }, `WebGL is needed for the 3D graph: ${e.message}`));
      fg = null;
      return false;
    }
    const controls = fg.controls();
    if (controls && controls.addEventListener) controls.addEventListener('start', () => { userMoved = true; });
    if (window.ResizeObserver) new ResizeObserver(() => { if (fg && canvas.clientWidth) fg.width(canvas.clientWidth).height(canvas.clientHeight); }).observe(canvas);
    return true;
  }

  // ── search ─────────────────────────────────────────────────────────────────
  async function runSearch() {
    if (busy) return;
    let payload;
    try { payload = searchPayload({ schema: ctx.getSchema(), query: queryInput.value, ...options() }); }
    catch (e) { toast(e.message, 'warning'); queryInput.focus(); return; }
    busy = true; searchBtn.classList.add('is-loading');
    mount(answerHost, skeleton('Searching…'));
    try {
      const data = await api.search(payload);
      const results = resultsOf(data);
      results.forEach((r) => { bankEnds[r.id] = r; (r.related || []).forEach((pt) => { if (!bankEnds[pt.id]) bankEnds[pt.id] = pt; }); });
      const connections = {};
      const queue = results.map((r) => r.id);
      const worker = async () => { while (queue.length) { const id = queue.shift(); try { connections[id] = await api.entryConnections(id); } catch { connections[id] = null; } } };
      await Promise.all(Array.from({ length: Math.min(4, queue.length) }, worker));
      Object.values(connections).forEach((c) => { if (!c) return; [...(c.outgoing || []), ...(c.incoming || [])].forEach((e) => { if (e.other && e.other.id && e.other.kind !== 'playbook_step' && !bankEnds[e.other.id]) bankEnds[e.other.id] = e.other; }); });
      lastAnswer = { payload, data, results, connections };
      renderAnswer(agentView(results, { collapse: Boolean(payload.collapse) }), payload, data);
      await render();
    } catch (e) {
      mount(answerHost, h('div', { class: 'kbx-alert danger' }, `Search failed: ${e.message}`));
    } finally {
      busy = false; searchBtn.classList.remove('is-loading');
    }
  }

  function renderAnswer(view, payload, raw) {
    const head = h('div', { class: 'kbx-graph-answer-head' },
      h('div', {}, h('b', {}, 'query_knowledge_bank'), ` · k=${payload.k} · collapse ${payload.collapse ? 'on' : 'off'}${payload.collapse ? ` · ${payload.collapse.max_neighbors} neighbors/result` : ''}`),
      view.collapse ? h('div', { class: 'kbx-muted', dataset: { role: 'graph-collapse-summary' } }, `collapse: ${view.collapse.groups} group${view.collapse.groups === 1 ? '' : 's'}, ${view.collapse.folded} folded, ${view.collapse.neighbors} neighbor${view.collapse.neighbors === 1 ? '' : 's'}`) : h('div', { class: 'kbx-muted' }, 'flat ranking (no pointers)'));
    const list = h('div', { class: 'kbx-graph-answer', dataset: { role: 'graph-results' } });
    if (!view.results.length) list.append(h('div', { class: 'kbx-hint' }, 'No results.'));
    view.results.forEach((r) => {
      const ptrs = (r.related || []).map((pt) => h('div', { class: `kbx-ptr ${pt.kind === 'neighbor' ? 'neighbor' : 'folded'}`, dataset: { entryId: pt.id }, title: pt.id, onClick: (e) => { e.stopPropagation(); focusId(pt.id); } }, pointerLine(pt)));
      if (r.related_truncated) ptrs.push(h('div', { class: 'kbx-ptr muted' }, `+${r.related_truncated} more connected entries not listed`));
      list.append(h('div', { class: 'kbx-graph-result', dataset: { entryId: r.id, role: 'graph-result' }, onClick: () => focusId(r.id) },
        h('div', { class: 'kbx-row', style: { gap: '6px', alignItems: 'baseline' } }, h('span', { class: 'kbx-chip' }, `#${r.rank}`), h('span', { class: 'kbx-mono kbx-muted', style: { fontSize: '11px' } }, r.id.slice(0, 8)), h('span', { class: 'kbx-muted', style: { fontSize: '11px' } }, `score ${r.score}`)),
        h('div', { class: 'kbx-graph-result-text' }, r.summary || r.useful_for || r.content.slice(0, 200)),
        ptrs.length ? h('div', { class: 'kbx-graph-ptrs' }, ...ptrs) : null));
    });
    const rawPre = h('pre', { class: 'kbx-graph-raw', style: { display: 'none' }, dataset: { role: 'graph-raw' } }, JSON.stringify({ request: payload, response: raw }, null, 2));
    const rawBtn = h('button', { class: 'kbx-btn kbx-btn-ghost kbx-btn-sm', type: 'button', dataset: { role: 'graph-raw-toggle', action: 'graph_raw_json_toggle' }, onClick: () => { const on = rawPre.style.display === 'none'; rawPre.style.display = on ? 'block' : 'none'; rawBtn.textContent = on ? 'Hide raw JSON' : 'Raw JSON'; } }, 'Raw JSON');
    mount(answerHost, head, list, h('div', { class: 'kbx-row', style: { gap: '6px', marginTop: '6px' } }, rawBtn), rawPre);
  }

  function focusId(id) {
    if (!fg) return;
    const n = fg.graphData().nodes.find((x) => x.id === id);
    if (n) selectNode(n);
  }

  async function selectNode(n) {
    selectedId = n.id;
    pendingFit = null; // the user took the camera: a render still settling must not pull it back out
    if (fg) fg.nodeColor(nodeColor); // re-evaluate colours (selected ring)
    flyTo(n);
    let entry = bankEnds[n.id];
    if (!entry || !(entry.content || entry.summary || entry.useful_for || entry.text)) {
      mount(selectedHost, skeleton('Loading entry…'));
      try { entry = await api.getEntry(n.id); bankEnds[n.id] = entry; n.text = labelFor(entry); }
      catch (e) { mount(selectedHost, h('div', { class: 'kbx-alert danger' }, `Could not load the entry: ${e.message}`)); return; }
    }
    const links = fg ? fg.graphData().links.filter((l) => (l.source.id || l.source) === n.id || (l.target.id || l.target) === n.id) : [];
    const painted = n.kind === 'lens' || n.kind === 'bank' ? view.paint.get(n.id) : null;
    const chip = n.kind === 'hit' ? `retrieved #${n.rank}` : n.kind === 'bank' || n.kind === 'lens' ? `${n.degree} connection${n.degree === 1 ? '' : 's'}` : n.kind === 'ctx' ? 'other connection' : `${n.kind} pointer`;
    mount(selectedHost,
      h('div', { class: 'kbx-row', style: { gap: '6px', alignItems: 'center', flexWrap: 'wrap' } }, h('span', { class: `kbx-chip ${n.kind === 'hit' ? '' : 'muted'}` }, chip),
        painted ? h('span', { class: 'kbx-chip muted', dataset: { role: 'graph-selected-lens' } }, h('i', { class: 'kbx-graph-lens-dot', style: { background: painted.color } }), painted.role) : null,
        h('span', { class: 'kbx-mono kbx-muted', style: { fontSize: '11px' } }, String(n.id).slice(0, 8))),
      h('div', { class: 'kbx-graph-selected-text' }, labelFor(entry)),
      entry.useful_for && labelFor(entry) !== entry.useful_for ? h('div', { class: 'kbx-muted', style: { fontSize: '12px', marginTop: '4px' } }, entry.useful_for) : null,
      h('div', { class: 'kbx-row', style: { gap: '6px', marginTop: '8px' } },
        h('button', { class: 'kbx-btn kbx-btn-sm kbx-btn-primary', type: 'button', dataset: { role: 'graph-open-entry', action: 'entry_open', targetEntryId: n.id, outcome: 'open' }, onClick: () => openEntryDetail(ctx, n.id) }, 'Open entry'),
        h('button', { class: 'kbx-btn kbx-btn-sm kbx-btn-ghost', type: 'button', dataset: { role: 'graph-expand', action: 'graph_expand_node', targetEntryId: n.id, outcome: 'request' }, onClick: () => expandNode(n.id) }, 'Show its connections')),
      links.length ? h('div', { class: 'kbx-graph-ptrs', style: { marginTop: '8px' } }, ...links.map((l) => {
        const src = l.source.id || l.source; const tgt = l.target.id || l.target; const other = src === n.id ? tgt : src;
        return h('div', { class: `kbx-ptr ${l.pointer ? 'folded' : 'muted'}` }, `${String(l.relation || '').replace(/_/g, ' ')} ${src === n.id ? '→' : '←'} ${labelFor(bankEnds[other]) || String(other).slice(0, 8)}${l.note ? ` — ${l.note}` : ''}`);
      })) : h('div', { class: 'kbx-hint', style: { marginTop: '8px' } }, 'No drawn connections.'));
  }

  /** Reveal one entry's whole neighbourhood (one hop), whatever the focus mode hides. */
  async function expandNode(id) {
    let conns;
    try { conns = await api.entryConnections(id); } catch (e) { toast(`Could not load connections: ${e.message}`, 'error'); return; }
    const known = new Set([...(bankEdges || []), ...extraEdges].map((e) => e.id));
    let added = 0;
    [...(conns.outgoing || []), ...(conns.incoming || [])].forEach((e) => {
      if (!e.to_entry_id || (e.other && e.other.kind === 'playbook_step')) return;
      if (e.other && e.other.id && !bankEnds[e.other.id]) bankEnds[e.other.id] = e.other;
      if (!known.has(e.id)) { extraEdges.push({ ...e, source: e.source === 'pointer' ? 'author' : e.source }); known.add(e.id); added += 1; }
    });
    // mark the neighbourhood as lit so a shrink/only focus shows it
    if (lastAnswer) {
      const extra = [...(conns.outgoing || []), ...(conns.incoming || [])].map((e) => e.other && e.other.id).filter(Boolean);
      lastAnswer.results = lastAnswer.results.map((r) => (r.id === id ? { ...r, related: [...(r.related || []), ...extra.filter((x) => !(r.related || []).some((pt) => pt.id === x)).map((x) => ({ id: x, relation: 'connected', direction: 'outgoing', kind: 'neighbor', text: labelFor(bankEnds[x]) }))] } : r));
      if (!lastAnswer.results.some((r) => r.id === id)) lastAnswer.results = [...lastAnswer.results, { id, content: '', useful_for: labelFor(bankEnds[id]), combined_score: 0, metadata: {}, related: extra.map((x) => ({ id: x, relation: 'connected', direction: 'outgoing', kind: 'neighbor', text: labelFor(bankEnds[x]) })) }];
    }
    await render('selection');
    toast(added ? `${added} connection${added === 1 ? '' : 's'} revealed` : 'Every connection of this entry is already drawn', 'info');
  }

  // ── lifecycle ──────────────────────────────────────────────────────────────
  async function load() {
    if (loaded) return;
    loaded = true;
    loadSettings();
    clear(answerHost);
    answerHost.append(h('div', { class: 'kbx-hint' }, 'Type a query and press Search to see what an agent would get back for it, lit up inside the bank.'));
    showOverlay(skeleton('Loading the bank’s connections…'));
    const ok = await initGraph();
    try { await fetchBankEdges(); }
    catch (e) { showOverlay(h('div', { class: 'kbx-alert danger' }, `Could not load connections: ${e.message}`)); return; }
    await fetchVocabulary();
    applyRelationFocus();
    renderLensBar();
    await ensureLensData();
    renderLensBar();
    if (!ok) { renderLensPanel(currentView()); return; }
    await render();
  }

  /** The bank's relations, for their colours (a service without /edge-types
      keeps the built-in colours and a stable pick for anything else). */
  async function fetchVocabulary() {
    if (ctx.relationVocabulary) { vocabulary = ctx.relationVocabulary; return; }
    if (!api.edgeTypes) return;
    try { vocabulary = await api.edgeTypes({ samples: false }); } catch { vocabulary = null; }
  }

  /** "Show in graph" on the Relations tab: draw only that relation, whole bank. */
  function applyRelationFocus() {
    const name = ctx.relationFocus;
    if (!name) return false;
    ctx.relationFocus = null;
    const names = [...new Set([...(bankEdges || []), ...extraEdges].map((e) => e && e.edge_type).filter(Boolean))];
    hiddenRelations = names.filter((n) => n !== name);
    queryInput.value = ''; lastAnswer = null;
    saveSettings();
    return true;
  }

  function onShow() {
    if (fg && canvas.clientWidth) fg.width(canvas.clientWidth).height(canvas.clientHeight);
    if (ctx.relationVocabulary) vocabulary = ctx.relationVocabulary;
    if (loaded) renderLensBar();   // the schema may have changed (a stakeholder dimension added or removed)
    if (applyRelationFocus()) render('picture');
  }

  return { el, load, onShow };
}

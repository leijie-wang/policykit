// Flowchart view of the policy.
//
// Draws the policy as a small set of primitives that each answer a plain
// question a member would ask ("When does this start?", "Who decides?", …),
// projected from the same form.blocks tree the block summary view renders.
// The projection comes from POST /flow (FLOW_SYSTEM_PROMPT); while it's in
// flight, or if it fails, a deterministic client-side projection of the
// tree (fallbackProjection) is drawn instead, so the view never blocks.
//
// Nodes bind back to the tree's own fields ("blockId.fieldName"), so values
// render live and edits go through index.html's normal pending-change →
// "Confirm changes" path (onDefinitionFieldChange). Changes that are
// structural rather than a value (moving a dial, rewording a message) are
// sent to the authoring agent, which rebuilds the tree.
//
// Reads through index.html's globals: S, resolveTree, resolveBinding,
// resolveTemplateVar, onDefinitionFieldChange, sendMessage,
// buildFieldControl, updateConfirmBtn, el.

const FS = {
  policyType: null,
  formRef: null,
  hash: null,
  cache: new Map(),       // tree hash → projection from /flow
  flow: null,             // projection currently drawn
  status: 'idle',         // 'agent' | 'loading' | 'error'
  selected: null,
  templateOpen: null,     // template id expanded for comparison
  templatesShown: true,
  templatesAll: false,    // show every template, not just the closest few
  messageEdits: {},       // source block id → message text the user wrote
  walk: null,
  level: 1,               // 1 = overview, 2 = review & approve
  stepId: null,           // node under review at level 2
  scrolledTo: null,       // last step scrolled into view
  approved: new Map(),    // node id → signature of what was approved
  acceptedDrafts: new Set(), // source block ids whose drafted message was approved as-is
  drawn: [],              // edges as drawn, for highlight/walk
  current: null,          // { flow, layout } last rendered
  tipTimer: null,
};

// Each primitive is labeled by the question it answers.
const PRIMITIVES = {
  trigger:  { question: 'When does this start?',   name: 'Trigger' },
  select:   { question: 'Who decides?',            name: 'Select' },
  gather:   { question: 'How do people weigh in?', name: 'Gather' },
  window:   { question: 'How long?',               name: 'Window' },
  decide:   { question: 'What counts as yes?',     name: 'Decide' },
  act:      { question: 'What happens?',           name: 'Act' },
  escalate: { question: 'Where does it go next?',  name: 'Escalate' },
  record:   { question: 'What is remembered?',     name: 'Record' },
  judge:    { question: 'Is an AI making a call?', name: 'Judge (AI)' },
};

const TRIGGER_KIND_LABELS = { event: 'Event', schedule: 'Schedule', condition: 'Condition' };

// The six value dials and the template bundles built on them, loaded from
// static/governance_templates.json (also read by app.py). Values differ
// between mechanisms mostly as positions on these dials; a template is a
// preset combination of positions, so comparing mechanisms means comparing
// templates rather than turning dials one node at a time.
let DIALS = {};
let TEMPLATES = [];
fetch('/policy-authoring/governance_templates.json')
  .then(r => r.json())
  .then(data => {
    DIALS = data.dials || {};
    TEMPLATES = data.templates || [];
    if (S.form) renderFlow(S.form);
  })
  .catch(err => console.warn('Could not load governance templates:', err));

const DURATION_HOURS = { minute: 1 / 60, minutes: 1 / 60, hour: 1, hours: 1, day: 24, days: 24, week: 168, weeks: 168 };

const $flowView   = document.getElementById('flow-view');
const $viewToggle = document.getElementById('view-toggle');

// ── View switching ────────────────────────────────────────────
function currentPolicyView() {
  try { return localStorage.getItem('policyView') || 'flow'; } catch { return 'flow'; }
}

function setPolicyView(view) {
  try { localStorage.setItem('policyView', view); } catch {}
  applyPolicyView();
  if (view === 'flow' && S.form) renderFlow(S.form);
}

function applyPolicyView() {
  const view = currentPolicyView();
  $flowView.style.display = view === 'flow' ? 'flex' : 'none';
  document.getElementById('summary-scroll').style.display = view === 'flow' ? 'none' : 'flex';
  $viewToggle.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.view === view));
  // Only the Flow view has the review step; the Blocks view keeps its old
  // ungated Generate.
  if (view !== 'flow') setGenerateGate(true);
}

$viewToggle.querySelectorAll('button').forEach(b => b.addEventListener('click', () => setPolicyView(b.dataset.view)));
applyPolicyView();

// ── Value helpers ─────────────────────────────────────────────
function flowEsc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function isEmptyValue(v) {
  return v == null || v === '' || (Array.isArray(v) && v.length === 0);
}

// Null when the field has no value yet — callers render that as an open
// decision rather than a blank.
function flowFieldValue(field) {
  const v = field.value;
  if (isEmptyValue(v)) return null;
  if (typeof v === 'object' && !Array.isArray(v) && 'amount' in v) return `${v.amount} ${v.unit}`;
  const list = Array.isArray(v) ? v : [v];
  if (field.type === 'channel_select') return list.map(x => '#' + x).join(', ');
  if (field.type === 'role_select' || field.type === 'user_select') return list.map(x => '@' + x).join(', ');
  if (typeof v === 'boolean') return v ? 'Yes' : 'No';
  if (field.type === 'number' || field.type === 'slider') {
    if (!field.unit) return String(v);
    return field.unit === '%' ? `${v}%` : `${v} ${field.unit}`;
  }
  return list.join(', ');
}

function isOpenField(field) {
  return field.resolved === false || (isEmptyValue(field.value) && field.optional === false);
}

function isAgentDefault(blockId, field) {
  return !!field.inferred && !isOpenField(field) && !S.userTouchedFields.has(`${blockId}.${field.name}`);
}

// Renders text holding {{blockId.fieldName}} tokens (live values from the
// tree) and {runtime_var} placeholders (filled in when the bot runs) as HTML.
// Values render with their own "#"/"@" prefix and unit, so a prefix written
// right before a token, or the unit repeated right after it, is dropped —
// "#{{x.channel}}" isn't "##general", "{{q.value}}%" isn't "50%%".
function renderFlowText(text, blocks) {
  if (!text) return '';
  const parts = String(text).split(/([#@]?\{\{[^}]+\}\}|\{[a-z_][a-z0-9_]*\})/i);
  return parts.map((part, i) => {
    const tok = part.match(/^([#@]?)\{\{([^}]+)\}\}$/);
    if (tok) {
      const binding = resolveBinding(blocks, tok[2]);
      if (!binding) return `<span class="fv">${flowEsc(tok[2].split('.').pop().replace(/_/g, ' '))}</span>`;
      const val = flowFieldValue(binding.field);
      if (val == null || isOpenField(binding.field)) {
        return `<span class="fv open">${flowEsc(binding.field.label || tok[2])}?</span>`;
      }
      const unit = binding.field.unit;
      if (unit && parts[i + 1] != null) {
        const esc = unit.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        parts[i + 1] = parts[i + 1].replace(new RegExp(unit === '%' ? '^\\s*%' : `^\\s*${esc}\\b`, 'i'), '');
      }
      const prefix = tok[1] && !val.startsWith(tok[1]) ? tok[1] : '';
      return `<span class="fv">${flowEsc(prefix + val)}</span>`;
    }
    const rv = part.match(/^\{([a-z_][a-z0-9_]*)\}$/i);
    if (rv) return `<span class="rv" title="Filled in when the bot runs">${flowEsc(rv[1].replace(/_/g, ' '))}</span>`;
    return flowEsc(part);
  }).join('');
}

function nodeBindings(node, blocks) {
  return (node.bindings || []).map(ref => {
    const b = resolveBinding(blocks, ref);
    return b ? { ref, block: b.block, field: b.field } : null;
  }).filter(Boolean);
}

// A window's duration dial follows its bound duration value live, so
// editing "48 hours" to "10 days" moves the dial without a round trip.
function nodeDials(node, blocks) {
  const dials = { ...(node.dials || {}) };
  if (node.type === 'window') {
    const dur = nodeBindings(node, blocks).find(b => b.field.type === 'duration' && b.field.value && typeof b.field.value === 'object');
    if (dur) {
      const hours = Number(dur.field.value.amount) * (DURATION_HOURS[dur.field.value.unit] || 1);
      dials.duration = hours < 24 ? 'hours' : (hours < 168 ? 'days' : 'week');
    }
  }
  return dials;
}

function nodeMessage(node) {
  const key = (node.source_blocks || [])[0];
  if (key && FS.messageEdits[key] != null) return { text: FS.messageEdits[key], drafted: false, edited: !FS.acceptedDrafts.has(key) };
  if (!node.message) return null;
  return { text: node.message, drafted: !!node.message_drafted, edited: false };
}

// Detail attributes shown in the tooltip and inspector (never on the node
// itself, to keep the drawing light).
function nodeDetails(node) {
  return [
    ['Who', node.who], ['Format', node.format], ['Rule', node.rule], ['If nobody acts', node.default],
    ['Who may take part', node.eligibility], ['Reminders', node.reminders],
    ['Visibility', node.visibility], ['Vote weight', node.weight],
  ].filter(([, v]) => v);
}

// ── Projection: fetch, cache, fallback ────────────────────────
function treeHash(form) {
  return `${form.policy_type}|${JSON.stringify(form.blocks || [])}`;
}

async function fetchProjection(form, hash) {
  FS.status = 'loading';
  try {
    const res = await fetch('/flow', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ form, community: S.community, user_messages: FS.messageEdits }),
    });
    const data = await res.json();
    if (!data.flow) throw new Error(data.error || 'no flow returned');
    if (data.dropped && data.dropped.length) console.warn('Flow projection — dropped:', data.dropped);
    FS.cache.set(hash, data.flow);
    if (FS.hash === hash) { FS.flow = data.flow; FS.status = 'agent'; }
  } catch (err) {
    console.warn('Flow projection failed, using basic layout:', err);
    if (FS.hash === hash) FS.status = 'error';
  }
  if (FS.hash === hash && S.form) renderFlow(S.form);
}

// Deterministic projection of the block tree, used until /flow answers or
// when it can't. Coarser than the agent's (no dials, lanes, drafted
// messages, or Gather/Window split), but structurally faithful.
function fallbackProjection(form) {
  const { roots, blocks } = resolveTree(form);
  const nodes = [], edges = [];
  const typeMap = { trigger: 'trigger', procedure: 'decide', action: 'act', setting: 'act' };
  const kids = id => blocks.filter(b => b.parentId === id);

  function toNode(b) {
    const refs = [
      ...(b.fields || []).map(f => `${b.id}.${f.name}`),
      ...kids(b.id).filter(c => c.type === 'setting' && !c.relation)
        .flatMap(s => (s.fields || []).map(f => `${s.id}.${f.name}`)),
    ];
    const answer = (b.sentenceTemplate || b.label || '').replace(/\{\{([^}]+)\}\}/g, (m, token) => {
      const binding = resolveTemplateVar(b, blocks, token);
      return binding && binding.block ? `{{${binding.block.id}.${binding.field.name}}}` : token.replace(/_/g, ' ');
    });
    nodes.push({ id: b.id, type: typeMap[b.type] || 'act', label: b.label, answer, bindings: refs, source_blocks: [b.id] });
  }

  function seq(items) {
    let entry = null, exits = [];
    items.forEach(item => {
      const r = item.type === 'definition' ? stage(item) : step(item);
      if (!r) return;
      if (entry == null) entry = r.entry;
      else exits.forEach(x => edges.push([x, r.entry, {}]));
      exits = r.exits;
    });
    return entry == null ? null : { entry, exits };
  }
  function stage(def) {
    // Triggers lead their stage regardless of authoring order.
    const inner = kids(def.id).filter(c => !c.relation && c.type !== 'setting')
      .sort((x, y) => (y.type === 'trigger') - (x.type === 'trigger'));
    const r = seq(inner);
    return r ? outcomes(def, r) : null;
  }
  function step(b) {
    toNode(b);
    return outcomes(b, { entry: b.id, exits: [b.id] });
  }
  function outcomes(owner, r) {
    const children = kids(owner.id);
    const branches = children.filter(c => c.relation === 'branch');
    const ow = children.find(c => c.relation === 'otherwise');
    let exits = r.exits;
    if (branches.length) {
      exits = [];
      branches.forEach(b => {
        const sub = b.type === 'definition' ? stage(b) : step(b);
        if (!sub) return;
        r.exits.forEach(x => edges.push([x, sub.entry, { when: b.edgeLabel || b.label }]));
        exits.push(...sub.exits);
      });
    }
    if (ow) {
      const sub = ow.type === 'definition' ? stage(ow) : step(ow);
      if (sub) {
        r.exits.forEach(x => edges.push([x, sub.entry, { when: ow.edgeLabel || 'otherwise', default: false }]));
        exits = [...exits, ...sub.exits];
      }
    }
    return { entry: r.entry, exits };
  }

  const r = seq(roots);
  if (r) r.exits.forEach(x => edges.push([x, 'end', {}]));
  return { purpose: '', values: [], standing: [], lanes: [], nodes, edges };
}

// ── Layout ────────────────────────────────────────────────────
// Longest-path ranking over forward edges; back edges (a loop like "extend
// voting → re-open the vote") are found by DFS and drawn on the side
// instead of affecting rank.
function layoutFlow(flow) {
  const ids = flow.nodes.map(n => n.id);
  const out = new Map(ids.map(id => [id, []]));
  const incoming = new Map(ids.map(id => [id, 0]));
  flow.edges.forEach(([a, b]) => {
    if (b === 'end' || !out.has(a) || !out.has(b)) return;
    out.get(a).push(b);
    incoming.set(b, incoming.get(b) + 1);
  });

  const back = new Set();
  const state = new Map();
  const dfs = id => {
    state.set(id, 1);
    out.get(id).forEach(n => {
      if (state.get(n) === 1) back.add(`${id}>${n}`);
      else if (!state.has(n)) dfs(n);
    });
    state.set(id, 2);
  };
  ids.filter(id => incoming.get(id) === 0).forEach(id => { if (!state.has(id)) dfs(id); });
  ids.forEach(id => { if (!state.has(id)) dfs(id); });

  const rank = new Map();
  const rankOf = id => {
    if (rank.has(id)) return rank.get(id);
    rank.set(id, 0); // cycle guard — back edges are already excluded
    let r = 0;
    flow.edges.forEach(([a, b]) => {
      if (b === id && out.has(a) && !back.has(`${a}>${b}`)) r = Math.max(r, rankOf(a) + 1);
    });
    rank.set(id, r);
    return r;
  };
  ids.forEach(id => rankOf(id));

  // Within a rank, order by the average position of each node's
  // predecessors — keeps branches roughly under what fed them.
  const pos = new Map();
  const maxRank = Math.max(0, ...rank.values());
  const rows = [];
  for (let r = 0; r <= maxRank; r++) {
    const row = ids.filter(id => rank.get(id) === r);
    const bary = id => {
      const preds = flow.edges.filter(([a, b]) => b === id && pos.has(a)).map(([a]) => pos.get(a));
      return preds.length ? preds.reduce((s, x) => s + x, 0) / preds.length : ids.indexOf(id);
    };
    row.sort((a, b) => bary(a) - bary(b) || ids.indexOf(a) - ids.indexOf(b));
    row.forEach((id, i) => pos.set(id, i));
    rows.push(row);
  }
  return { rank, rows, back, maxRank };
}

function laneOf(node, flow, nodeById) {
  if (!flow.lanes.length) return 0;
  if (node.lane && flow.lanes.includes(node.lane)) return flow.lanes.indexOf(node.lane);
  // Lane-less steps take the lane of whatever feeds them.
  const pred = flow.edges.find(([a, b]) => b === node.id && nodeById.get(a) && nodeById.get(a).lane);
  return pred ? Math.max(0, flow.lanes.indexOf(nodeById.get(pred[0]).lane)) : 0;
}

// ── Rendering ─────────────────────────────────────────────────
function renderFlow(form) {
  if (!form || currentPolicyView() !== 'flow') return;
  stopWalk();
  hideFlowTip();

  if (FS.policyType !== form.policy_type) {
    FS.policyType = form.policy_type;
    FS.selected = null;
    FS.messageEdits = {};
    FS.templateOpen = null;
    FS.level = 1;
    FS.stepId = null;
    FS.scrolledTo = null;
    FS.approved = new Map();
    FS.acceptedDrafts = new Set();
    FS.flow = null;
  }

  // A new form object from the agent may mean a new tree; a local field
  // edit mutates the same object in place, and only needs a redraw — its
  // values are read live through bindings.
  if (form !== FS.formRef) {
    FS.formRef = form;
    const hash = treeHash(form);
    if (hash !== FS.hash) {
      FS.hash = hash;
      if (FS.cache.has(hash)) {
        FS.flow = FS.cache.get(hash);
        FS.status = 'agent';
      } else {
        fetchProjection(form, hash);
      }
    }
  }

  const { blocks } = resolveTree(form);
  // While redrawing, keep showing the agent's previous drawing of this
  // policy (dimmed) rather than flashing to the basic layout.
  const flow = FS.flow && FS.status !== 'error' ? FS.flow : fallbackProjection(form);
  if (FS.selected && !flow.nodes.some(n => n.id === FS.selected)) FS.selected = null;

  // Every field edit re-renders the whole view — keep the user's place.
  const prevScroll = $flowView.querySelector('.flow-scroll');
  const prevInspector = $flowView.querySelector('.flow-inspector');
  const keep = {
    left: prevScroll ? prevScroll.scrollLeft : 0,
    top: prevScroll ? prevScroll.scrollTop : 0,
    inspector: prevInspector ? prevInspector.scrollTop : 0,
  };

  $flowView.innerHTML = '';
  $flowView.appendChild(buildFlowToolbar(flow, blocks));

  const scroll = el('div', 'flow-scroll');
  const canvas = el('div', 'flow-canvas');
  if (FS.status === 'loading') canvas.classList.add('is-updating');
  scroll.appendChild(canvas);
  $flowView.appendChild(scroll);

  // Level 1 is about structure: purpose and template comparison above the
  // chart. Level 2 is about specifics, so the chart stands alone.
  if (FS.level === 1) {
    canvas.appendChild(buildCultureHeader(flow));
    canvas.appendChild(buildTemplateStrip(flow, blocks, form));
  }
  const layout = layoutFlow(flow);
  const order = reviewOrder(flow, layout);
  if (FS.level === 2 && !order.some(n => n.id === FS.stepId)) {
    FS.stepId = (order.find(n => !isApproved(n, blocks)) || order[0] || {}).id || null;
  }
  const grid = buildFlowGrid(flow, blocks, layout);
  canvas.appendChild(grid);

  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.classList.add('flow-edges');
  grid.prepend(svg);
  const labels = el('div', 'flow-edge-labels');
  grid.appendChild(labels);

  $flowView.appendChild(el('div', 'flow-narration'));
  $flowView.classList.toggle('level-2', FS.level === 2);
  const inspector = FS.level === 2 ? buildReviewPanel(flow, blocks, order) : buildOverviewPanel(flow, blocks, order);
  $flowView.appendChild(inspector);
  scroll.scrollTo(keep.left, keep.top);
  inspector.scrollTop = keep.inspector;
  setGenerateGate(order.length > 0 && order.every(n => isApproved(n, blocks)));

  FS.current = { flow, layout, order };
  requestAnimationFrame(() => {
    drawEdges(grid, svg, labels, flow, layout);
    applyHighlight();
    if (FS.level === 2 && FS.stepId && FS.scrolledTo !== FS.stepId) {
      FS.scrolledTo = FS.stepId;
      const n = grid.querySelector(`.flow-node[data-flow-id="${CSS.escape(FS.stepId)}"]`);
      if (n) n.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' });
    }
  });
}

// Culture sits above the flow, not in it: what the policy is for and the
// values it answers to, plus standing structure that exists before any of
// it runs (council membership, delegations, term limits).
function buildCultureHeader(flow) {
  const head = el('div', 'flow-culture');
  if (!flow.purpose && !(flow.values || []).length && !(flow.standing || []).length) {
    head.classList.add('empty');
    return head;
  }
  const purpose = el('div', 'flow-purpose');
  purpose.innerHTML =
    `<div class="fc-kicker">This policy is for</div>` +
    `<div class="fc-purpose">${flowEsc(flow.purpose || '—')}</div>` +
    ((flow.values || []).length ? `<div class="fc-values">${flow.values.map(v => `<span>${flowEsc(v)}</span>`).join('')}</div>` : '');
  head.appendChild(purpose);
  if ((flow.standing || []).length) {
    const standing = el('div', 'flow-standing');
    standing.innerHTML =
      `<div class="fc-kicker">Already in place</div>` +
      flow.standing.map(s => `<div class="fc-standing-item"><b>${flowEsc(s.label)}</b>${s.detail ? ` — ${flowEsc(s.detail)}` : ''}</div>`).join('');
    head.appendChild(standing);
  }
  return head;
}

// ── Template comparison ───────────────────────────────────────
// The policy's own position on each dial, read off its nodes.
function policyPositions(flow, blocks) {
  const pos = {};
  flow.nodes.forEach(n => {
    const dials = nodeDials(n, blocks);
    Object.keys(dials).forEach(id => { if (DIALS[id] && !(id in pos)) pos[id] = dials[id]; });
  });
  return pos;
}

function policyCategory(positions, form) {
  if (positions.harm_response) return 'moderation';
  return /moderat|sanction|strike|ban\b|report|harass|harm/i.test(form.policy_type || '') ? 'moderation' : 'decision';
}

// How many dials the policy and the template both take a position on, and
// how many of those agree.
function templateMatch(template, positions) {
  let both = 0, same = 0;
  Object.keys(DIALS).forEach(id => {
    const t = template.positions[id], p = positions[id];
    if (t == null || p == null) return;
    both++;
    if (t === p) same++;
  });
  return { both, same, score: both ? same / both : 0 };
}

function positionLabel(dialId, pos) {
  const p = DIALS[dialId] && DIALS[dialId].positions.find(x => x.id === pos);
  return p ? p.label : pos;
}

const TEMPLATES_SHOWN = 3;

function buildTemplateStrip(flow, blocks, form) {
  const wrap = el('div', 'flow-templates');
  if (!TEMPLATES.length) { wrap.classList.add('empty'); return wrap; }

  const positions = policyPositions(flow, blocks);
  const known = Object.keys(positions).length > 0;
  const category = policyCategory(positions, form);
  const templates = TEMPLATES.filter(t => t.category === category);
  const scored = templates.map(t => ({ t, m: templateMatch(t, positions) }));
  const best = known && scored.length
    ? scored.reduce((a, b) => (b.m.score > a.m.score || (b.m.score === a.m.score && b.m.same > a.m.same) ? b : a))
    : null;
  const isBest = t => !!best && best.t === t && best.m.same > 0;

  const head = el('button', 'ft-head');
  head.type = 'button';
  head.innerHTML =
    `<span class="flow-caret">${FS.templatesShown ? '▾' : '▸'}</span>` +
    `<span class="ft-head-title">Compare with templates</span>` +
    (best && best.m.same ? `<span class="ft-closest">closest: <b>${flowEsc(best.t.name)}</b> · ${best.m.same} of ${best.m.both} match</span>` : '');
  head.addEventListener('click', () => { FS.templatesShown = !FS.templatesShown; renderFlow(S.form); });
  wrap.appendChild(head);
  if (!FS.templatesShown) return wrap;

  // A few templates at a glance: the closest matches first, the rest on
  // request. Without a known position, library order.
  const ranked = known ? [...scored].sort((a, b) => b.m.score - a.m.score || b.m.same - a.m.same) : scored;
  const shown = FS.templatesAll ? ranked : ranked.filter((x, i) => i < TEMPLATES_SHOWN || x.t.id === FS.templateOpen);
  const row = el('div', 'ft-cards');
  shown.forEach(({ t }) => {
    // A div, not a <button>: Chrome sizes flex children of a button to its
    // border box, which pushed the indicator past the card's padding.
    const card = el('div', 'ft-card' + (FS.templateOpen === t.id ? ' open' : '') + (isBest(t) ? ' closest' : ''));
    card.setAttribute('role', 'button');
    card.tabIndex = 0;
    card.setAttribute('aria-expanded', String(FS.templateOpen === t.id));
    card.innerHTML =
      `<div class="ft-name">${flowEsc(t.name)}${isBest(t) ? '<span class="ft-tag">closest</span>' : ''}</div>` +
      `<div class="ft-summary">${flowEsc(t.summary)}</div>`;
    card.appendChild(buildValueIndicator(t, known ? positions : null));
    const toggle = () => { FS.templateOpen = FS.templateOpen === t.id ? null : t.id; renderFlow(S.form); };
    card.addEventListener('click', toggle);
    card.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(); } });
    row.appendChild(card);
  });
  wrap.appendChild(row);

  if (ranked.length > TEMPLATES_SHOWN) {
    const more = el('button', 'ft-more');
    more.type = 'button';
    more.textContent = FS.templatesAll ? 'Show fewer' : `Show all ${ranked.length} templates`;
    more.addEventListener('click', () => { FS.templatesAll = !FS.templatesAll; renderFlow(S.form); });
    wrap.appendChild(more);
  }

  if (known) {
    const key = el('div', 'ft-key');
    key.innerHTML = '<span><i class="tv-dot"></i>template</span><span><i class="tv-ring"></i>your policy, where it differs</span>';
    wrap.appendChild(key);
  }

  const open = templates.find(t => t.id === FS.templateOpen);
  if (open) wrap.appendChild(buildTemplateDetail(open, known ? positions : null, flow));
  return wrap;
}

// Six rows, one per dial: the template's position filled in, the policy's
// own position ringed where the two differ.
function buildValueIndicator(template, positions) {
  const grid = el('div', 'tv');
  Object.entries(DIALS).forEach(([id, dial]) => {
    const t = template.positions[id];
    const p = positions ? positions[id] : null;
    const differs = t != null && p != null && t !== p;
    const r = el('div', 'tv-row' + (t == null ? ' na' : '') + (differs ? ' differs' : ''));
    const stops = dial.positions.map(pos =>
      `<i class="${pos.id === t ? 'on' : ''}${differs && pos.id === p ? ' mine' : ''}"></i>`).join('');
    r.innerHTML =
      `<span class="tv-k">${flowEsc(dial.title)}</span>` +
      `<span class="tv-track">${stops}</span>`;
    r.title = t == null
      ? `${dial.title}: doesn't apply`
      : `${dial.title}: ${positionLabel(id, t)}${differs ? ` (yours: ${positionLabel(id, p)})` : ''}`;
    grid.appendChild(r);
  });
  return grid;
}

function buildTemplateDetail(template, positions, flow) {
  const d = el('div', 'ft-detail');
  const diffs = positions
    ? Object.keys(DIALS).filter(id => template.positions[id] != null && positions[id] != null && template.positions[id] !== positions[id])
    : [];

  let html = `<div class="ftd-title">${flowEsc(template.name)}</div><div class="ftd-summary">${flowEsc(template.summary)}</div>`;
  if (positions) {
    html += diffs.length
      ? `<div class="ftd-sec">What would change from your policy</div><ul class="ftd-diffs">` +
        diffs.map(id =>
          `<li><span class="ftd-k">${flowEsc(DIALS[id].title)}</span> ${flowEsc(positionLabel(id, positions[id]))} → <b>${flowEsc(positionLabel(id, template.positions[id]))}</b>` +
          `<div class="ftd-trade">${flowEsc(DIALS[id].tradeoff)}</div></li>`).join('') +
        `</ul>`
      : `<div class="ftd-same">Your policy already matches this template on every dial it sets.</div>`;
  }
  html +=
    `<div class="ftd-cols">` +
    `<div><div class="ftd-sec">Pays attention to</div><ul>${template.sensitivities.map(x => `<li>${flowEsc(x)}</li>`).join('')}</ul></div>` +
    `<div><div class="ftd-sec">Can overlook</div><ul>${template.oversights.map(x => `<li>${flowEsc(x)}</li>`).join('')}</ul></div>` +
    `</div>`;
  d.innerHTML = html;

  const acts = el('div', 'ftd-actions');
  const explain = el('button', 'fd-explain');
  explain.type = 'button';
  explain.textContent = 'What would this mean for us?';
  explain.addEventListener('click', () => sendMessage(
    `How would our policy play out if we used the "${template.name}" template instead (${template.summary})?` +
    (diffs.length ? ` It would change: ${diffs.map(id => `${DIALS[id].title.toLowerCase()} from "${positionLabel(id, positions[id])}" to "${positionLabel(id, template.positions[id])}"`).join('; ')}.` : '') +
    ` It tends to pay attention to: ${template.sensitivities.join('; ')}. It can overlook: ${template.oversights.join('; ')}.` +
    (flow.purpose ? ` Weigh this against the policy's purpose: ${flow.purpose}` : '') +
    ' Just explain — don\'t change the policy yet.'
  ));
  acts.appendChild(explain);
  if (!positions || diffs.length) {
    const apply = el('button', 'fd-apply');
    apply.type = 'button';
    apply.textContent = `Switch to ${template.name}`;
    apply.addEventListener('click', () => {
      FS.templateOpen = null;
      sendMessage(
        `Rework the policy to follow the "${template.name}" template: ` +
        Object.entries(template.positions).filter(([, v]) => v != null)
          .map(([id, v]) => `${DIALS[id].title.toLowerCase()}: ${positionLabel(id, v)}`).join('; ') +
        '. Keep the parts that don\'t depend on these choices.'
      );
    });
    acts.appendChild(apply);
  }
  d.appendChild(acts);
  return d;
}

function buildFlowGrid(flow, blocks, layout) {
  const nodeById = new Map(flow.nodes.map(n => [n.id, n]));
  const laneCount = Math.max(1, flow.lanes.length);
  const grid = el('div', 'flow-grid' + (flow.lanes.length ? ' has-lanes' : ''));
  grid.style.gridTemplateColumns = `repeat(${laneCount}, minmax(250px, auto))`;

  // With more than one body acting, each gets a lane — the hand-offs
  // between council, community, and moderators read as moves across lanes.
  let rowOffset = 1;
  if (flow.lanes.length) {
    flow.lanes.forEach((lane, i) => {
      const h = el('div', 'flow-lane-head');
      h.style.gridColumn = String(i + 1);
      h.style.gridRow = '1';
      h.textContent = lane;
      grid.appendChild(h);
    });
    rowOffset = 2;
  }

  layout.rows.forEach((row, r) => {
    const cells = new Map();
    row.forEach(id => {
      const node = nodeById.get(id);
      const lane = laneOf(node, flow, nodeById);
      if (!cells.has(lane)) cells.set(lane, []);
      cells.get(lane).push(node);
    });
    cells.forEach((nodes, lane) => {
      const cell = el('div', 'flow-cell' + (nodes.length > 1 ? ' multi' : ''));
      cell.style.gridColumn = String(lane + 1);
      cell.style.gridRow = String(r + rowOffset);
      nodes.forEach(n => cell.appendChild(buildNodeCard(n, blocks)));
      grid.appendChild(cell);
    });
  });

  const end = el('div', 'flow-terminal');
  end.dataset.flowId = 'end';
  end.textContent = 'Done';
  end.style.gridColumn = '1 / -1';
  end.style.gridRow = String(layout.maxRank + 1 + rowOffset);
  grid.appendChild(end);
  return grid;
}

function buildNodeCard(node, blocks) {
  const prim = PRIMITIVES[node.type];
  const card = el('div', `flow-node prim-${node.type}` + (node.type === 'trigger' && node.trigger_kind ? ` kind-${node.trigger_kind}` : ''));
  card.dataset.flowId = node.id;
  card.tabIndex = 0;

  const bound = nodeBindings(node, blocks);
  const openCount = bound.filter(b => isOpenField(b.field)).length;
  const defaultCount = bound.filter(b => isAgentDefault(b.block.id, b.field)).length;
  if (openCount) card.classList.add('has-open');
  const approved = FS.level === 2 && isApproved(node, blocks);
  if (approved) card.classList.add('is-approved');
  if (FS.level === 2 && node.id === FS.stepId) card.classList.add('is-current');

  const head = el('div', 'flow-node-head');
  head.innerHTML =
    `<span class="fq">${flowEsc(prim.question)}</span>` +
    (approved ? '<span class="flow-flag ok" title="You approved this step">✓ approved</span>' : openCount ? `<span class="flow-flag open" title="${openCount} value(s) still need a decision">${openCount} open</span>`
      : defaultCount ? `<span class="flow-flag dflt" title="${defaultCount} value(s) chosen by the agent, not yet confirmed by you">✦ ${defaultCount}</span>` : '');
  card.appendChild(head);

  const title = el('div', 'flow-node-title');
  title.innerHTML =
    flowEsc(node.label || prim.name) +
    (node.type === 'trigger' && TRIGGER_KIND_LABELS[node.trigger_kind] ? ` <span class="fk">${TRIGGER_KIND_LABELS[node.trigger_kind]}</span>` : '') +
    (node.type === 'judge' ? ' <span class="fk ai">AI</span>' : '');
  card.appendChild(title);

  // The node itself stays a glance: its question, its name, a few short
  // values, and for an act the start of the message members will read.
  // The full sentence and every detail live in the tooltip and inspector.
  const chips = bound
    .filter(b => !isLongText(b.field))
    .sort((x, y) => isOpenField(y.field) - isOpenField(x.field))
    .slice(0, MAX_NODE_CHIPS);
  if (chips.length || node.reminders) {
    const v = el('div', 'flow-node-values');
    chips.forEach(({ block, field }) => v.appendChild(buildValueChip(block, field)));
    if (node.reminders) {
      const r = el('span', 'fnv rem');
      r.textContent = '⏰ reminders';
      r.title = `Reminders: ${node.reminders}`;
      v.appendChild(r);
    }
    const hidden = bound.filter(b => !isLongText(b.field)).length - chips.length;
    if (hidden > 0) {
      const more = el('span', 'fnv more');
      more.textContent = `+${hidden}`;
      v.appendChild(more);
    }
    card.appendChild(v);
  }

  // What members will read is policy content, so a preview stays on the
  // node — two lines, the rest in the inspector.
  if (node.type === 'act') {
    const msg = nodeMessage(node);
    const m = el('div', 'flow-message' + (msg ? '' : ' missing') + (msg && msg.drafted ? ' drafted' : ''));
    m.innerHTML = msg
      ? `<div class="fm-label">Members see${msg.drafted ? ' <span>draft</span>' : msg.edited ? ' <span class="edited">edited</span>' : ''}</div><div class="fm-text">${renderFlowText(msg.text, blocks)}</div>`
      : '<div class="fm-label">No message yet</div>';
    card.appendChild(m);
  }

  card.addEventListener('click', () => selectFlowNode(node.id));
  card.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectFlowNode(node.id); } });
  card.addEventListener('mouseenter', () => showFlowTip(node, blocks, card));
  card.addEventListener('mouseleave', hideFlowTip);
  return card;
}

const MAX_NODE_CHIPS = 3;
const CHIP_MAX_CHARS = 22;

// Free text long enough to be wording (a DM, a list of patterns written out)
// rather than a setting — it belongs in the inspector, not a chip.
function isLongText(field) {
  return typeof field.value === 'string' && field.value.length > 40;
}

// A value shortened to fit a chip: lists collapse to "first +N", long text
// is cut. The full value is the chip's tooltip.
function compactValue(field) {
  const v = field.value;
  if (Array.isArray(v) && v.length > 1) {
    const first = flowFieldValue({ ...field, value: [v[0]] });
    return `${first} +${v.length - 1}`;
  }
  const full = flowFieldValue(field);
  return full.length > CHIP_MAX_CHARS ? full.slice(0, CHIP_MAX_CHARS - 1).trimEnd() + '…' : full;
}

function buildValueChip(block, field) {
  const chip = el('span', 'fnv');
  const label = field.label || block.label || field.name;
  if (isOpenField(field) || flowFieldValue(field) == null) {
    chip.classList.add('open');
    chip.textContent = `${label}?`;
    chip.title = `${label}: needs a decision`;
  } else {
    chip.textContent = compactValue(field);
    chip.title = `${label}: ${flowFieldValue(field)}`;
    if (isAgentDefault(block.id, field)) chip.classList.add('dflt');
  }
  return chip;
}

// ── Toolbar ───────────────────────────────────────────────────
function buildFlowToolbar(flow, blocks) {
  const bar = el('div', 'flow-toolbar');

  const approvedCount = flow.nodes.filter(n => isApproved(n, blocks)).length;
  const tabs = el('div', 'flow-levels');
  [[1, 'Overview'], [2, `Review &amp; approve <span>${approvedCount}/${flow.nodes.length}</span>`]].forEach(([lvl, label]) => {
    const t = el('button', 'flow-level' + (FS.level === lvl ? ' on' : ''));
    t.type = 'button';
    t.innerHTML = `<b>${lvl}</b> ${label}`;
    t.addEventListener('click', () => setFlowLevel(lvl));
    tabs.appendChild(t);
  });
  bar.appendChild(tabs);

  if (FS.level === 1) {
    const walkBtn = el('button', 'flow-tool');
    walkBtn.type = 'button';
    walkBtn.id = 'flow-walk-btn';
    walkBtn.textContent = '▶ Play';
    walkBtn.title = 'Animate the policy in the order it runs';
    walkBtn.addEventListener('click', () => (FS.walk ? stopWalk() : startWalk()));
    bar.appendChild(walkBtn);
  }

  const legend = el('span', 'flow-legend');
  legend.innerHTML =
    '<span><svg width="22" height="6"><line x1="0" y1="3" x2="22" y2="3" class="lg-solid"/></svg>happens by default</span>' +
    '<span><svg width="22" height="6"><line x1="0" y1="3" x2="22" y2="3" class="lg-dashed"/></svg>only if someone acts</span>';
  bar.appendChild(legend);

  bar.appendChild(el('span', 'flow-spacer'));

  const status = el('span', `flow-status ${FS.status}`);
  if (FS.status === 'loading') status.textContent = FS.flow ? 'Redrawing…' : 'Drawing…';
  else if (FS.status === 'error') {
    status.textContent = 'Basic layout ';
    const retry = el('button', 'flow-retry');
    retry.type = 'button';
    retry.textContent = 'Retry';
    retry.title = 'The agent couldn\'t draw this flowchart — try again';
    retry.addEventListener('click', () => { FS.hash = null; FS.formRef = null; renderFlow(S.form); });
    status.appendChild(retry);
  }
  bar.appendChild(status);
  return bar;
}

function setFlowLevel(level, stepId) {
  stopWalk();
  FS.level = level;
  FS.selected = null;
  if (level === 2 && stepId) FS.stepId = stepId;
  renderFlow(S.form);
}

// ── Review state ──────────────────────────────────────────────
// Steps are reviewed in the order the policy runs: rank by rank, left to
// right within a rank.
function reviewOrder(flow, layout) {
  const byId = new Map(flow.nodes.map(n => [n.id, n]));
  return layout.rows.flat().map(id => byId.get(id)).filter(Boolean);
}

// What the user actually approved: every value the step shows and the
// message members will read. Any later change reopens the step.
function nodeSignature(node, blocks) {
  const msg = node.type === 'act' ? nodeMessage(node) : null;
  return JSON.stringify({ v: nodeBindings(node, blocks).map(b => b.field.value), m: msg ? msg.text : null });
}

function isApproved(node, blocks) {
  return FS.approved.get(node.id) === nodeSignature(node, blocks);
}

function approvalBlockers(node, blocks) {
  return nodeBindings(node, blocks)
    .filter(b => isOpenField(b.field))
    .map(b => b.field.label || b.field.name);
}

function setGenerateGate(ready) {
  const btn = document.getElementById('summary-generate-btn');
  if (!btn) return;
  btn.disabled = !ready;
  btn.title = ready ? '' : 'Approve every step in Review & approve first';
}

// Approving confirms the agent's defaults on this step (so they stop being
// flagged as unconfirmed, here and in the next chat turn) and keeps a
// drafted message as the wording members will read.
function approveStep(node, blocks) {
  nodeBindings(node, blocks).forEach(b => S.userTouchedFields.add(`${b.block.id}.${b.field.name}`));
  const msg = node.type === 'act' ? nodeMessage(node) : null;
  const key = (node.source_blocks || [])[0];
  if (msg && msg.drafted && key) {
    FS.messageEdits[key] = msg.text;
    FS.acceptedDrafts.add(key);
  }
  FS.approved.set(node.id, nodeSignature(node, blocks));

  const order = FS.current ? FS.current.order : [];
  const i = order.findIndex(n => n.id === node.id);
  const next = [...order.slice(i + 1), ...order.slice(0, i)].find(n => !isApproved(n, blocks));
  if (next) FS.stepId = next.id;
  renderFlow(S.form);
}

// ── Selection, highlight ──────────────────────────────────────
function selectFlowNode(id) {
  if (FS.level === 2) FS.stepId = id;
  else FS.selected = FS.selected === id ? null : id;
  renderFlow(S.form);
}

function downstreamOf(id) {
  const adj = new Map();
  FS.drawn.forEach(e => {
    if (e.back) return;
    if (!adj.has(e.from)) adj.set(e.from, []);
    adj.get(e.from).push(e.to);
  });
  const seen = new Set();
  const stack = [...(adj.get(id) || [])];
  while (stack.length) {
    const cur = stack.pop();
    if (seen.has(cur)) continue;
    seen.add(cur);
    (adj.get(cur) || []).forEach(n => stack.push(n));
  }
  return seen;
}

function applyHighlight() {
  const grid = $flowView.querySelector('.flow-grid');
  if (!grid) return;
  const active = !!FS.selected && !FS.walk;
  grid.classList.toggle('has-selection', active);
  grid.querySelectorAll('.is-selected,.is-downstream').forEach(n => n.classList.remove('is-selected', 'is-downstream'));
  grid.querySelectorAll('.downstream').forEach(p => p.classList.remove('downstream'));
  if (!active) return;
  const sel = grid.querySelector(`[data-flow-id="${CSS.escape(FS.selected)}"]`);
  if (sel) sel.classList.add('is-selected');
  const down = downstreamOf(FS.selected);
  down.forEach(id => {
    const n = grid.querySelector(`[data-flow-id="${CSS.escape(id)}"]`);
    if (n) n.classList.add('is-downstream');
  });
  grid.querySelectorAll('[data-edge-from]').forEach(p => {
    const from = p.dataset.edgeFrom;
    if ((from === FS.selected || down.has(from)) && p.dataset.back !== '1') p.classList.add('downstream');
  });
}

// ── Level 1: overview panel ───────────────────────────────────
// Read-only. Shows what a step does and sends the user to Review to change
// any of it — values are never edited at this level.
function buildOverviewPanel(flow, blocks, order) {
  const panel = el('div', 'flow-inspector');
  const node = FS.selected && flow.nodes.find(n => n.id === FS.selected);
  if (!node) {
    panel.classList.add('cta');
    const all = order.flatMap(n => nodeBindings(n, blocks));
    const open = all.filter(b => isOpenField(b.field)).length;
    const defaults = all.filter(b => isAgentDefault(b.block.id, b.field)).length;
    const drafts = order.filter(n => n.type === 'act' && (!nodeMessage(n) || nodeMessage(n).drafted)).length;
    const approved = order.filter(n => isApproved(n, blocks)).length;
    const done = order.length > 0 && approved === order.length;
    const facts = [
      `${order.length} step${order.length === 1 ? '' : 's'}`,
      open && `<span class="c-open">${open} open decision${open === 1 ? '' : 's'}</span>`,
      defaults && `<span class="c-dflt">${defaults} agent default${defaults === 1 ? '' : 's'}</span>`,
      drafts && `<span class="c-draft">${drafts} draft message${drafts === 1 ? '' : 's'}</span>`,
    ].filter(Boolean).join(' · ');
    const text = el('div', 'cta-text');
    text.innerHTML =
      `<b>${done ? 'Every step is approved.' : 'Next: review and approve each step.'}</b>` +
      `<span>${facts}. Settle the overall shape here, then check the specific values step by step before generating.</span>`;
    const go = el('button', 'cta-btn');
    go.type = 'button';
    go.textContent = approved === 0 ? 'Start review →' : done ? 'Open review' : `Continue review (${approved}/${order.length}) →`;
    go.addEventListener('click', () => setFlowLevel(2));
    panel.append(text, go);
    return panel;
  }
  const prim = PRIMITIVES[node.type];

  const head = el('div', 'fi-head');
  head.innerHTML =
    `<div><div class="fi-q prim-${node.type}">${flowEsc(prim.question)}</div>` +
    `<div class="fi-title">${flowEsc(node.label || prim.name)}</div></div>`;
  const close = el('button', 'fi-close');
  close.type = 'button';
  close.textContent = '✕';
  close.title = 'Close';
  close.addEventListener('click', () => { FS.selected = null; renderFlow(S.form); });
  head.appendChild(close);
  panel.appendChild(head);

  if (node.answer) {
    const a = el('div', 'fi-answer');
    a.innerHTML = renderFlowText(node.answer, blocks);
    panel.appendChild(a);
  }

  const rows = [
    ...nodeDetails(node).map(([k, v]) => [k, renderFlowText(v, blocks)]),
    ...nodeBindings(node, blocks).map(({ block, field }) => {
      const val = flowFieldValue(field);
      return [field.label || field.name, isOpenField(field) || val == null
        ? '<span class="fv open">needs a decision</span>'
        : `${flowEsc(val)}${isAgentDefault(block.id, field) ? ' <span class="ov-dflt" title="Picked by the agent">✦</span>' : ''}`];
    }),
  ];
  const msg = node.type === 'act' ? nodeMessage(node) : null;
  if (msg) rows.push(['Members see', `“${renderFlowText(msg.text, blocks)}”`]);
  if (rows.length) {
    const d = el('div', 'fi-details');
    d.innerHTML = rows.map(([k, v]) => `<div><span>${flowEsc(k)}</span><b>${v}</b></div>`).join('');
    panel.appendChild(d);
  }

  const down = [...downstreamOf(node.id)].filter(id => id !== 'end');
  if (down.length) {
    const d = el('div', 'fi-affects');
    d.textContent = `Shapes ${down.length} later step${down.length === 1 ? '' : 's'} (highlighted)`;
    panel.appendChild(d);
  }

  const acts = el('div', 'fi-ask');
  const review = el('button', 'cta-btn small');
  review.type = 'button';
  review.textContent = 'Review this step →';
  review.addEventListener('click', () => setFlowLevel(2, node.id));
  const askBtn = el('button', 'fi-ask-btn');
  askBtn.type = 'button';
  askBtn.textContent = '💬 What are the alternatives to this step?';
  askBtn.addEventListener('click', () => sendMessage(
    `Looking at the "${node.label || prim.name}" step ("${prim.question}") in the flowchart: what are the realistic alternatives to how this works, and what would each change for members later in the process?` +
    (flow.purpose ? ` Weigh them against the policy's purpose: ${flow.purpose}` : '') +
    ' Just explain — don\'t change the policy yet.'
  ));
  acts.append(review, askBtn);
  panel.appendChild(acts);
  return panel;
}

// ── Level 2: review & approve ─────────────────────────────────
function buildReviewPanel(flow, blocks, order) {
  const panel = el('div', 'flow-inspector review');
  const idx = order.findIndex(n => n.id === FS.stepId);
  const node = order[idx];
  const approvedCount = order.filter(n => isApproved(n, blocks)).length;
  const allDone = order.length > 0 && approvedCount === order.length;

  // One segment per step; click to jump.
  const progress = el('div', 'rv-progress');
  order.forEach((n, i) => {
    const seg = el('button', 'rv-seg' +
      (isApproved(n, blocks) ? ' done' : FS.approved.has(n.id) ? ' changed' : '') +
      (approvalBlockers(n, blocks).length ? ' open' : '') +
      (i === idx ? ' current' : ''));
    seg.type = 'button';
    seg.title = `${i + 1}. ${n.label || PRIMITIVES[n.type].name}`;
    seg.addEventListener('click', () => { FS.stepId = n.id; renderFlow(S.form); });
    progress.appendChild(seg);
  });
  panel.appendChild(progress);

  if (allDone) {
    const done = el('div', 'rv-done');
    done.innerHTML = `<b>✓ All ${order.length} steps approved.</b> You can generate the policy bot below.` +
      (Object.keys(S.pendingFieldChanges).length ? ' Confirm your edits first so the agent records them.' : '');
    panel.appendChild(done);
  }
  if (!node) return panel;
  const prim = PRIMITIVES[node.type];
  const approved = isApproved(node, blocks);
  const changed = !approved && FS.approved.has(node.id);

  const head = el('div', 'rv-head');
  head.innerHTML =
    `<div class="rv-meta">Step ${idx + 1} of ${order.length} · <span class="prim-${node.type}">${flowEsc(prim.question)}</span></div>` +
    `<div class="rv-title">${flowEsc(node.label || prim.name)}` +
    (approved ? ' <span class="flow-flag ok">✓ approved</span>' : changed ? ' <span class="flow-flag open">changed since you approved it</span>' : '') +
    `</div>`;
  panel.appendChild(head);

  if (node.answer) {
    const a = el('div', 'fi-answer');
    a.innerHTML = renderFlowText(node.answer, blocks);
    panel.appendChild(a);
  }

  const bound = nodeBindings(node, blocks);
  if (bound.length) {
    const sec = el('div', 'fi-section');
    sec.innerHTML = '<div class="fi-section-title">Check these values</div>';
    bound.forEach(b => sec.appendChild(buildInspectorField(node, b.block, b.field, flow)));
    panel.appendChild(sec);
  }
  if (node.type === 'act') panel.appendChild(buildMessageEditor(node));
  if (!bound.length && node.type !== 'act') {
    const none = el('div', 'fi-why');
    none.textContent = 'Nothing to set on this step — approve it if it describes what should happen.';
    panel.appendChild(none);
  }

  const blockers = approvalBlockers(node, blocks);
  const actions = el('div', 'rv-actions');
  const back = el('button', 'rv-back');
  back.type = 'button';
  back.textContent = '← Back';
  back.disabled = idx <= 0;
  back.addEventListener('click', () => { FS.stepId = order[idx - 1].id; renderFlow(S.form); });
  actions.appendChild(back);
  actions.appendChild(el('span', 'flow-spacer'));
  if (blockers.length) {
    const why = el('span', 'rv-blocked');
    why.textContent = `Decide ${blockers.join(', ')} first`;
    actions.appendChild(why);
  }
  const ok = el('button', 'rv-approve');
  ok.type = 'button';
  ok.disabled = blockers.length > 0 || approved;
  ok.textContent = approved
    ? '✓ Approved'
    : changed ? 'Approve again' : idx < order.length - 1 ? 'Approve & next →' : 'Approve';
  ok.addEventListener('click', () => approveStep(node, blocks));
  actions.appendChild(ok);
  if (approved && idx < order.length - 1) {
    const next = el('button', 'rv-back');
    next.type = 'button';
    next.textContent = 'Next →';
    next.addEventListener('click', () => { FS.stepId = order[idx + 1].id; renderFlow(S.form); });
    actions.appendChild(next);
  }
  panel.appendChild(actions);
  return panel;
}

function buildMessageEditor(node) {
  const wrap = el('div', 'fi-message');
  const msg = nodeMessage(node);
  wrap.innerHTML =
    `<div class="fi-section-title">What members are told${msg && msg.drafted ? ' <span class="fi-draft">drafted by the agent</span>' : ''}</div>`;
  const ta = el('textarea', 'fi-message-input');
  ta.rows = 3;
  ta.value = msg ? msg.text : '';
  ta.placeholder = 'Write the message members will read…';
  const hint = el('div', 'fi-why');
  hint.innerHTML = 'Use <span class="rv">{name}</span> for values filled in when the bot runs, like {channel_name} or {yes}.';
  const key = (node.source_blocks || [])[0];
  ta.addEventListener('change', () => {
    if (!key) return;
    const text = ta.value.trim();
    FS.messageEdits[key] = text;
    FS.acceptedDrafts.delete(key);
    // Rides along with the next "Confirm changes" so the agent records it
    // in the policy itself, not just in this drawing.
    S.pendingFieldChanges[`flow:${key}:message`] = { label: `the message for "${node.label}"`, value: `"${text}"` };
    updateConfirmBtn();
    renderFlow(S.form);
  });
  wrap.append(ta, hint);
  return wrap;
}

function buildInspectorField(node, block, field, flow) {
  const row = el('div', 'fi-field' + (isOpenField(field) ? ' open' : ''));
  const top = el('div', 'fi-field-top');
  const label = el('span', 'fi-label');
  label.textContent = field.label || block.label || field.name;
  top.appendChild(label);
  if (isOpenField(field)) {
    top.insertAdjacentHTML('beforeend', '<span class="flow-flag open">needs a decision</span>');
  } else if (isAgentDefault(block.id, field)) {
    top.insertAdjacentHTML('beforeend', '<span class="flow-flag dflt" title="Picked by the agent, not yet confirmed by you">✦ agent default</span>');
  }
  row.appendChild(top);

  const onChange = value => onDefinitionFieldChange(block.id, field.name, value);
  // A single-choice dropdown renders as its full set of options instead of a
  // closed <select> — the alternatives are the point of this panel.
  let control;
  if (field.type === 'dropdown' && (field.options || []).length) {
    control = el('div', 'chips');
    field.options.forEach(o => {
      const chip = el('button', 'chip' + (field.value === o ? ' on' : ''));
      chip.type = 'button';
      chip.textContent = o;
      chip.addEventListener('click', () => onChange(o));
      control.appendChild(chip);
    });
  } else {
    control = buildFieldControl(field, onChange);
  }
  row.appendChild(control);

  const why = field.rationale || field.note;
  if (why) {
    const w = el('div', 'fi-why');
    w.textContent = (field.rationale ? 'Why this default: ' : '') + why;
    row.appendChild(w);
  }

  const alternatives = (field.options || []).filter(o => !(Array.isArray(field.value) ? field.value.includes(o) : field.value === o));
  if (alternatives.length || field.structural) {
    const cmp = el('button', 'fi-compare');
    cmp.type = 'button';
    cmp.textContent = 'Compare options →';
    cmp.addEventListener('click', () => {
      const current = flowFieldValue(field) || 'not set yet';
      const alts = alternatives.length ? ` versus ${alternatives.join(', ')}` : '';
      sendMessage(
        `For "${field.label || field.name}" in the "${node.label}" step: compare the current choice (${current})${alts}. What would each option change about how this policy plays out for members?` +
        (flow.purpose ? ` Consider the policy's purpose: ${flow.purpose}` : '') +
        ' Just explain — don\'t change the policy yet.'
      );
    });
    row.appendChild(cmp);
  }
  return row;
}

// ── Hover tooltip ─────────────────────────────────────────────
const $flowTip = (() => {
  const t = el('div', 'flow-tip');
  document.body.appendChild(t);
  return t;
})();

function showFlowTip(node, blocks, anchor) {
  clearTimeout(FS.tipTimer);
  FS.tipTimer = setTimeout(() => {
    const prim = PRIMITIVES[node.type];
    const rows = [
      ...nodeDetails(node).map(([k, v]) => `<div class="ft-row"><span>${k}</span><b>${renderFlowText(v, blocks)}</b></div>`),
      ...nodeBindings(node, blocks).map(({ block, field }) => {
        const val = flowFieldValue(field);
        const cls = isOpenField(field) || val == null ? 'open' : (isAgentDefault(block.id, field) ? 'dflt' : '');
        return `<div class="ft-row"><span>${flowEsc(field.label || field.name)}</span><b class="${cls}">${flowEsc(val ?? 'needs a decision')}${cls === 'dflt' ? ' ✦' : ''}</b></div>`;
      }),
    ].join('');
    $flowTip.innerHTML =
      `<div class="ft-type">${flowEsc(prim.question)}</div>` +
      `<div class="ft-title">${flowEsc(node.label || prim.name)}</div>` +
      (node.answer ? `<div class="ft-sentence">${renderFlowText(node.answer, blocks)}</div>` : '') +
      (rows ? `<div class="ft-rows">${rows}</div>` : '');
    const r = anchor.getBoundingClientRect();
    $flowTip.classList.add('visible');
    const tw = $flowTip.offsetWidth, th = $flowTip.offsetHeight;
    let left = r.right + 10;
    if (left + tw > window.innerWidth - 8) left = Math.max(8, r.left - tw - 10);
    const top = Math.min(Math.max(8, r.top), window.innerHeight - th - 8);
    $flowTip.style.left = `${left}px`;
    $flowTip.style.top = `${top}px`;
  }, 180);
}

function hideFlowTip() {
  clearTimeout(FS.tipTimer);
  $flowTip.classList.remove('visible');
}

// ── Edges ─────────────────────────────────────────────────────
function drawEdges(grid, svg, labelLayer, flow, layout) {
  const g = grid.getBoundingClientRect();
  svg.setAttribute('width', grid.scrollWidth);
  svg.setAttribute('height', grid.scrollHeight);
  svg.innerHTML =
    '<defs>' +
    '<marker id="flow-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,1 L9,5 L0,9 z" class="flow-arrowhead"/></marker>' +
    '<marker id="flow-arrow-hi" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,1 L9,5 L0,9 z" class="flow-arrowhead hi"/></marker>' +
    '</defs>';
  labelLayer.innerHTML = '';

  const box = n => {
    const r = n.getBoundingClientRect();
    return { l: r.left - g.left, t: r.top - g.top, r: r.right - g.left, b: r.bottom - g.top, cx: (r.left + r.right) / 2 - g.left, cy: (r.top + r.bottom) / 2 - g.top };
  };
  const nodeEl = id => grid.querySelector(`[data-flow-id="${CSS.escape(id)}"]`);

  // Lane bands behind everything.
  grid.querySelectorAll('.flow-lane-head').forEach((h, i) => {
    const H = box(h);
    const rect = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    rect.setAttribute('x', H.l);
    rect.setAttribute('y', H.t);
    rect.setAttribute('width', H.r - H.l);
    rect.setAttribute('height', grid.scrollHeight - H.t - 4);
    rect.setAttribute('rx', 10);
    rect.setAttribute('class', `flow-lane-band${i % 2 ? ' alt' : ''}`);
    svg.appendChild(rect);
  });

  const rankOf = id => (id === 'end' ? layout.maxRank + 1 : layout.rank.get(id));
  const outCount = new Map(), inCount = new Map();
  flow.edges.forEach(([a, b]) => {
    outCount.set(a, (outCount.get(a) || 0) + 1);
    inCount.set(b, (inCount.get(b) || 0) + 1);
  });
  // An edge that skips ranks is routed around, not through, the nodes in
  // between.
  const allNodes = [...grid.querySelectorAll('.flow-node')].map(n => ({ id: n.dataset.flowId, ...box(n) }));
  // Forks branch below the whole row, not just below their own card — a
  // taller card beside the source would otherwise sit on the fork line.
  const rowBottom = r => Math.max(-Infinity, ...allNodes.filter(n => rankOf(n.id) === r).map(n => n.b));
  const rightEdgeBetween = (r1, r2) => Math.max(-Infinity, ...allNodes.filter(n => rankOf(n.id) > r1 && rankOf(n.id) < r2).map(n => n.r));
  let bypassLane = 0;

  FS.drawn = [];
  flow.edges.forEach(([from, to, attrs]) => {
    attrs = attrs || {};
    const a = nodeEl(from), b = nodeEl(to);
    if (!a || !b) return;
    const A = box(a), B = box(b);
    const isBack = layout.back.has(`${from}>${to}`);
    let d, lx, ly;

    if (isBack) {
      const x = Math.max(A.r, B.r, rightEdgeBetween(rankOf(to) - 1, rankOf(from) + 1)) + 26 + bypassLane++ * 10;
      d = `M${A.r},${A.cy} H${x} V${B.cy} H${B.r + 2}`;
      lx = x; ly = (A.cy + B.cy) / 2;
    } else {
      const skip = rankOf(to) - rankOf(from) > 1;
      const blocked = skip && allNodes.some(n => n.id !== from && n.id !== to && rankOf(n.id) > rankOf(from) && rankOf(n.id) < rankOf(to) && (
        (A.cx >= n.l - 4 && A.cx <= n.r + 4) || (B.cx >= n.l - 4 && B.cx <= n.r + 4)));
      if (blocked) {
        const x = Math.max(A.r, rightEdgeBetween(rankOf(from), rankOf(to))) + 22 + bypassLane++ * 10;
        const y1 = A.b + 16, y2 = B.t - 16;
        d = `M${A.cx},${A.b} V${y1} H${x} V${y2} H${B.cx} V${B.t - 2}`;
        lx = x; ly = (y1 + y2) / 2;
      } else {
        const fork = (outCount.get(from) || 0) > 1;
        const merge = (inCount.get(to) || 0) > 1;
        const below = Math.max(A.b, rowBottom(rankOf(from)));
        const midY = fork ? below + 18 : merge ? B.t - 16 : (below + B.t) / 2;
        d = elbowPath(A.cx, A.b, B.cx, B.t - 2, midY);
        lx = fork ? B.cx : A.cx;
        ly = fork ? below + 18 : (below + (merge ? B.t - 16 : B.t)) / 2;
      }
    }

    // Solid = the path taken when nobody acts; dashed = only if someone
    // does. The biggest value difference between lazy consensus and a
    // majority vote is visible at a glance.
    const dashed = attrs.default === false;
    const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    p.setAttribute('d', d);
    p.setAttribute('class', 'flow-edge' + (dashed ? ' dashed' : '') + (attrs.default === true ? ' default' : '') + (isBack ? ' back' : ''));
    p.setAttribute('marker-end', 'url(#flow-arrow)');
    p.dataset.edgeFrom = from;
    p.dataset.edgeTo = to;
    if (isBack) p.dataset.back = '1';
    svg.appendChild(p);
    FS.drawn.push({ from, to, back: isBack });

    // Data handed along the arrow is drawn on it — the hidden hand-off is
    // where people lose track of what a later step is working with.
    const carries = attrs.carries || [];
    if (attrs.when || carries.length) {
      const lbl = el('div', 'flow-edge-label' + (dashed ? ' dashed' : '') + (attrs.default === true ? ' default' : ''));
      lbl.dataset.edgeFrom = from;
      if (isBack) lbl.dataset.back = '1';
      lbl.style.left = `${lx}px`;
      lbl.style.top = `${ly}px`;
      lbl.innerHTML =
        (attrs.when ? `<span class="el-when">${flowEsc(attrs.when)}</span>` : '') +
        (carries.length ? `<span class="el-carries">${carries.map(c => flowEsc(c)).join(', ')}</span>` : '');
      labelLayer.appendChild(lbl);
    }
  });
}

function elbowPath(x1, y1, x2, y2, midY) {
  if (Math.abs(x1 - x2) < 1) return `M${x1},${y1} V${y2}`;
  const dir = x2 > x1 ? 1 : -1;
  const r = Math.max(0, Math.min(8, Math.abs(x2 - x1) / 2, midY - y1, y2 - midY));
  return `M${x1},${y1} V${midY - r} Q${x1},${midY} ${x1 + dir * r},${midY} H${x2 - dir * r} Q${x2},${midY} ${x2},${midY + r} V${y2}`;
}

// Redraw on panel resize — edges are absolute coordinates over a grid
// layout that reflows on its own.
new ResizeObserver(() => {
  const grid = $flowView.querySelector('.flow-grid');
  const svg = grid && grid.querySelector('.flow-edges');
  const labels = grid && grid.querySelector('.flow-edge-labels');
  if (svg && FS.current) { drawEdges(grid, svg, labels, FS.current.flow, FS.current.layout); applyHighlight(); updateWalk(); }
}).observe($flowView);

// ── Walk-through ──────────────────────────────────────────────
const WALK_INTERVAL_MS = 2800;

function walkOrder() {
  const grid = $flowView.querySelector('.flow-grid');
  if (!grid || !FS.current) return [];
  const { layout } = FS.current;
  return [...grid.querySelectorAll('.flow-node')]
    .map((n, i) => ({ n, i, r: layout.rank.get(n.dataset.flowId) ?? 0 }))
    .sort((x, y) => x.r - y.r || x.i - y.i)
    .map(x => x.n);
}

function startWalk() {
  hideFlowTip();
  FS.selected = null;
  FS.walk = { i: 0, timer: null, playing: false };
  $flowView.classList.add('walking');
  applyHighlight();
  const btn = document.getElementById('flow-walk-btn');
  if (btn) btn.textContent = '■ Stop';
  playWalk();
  updateWalk();
}

function playWalk() {
  if (!FS.walk) return;
  clearInterval(FS.walk.timer);
  FS.walk.timer = setInterval(() => {
    if (!FS.walk) return;
    if (FS.walk.i >= walkOrder().length - 1) { pauseWalk(); return; }
    FS.walk.i++;
    updateWalk();
  }, WALK_INTERVAL_MS);
  FS.walk.playing = true;
}

function pauseWalk() {
  if (!FS.walk) return;
  clearInterval(FS.walk.timer);
  FS.walk.playing = false;
  updateWalk();
}

function stopWalk() {
  if (!FS.walk) return;
  clearInterval(FS.walk.timer);
  FS.walk = null;
  $flowView.classList.remove('walking');
  const btn = document.getElementById('flow-walk-btn');
  if (btn) btn.textContent = '▶ Walk through';
  $flowView.querySelectorAll('.walk-active,.walk-done').forEach(n => n.classList.remove('walk-active', 'walk-done'));
  $flowView.querySelectorAll('.flow-edge.active').forEach(p => { p.classList.remove('active'); p.setAttribute('marker-end', 'url(#flow-arrow)'); });
  const narr = $flowView.querySelector('.flow-narration');
  if (narr) narr.innerHTML = '';
  applyHighlight();
}

function updateWalk() {
  if (!FS.walk || !S.form || !FS.current) return;
  const order = walkOrder();
  if (!order.length) return;
  FS.walk.i = Math.max(0, Math.min(FS.walk.i, order.length - 1));
  const cur = order[FS.walk.i];
  const curId = cur.dataset.flowId;
  const prevIds = new Set(order.slice(0, FS.walk.i).map(n => n.dataset.flowId));

  order.forEach((n, i) => {
    n.classList.toggle('walk-active', i === FS.walk.i);
    n.classList.toggle('walk-done', i < FS.walk.i);
  });
  // Light up the arrow(s) arriving from steps already walked.
  $flowView.querySelectorAll('.flow-edge').forEach(p => {
    const on = p.dataset.edgeTo === curId && prevIds.has(p.dataset.edgeFrom);
    p.classList.toggle('active', on);
    p.setAttribute('marker-end', on ? 'url(#flow-arrow-hi)' : 'url(#flow-arrow)');
  });
  cur.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' });

  const { blocks } = resolveTree(S.form);
  const node = FS.current.flow.nodes.find(n => n.id === curId);
  const narr = $flowView.querySelector('.flow-narration');
  if (!node || !narr) return;
  const prim = PRIMITIVES[node.type];
  const via = FS.current.flow.edges.find(([a, b, at]) => b === curId && prevIds.has(a) && at && at.when);
  const msg = node.type === 'act' ? nodeMessage(node) : null;
  narr.innerHTML =
    `<div class="fn-meta">Step ${FS.walk.i + 1} of ${order.length} · ${flowEsc(prim.question)}${via ? ` · <span class="fn-cond">${flowEsc(via[2].when)}</span>` : ''}</div>` +
    `<div class="fn-title">${flowEsc(node.label || prim.name)}</div>` +
    (node.answer ? `<div class="fn-sentence">${renderFlowText(node.answer, blocks)}</div>` : '') +
    (msg ? `<div class="fn-msg">Members see: “${renderFlowText(msg.text, blocks)}”</div>` : '') +
    `<div class="fn-controls">` +
    `<button type="button" data-walk="prev" ${FS.walk.i === 0 ? 'disabled' : ''}>← Prev</button>` +
    `<button type="button" data-walk="toggle">${FS.walk.playing ? 'Pause' : 'Play'}</button>` +
    `<button type="button" data-walk="next" ${FS.walk.i >= order.length - 1 ? 'disabled' : ''}>Next →</button>` +
    `</div>`;
  narr.querySelectorAll('[data-walk]').forEach(b => b.addEventListener('click', () => {
    if (!FS.walk) return;
    const act = b.dataset.walk;
    if (act === 'toggle') { FS.walk.playing ? pauseWalk() : playWalk(); updateWalk(); return; }
    pauseWalk();
    FS.walk.i += act === 'next' ? 1 : -1;
    updateWalk();
  }));
}

document.addEventListener('keydown', e => {
  if (!FS.walk) return;
  if (e.key === 'Escape') stopWalk();
  else if (e.key === 'ArrowRight') { pauseWalk(); FS.walk.i++; updateWalk(); }
  else if (e.key === 'ArrowLeft') { pauseWalk(); FS.walk.i--; updateWalk(); }
});

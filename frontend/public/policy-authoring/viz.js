// Visualization renderers for Policy Assistant
// Each renderer(data) returns a DOM element.

const VIZ_TITLES = {
  ranked_choice_flow:   'Ranked Choice — how elimination rounds work',
  approval_tally:       'Approval Voting — who approves whom',
  delegation_graph:     'Liquid Democracy — who delegates to whom',
  escalation_ladder:    'Moderation Escalation — step-by-step',
  plurality_race:       'Plurality Voting — highest count wins',
  quadratic_allocation: 'Quadratic Voting — credits vs. votes',
};

function renderVisualization(viz) {
  if (!viz || !viz.type) return null;
  const renderer = VIZ_RENDERERS[viz.type];
  if (!renderer) return null;

  const wrap = document.createElement('div');
  wrap.className = 'viz-wrap';

  const title = document.createElement('div');
  title.className = 'viz-title';
  title.textContent = VIZ_TITLES[viz.type] || viz.type;
  wrap.appendChild(title);

  try {
    const content = renderer(viz.data || {});
    if (content) wrap.appendChild(content);
  } catch (e) {
    const err = document.createElement('div');
    err.className = 'viz-error';
    err.textContent = 'Could not render visualization.';
    wrap.appendChild(err);
    console.error('viz render error:', e);
  }
  return wrap;
}

// ── Ranked Choice Flow ────────────────────────────────────────────────────────
// data: { candidates: string[], ballots: number[][] }
// Each ballot is an ordered list of candidate indices (0 = first choice).

function renderRCV(data) {
  const candidates = data.candidates || [];
  const ballots    = (data.ballots || []).map(b => [...b]);
  const rounds     = simulateRCV(candidates, ballots);
  if (!rounds.length) return null;

  let current = 0;

  const container = document.createElement('div');
  container.className = 'viz-rcv';

  const nav = document.createElement('div');
  nav.className = 'rcv-nav';

  const prevBtn = vzBtn('← Prev', true);
  const stepLbl = document.createElement('span');
  stepLbl.className = 'rcv-step';
  const nextBtn = vzBtn('Next →', rounds.length <= 1);

  prevBtn.addEventListener('click', () => { if (current > 0) { current--; paint(); } });
  nextBtn.addEventListener('click', () => { if (current < rounds.length - 1) { current++; paint(); } });
  nav.append(prevBtn, stepLbl, nextBtn);

  const display = document.createElement('div');
  display.className = 'rcv-display';

  function paint() {
    const r = rounds[current];
    stepLbl.textContent = `Round ${current + 1} of ${rounds.length}`;
    prevBtn.disabled = current === 0;
    nextBtn.disabled = current === rounds.length - 1;
    display.innerHTML = '';

    candidates.forEach((name, i) => {
      const count   = r.counts[i] || 0;
      const pct     = r.total > 0 ? count / r.total : 0;
      const isElim  = r.eliminated === i;
      const isWin   = r.winner === i;
      const isDead  = !r.active.includes(i) && r.eliminated !== i;

      const row = document.createElement('div');
      row.className = 'rcv-row' +
        (isElim ? ' rcv-elim' : '') +
        (isWin  ? ' rcv-win'  : '') +
        (isDead ? ' rcv-dead' : '');

      const lbl = document.createElement('span');
      lbl.className = 'rcv-lbl';
      lbl.textContent = name;

      const barWrap = document.createElement('div');
      barWrap.className = 'rcv-bar-wrap';

      const bar = document.createElement('div');
      bar.className = 'rcv-bar';
      bar.style.width = isDead ? '0%' : `${pct * 100}%`;

      const cnt = document.createElement('span');
      cnt.className = 'rcv-cnt';
      cnt.textContent = isDead ? '' : `${count} (${Math.round(pct * 100)}%)`;

      barWrap.append(bar, cnt);
      row.append(lbl, barWrap);

      if (isElim) row.appendChild(vzTag('eliminated', 'elim'));
      if (isWin)  row.appendChild(vzTag('winner',     'win'));

      display.appendChild(row);
    });

    const note = document.createElement('div');
    note.className = 'rcv-note';
    const threshold = Math.floor(r.total / 2) + 1;
    note.textContent = `Majority threshold: ${threshold} votes (>50% of ${r.total} cast)`;
    display.appendChild(note);
  }

  container.append(nav, display);
  paint();
  return container;
}

function simulateRCV(candidates, ballots) {
  const rounds = [];
  let active = candidates.map((_, i) => i);

  while (active.length > 1) {
    const counts = {};
    active.forEach(c => { counts[c] = 0; });
    ballots.forEach(b => {
      for (const c of b) { if (active.includes(c)) { counts[c]++; break; } }
    });

    const total = Object.values(counts).reduce((s, n) => s + n, 0);
    if (!total) break;

    const round = { counts: { ...counts }, active: [...active], total };
    const winner = active.find(c => counts[c] > total / 2);

    if (winner !== undefined) {
      round.winner = winner;
      rounds.push(round);
      break;
    }

    const minCount  = Math.min(...active.map(c => counts[c]));
    const eliminated = active.find(c => counts[c] === minCount);
    round.eliminated = eliminated;
    rounds.push(round);
    active = active.filter(c => c !== eliminated);
  }

  if (active.length === 1) {
    const last = rounds[rounds.length - 1];
    if (last && last.winner === undefined) last.winner = active[0];
  }

  return rounds;
}

// ── Approval Tally ────────────────────────────────────────────────────────────
// data: { candidates: string[], voters: string[], approvals: boolean[][] }

function renderApproval(data) {
  const candidates = data.candidates || [];
  const voters     = data.voters     || [];
  const approvals  = data.approvals  || [];

  const wrap  = document.createElement('div');
  wrap.className = 'viz-approval';

  const table = document.createElement('table');
  table.className = 'approval-tbl';

  const thead = document.createElement('thead');
  const hrow  = document.createElement('tr');
  const th0   = document.createElement('th'); hrow.appendChild(th0);
  candidates.forEach(c => {
    const th = document.createElement('th'); th.textContent = c; hrow.appendChild(th);
  });
  thead.appendChild(hrow);
  table.appendChild(thead);

  const tbody = document.createElement('tbody');
  voters.forEach((voter, vi) => {
    const row = document.createElement('tr');
    const td0 = document.createElement('td');
    td0.className = 'voter-label'; td0.textContent = voter;
    row.appendChild(td0);
    (approvals[vi] || []).forEach(approved => {
      const td = document.createElement('td');
      td.className = 'approval-cell' + (approved ? ' approved' : '');
      td.textContent = approved ? '✓' : '';
      row.appendChild(td);
    });
    tbody.appendChild(row);
  });
  table.appendChild(tbody);

  const tfoot   = document.createElement('tfoot');
  const totalRow = document.createElement('tr');
  const totLbl  = document.createElement('td');
  totLbl.className = 'voter-label'; totLbl.textContent = 'Total';
  totalRow.appendChild(totLbl);

  candidates.forEach((_, ci) => {
    const total = voters.reduce((s, _, vi) => s + ((approvals[vi]?.[ci]) ? 1 : 0), 0);
    const td  = document.createElement('td');
    td.className = 'approval-total';
    td.textContent = total;
    const sub = document.createElement('div');
    sub.className = 'approval-pct';
    sub.textContent = voters.length ? `${Math.round(total / voters.length * 100)}%` : '';
    td.appendChild(sub);
    totalRow.appendChild(td);
  });
  tfoot.appendChild(totalRow);
  table.appendChild(tfoot);

  wrap.appendChild(table);
  return wrap;
}

// ── Delegation Graph ──────────────────────────────────────────────────────────
// data: { nodes: [{id, label, is_delegate}], edges: [{from, to}] }

function renderDelegation(data) {
  const nodes = data.nodes || [];
  const edges = data.edges || [];

  const W = 420, H = 260, R_DEL = 20, R_VOT = 14, PAD = 55;

  const svg = svgEl('svg');
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('width', '100%');
  svg.style.maxWidth = `${W}px`;
  svg.style.display  = 'block';

  // Arrowhead marker
  const defs   = svgEl('defs');
  const marker = svgEl('marker');
  marker.setAttribute('id', 'del-arrow');
  marker.setAttribute('markerWidth', '8'); marker.setAttribute('markerHeight', '8');
  marker.setAttribute('refX', '7');        marker.setAttribute('refY', '3');
  marker.setAttribute('orient', 'auto');
  const arrowPath = svgEl('path');
  arrowPath.setAttribute('d', 'M0,0 L0,6 L8,3 z');
  arrowPath.setAttribute('fill', '#94a3b8');
  marker.appendChild(arrowPath); defs.appendChild(marker); svg.appendChild(defs);

  const delegates = nodes.filter(n => n.is_delegate);
  const voters    = nodes.filter(n => !n.is_delegate);
  const pos = {};

  // Delegates on the right, voters on the left
  delegates.forEach((n, i) => {
    pos[n.id] = {
      x: W - PAD,
      y: PAD + i * ((H - 2 * PAD) / Math.max(delegates.length - 1, 1)),
    };
  });
  voters.forEach((n, i) => {
    pos[n.id] = {
      x: PAD,
      y: PAD + i * ((H - 2 * PAD) / Math.max(voters.length - 1, 1)),
    };
  });

  edges.forEach(e => {
    const f = pos[e.from], t = pos[e.to];
    if (!f || !t) return;
    const toR = nodes.find(n => n.id === e.to)?.is_delegate ? R_DEL : R_VOT;
    const line = svgEl('line');
    line.setAttribute('x1', f.x); line.setAttribute('y1', f.y);
    line.setAttribute('x2', t.x - toR - 2); line.setAttribute('y2', t.y);
    line.setAttribute('stroke', '#94a3b8'); line.setAttribute('stroke-width', '1.5');
    line.setAttribute('marker-end', 'url(#del-arrow)');
    svg.appendChild(line);
  });

  nodes.forEach(n => {
    const p = pos[n.id]; if (!p) return;
    const r    = n.is_delegate ? R_DEL : R_VOT;
    const fill = n.is_delegate ? '#2563eb' : '#e0e7ff';
    const tc   = n.is_delegate ? '#fff'    : '#1e3a8a';

    const circle = svgEl('circle');
    circle.setAttribute('cx', p.x); circle.setAttribute('cy', p.y); circle.setAttribute('r', r);
    circle.setAttribute('fill', fill); circle.setAttribute('stroke', '#2563eb');
    circle.setAttribute('stroke-width', '1.5');

    const text = svgEl('text');
    text.setAttribute('x', p.x); text.setAttribute('y', p.y + 4);
    text.setAttribute('text-anchor', 'middle');
    text.setAttribute('fill', tc); text.setAttribute('font-size', '10');
    text.setAttribute('font-weight', '600');
    text.setAttribute('font-family', 'sans-serif');
    text.textContent = n.label.length > 7 ? n.label.slice(0, 7) : n.label;

    svg.append(circle, text);
  });

  // Legend
  [
    { x: 14, fill: '#e0e7ff', label: 'Voter',    lx: 24 },
    { x: 80, fill: '#2563eb', label: 'Delegate', lx: 90 },
  ].forEach(({ x, fill, label, lx }) => {
    const c = svgEl('circle');
    c.setAttribute('cx', x); c.setAttribute('cy', H - 14); c.setAttribute('r', 7);
    c.setAttribute('fill', fill); c.setAttribute('stroke', '#2563eb'); c.setAttribute('stroke-width', '1.5');
    const t = svgEl('text');
    t.setAttribute('x', lx); t.setAttribute('y', H - 10);
    t.setAttribute('fill', '#6b7280'); t.setAttribute('font-size', '10');
    t.setAttribute('font-family', 'sans-serif');
    t.textContent = label;
    svg.append(c, t);
  });

  const wrap = document.createElement('div');
  wrap.className = 'viz-delegation';
  wrap.appendChild(svg);
  return wrap;
}

// ── Escalation Ladder ─────────────────────────────────────────────────────────
// data: { steps: [{label, description, trigger}] }

function renderEscalation(data) {
  const steps = data.steps || [];
  const ICONS = ['📋', '🔇', '🔕', '🚫', '⛔'];
  const COLORS = ['#6b7280', '#f59e0b', '#ef4444', '#dc2626', '#991b1b'];

  const wrap = document.createElement('div');
  wrap.className = 'viz-ladder';

  steps.forEach((step, i) => {
    const row = document.createElement('div');
    row.className = 'ladder-step';
    row.style.setProperty('--step-color', COLORS[Math.min(i, COLORS.length - 1)]);

    const icon = document.createElement('div');
    icon.className = 'ladder-icon';
    icon.textContent = ICONS[Math.min(i, ICONS.length - 1)];

    const body = document.createElement('div');
    body.className = 'ladder-body';

    const lbl = document.createElement('div');
    lbl.className = 'ladder-label'; lbl.textContent = step.label;

    const desc = document.createElement('div');
    desc.className = 'ladder-desc'; desc.textContent = step.description || '';

    if (step.trigger) {
      const trig = document.createElement('div');
      trig.className = 'ladder-trigger'; trig.textContent = `Trigger: ${step.trigger}`;
      body.append(lbl, desc, trig);
    } else {
      body.append(lbl, desc);
    }

    row.append(icon, body);
    wrap.appendChild(row);

    if (i < steps.length - 1) {
      const conn = document.createElement('div');
      conn.className = 'ladder-connector';
      wrap.appendChild(conn);
    }
  });

  return wrap;
}

// ── Plurality Race ────────────────────────────────────────────────────────────
// data: { candidates: string[], votes: number[], total?: number }

function renderPlurality(data) {
  const candidates = data.candidates || [];
  const votes      = data.votes      || [];
  const total      = data.total      || votes.reduce((a, b) => a + b, 0) || 1;
  const maxVotes   = Math.max(...votes, 1);
  const winnerIdx  = votes.indexOf(maxVotes);

  const wrap = document.createElement('div');
  wrap.className = 'viz-plurality';

  candidates.forEach((name, i) => {
    const count = votes[i] || 0;
    const pct   = count / total;
    const isWin = i === winnerIdx;

    const row = document.createElement('div');
    row.className = 'rcv-row' + (isWin ? ' rcv-win' : '');

    const lbl = document.createElement('span');
    lbl.className = 'rcv-lbl'; lbl.textContent = name;

    const barWrap = document.createElement('div');
    barWrap.className = 'rcv-bar-wrap';
    const bar = document.createElement('div');
    bar.className = 'rcv-bar'; bar.style.width = `${pct * 100}%`;
    const cnt = document.createElement('span');
    cnt.className = 'rcv-cnt'; cnt.textContent = `${count} (${Math.round(pct * 100)}%)`;
    barWrap.append(bar, cnt);

    row.append(lbl, barWrap);
    if (isWin) row.appendChild(vzTag('winner', 'win'));
    wrap.appendChild(row);
  });

  const note = document.createElement('div');
  note.className = 'rcv-note';
  note.textContent = `${total} total votes — highest count wins, no majority required`;
  wrap.appendChild(note);
  return wrap;
}

// ── Quadratic Allocation ──────────────────────────────────────────────────────
// data: { proposals: string[], credits: number, example_allocation: [{proposal, votes, cost}] }

function renderQuadratic(data) {
  const proposals  = data.proposals          || [];
  const credits    = data.credits            || 100;
  const allocation = data.example_allocation || [];
  const maxVotes   = Math.max(...allocation.map(a => a.votes || 0), 1);

  const wrap = document.createElement('div');
  wrap.className = 'viz-quadratic';

  const hdr = document.createElement('div');
  hdr.className = 'qv-header';
  hdr.textContent = `Example: ${credits} credits to spend`;
  wrap.appendChild(hdr);

  allocation.forEach((alloc, i) => {
    const name  = proposals[alloc.proposal ?? i] || `Proposal ${i + 1}`;
    const votes = alloc.votes || 0;
    const cost  = alloc.cost  ?? votes * votes;

    const row = document.createElement('div');
    row.className = 'qv-row';

    const top = document.createElement('div');
    top.className = 'qv-top';
    const lbl  = document.createElement('span'); lbl.className  = 'qv-lbl';  lbl.textContent  = name;
    const meta = document.createElement('span'); meta.className = 'qv-meta'; meta.textContent =
      `${votes} vote${votes !== 1 ? 's' : ''} = ${cost} credits`;
    top.append(lbl, meta);

    const bw  = document.createElement('div'); bw.className  = 'rcv-bar-wrap';
    const bar = document.createElement('div'); bar.className = 'rcv-bar qv-vote-bar';
    bar.style.width = `${(votes / maxVotes) * 100}%`;
    bw.appendChild(bar);

    const cb  = document.createElement('div'); cb.className  = 'qv-cost-bar';
    cb.style.width = `${Math.min((cost / credits) * 100, 100)}%`;
    const cl  = document.createElement('div'); cl.className  = 'qv-cost-lbl';
    cl.textContent = `${Math.round(cost / credits * 100)}% of total credits`;

    row.append(top, bw, cb, cl);
    wrap.appendChild(row);
  });

  const note = document.createElement('div');
  note.className = 'rcv-note';
  note.textContent = 'Cost = votes². Concentrating votes costs exponentially more credits.';
  wrap.appendChild(note);
  return wrap;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function vzBtn(label, disabled) {
  const b = document.createElement('button');
  b.className = 'rcv-btn'; b.textContent = label; b.disabled = disabled;
  return b;
}

function vzTag(label, kind) {
  const t = document.createElement('span');
  t.className = `rcv-tag rcv-tag-${kind}`; t.textContent = label;
  return t;
}

function svgEl(tag) {
  return document.createElementNS('http://www.w3.org/2000/svg', tag);
}

const VIZ_RENDERERS = {
  ranked_choice_flow:   renderRCV,
  approval_tally:       renderApproval,
  delegation_graph:     renderDelegation,
  escalation_ladder:    renderEscalation,
  plurality_race:       renderPlurality,
  quadratic_allocation: renderQuadratic,
};

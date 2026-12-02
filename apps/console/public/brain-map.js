// Brain map: the local brain as a living graph. Neurons (areas, checks, guards, scopes, signals), the sessions that
// touched them and the lessons it keeps, laid out by a small force simulation and drawn on a canvas. Learned synapses
// are drawn by the weight they rank with now (green helps, red hurts). Each new MCP call in the journal animates where
// it lands: a commit travels from its session to its area, a suggestion fans out to the ranked checks, a settle lights
// the learned synapse, a veto flashes red, a lesson glows. Replay grows the graph again from the first call.
// Read-only. Polls /api/brain-map and /api/interactions while the view is open.
const POLL_MS = 2000;
const REPLAY_MS = 420;
const COLORS = { area: '#3ddc97', check: '#4cc9f0', scope: '#6f7d76', constraint: '#f4a261', guard: '#ff6b6b', signal: '#c77dff', episode: '#a7b3ad', lesson: '#ffd166' };
const OUTCOME = { accepted: '#3ddc97', rejected: '#ff6b6b', lapsed: '#6f7d76' };
const RING = { area: 0.32, check: 0.12, signal: 0.2, constraint: 0.5, guard: 0.5, scope: 0.62, lesson: 0.72, episode: 0.9 };
const SIZE = { area: 7, check: 8, guard: 7, constraint: 6, signal: 5, scope: 4, episode: 3.5, lesson: 6 };
const color = node => COLORS[node.type] ?? '#cfd8d3';
const short = id => String(id).replace(/^(area|check|scope|constraint|guard|signal):/, '');
const clock = ts => ts ? new Date(ts * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '';

export function createBrainMap({ element, icon, badge, api }) {
  const reduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  const state = { nodes: new Map(), edges: [], stats: null, error: '', configured: true, next: 0, history: [], seeded: false, live: true,
    pulses: [], ripples: [], ticker: [], suggestions: new Map(), hover: null, selected: null, replay: null, show: { fact: true, learned: true, episodic: true, knowledge: true, labels: true },
    view: { x: 0, y: 0, k: 1 }, drag: null, heat: 1, timer: null, frame: null, container: null, canvas: null, panel: null, tickerEl: null, statsEl: null, size: { w: 800, h: 600 } };

  // ---- data ----
  function merge(map) {
    const { w, h } = state.size; const keep = new Map(state.nodes);
    state.nodes = new Map();
    for (const node of map.nodes) {
      const old = keep.get(node.id); const angle = Math.random() * 2 * Math.PI; const r = (RING[node.type] ?? 0.5) * Math.min(w, h) / 2;
      state.nodes.set(node.id, { ...node, x: old?.x ?? w / 2 + Math.cos(angle) * r, y: old?.y ?? h / 2 + Math.sin(angle) * r, vx: old?.vx ?? 0, vy: old?.vy ?? 0, born: old?.born ?? performance.now() });
    }
    for (const [id, node] of keep) if (!state.nodes.has(id) && node.transient) state.nodes.set(id, node); // a session the snapshot has not caught up with
    state.edges = map.edges.filter(edge => state.nodes.has(edge.src) && state.nodes.has(edge.dst));
    state.stats = map.stats;
    const added = [...state.nodes.keys()].filter(id => !keep.has(id)).length;
    if (!keep.size) state.heat = 1; else if (added) state.heat = Math.max(state.heat, 0.3);
  }
  function transient(id, type = 'episode') {
    if (state.nodes.has(id)) return state.nodes.get(id);
    const { w, h } = state.size; const angle = Math.random() * 2 * Math.PI; const r = RING[type] * Math.min(w, h) / 2;
    const node = { id, type, layer: 'episodic', label: id, status: 'open', x: w / 2 + Math.cos(angle) * r, y: h / 2 + Math.sin(angle) * r, vx: 0, vy: 0, born: performance.now(), transient: true };
    state.nodes.set(id, node); state.heat = Math.max(state.heat, 0.4);
    return node;
  }
  async function poll() {
    if (state.inflight) return; state.inflight = true;
    try {
      const [map, journal] = await Promise.all([api('/api/brain-map'), api(`/api/interactions?after=${state.next}`)]);
      state.configured = map.configured !== false;
      state.error = map.error ?? '';
      if (map.map) merge(map.map);
      if (journal.reset) { state.history = []; state.seeded = false; }
      state.next = journal.next ?? state.next;
      const fresh = (journal.entries ?? []).filter(entry => entry.tool !== 'initialize');
      state.history.push(...fresh);
      for (const entry of fresh) if (entry.tool === 'brain_suggest' && entry.ok) state.suggestions.set(entry.result?.suggestion, entry);
      if (state.seeded && state.live && !state.replay) for (const entry of fresh) fire(entry);
      if (!state.seeded) { state.ticker = state.history.slice(-14).reverse().map(describe); state.seeded = true; }
      chrome();
    } catch (error) { state.error = error.message; chrome(); }
    finally { state.inflight = false; }
  }
  function schedule() {
    clearTimeout(state.timer);
    if (!state.container?.isConnected) { stop(); return; }
    state.timer = setTimeout(async () => { await poll(); schedule(); }, POLL_MS);
  }
  function stop() { clearTimeout(state.timer); cancelAnimationFrame(state.frame); state.timer = state.frame = null; }

  // ---- what a call looks like on the map ----
  function describe(entry) {
    const a = entry.args ?? {}; const r = entry.result ?? {};
    const tool = entry.tool.replace(/^brain_/, '');
    let text = tool, tone = '';
    if (entry.error?.code === 'vetoed') { text = `veto: ${short(entry.error.item ?? a.item)}`; tone = 'red'; }
    else if (!entry.ok) { text = `${tool} failed`; tone = 'red'; }
    else if (tool === 'commit') text = `commit ${short(a.item)}`;
    else if (tool === 'suggest') { text = `suggest for ${short(a.for)} → ${short(r.winner?.item ?? '')}`; tone = 'cyan'; }
    else if (tool === 'settle') { text = `settle ${a.outcome}`; tone = a.outcome === 'accepted' ? 'green' : a.outcome === 'rejected' ? 'red' : ''; }
    else if (tool === 'open_episode') text = `open ${r.id ?? ''}`;
    else if (tool === 'close_episode') text = `close ${a.episode ?? ''} (${a.outcome ?? ''})`;
    else if (/knowledge/.test(tool)) { text = tool.replace(/_/g, ' '); tone = 'gold'; }
    return { ts: entry.ts, text, tone, source: entry.source ?? 'agent' };
  }
  function pulse(from, to, tint, delay = 0) {
    const a = state.nodes.get(from), b = state.nodes.get(to);
    if (a && b) state.pulses.push({ a, b, color: tint, start: performance.now() + delay, ms: 900 });
  }
  function ripple(id, tint, delay = 0) { const node = state.nodes.get(id); if (node) state.ripples.push({ node, color: tint, start: performance.now() + delay, ms: 1300 }); }
  function fire(entry) {
    state.ticker.unshift(describe(entry)); state.ticker.length = Math.min(state.ticker.length, 14);
    const a = entry.args ?? {}; const r = entry.result ?? {};
    const episode = entry.episode ?? a.episode ?? r.id;
    if (entry.tool === 'brain_open_episode' && entry.ok && r.id) { transient(r.id); ripple(r.id, '#4cc9f0'); return; }
    if (episode && !state.nodes.has(episode) && entry.ok) transient(episode);
    if (entry.error?.code === 'vetoed') { const item = entry.error.item ?? a.item; pulse(episode, item, '#ff6b6b'); ripple(item, '#ff6b6b', 500); return; }
    if (!entry.ok) return;
    switch (entry.tool) {
      case 'brain_commit': pulse(episode, a.item, '#4cc9f0'); ripple(a.item, '#4cc9f0', 700); break;
      case 'brain_suggest': {
        ripple(a.for, '#ffffff');
        (r.ranked ?? a.candidates ?? []).slice(0, 5).forEach((c, i) => pulse(a.for, c.item, c.item === r.winner?.item ? '#3ddc97' : 'rgba(76,201,240,.55)', 150 + i * 120));
        if (r.winner?.item) ripple(r.winner.item, '#3ddc97', 900);
        break;
      }
      case 'brain_settle': {
        const s = state.suggestions.get(a.suggestion); const tint = OUTCOME[a.outcome] ?? '#6f7d76';
        if (s) { pulse(s.args?.for, s.result?.winner?.item, tint); ripple(s.result?.winner?.item, tint, 700); }
        ripple(episode, tint); break;
      }
      case 'brain_close_episode': ripple(episode, OUTCOME[a.outcome] ?? '#a7b3ad'); break;
      case 'brain_record': for (const m of (a.mentions ?? []).slice(0, 8)) pulse(episode, m, 'rgba(199,125,255,.7)'); break;
      default:
        if (/knowledge/.test(entry.tool)) {
          const key = a.event?.claim?.key ?? a.key ?? r.claim?.key;
          const lessons = [...state.nodes.values()].filter(n => n.type === 'lesson' && (!key || n.label === key));
          lessons.slice(0, 6).forEach((n, i) => ripple(n.id, '#ffd166', i * 80));
        } else if (episode) ripple(episode, '#a7b3ad');
    }
  }

  // ---- replay: grow the graph again from the first call ----
  function startReplay() {
    if (!state.history.length) return;
    if (state.replay) { endReplay(); return; }
    const first = state.history[0].ts;
    state.replay = { index: 0, time: first - 1, timer: null };
    state.ticker = []; state.pulses = []; state.ripples = [];
    const step = () => {
      const replay = state.replay; if (!replay || !state.container?.isConnected) return;
      const entry = state.history[replay.index++];
      if (!entry) { endReplay(); return; }
      replay.time = entry.ts; fire(entry); chrome();
      replay.timer = setTimeout(step, reduced() ? 60 : REPLAY_MS);
    };
    chrome(); step();
  }
  function endReplay() { if (state.replay) clearTimeout(state.replay.timer); state.replay = null; chrome(); }
  function visible(node) {
    if (!state.show[node.layer === 'episodic' || node.layer === 'knowledge' ? node.layer : 'fact']) return false;
    if (state.replay) {
      if (node.type === 'episode') return (node.opened_at ?? Infinity) <= state.replay.time;
      if (node.type === 'lesson') return (node.observed_at ?? 0) <= state.replay.time;
    }
    return true;
  }
  function edgeVisible(edge) {
    const key = edge.layer === 'fact' ? 'fact' : edge.layer;
    if (!state.show[key]) return false;
    const a = state.nodes.get(edge.src), b = state.nodes.get(edge.dst);
    if (!a || !b || !visible(a) || !visible(b)) return false;
    if (state.replay && edge.layer === 'learned' && edge.updated_at > state.replay.time) return false;
    return true;
  }

  // ---- layout ----
  function tick() {
    const nodes = [...state.nodes.values()].filter(visible); const { w, h } = state.size; const cx = w / 2, cy = h / 2, R = Math.min(w, h) / 2;
    const heat = state.heat;
    for (let i = 0; i < nodes.length; i++) {
      const a = nodes[i];
      for (let j = i + 1; j < nodes.length; j++) {
        const b = nodes[j]; let dx = a.x - b.x, dy = a.y - b.y; let d2 = dx * dx + dy * dy || 0.01;
        if (d2 > 90000) continue;
        const f = Math.min(2, 900 / d2); const d = Math.sqrt(d2); dx /= d; dy /= d;
        a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
      }
      const dx = a.x - cx, dy = a.y - cy; const d = Math.sqrt(dx * dx + dy * dy) || 1; const target = (RING[a.type] ?? 0.5) * R;
      const pull = (target - d) * 0.012; a.vx += dx / d * pull; a.vy += dy / d * pull;
    }
    for (const edge of state.edges) {
      if (!edgeVisible(edge)) continue;
      const a = state.nodes.get(edge.src), b = state.nodes.get(edge.dst);
      const dx = b.x - a.x, dy = b.y - a.y; const d = Math.sqrt(dx * dx + dy * dy) || 1;
      const rest = edge.layer === 'episodic' ? 110 : 70; const k = edge.layer === 'learned' ? 0.02 : edge.layer === 'episodic' ? 0.003 : 0.008;
      const f = (d - rest) * k; a.vx += dx / d * f; a.vy += dy / d * f; b.vx -= dx / d * f; b.vy -= dy / d * f;
    }
    for (const n of nodes) {
      if (state.drag?.node === n) { n.vx = n.vy = 0; continue; }
      n.vx = Math.max(-6, Math.min(6, n.vx * 0.82)); n.vy = Math.max(-6, Math.min(6, n.vy * 0.82)); n.x += n.vx * heat; n.y += n.vy * heat;
      n.x = Math.min(w - 16, Math.max(16, n.x)); n.y = Math.min(h - 28, Math.max(16, n.y));
      // a slow breathing drift keeps the picture alive once it has settled
      if (!reduced()) { const t = performance.now() / 4000 + (n.x + n.y) / 300; n.x += Math.sin(t) * 0.04; n.y += Math.cos(t) * 0.04; }
    }
    state.heat = Math.max(0.02, heat * 0.99);
  }

  // ---- drawing ----
  function draw() {
    const canvas = state.canvas; if (!canvas?.isConnected) return;
    const ctx = canvas.getContext('2d'); const dpr = window.devicePixelRatio || 1; const { w, h } = state.size; const now = performance.now(); const { x: ox, y: oy, k } = state.view;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const bg = ctx.createRadialGradient(w / 2, h / 2, 0, w / 2, h / 2, Math.max(w, h) / 1.3);
    bg.addColorStop(0, '#13201b'); bg.addColorStop(1, '#070b09'); ctx.fillStyle = bg; ctx.fillRect(0, 0, w, h);
    ctx.setTransform(dpr * k, 0, 0, dpr * k, dpr * ox, dpr * oy);
    const focus = state.selected ?? state.hover; const near = new Set();
    if (focus) { near.add(focus.id); for (const e of state.edges) { if (e.src === focus.id) near.add(e.dst); if (e.dst === focus.id) near.add(e.src); } }
    // synapses
    for (const e of state.edges) {
      if (!edgeVisible(e)) continue;
      const a = state.nodes.get(e.src), b = state.nodes.get(e.dst); const dim = focus && !(near.has(e.src) && near.has(e.dst)) ? 0.15 : 1;
      ctx.beginPath(); ctx.setLineDash([]);
      if (e.layer === 'learned') {
        const v = e.effective ?? e.weight ?? 0; ctx.strokeStyle = v >= 0 ? `rgba(61,220,151,${0.85 * dim})` : `rgba(255,107,107,${0.85 * dim})`; ctx.lineWidth = 1.5 + Math.min(1, Math.abs(v)) * 6;
        ctx.shadowColor = v >= 0 ? '#3ddc97' : '#ff6b6b'; ctx.shadowBlur = reduced() ? 0 : 10;
      } else if (e.layer === 'episodic') {
        ctx.strokeStyle = e.rel === 'suggested' ? hexA(OUTCOME[e.outcome] ?? '#4cc9f0', 0.45 * dim) : `rgba(76,201,240,${0.13 * dim})`; ctx.lineWidth = e.rel === 'suggested' ? 1.2 : 0.7; ctx.shadowBlur = 0;
        if (e.rel === 'suggested') ctx.setLineDash([3, 4]);
      } else { ctx.strokeStyle = `rgba(207,216,211,${(e.rel === 'verified_by' ? 0.22 : 0.12) * dim})`; ctx.lineWidth = e.rel === 'verified_by' ? 0.5 + (e.weight ?? 0.3) * 2 : 0.8; ctx.shadowBlur = 0; }
      ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    }
    ctx.setLineDash([]); ctx.shadowBlur = 0;
    // pulses: a comet travelling along the path a call took
    state.pulses = state.pulses.filter(p => now < p.start + p.ms);
    for (const p of state.pulses) {
      const t = (now - p.start) / p.ms; if (t < 0) continue;
      const ease = t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
      const x = p.a.x + (p.b.x - p.a.x) * ease, y = p.a.y + (p.b.y - p.a.y) * ease;
      const tail = Math.max(0, ease - 0.18); const tx = p.a.x + (p.b.x - p.a.x) * tail, ty = p.a.y + (p.b.y - p.a.y) * tail;
      const grad = ctx.createLinearGradient(tx, ty, x, y); grad.addColorStop(0, 'rgba(0,0,0,0)'); grad.addColorStop(1, p.color);
      ctx.strokeStyle = grad; ctx.lineWidth = 2.5; ctx.beginPath(); ctx.moveTo(tx, ty); ctx.lineTo(x, y); ctx.stroke();
      ctx.fillStyle = p.color; ctx.shadowColor = p.color; ctx.shadowBlur = 16; ctx.beginPath(); ctx.arc(x, y, 3, 0, 2 * Math.PI); ctx.fill(); ctx.shadowBlur = 0;
    }
    // neurons
    for (const n of state.nodes.values()) {
      if (!visible(n)) continue;
      const dim = focus && !near.has(n.id) ? 0.25 : 1; const r = (SIZE[n.type] ?? 5) * (n === focus ? 1.5 : 1);
      const age = Math.min(1, (now - (n.born ?? 0)) / 700); const grow = reduced() ? 1 : 1 - (1 - age) ** 3;
      let fill = color(n);
      if (n.type === 'lesson' && n.state !== 'published') fill = '#7a6a3a';
      if (n.type === 'episode') fill = n.status === 'open' ? '#4cc9f0' : OUTCOME[n.outcome] ?? '#a7b3ad';
      ctx.globalAlpha = dim; ctx.fillStyle = fill; ctx.shadowColor = fill; ctx.shadowBlur = reduced() ? 0 : (n.type === 'episode' ? 4 : 14);
      ctx.beginPath();
      if (n.type === 'lesson') diamond(ctx, n.x, n.y, r * grow * 1.3); else if (n.type === 'guard' || n.type === 'constraint') hexagon(ctx, n.x, n.y, r * grow * 1.15); else ctx.arc(n.x, n.y, r * grow, 0, 2 * Math.PI);
      ctx.fill(); ctx.shadowBlur = 0;
      if (n.type === 'episode' && n.status === 'open' && !reduced()) { const t = (now / 1200) % 1; ctx.strokeStyle = hexA('#4cc9f0', 1 - t); ctx.lineWidth = 1; ctx.beginPath(); ctx.arc(n.x, n.y, r + t * 10, 0, 2 * Math.PI); ctx.stroke(); }
      if (state.show.labels && (n.type !== 'episode' && n.type !== 'scope' || n === focus || near.has(n.id) && focus)) {
        ctx.fillStyle = `rgba(230,238,233,${0.85 * dim})`; ctx.font = `${n.type === 'area' || n.type === 'check' ? 11 : 10}px "IBM Plex Mono", monospace`; ctx.textAlign = 'center';
        const text = n.type === 'lesson' ? n.label : short(n.id); ctx.fillText(text.length > 26 ? `${text.slice(0, 24)}…` : text, n.x, n.y - r - 6);
      }
      ctx.globalAlpha = 1;
    }
    // ripples
    state.ripples = state.ripples.filter(p => now < p.start + p.ms);
    for (const p of state.ripples) {
      const t = (now - p.start) / p.ms; if (t < 0) continue;
      ctx.strokeStyle = hexA(p.color, 1 - t); ctx.lineWidth = 2.5 * (1 - t) + 0.5; ctx.beginPath(); ctx.arc(p.node.x, p.node.y, 6 + t * 34, 0, 2 * Math.PI); ctx.stroke();
      ctx.fillStyle = hexA(p.color, 0.25 * (1 - t)); ctx.beginPath(); ctx.arc(p.node.x, p.node.y, 6 + t * 14, 0, 2 * Math.PI); ctx.fill();
    }
    ctx.setTransform(1, 0, 0, 1, 0, 0);
  }
  function loop() {
    if (!state.canvas?.isConnected) { stop(); return; }
    resize(); tick(); draw();
    state.frame = requestAnimationFrame(loop);
  }
  function resize() {
    const canvas = state.canvas; const box = canvas.parentElement.getBoundingClientRect(); const w = Math.max(320, Math.round(box.width)), h = Math.max(420, Math.round(Math.min(760, window.innerHeight - 220)));
    if (w === state.size.w && h === state.size.h) return;
    const dpr = window.devicePixelRatio || 1; state.size = { w, h };
    canvas.width = w * dpr; canvas.height = h * dpr; canvas.style.width = `${w}px`; canvas.style.height = `${h}px`;
  }

  // ---- pointer ----
  function at(event) {
    const box = state.canvas.getBoundingClientRect(); const { x, y, k } = state.view;
    const px = (event.clientX - box.left - x) / k, py = (event.clientY - box.top - y) / k;
    let best = null, bestD = 18 / k;
    for (const n of state.nodes.values()) { if (!visible(n)) continue; const d = Math.hypot(n.x - px, n.y - py); if (d < bestD) { best = n; bestD = d; } }
    return { node: best, px, py };
  }
  function pointer(canvas) {
    canvas.addEventListener('pointermove', event => {
      if (state.drag && !state.drag.moved && Math.hypot(event.clientX - state.drag.sx, event.clientY - state.drag.sy) < 4) return;
      if (state.drag) {
        if (state.drag.node) { const { px, py } = at(event); state.drag.node.x = px; state.drag.node.y = py; state.drag.moved = true; }
        else { state.view.x = state.drag.vx + event.clientX - state.drag.sx; state.view.y = state.drag.vy + event.clientY - state.drag.sy; state.drag.moved = true; }
        return;
      }
      const { node } = at(event); if (node !== state.hover) { state.hover = node; canvas.style.cursor = node ? 'pointer' : 'grab'; tooltip(node, event); } else if (node) tooltip(node, event);
    });
    canvas.addEventListener('pointerleave', () => { state.hover = null; tooltip(null); });
    canvas.addEventListener('pointerdown', event => { const { node } = at(event); state.drag = { node, sx: event.clientX, sy: event.clientY, vx: state.view.x, vy: state.view.y, moved: false }; canvas.setPointerCapture(event.pointerId); });
    canvas.addEventListener('pointerup', event => {
      const drag = state.drag; state.drag = null;
      if (drag && !drag.moved) { state.selected = drag.node && drag.node !== state.selected ? drag.node : null; details(); }
      if (drag?.node) state.heat = Math.max(state.heat, 0.3);
      canvas.releasePointerCapture?.(event.pointerId);
    });
    canvas.addEventListener('wheel', event => {
      event.preventDefault(); const box = canvas.getBoundingClientRect(); const mx = event.clientX - box.left, my = event.clientY - box.top;
      const k = Math.min(4, Math.max(0.4, state.view.k * Math.exp(-event.deltaY * 0.0015)));
      state.view.x = mx - (mx - state.view.x) * k / state.view.k; state.view.y = my - (my - state.view.y) * k / state.view.k; state.view.k = k;
    }, { passive: false });
  }
  function tooltip(node, event) {
    const tip = state.container?.querySelector('.bm-tip'); if (!tip) return;
    if (!node) { tip.hidden = true; return; }
    const box = state.canvas.getBoundingClientRect();
    tip.hidden = false; tip.style.left = `${event.clientX - box.left + 14}px`; tip.style.top = `${event.clientY - box.top + 14}px`;
    tip.replaceChildren(element('strong', {}, node.type === 'lesson' ? node.label : node.id), element('span', {}, [node.type, node.status, node.outcome, node.state].filter(Boolean).join(' · ')));
  }
  function details() {
    const panel = state.panel; if (!panel) return;
    const n = state.selected;
    if (!n) { panel.replaceChildren(element('p', { class: 'muted' }, 'Select a neuron to see its synapses, the sessions that touched it and what the brain learned there.')); return; }
    const order = { learned: 0, fact: 1, episodic: 2 };
    const links = state.edges.filter(e => e.src === n.id || e.dst === n.id).sort((a, b) => (order[a.layer] ?? 3) - (order[b.layer] ?? 3));
    const rows = links.slice(0, 40).map(e => {
      const other = e.src === n.id ? e.dst : e.src; const dir = e.src === n.id ? '→' : '←';
      const weight = e.layer === 'learned' ? `now ${(e.effective ?? 0).toFixed(3)} · stored ${(e.weight ?? 0).toFixed(3)} · +${e.evidence?.['+'] ?? 0}/−${e.evidence?.['-'] ?? 0}` : e.layer === 'fact' ? `prior ${Number(e.weight ?? 0).toFixed(2)}` : e.outcome ?? e.status ?? '';
      return element('li', { class: `bm-link ${e.layer}` }, element('span', { class: 'bm-rel' }, `${dir} ${e.rel}`), element('button', { type: 'button', class: 'linklike', onclick: () => { state.selected = state.nodes.get(other) ?? null; details(); } }, short(other)), element('span', { class: 'muted' }, weight));
    });
    panel.replaceChildren(...[
      element('div', { class: 'bm-title' }, element('span', { class: `bm-swatch ${n.type}` }), element('strong', {}, n.type === 'lesson' ? n.label : n.id)),
      element('p', { class: 'muted' }, [n.type, n.layer, n.status, n.outcome, n.state, n.kind].filter(Boolean).join(' · ')),
      n.text && element('p', { class: 'bm-text' }, n.text),
      n.label && n.label !== n.id && n.type !== 'lesson' && element('p', {}, n.label),
      (n.opened_at || n.observed_at) && element('p', { class: 'muted' }, n.opened_at ? `opened ${clock(n.opened_at)}${n.closed_at ? ` · closed ${clock(n.closed_at)}` : ''}` : `observed ${clock(n.observed_at)}${n.valid_until ? ` · valid until ${clock(n.valid_until)}` : ''}`),
      element('h3', {}, `${links.length} synapse${links.length === 1 ? '' : 's'}`),
      element('ul', { class: 'bm-links' }, rows)].filter(Boolean));
  }

  // ---- chrome around the canvas ----
  function chrome() {
    if (!state.container) return;
    const s = state.stats;
    state.statsEl?.replaceChildren(...(s ? [['neurons', s.neurons], ['synapses', s.synapses], ['learned', s.learned], ['sessions', s.episodes], ['lessons', s.lessons], ['calls', state.history.length]].map(([label, value]) => element('div', { class: 'metric' }, element('strong', {}, String(value)), element('span', {}, label))) : []));
    state.tickerEl?.replaceChildren(...state.ticker.map(t => element('li', { class: `bm-tick ${t.tone}` }, element('time', {}, clock(t.ts)), element('span', {}, t.text), badge(t.source))));
    const replay = state.container.querySelector('.bm-replay');
    if (replay) { replay.querySelector('span').textContent = state.replay ? `Replaying ${state.replay.index}/${state.history.length}` : 'Replay history'; replay.classList.toggle('active', !!state.replay); }
    const progress = state.container.querySelector('.bm-progress');
    if (progress) progress.style.width = state.replay ? `${100 * state.replay.index / Math.max(1, state.history.length)}%` : '0%';
    const notice = state.container.querySelector('.bm-notice');
    if (notice) { notice.hidden = !state.error && state.configured; notice.textContent = !state.configured ? 'No local brain is configured for this console (set CONSOLE_INTERACTIONS_BRAIN).' : state.error; }
  }
  const toggle = (key, label) => element('label', { class: 'bm-toggle' }, element('input', { type: 'checkbox', checked: state.show[key], onchange: event => { state.show[key] = event.target.checked; state.heat = Math.max(state.heat, 0.3); } }), label);
  const legend = () => element('ul', { class: 'bm-legend', 'aria-label': 'Legend' },
    Object.entries({ area: 'area', check: 'check', guard: 'guard / constraint', signal: 'signal', scope: 'scope', episode: 'session', lesson: 'lesson' }).map(([type, label]) => element('li', {}, element('span', { class: `bm-swatch ${type}` }), label)),
    element('li', {}, element('span', { class: 'bm-line plus' }), 'learned, helps'), element('li', {}, element('span', { class: 'bm-line minus' }), 'learned, hurts'));

  return {
    view() {
      stop();
      state.canvas = element('canvas', { class: 'bm-canvas', role: 'img', 'aria-label': 'Animated graph of the brain: neurons, synapses, sessions and lessons. Details are listed beside it.' });
      state.panel = element('div', { class: 'bm-detail' });
      state.tickerEl = element('ol', { class: 'bm-ticker', 'aria-live': 'polite' });
      state.statsEl = element('div', { class: 'bm-stats metrics' });
      state.container = element('div', { class: 'workspace bm', 'data-view': 'brain-map' },
        element('div', { class: 'bm-bar' }, state.statsEl,
          element('div', { class: 'bm-controls' },
            element('button', { type: 'button', class: 'bm-replay', onclick: startReplay }, icon('history'), element('span', {}, 'Replay history')),
            element('label', { class: 'bm-toggle' }, element('input', { type: 'checkbox', checked: state.live, onchange: event => { state.live = event.target.checked; } }), 'Live'),
            toggle('fact', 'Facts'), toggle('learned', 'Learned'), toggle('episodic', 'Sessions'), toggle('knowledge', 'Lessons'), toggle('labels', 'Labels'),
            element('button', { type: 'button', class: 'icon-button', title: 'Reset view', 'aria-label': 'Reset view', onclick: () => { state.view = { x: 0, y: 0, k: 1 }; state.heat = 1; } }, icon('scan')))),
        element('p', { class: 'notice bm-notice', role: 'status', hidden: true }),
        element('div', { class: 'bm-progress-track' }, element('div', { class: 'bm-progress' })),
        element('div', { class: 'bm-grid' },
          element('div', { class: 'bm-stage' }, state.canvas, element('div', { class: 'bm-tip', hidden: true }), legend()),
          element('aside', { class: 'bm-side' }, state.panel, element('h3', {}, 'Live calls'), state.tickerEl)),
        element('p', { class: 'muted bm-foot' }, 'Read-only: python -m neurons.maintain map, plus the MCP journal. Drag to pan or move a neuron, scroll to zoom.'));
      pointer(state.canvas); details(); chrome();
      requestAnimationFrame(() => { if (!state.canvas.isConnected) return; resize(); if (reduced()) for (let i = 0; i < 300; i++) tick(); loop(); });
      queueMicrotask(async () => { await poll(); if (reduced()) for (let i = 0; i < 300; i++) tick(); schedule(); });
      return state.container;
    },
  };
}

function hexA(hex, alpha) {
  if (!hex.startsWith('#')) return hex;
  const v = parseInt(hex.slice(1), 16); return `rgba(${v >> 16 & 255},${v >> 8 & 255},${v & 255},${Math.max(0, alpha)})`;
}
function diamond(ctx, x, y, r) { ctx.moveTo(x, y - r); ctx.lineTo(x + r, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r, y); ctx.closePath(); }
function hexagon(ctx, x, y, r) { for (let i = 0; i < 6; i++) { const a = Math.PI / 3 * i + Math.PI / 6; i ? ctx.lineTo(x + r * Math.cos(a), y + r * Math.sin(a)) : ctx.moveTo(x + r * Math.cos(a), y + r * Math.sin(a)); } ctx.closePath(); }

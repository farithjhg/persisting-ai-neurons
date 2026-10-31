/* ── Virtual Waiter Consult Demo – app.js ───────────────────
   Plain ES module, no bundler.
   Chat rides POST /api/chat (the waiter /consult edge); each reply shows a
   HIT (🧠 Brain, 0 LLM) or MISS (🤖 LLM, +1) badge. The live metrics panel polls
   GET /api/metrics and charts LLM calls per visit + running HIT rate. "Run a shift"
   drives scripted guest visits so repeated questions visibly drive LLM calls to 0.
──────────────────────────────────────────────────────────── */

// ── State ────────────────────────────────────────────────────
let sending = false;
let shiftRunning = false;
let currentVisitId = null;   // the active guest's visit id (null = open a new visit)

// ── DOM refs ─────────────────────────────────────────────────
const btnSend      = document.getElementById('btn-send');
const btnNewVisit  = document.getElementById('btn-new-visit');
const btnRunShift  = document.getElementById('btn-run-shift');
const btnConfigTab = document.getElementById('btn-config-tab');
const msgInput     = document.getElementById('msg-input');
const messagesEl   = document.getElementById('messages');
const brainState   = document.getElementById('brain-state');
const metricsFeed  = document.getElementById('metrics-feed');
const visitBadge   = document.getElementById('visit-badge');
const configPanel  = document.getElementById('config-panel');
const configBadge  = document.getElementById('config-badge');
const configStatusArea = document.getElementById('config-status-area');

// Config form fields
const cfgName     = document.getElementById('cfg-name');
const cfgDomain   = document.getElementById('cfg-domain');
const cfgProvider = document.getElementById('cfg-provider');
const cfgApiKey   = document.getElementById('cfg-api-key');
const cfgModel    = document.getElementById('cfg-model');
const btnSaveConfig = document.getElementById('btn-save-config');

// Stats bar
const statHitRate     = document.getElementById('stat-hit-rate');
const statLlmPerVisit = document.getElementById('stat-llm-per-visit');
const statTotalLlm    = document.getElementById('stat-total-llm');
const statVisits      = document.getElementById('stat-visits');

// ── Helpers ──────────────────────────────────────────────────

/** GET/POST with JSON. Throws an Error with a readable message on non-2xx. */
async function apiFetch(path, opts = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...opts.headers },
    ...opts,
  });
  let body;
  try { body = await res.json(); } catch { body = {}; }
  if (!res.ok) {
    const msg = body?.message || body?.error || res.statusText;
    throw new Error(`${res.status}: ${msg}`);
  }
  return body;
}

function escHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/** Badge markup for a consult outcome. */
function outcomeBadgeHtml(outcome, llmCalls) {
  if (outcome === 'HIT') {
    return '<span class="badge-hit">🧠 Brain · 0 LLM</span>';
  }
  return `<span class="badge-miss">🤖 LLM · +${llmCalls ?? 1}</span>`;
}

/** Turn a reason code into a short human label. */
function reasonLabel(reason) {
  const map = {
    'allergen-guard': 'allergen guard',
    'service-flow': 'service flow',
    'menu-fact': 'menu fact',
    'learned-pairing': 'learned pairing',
    'cold-pairing': 'new pairing',
    'ungrounded': 'novel question',
    'live-state': 'live kitchen state',
  };
  return map[reason] ?? reason;
}

/** Pretty item id → readable name (fallback when no menu lookup). */
function itemLabel(id) {
  const name = menuNames.get(id);
  if (name) return name;
  return String(id).replace(/^item:/, '').replace(/-/g, ' ');
}

function showError(container, message) {
  const el = document.createElement('div');
  el.className = 'error-notice';
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => el.remove(), 8000);
}

function setVisitBadge() {
  if (currentVisitId) {
    visitBadge.textContent = currentVisitId.replace(/^visit:/, 'visit ');
    visitBadge.className = 'badge';
  } else {
    visitBadge.textContent = 'New visit';
    visitBadge.className = 'badge muted';
  }
}

// ── Menu (Panel 1) ───────────────────────────────────────────
const menuNames = new Map(); // item id → name

async function loadMenu() {
  try {
    const menu = await apiFetch('/api/menu');
    renderMenu(menu);
  } catch (err) {
    brainState.innerHTML = `<p class="muted">Could not load the menu: ${escHtml(err.message)}</p>`;
  }
}

function renderMenu(menu) {
  const items = Array.isArray(menu.items) ? menu.items : [];
  menuNames.clear();
  for (const it of items) menuNames.set(`item:${it.id}`, it.name);

  // Group items by category in a stable order.
  const ORDER = ['main', 'starter', 'dessert', 'drink'];
  const LABELS = { main: 'Mains', starter: 'Starters', dessert: 'Desserts', drink: 'Drinks' };
  const groups = new Map();
  for (const it of items) {
    const cat = it.category || 'other';
    if (!groups.has(cat)) groups.set(cat, []);
    groups.get(cat).push(it);
  }
  const cats = [...groups.keys()].sort((a, b) => {
    const ia = ORDER.indexOf(a), ib = ORDER.indexOf(b);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
  });

  let html = `<div class="seeded-note badge badge-configured">✓ Seeded from ${escHtml(menu.restaurant ?? 'Brunchit Chueca')}</div>`;

  for (const cat of cats) {
    const label = LABELS[cat] ?? (cat.charAt(0).toUpperCase() + cat.slice(1));
    html += `<div class="fact-group"><h3 class="fact-group-header">${escHtml(label)}</h3>`;
    for (const it of groups.get(cat)) {
      const price = typeof it.price_eur === 'number' ? `€${it.price_eur.toFixed(2)}` : '';
      const desc = it.description
        ? escHtml(it.description.length > 120 ? it.description.slice(0, 117) + '…' : it.description)
        : '';
      html += `
        <div class="fact-card">
          <div class="fact-card-header">
            <span class="fact-card-name">${escHtml(it.name ?? it.id)}</span>
            ${price ? `<span class="type-badge type-badge-plan">${price}</span>` : ''}
          </div>
          ${desc ? `<div class="fact-card-desc">${desc}</div>` : ''}
        </div>`;
    }
    html += `</div>`;
  }

  // Allergens the Brain guards deterministically (0 LLM).
  const allergens = Array.isArray(menu.allergens) ? menu.allergens : [];
  if (allergens.length) {
    html += `<div class="fact-group"><h3 class="fact-group-header">Allergens guarded (0 LLM)</h3>`;
    html += `<div class="allergen-tags">`;
    for (const a of allergens) html += `<span class="type-badge type-badge-constraint">${escHtml(a)}</span>`;
    html += `</div></div>`;
  }

  brainState.innerHTML = html;
}

// ── Config (Panel 1) ─────────────────────────────────────────
async function loadConfigStatus() {
  try {
    const status = await apiFetch('/api/config/status');
    if (status.status === 'configured') {
      configBadge.innerHTML = '<span class="badge badge-configured">⚙️ Config stored ✓</span>';
    } else if (status.status === 'unavailable') {
      configBadge.innerHTML = '<span class="badge muted">MongoDB not connected (using .env defaults)</span>';
    } else {
      configBadge.innerHTML = '<span class="badge muted">Using .env defaults</span>';
    }
  } catch {
    configBadge.innerHTML = '<span class="badge muted">Config unavailable</span>';
  }
}

function toggleConfigPanel(show) {
  const showConfig = show !== undefined ? show : configPanel.style.display === 'none';
  configPanel.style.display = showConfig ? '' : 'none';
  brainState.style.display  = showConfig ? 'none' : '';
  btnConfigTab.textContent  = showConfig ? '✕ Close' : '⚙️ Configure';
  if (showConfig) loadConfigForm();
}

async function loadConfigForm() {
  try {
    const config = await apiFetch('/api/config');
    cfgName.value     = config.name ?? '';
    cfgDomain.value   = config.domain ?? '';
    cfgProvider.value = config.llm_provider ?? 'anthropic';
    cfgModel.value    = config.llm_model ?? '';
  } catch (err) {
    if (!err.message.startsWith('404') && !err.message.startsWith('503')) {
      configStatusArea.innerHTML = `<div class="error-notice">Could not load config: ${escHtml(err.message)}</div>`;
    }
  }
}

async function saveConfigForm() {
  configStatusArea.innerHTML = '';
  btnSaveConfig.disabled = true;
  try {
    const payload = {
      name: cfgName.value.trim(),
      domain: cfgDomain.value.trim(),
      llm_provider: cfgProvider.value,
      llm_model: cfgModel.value.trim(),
    };
    const keyValue = cfgApiKey.value.trim();
    if (keyValue) payload.llm_api_key = keyValue;
    const result = await apiFetch('/api/config', { method: 'POST', body: JSON.stringify(payload) });
    const note = result.note ? ` ${escHtml(result.note)}` : '';
    configStatusArea.innerHTML = `<div class="badge badge-configured" style="margin-bottom:8px">✓ Saved.${note}</div>`;
    cfgApiKey.value = '';
    await loadConfigStatus();
  } catch (err) {
    configStatusArea.innerHTML = `<div class="error-notice">Save failed: ${escHtml(err.message)}</div>`;
  } finally {
    btnSaveConfig.disabled = false;
  }
}

// ── Metrics (Panel 3 + Stats bar) ────────────────────────────
async function loadMetrics() {
  try {
    const m = await apiFetch('/api/metrics');
    renderMetrics(m);
  } catch {
    // non-fatal
  }
}

function renderMetrics(m) {
  const hitRate = typeof m.hit_rate === 'number' ? m.hit_rate : 0;
  const avgLlm  = typeof m.avg_llm_calls_per_visit === 'number' ? m.avg_llm_calls_per_visit : 0;
  const totLlm  = typeof m.total_llm_calls === 'number' ? m.total_llm_calls : 0;
  const visits  = typeof m.visits_seen === 'number' ? m.visits_seen : 0;

  statHitRate.textContent     = `${Math.round(hitRate * 100)}%`;
  statLlmPerVisit.textContent = avgLlm.toFixed(2);
  statTotalLlm.textContent    = totLlm;
  statVisits.textContent      = visits;

  const perVisit = m.per_visit && typeof m.per_visit === 'object' ? m.per_visit : {};
  const entries = Object.entries(perVisit);
  if (entries.length === 0) {
    metricsFeed.innerHTML = '<p class="muted">No visits yet. Chat with a guest or run a shift.</p>';
    return;
  }

  // Order visits by their numeric suffix so the bar chart reads left-to-right in time.
  entries.sort((a, b) => {
    const na = Number(String(a[0]).replace(/\D/g, '')) || 0;
    const nb = Number(String(b[0]).replace(/\D/g, '')) || 0;
    return na - nb;
  });

  const maxLlm = Math.max(1, ...entries.map(([, v]) => v.llm_calls ?? 0));

  let html = `
    <div class="metric-summary">
      <div class="metric-headline">${avgLlm.toFixed(2)} <small>LLM calls / visit</small></div>
      <div class="metric-sub">HIT rate ${Math.round(hitRate * 100)}% · ${totLlm} LLM calls across ${visits} visit${visits !== 1 ? 's' : ''}</div>
      <div class="metric-sub muted">Allergen decisions resolved by the Brain only — ${m.allergen_llm_calls ?? 0} LLM calls.</div>
    </div>
    <h3 class="fact-group-header" style="margin-top:14px;">LLM calls per visit</h3>
    <div class="llm-chart">`;

  for (const [vid, v] of entries) {
    const calls = v.llm_calls ?? 0;
    const pct = Math.round((calls / maxLlm) * 100);
    const label = vid.replace(/^visit:/, '');
    html += `
      <div class="llm-bar-row">
        <span class="llm-bar-label">${escHtml(label)}</span>
        <div class="llm-bar-track">
          <div class="llm-bar-fill ${calls === 0 ? 'zero' : ''}" style="width:${calls === 0 ? 100 : pct}%"></div>
        </div>
        <span class="llm-bar-value">${calls === 0 ? '0 · 🧠' : `${calls} · 🤖`}</span>
      </div>`;
  }
  html += `</div>`;
  metricsFeed.innerHTML = html;
}

// ── Chat ─────────────────────────────────────────────────────

/**
 * Send one message through /api/chat and render the reply + badge.
 * Returns the parsed response (so the shift runner can chain turns on a visit).
 */
async function postTurn(message, { render = true } = {}) {
  const payload = { message };
  if (currentVisitId) payload.visit_id = currentVisitId;

  let turnEl = null;
  if (render) {
    turnEl = document.createElement('div');
    turnEl.className = 'turn';
    turnEl.innerHTML = `
      <div class="turn-q">${escHtml(message)}</div>
      <div class="turn-a muted" style="font-size:13px">Thinking…</div>`;
    messagesEl.appendChild(turnEl);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  const data = await apiFetch('/api/chat', { method: 'POST', body: JSON.stringify(payload) });

  // The server opens a visit when none was supplied; keep subsequent turns on it.
  if (data.visit_id) {
    currentVisitId = data.visit_id;
    setVisitBadge();
  }

  if (render && turnEl) renderReply(turnEl, message, data);
  loadMetrics();
  return data;
}

function renderReply(turnEl, message, data) {
  const outcome = data.outcome ?? 'MISS';
  const reply = data.reply && data.reply.trim() ? escHtml(data.reply) : vetoOrFallbackText(data);

  let extra = '';
  if (data.vetoed && Object.keys(data.vetoed).length) {
    extra += renderVeto(data);
  }
  if (data.live_state_required) {
    extra += `<div class="veto-note muted">↪ Needs live kitchen state — handed off to the running service (0 LLM).</div>`;
  }

  turnEl.innerHTML = `
    <div class="turn-q">${escHtml(message)}</div>
    <div class="turn-a">${reply}</div>
    ${extra}
    <div class="turn-meta">
      ${outcomeBadgeHtml(outcome, data.llm_calls)}
      <span class="reason-chip">${escHtml(reasonLabel(data.reason))}</span>
    </div>`;
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

/** When the consult layer returns no answer text (e.g. a pure allergen veto). */
function vetoOrFallbackText(data) {
  if (data.vetoed && Object.keys(data.vetoed).length) {
    return 'Ese plato no es seguro para la alergia declarada. Te propongo una alternativa segura:';
  }
  if (data.live_state_required) {
    return 'Déjame comprobar el estado de tu pedido en cocina.';
  }
  return '(sin respuesta)';
}

function renderVeto(data) {
  const vetoed = data.vetoed ?? {};
  const alts = Array.isArray(data.safe_alternatives) ? data.safe_alternatives : [];
  let html = `<div class="veto-box">`;
  for (const [itemId, allergens] of Object.entries(vetoed)) {
    const allergenNames = Object.keys(allergens).map(a => a.replace(/^allergen:/, ''));
    html += `<div class="veto-line">🚫 <strong>${escHtml(itemLabel(itemId))}</strong> — contiene ${escHtml(allergenNames.join(', '))}</div>`;
  }
  if (alts.length) {
    html += `<div class="veto-alts">✅ Seguro: ${alts.map(a => `<strong>${escHtml(itemLabel(a))}</strong>`).join(', ')}</div>`;
  }
  html += `</div>`;
  return html;
}

async function sendMessage() {
  const message = msgInput.value.trim();
  if (!message || sending) return;
  sending = true;
  btnSend.disabled = true;
  msgInput.value = '';
  try {
    await postTurn(message);
  } catch (err) {
    const errDiv = document.createElement('div');
    errDiv.className = 'error-notice';
    errDiv.textContent = `Chat error: ${err.message}`;
    messagesEl.appendChild(errDiv);
  } finally {
    sending = false;
    btnSend.disabled = false;
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }
}

function startNewVisit() {
  currentVisitId = null;
  setVisitBadge();
  const divider = document.createElement('div');
  divider.className = 'visit-divider';
  divider.textContent = '— new guest —';
  messagesEl.appendChild(divider);
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

// ── Run a shift ──────────────────────────────────────────────
// Scripted guest visits. The "croque-coffee" pattern asks what coffee pairs with the
// croque madame: a MISS the first time (a cold pairing the Brain must resolve), then a
// HIT on later visits once the Brain has learned it — so LLM calls per visit fall to 0.
const SHIFT_PATTERNS = {
  'croque-coffee': [
    'No allergies',
    'The croque madame please',
    'What coffee goes with the croque madame?',
    'A cafe con leche please',
    'The bill please',
    'Cash',
  ],
  'gluten-safe-main': [
    'I am allergic to gluten',
    'Is the croque madame safe for me?',
    'Then the huevos rotos, please',
    'A flat white con avena',
    'The bill please',
    'Card',
  ],
  'no-allergy-avo': [
    'No allergies',
    'The avo toast please',
    'A green detox please',
    'Cash',
  ],
};

async function runShift() {
  if (shiftRunning) return;
  shiftRunning = true;
  btnRunShift.disabled = true;
  btnSend.disabled = true;
  const prevLabel = btnRunShift.textContent;

  // Three rounds of the three patterns = 9 visits. Repeating the croque-coffee pattern
  // across rounds is what drives its LLM/visit toward zero.
  const ROUNDS = 3;
  const patternOrder = ['croque-coffee', 'gluten-safe-main', 'no-allergy-avo'];
  let visitNo = 0;
  const total = ROUNDS * patternOrder.length;

  try {
    for (let round = 0; round < ROUNDS; round++) {
      for (const pattern of patternOrder) {
        visitNo++;
        btnRunShift.textContent = `Running… visit ${visitNo}/${total}`;
        startNewVisit();
        for (const line of SHIFT_PATTERNS[pattern]) {
          // Render the turns so the HIT/MISS badges stream in the chat.
          await postTurn(line);
          await sleep(120);
        }
      }
    }
  } catch (err) {
    showError(metricsFeed, `Shift error: ${err.message}`);
  } finally {
    shiftRunning = false;
    btnRunShift.disabled = false;
    btnRunShift.textContent = prevLabel;
    btnSend.disabled = false;
    await loadMetrics();
  }
}

function sleep(ms) {
  return new Promise(r => setTimeout(r, ms));
}

// ── Event Listeners ──────────────────────────────────────────
btnConfigTab.addEventListener('click', () => toggleConfigPanel());
btnSaveConfig.addEventListener('click', saveConfigForm);
btnSend.addEventListener('click', sendMessage);
btnNewVisit.addEventListener('click', startNewVisit);
btnRunShift.addEventListener('click', runShift);

msgInput.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    e.preventDefault();
    sendMessage();
  }
});

// ── Init ─────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  setVisitBadge();
  loadMenu();
  loadConfigStatus();
  loadMetrics();
  setInterval(loadMetrics, 4000);
});

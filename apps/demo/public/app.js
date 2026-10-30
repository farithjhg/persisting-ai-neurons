/* ── BaaS Demo – app.js ─────────────────────────────────────
   Plain ES module, no bundler.
   Polls /api/trust every 3s, /api/stats every 5s.
──────────────────────────────────────────────────────────── */

// ── State ────────────────────────────────────────────────────
let seeded = false;
let sending = false;
let configured = false;

// ── DOM refs ─────────────────────────────────────────────────
const btnSeed   = document.getElementById('btn-seed');
const btnReset  = document.getElementById('btn-reset');
const btnSend   = document.getElementById('btn-send');
const btnConfigTab = document.getElementById('btn-config-tab');
const msgInput  = document.getElementById('msg-input');
const messagesEl = document.getElementById('messages');
const brainState = document.getElementById('brain-state');
const trustFeed  = document.getElementById('trust-feed');
const chatStatus = document.getElementById('chat-status');
const configPanel = document.getElementById('config-panel');
const configBadge = document.getElementById('config-badge');
const configStatusArea = document.getElementById('config-status-area');

// Knowledge JSON refs
const knowledgeJson     = document.getElementById('knowledge-json');
const jsonValidationMsg = document.getElementById('json-validation-msg');
const btnUploadJson     = document.getElementById('btn-upload-json');
const fileInput         = document.getElementById('file-input');

// Config form fields
const cfgName    = document.getElementById('cfg-name');
const cfgDomain  = document.getElementById('cfg-domain');
const cfgProvider = document.getElementById('cfg-provider');
const cfgApiKey  = document.getElementById('cfg-api-key');
const cfgModel   = document.getElementById('cfg-model');
const btnSaveConfig = document.getElementById('btn-save-config');

const statTotal   = document.getElementById('stat-total');
const statBrain   = document.getElementById('stat-brain');
const statLlm     = document.getElementById('stat-llm');
const statLlmOnly = document.getElementById('stat-llm-only');

// ── Helpers ──────────────────────────────────────────────────

/**
 * POST/GET with JSON, returns parsed body.
 * Throws an Error with a user-readable message on non-2xx.
 */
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

function sourceBadgeHtml(source) {
  if (source === 'brain') {
    return '<span class="badge-brain">🧠 Brain</span>';
  }
  if (source === 'llm+brain') {
    return '<span class="badge-llm-brain">🤖+🧠 LLM+Brain</span>';
  }
  return '<span class="badge-llm">🤖 LLM</span>';
}

function claimStateCls(state) {
  const map = {
    observed:    'claim-state-observed',
    provisional: 'claim-state-provisional',
    trusted:     'claim-state-trusted',
    withdrawn:   'claim-state-withdrawn',
  };
  return map[state] ?? 'claim-state-observed';
}

function escHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function showError(container, message) {
  const el = document.createElement('div');
  el.className = 'error-notice';
  el.textContent = message;
  container.appendChild(el);
  // auto-remove after 8s
  setTimeout(() => el.remove(), 8000);
}

// ── Knowledge JSON Validation & Upload ───────────────────────

/**
 * Parse and validate a knowledge JSON string.
 * Returns { valid: boolean, message: string }.
 */
function validateJson(text) {
  if (!text || !text.trim()) return { valid: false, message: '' };
  let doc;
  try {
    doc = JSON.parse(text);
  } catch (e) {
    return { valid: false, message: `Invalid JSON: ${e.message}` };
  }
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) {
    return { valid: false, message: 'Document must be a JSON object.' };
  }
  if (!Array.isArray(doc.facts) || doc.facts.length === 0) {
    return { valid: false, message: 'Document must have a non-empty `facts` array.' };
  }
  for (const fact of doc.facts) {
    if (typeof fact.id !== 'string' || !fact.id.trim()) {
      return { valid: false, message: 'Each fact must have a string `id`.' };
    }
    if (typeof fact.type !== 'string' || !fact.type.trim()) {
      return { valid: false, message: `Fact "${fact.id}" must have a string \`type\`.` };
    }
  }
  return { valid: true, message: `Valid knowledge document — ${doc.facts.length} fact${doc.facts.length !== 1 ? 's' : ''}` };
}

function applyValidationResult({ valid, message }) {
  if (!message) {
    jsonValidationMsg.textContent = '';
    jsonValidationMsg.className = 'validation-msg';
    return;
  }
  jsonValidationMsg.textContent = message;
  jsonValidationMsg.className = `validation-msg ${valid ? 'valid' : 'invalid'}`;
}

// Debounced validation on textarea input
let _validationTimer = null;
knowledgeJson.addEventListener('input', () => {
  clearTimeout(_validationTimer);
  _validationTimer = setTimeout(() => {
    applyValidationResult(validateJson(knowledgeJson.value));
  }, 500);
});

// File upload: button click opens file picker
btnUploadJson.addEventListener('click', () => fileInput.click());

// File upload: read file, populate textarea, validate immediately
fileInput.addEventListener('change', () => {
  const file = fileInput.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = (e) => {
    knowledgeJson.value = e.target.result;
    applyValidationResult(validateJson(knowledgeJson.value));
  };
  reader.readAsText(file);
  // Reset so the same file can be re-uploaded
  fileInput.value = '';
});

// ── Config (Panel 1) ─────────────────────────────────────────

/**
 * Fetch /api/config/status, update the config badge and seed button state.
 */
async function loadConfigStatus() {
  try {
    const status = await apiFetch('/api/config/status');
    if (status.status === 'configured' && status.has_api_key) {
      configured = true;
      configBadge.innerHTML = '<span class="badge badge-configured">⚙️ Configured ✓</span>';
    } else if (status.status === 'unavailable') {
      configured = false;
      configBadge.innerHTML = '<span class="badge muted">⚠️ MongoDB not connected</span>';
    } else {
      configured = false;
      configBadge.innerHTML = '<span class="badge badge-unconfigured">⚠️ Setup required</span>';
    }
    // Disable seed button until configured
    btnSeed.disabled = !configured;
  } catch {
    configured = false;
    configBadge.innerHTML = '<span class="badge muted">Config unavailable</span>';
    btnSeed.disabled = true;
  }
}

/**
 * Toggle between brain-state view and config-panel.
 * @param {boolean} [show]  — true = show config; false = show brain state; omit = toggle
 */
function toggleConfigPanel(show) {
  const showConfig = show !== undefined ? show : configPanel.style.display === 'none';
  configPanel.style.display = showConfig ? '' : 'none';
  brainState.style.display  = showConfig ? 'none' : '';
  const knowledgeSection = document.getElementById('knowledge-section');
  if (knowledgeSection) knowledgeSection.style.display = showConfig ? 'none' : '';
  btnConfigTab.textContent  = showConfig ? '✕ Close' : '⚙️ Configure';
  if (showConfig) {
    loadConfigForm();
  }
}

/**
 * Fetch /api/config and pre-populate form fields (never populates API key field).
 */
async function loadConfigForm() {
  try {
    const config = await apiFetch('/api/config');
    cfgName.value     = config.name ?? '';
    cfgDomain.value   = config.domain ?? '';
    cfgProvider.value = config.llm_provider ?? 'anthropic';
    cfgModel.value    = config.llm_model ?? '';
    // cfgApiKey intentionally left blank for security
  } catch (err) {
    // 404 is expected when no config saved yet — silently ignore
    if (!err.message.startsWith('404')) {
      configStatusArea.innerHTML = `<div class="error-notice">Could not load config: ${escHtml(err.message)}</div>`;
    }
  }
}

/**
 * POST form values to /api/config, refresh status on success.
 * llm_api_key is omitted from the payload when the field is blank so the
 * server preserves the previously-stored key.
 */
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
    // Only include the API key if the user actually typed something
    const keyValue = cfgApiKey.value.trim();
    if (keyValue) {
      payload.llm_api_key = keyValue;
    }
    await apiFetch('/api/config', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    configStatusArea.innerHTML = '<div class="badge badge-configured" style="margin-bottom:8px">✓ Configuration saved</div>';
    cfgApiKey.value = '';  // clear the key field after save
    await loadConfigStatus();
  } catch (err) {
    configStatusArea.innerHTML = `<div class="error-notice">Save failed: ${escHtml(err.message)}</div>`;
  } finally {
    btnSaveConfig.disabled = false;
  }
}

// ── Brain State (Panel 1) ────────────────────────────────────
async function loadBrainState() {
  try {
    const [data, constraintsData] = await Promise.all([
      apiFetch('/api/brain/state'),
      apiFetch('/api/brain/constraints'),
    ]);
    renderBrainState(data, constraintsData);
  } catch (err) {
    // Non-fatal – brain may not be seeded yet
    brainState.innerHTML = '<p class="muted">Brain not yet seeded.</p>';
  }
}

function renderBrainState(data, constraintsData) {
  // /api/brain/state returns { info, facts: { facts: [...], total: N }, constraints: N }
  const factsArr = Array.isArray(data.facts)
    ? data.facts
    : Array.isArray(data.facts?.facts)
      ? data.facts.facts
      : [];
  const constraintsCount = typeof data.constraints === 'number'
    ? data.constraints
    : Array.isArray(data.constraints) ? data.constraints.length : 0;

  if (factsArr.length === 0 && constraintsCount === 0) {
    brainState.innerHTML = '<p class="muted">Brain not yet seeded.</p>';
    return;
  }

  // Build a connection count map from the edge list returned by /api/brain/state.
  // A fact counts as connected when it is the source OR the target of an edge,
  // so increment both endpoints. Initialise every known fact id to 0.
  const connCount = new Map();
  for (const f of factsArr) {
    const id = f.id ?? f.fact_id ?? '';
    if (id && !connCount.has(id)) connCount.set(id, 0);
  }
  const synapses = Array.isArray(data.synapses) ? data.synapses : [];
  for (const syn of synapses) {
    const src = syn.src ?? syn.source ?? syn.from ?? '';
    const dst = syn.dst ?? syn.target ?? syn.to ?? '';
    if (src) connCount.set(src, (connCount.get(src) ?? 0) + 1);
    if (dst) connCount.set(dst, (connCount.get(dst) ?? 0) + 1);
  }

  // Group facts by type
  const KNOWN_GROUPS = {
    product:    { label: 'Products',  badge: 'product',    facts: [] },
    feature:    { label: 'Features',  badge: 'feature',    facts: [] },
    plan:       { label: 'Plans',     badge: 'plan',       facts: [] },
    faq:        { label: 'FAQs',      badge: 'faq',        facts: [] },
  };
  // Catch-all map for custom types not in KNOWN_GROUPS
  const customGroups = new Map(); // type → { label, badge, facts[] }

  for (const f of factsArr) {
    const t = (f.type ?? f.kind ?? '').toLowerCase();
    if (KNOWN_GROUPS[t]) {
      KNOWN_GROUPS[t].facts.push(f);
    } else if (t) {
      if (!customGroups.has(t)) {
        const label = t.charAt(0).toUpperCase() + t.slice(1) + 's';
        customGroups.set(t, { label, badge: t, facts: [] });
      }
      customGroups.get(t).facts.push(f);
    }
  }

  // Merge into a single ordered list: known types first, then custom
  const groups = { ...KNOWN_GROUPS };
  for (const [k, v] of customGroups) {
    groups[k] = v;
  }

  const onFailLabel = { refuse: 'Block action', confirm: 'Require confirmation', drop: 'Silently drop' };

  let html = '';

  // Render each type group
  for (const [, group] of Object.entries(groups)) {
    if (group.facts.length === 0) continue;
    html += `<div class="fact-group">`;
    html += `<h3 class="fact-group-header">${escHtml(group.label)}</h3>`;
    for (const f of group.facts) {
      const id    = f.id ?? f.fact_id ?? '';
      const name  = escHtml(f.name ?? f.props?.name ?? f.props?.question ?? id);
      const rawDesc = f.description ?? f.props?.description ?? f.props?.answer ?? '';
      const desc  = escHtml(rawDesc.length > 120 ? rawDesc.slice(0, 117) + '…' : rawDesc);
      const conns = connCount.get(id) ?? 0;
      html += `
        <div class="fact-card">
          <div class="fact-card-header">
            <span class="fact-card-name">${name}</span>
            <span class="type-badge type-badge-${escHtml(group.badge)}">${escHtml(group.badge)}</span>
          </div>
          <div class="fact-card-meta">${conns} connection${conns !== 1 ? 's' : ''}</div>
          ${desc ? `<div class="fact-card-desc">${desc}</div>` : ''}
        </div>`;
    }
    html += `</div>`;
  }

  // Rules section from constraintsData
  const constraintsList = Array.isArray(constraintsData?.constraints) ? constraintsData.constraints : [];
  if (constraintsList.length > 0) {
    html += `<div class="fact-group">`;
    html += `<h3 class="fact-group-header">Rules</h3>`;
    for (const c of constraintsList) {
      const rawId  = c.id ?? '';
      const name   = escHtml(rawId.replace(/^constraint:/, '').replace(/-/g, ' '));
      const action = escHtml(onFailLabel[c.on_fail] ?? c.on_fail ?? '');
      html += `
        <div class="fact-card">
          <div class="fact-card-header">
            <span class="fact-card-name">${name}</span>
            <span class="type-badge type-badge-constraint">rule</span>
          </div>
          ${action ? `<div class="fact-card-meta">${action}</div>` : ''}
        </div>`;
    }
    html += `</div>`;
  } else if (constraintsCount > 0) {
    // Fallback: just show count if no full list available
    html += `<div class="fact-group">`;
    html += `<h3 class="fact-group-header">Rules</h3>`;
    html += `<div class="fact-card"><div class="fact-card-header"><span class="fact-card-name">${constraintsCount} constraint${constraintsCount !== 1 ? 's' : ''} active</span><span class="type-badge type-badge-constraint">rule</span></div></div>`;
    html += `</div>`;
  }

  brainState.innerHTML = html;
}

// ── Stats (Stats Bar) ────────────────────────────────────────
async function loadStats() {
  try {
    const s = await apiFetch('/api/stats');
    statTotal.textContent   = s.total_turns     ?? 0;
    statBrain.textContent   = s.brain_answered  ?? 0;
    statLlm.textContent     = s.llm_answered    ?? 0;
    statLlmOnly.textContent = s.llm_only        ?? 0;
  } catch {
    // non-fatal
  }
}

// ── Trust Feed (Panel 3) ─────────────────────────────────────
async function loadTrust() {
  try {
    const data = await apiFetch('/api/trust');
    renderTrustFeed(Array.isArray(data) ? data : []);
  } catch {
    // non-fatal
  }
}

function renderTrustFeed(claims) {
  if (claims.length === 0) {
    trustFeed.innerHTML = '<p class="muted">No claims yet. Start chatting.</p>';
    return;
  }

  let html = '';
  for (const c of claims) {
    const key         = escHtml(String(c.claim_key ?? '').slice(0, 60));
    const state       = c.state ?? 'observed';
    const acceptCount = typeof c.accept_count === 'number' ? c.accept_count : 0;
    const progress    = typeof c.progress === 'number' ? c.progress : Math.min(acceptCount / 3, 1.0);
    const pct         = Math.round(progress * 100);
    const stateCls    = claimStateCls(state);
    const isTrusted   = state === 'trusted';
    const demoApproved = c.demo_approved === true;

    html += `
      <div class="claim-row${isTrusted ? ' trusted' : ''}">
        <div class="claim-key">${key}</div>
        <div class="turn-meta">
          <span class="claim-state-badge ${stateCls}">${state}</span>
          <small class="muted">${acceptCount} accept${acceptCount !== 1 ? 's' : ''}</small>
        </div>
        <div class="progress-bar">
          <div class="progress-fill" style="width:${pct}%"></div>
        </div>
        ${isTrusted ? '<div class="claim-trusted-msg">✓ Brain can now answer this without LLM</div>' : ''}
        ${isTrusted && demoApproved ? '<div class="claim-demo-note">Demo mode: admin-approved after 3 accepts</div>' : ''}
      </div>`;
  }
  trustFeed.innerHTML = html;
}

// ── Chat ─────────────────────────────────────────────────────
async function sendMessage() {
  const message = msgInput.value.trim();
  if (!message || sending) return;

  sending = true;
  btnSend.disabled = true;

  // Optimistic question display
  const turnEl = document.createElement('div');
  turnEl.className = 'turn';
  turnEl.innerHTML = `
    <div class="turn-q">${escHtml(message)}</div>
    <div class="turn-a muted" style="font-size:13px">Thinking…</div>`;
  messagesEl.appendChild(turnEl);
  messagesEl.scrollTop = messagesEl.scrollHeight;
  msgInput.value = '';

  try {
    const data = await apiFetch('/api/chat', {
      method: 'POST',
      body: JSON.stringify({ message }),
    });

    const reply    = escHtml(data.reply ?? '(no reply)');
    const source   = data.source ?? 'llm';
    const claimKey = data.claim_key ?? '';

    turnEl.innerHTML = `
      <div class="turn-q">${escHtml(message)}</div>
      <div class="turn-a">${reply}</div>
      <div class="turn-meta">
        ${sourceBadgeHtml(source)}
        <button class="thumb-btn" data-claim-key="${escHtml(claimKey)}" data-action="accept" title="Helpful">👍</button>
        <button class="thumb-btn" data-claim-key="${escHtml(claimKey)}" data-action="reject" title="Not helpful">👎</button>
      </div>`;

    // Refresh trust feed right away
    loadTrust();
    loadStats();
  } catch (err) {
    const errDiv = document.createElement('div');
    errDiv.className = 'error-notice';
    errDiv.textContent = `Chat error: ${err.message}`;
    turnEl.appendChild(errDiv);
  } finally {
    sending = false;
    btnSend.disabled = !seeded;
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }
}

// ── Feedback (thumbs) ────────────────────────────────────────
async function handleFeedback(btn) {
  const claimKey = btn.dataset.claimKey;
  const action   = btn.dataset.action; // 'accept' | 'reject'
  if (!claimKey) return;

  // Disable both thumbs in this turn
  const meta = btn.closest('.turn-meta');
  if (meta) meta.querySelectorAll('.thumb-btn').forEach(b => b.disabled = true);

  try {
    await apiFetch(`/api/trust/${action}`, {
      method: 'POST',
      body: JSON.stringify({ claim_key: claimKey }),
    });
    btn.textContent = action === 'accept' ? '✓' : '✗';
    loadTrust();
  } catch (err) {
    if (meta) {
      showError(meta.closest('.turn'), `Feedback error: ${err.message}`);
    }
    if (meta) meta.querySelectorAll('.thumb-btn').forEach(b => b.disabled = false);
  }
}

// ── Event Listeners ──────────────────────────────────────────

btnConfigTab.addEventListener('click', () => toggleConfigPanel());
btnSaveConfig.addEventListener('click', saveConfigForm);

btnSeed.addEventListener('click', async () => {
  if (!configured) {
    showError(document.querySelector('.panel-setup .panel-body'), 'Save your configuration before seeding');
    return;
  }
  btnSeed.disabled = true;

  // Determine body: if the user has typed/uploaded a valid knowledge doc, send it;
  // otherwise send empty {} to fall back to DEMO_SEED
  const jsonText = knowledgeJson.value.trim();
  let bodyPayload = '{}';
  if (jsonText) {
    const validation = validateJson(jsonText);
    if (!validation.valid) {
      applyValidationResult(validation);
      showError(document.querySelector('.panel-setup .panel-body'), 'Fix JSON errors before seeding.');
      btnSeed.disabled = !configured;
      return;
    }
    bodyPayload = jsonText;
  }

  try {
    const result = await apiFetch('/api/brain/seed', { method: 'POST', body: bodyPayload });
    seeded = true;
    btnSend.disabled = false;
    chatStatus.textContent = '✓ Brain seeded';
    chatStatus.className   = 'badge';

    // Show seeded counts in a success message
    const s = result.seeded ?? {};
    const seedMsg = document.createElement('div');
    seedMsg.className = 'badge badge-configured';
    seedMsg.style.cssText = 'margin-bottom:8px; display:block;';
    seedMsg.textContent = `✓ Seeded: ${s.facts ?? 0} facts, ${s.relationships ?? 0} relationships, ${s.rules ?? 0} rules`;
    brainState.prepend(seedMsg);
    setTimeout(() => seedMsg.remove(), 6000);

    // Warn about any partial failures
    const errs = Array.isArray(result.errors) ? result.errors : [];
    if (errs.length > 0) {
      const panelBody = document.querySelector('.panel-setup .panel-body');
      const errSummary = errs.map(e => `${e.item}: ${e.error}`).join('\n');
      showError(panelBody, `⚠ ${errs.length} item${errs.length !== 1 ? 's' : ''} failed to seed:\n${errSummary}`);
    }

    loadBrainState();
  } catch (err) {
    showError(document.querySelector('.panel-setup .panel-body'), `Seed error: ${err.message}`);
  } finally {
    btnSeed.disabled = !configured;
  }
});

btnReset.addEventListener('click', async () => {
  if (!confirm('Reset the brain? This clears all learned knowledge and chat history.')) return;
  btnReset.disabled = true;
  try {
    await apiFetch('/api/brain/reset', { method: 'POST', body: '{}' });
    seeded = false;
    btnSend.disabled = true;
    messagesEl.innerHTML = '';
    trustFeed.innerHTML  = '<p class="muted">No claims yet. Start chatting.</p>';
    chatStatus.textContent = 'Seed the brain first';
    chatStatus.className   = 'badge muted';
    statTotal.textContent = statBrain.textContent = statLlm.textContent = statLlmOnly.textContent = '0';
    loadBrainState();
  } catch (err) {
    showError(document.querySelector('.panel-setup .panel-body'), `Reset error: ${err.message}`);
  } finally {
    btnReset.disabled = false;
  }
});

btnSend.addEventListener('click', sendMessage);

msgInput.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    e.preventDefault();
    sendMessage();
  }
});

// Delegate thumbs clicks
messagesEl.addEventListener('click', (e) => {
  const btn = e.target.closest('.thumb-btn');
  if (btn) handleFeedback(btn);
});

// ── Init ─────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  loadConfigStatus();
  loadBrainState();
  loadStats();
  loadTrust();

  setInterval(loadStats, 5000);
  setInterval(loadTrust, 3000);
});

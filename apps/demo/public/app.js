/* ── BaaS Demo – app.js ─────────────────────────────────────
   Plain ES module, no bundler.
   Polls /api/trust every 3s, /api/stats every 5s.
──────────────────────────────────────────────────────────── */

// ── State ────────────────────────────────────────────────────
let seeded = false;
let sending = false;

// ── DOM refs ─────────────────────────────────────────────────
const btnSeed   = document.getElementById('btn-seed');
const btnReset  = document.getElementById('btn-reset');
const btnSend   = document.getElementById('btn-send');
const msgInput  = document.getElementById('msg-input');
const messagesEl = document.getElementById('messages');
const brainState = document.getElementById('brain-state');
const trustFeed  = document.getElementById('trust-feed');
const chatStatus = document.getElementById('chat-status');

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

// ── Brain State (Panel 1) ────────────────────────────────────
async function loadBrainState() {
  try {
    const data = await apiFetch('/api/brain/state');
    renderBrainState(data);
  } catch (err) {
    // Non-fatal – brain may not be seeded yet
    brainState.innerHTML = '<p class="muted">Brain not yet seeded.</p>';
  }
}

function renderBrainState(data) {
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

  let html = `
    <div class="brain-state-info">
      <div class="brain-fact-row">
        <span>Facts loaded</span>
        <code>${factsArr.length}</code>
      </div>
      <div class="brain-fact-row">
        <span>Constraints</span>
        <code>${constraintsCount}</code>
      </div>`;

  if (factsArr.length > 0) {
    html += '<div style="margin-top:12px"><h3>Facts</h3></div>';
    for (const f of factsArr) {
      const id   = escHtml(f.id ?? f.fact_id ?? '?');
      const type = escHtml(f.type ?? f.kind ?? '');
      const name = escHtml(f.props?.name ?? f.name ?? '');
      html += `
        <div class="brain-fact-row">
          <code>${id}</code>
          <span style="color:var(--muted);font-size:11px">${type}${name ? ' · ' + name : ''}</span>
        </div>`;
    }
  }

  html += '</div>';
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

btnSeed.addEventListener('click', async () => {
  btnSeed.disabled = true;
  try {
    const result = await apiFetch('/api/brain/seed', { method: 'POST', body: '{}' });
    seeded = true;
    btnSend.disabled = false;
    chatStatus.textContent = '✓ Brain seeded';
    chatStatus.className   = 'badge';
    loadBrainState();
  } catch (err) {
    showError(document.querySelector('.panel-setup .panel-body'), `Seed error: ${err.message}`);
  } finally {
    btnSeed.disabled = false;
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
  loadBrainState();
  loadStats();
  loadTrust();

  setInterval(loadStats, 5000);
  setInterval(loadTrust, 3000);
});

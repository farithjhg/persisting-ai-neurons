import { createExplorer } from './explorer.js';
import { createWalkthrough } from './walkthrough.js';
import { createReuseDemo as createLiveDemo } from './reuse-demo.js';
import { createInteractions } from './interactions.js';
import { createBrainMap } from './brain-map.js';

const root = document.querySelector('#app');
const state = { brains: [], brain: '', session: '', liveDemo: null, view: 'explorer', knowledgeView: 'import', profile: null, profiles: {}, conversations: {}, history: [], knowledge: null, info: null, busy: false, error: '', notice: '', seed: '', preview: null, imported: null, replace: false, message: '', context: new Set(), selected: null, inspect: 'decision', episode: null };
const currentConversation = () => state.conversations[state.brain];
const currentTurn = () => currentConversation()?.turns.find(turn => turn.id === state.selected) ?? currentConversation()?.turns.at(-1);
const pending = () => currentConversation()?.turns.some(turn => turn.status === 'answered' && !turn.feedback);
const profile = () => state.profiles[state.brain] ?? state.profile;
const clientDemo = () => state.liveDemo?.client_demo === true;
const views = () => [['explorer', 'square-terminal', 'API Explorer'], ['connection', 'plug', 'Connections'], ['knowledge', 'database', 'Knowledge'], ['rules', 'shield-check', 'Rules'], ['episodes', 'workflow', 'Episodes'], ['interactions', 'radio', 'Interactions'], ['brainmap', 'orbit', 'Brain map'], ['activity', 'activity', 'Activity'], ['chat', 'messages-square', 'Chat'], ['contracts', 'braces', 'Contracts']].filter(([view]) => !clientDemo() || view !== 'chat');
const knowledgeTabs = () => clientDemo() ? ['facts', 'relationships'] : ['import', 'facts', 'relationships'];

function element(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) {
    if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (key === 'class') node.className = value;
    else if (key === 'value') node.value = value;
    else if (value === true) node.setAttribute(key, '');
    else if (value !== false && value != null) node.setAttribute(key, value);
  }
  for (const child of children.flat(Infinity)) if (child != null && child !== false) node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  return node;
}
const icon = name => element('i', { 'data-lucide': name, 'aria-hidden': 'true' });
const demo = createWalkthrough({ element, icon });
const liveDemo = createLiveDemo({ element, icon, api, guided: demo, configuration: () => state.liveDemo });
const button = (name, label, action, options = {}) => element('button', { type: 'button', title: label, 'aria-label': label, disabled: state.busy || options.disabled, class: options.iconOnly ? `icon-button ${options.class ?? ''}` : options.class ?? '', onclick: action }, icon(name), !options.iconOnly && label);
const badge = (label, style = '') => element('span', { class: `badge ${style}` }, label);
const pretty = value => JSON.stringify(value, null, 2);
const placeholder = (name, label) => element('div', { class: 'placeholder' }, icon(name), element('p', {}, label));
const metric = (value, label) => element('div', { class: 'metric' }, element('strong', {}, value), element('span', {}, label));
const numeric = value => Number(value).toFixed(3);
const explorer = createExplorer({ element, icon, button, badge, pretty, run, api, render, download, brain: () => state.brain, connection: () => state.brains.find(brain => brain.id === state.brain), busy: () => state.busy, facts: () => state.knowledge?.facts });

async function api(path, body) {
  const response = await fetch(path, { method: body === undefined ? 'GET' : 'POST', headers: { 'Content-Type': 'application/json', 'X-Console-Session': state.session }, body: body === undefined ? undefined : JSON.stringify(body) });
  const result = await response.json();
  if (!response.ok) { const error = new Error(result.error ?? `Request failed (${response.status})`); error.trace = result.trace; throw error; }
  return result;
}
async function run(action) {
  if (state.busy) return;
  state.busy = true; state.error = ''; state.notice = ''; render();
  try { await action(); } catch (error) { state.error = error.message; }
  finally { state.busy = false; render(); }
}
async function refresh() {
  state.info = null; state.knowledge = null; state.trust = null;
  state.info = await api(`/api/brains/${state.brain}/status`);
  state.knowledge = await api(`/api/brains/${state.brain}/knowledge`);
  try { state.trust = await api(`/api/brains/${state.brain}/trust`); } catch { state.trust = null; }
}
async function selectBrain(id) {
  state.brain = id; state.preview = null; state.imported = null; state.replace = false; state.selected = null; state.episode = null; state.context.clear(); state.message = ''; state.history = [];
  await refresh();
  if (state.view === 'activity') state.history = (await api(`/api/brains/${state.brain}/episodes`)).episodes;
}
async function navigate(view) {
  state.view = view;
  if (view === 'activity') state.history = (await api(`/api/brains/${state.brain}/episodes`)).episodes;
}
async function send(message = state.message) {
  if (!message.trim()) return;
  if (!currentConversation()) state.conversations[state.brain] = await api('/api/conversations', { brain_id: state.brain, profile: profile() });
  const conversation = currentConversation();
  const records = state.context.size ? [{ kind: profile().record_kind, mentions: [...state.context] }] : [];
  const turn = await api(`/api/conversations/${conversation.id}/messages`, { message, records });
  conversation.turns.push(turn); state.message = ''; state.selected = turn.id; state.inspect = 'decision'; state.episode = null;
}
async function settle(turn, outcome) {
  const conversation = currentConversation();
  const updated = await api(`/api/conversations/${conversation.id}/turns/${turn.id}/feedback`, { outcome });
  conversation.turns[conversation.turns.findIndex(item => item.id === turn.id)] = updated;
  state.selected = turn.id;
}
function download(name, data) {
  const url = URL.createObjectURL(new Blob([pretty(data)], { type: 'application/json' }));
  const link = element('a', { href: url, download: name }); link.click(); URL.revokeObjectURL(url);
}
function heading() {
  const labels = { explorer: 'API Explorer', connection: 'Connections', episodes: 'Episode workspace', rules: 'Rules and learning', chat: 'Conversation', knowledge: 'Knowledge', interactions: 'Agent interactions', brainmap: 'Brain map', activity: 'Episode history', contracts: 'Integration contracts' };
  return element('header', { class: 'topbar' },
    element('div', {}, element('div', { class: 'eyebrow' }, `${state.view === 'interactions' ? 'Local brain (read from its directory)' : state.brains.find(brain => brain.id === state.brain)?.label ?? 'Brain console'} / ${state.view}`), element('h1', {}, labels[state.view])),
    element('div', { class: 'toolbar' }, button('play', 'DEMO', () => liveDemo.open(), { class: 'primary' }), badge(state.view === 'chat' ? 'Profile-based chat' : 'Native Brain API'), button('refresh-cw', 'Refresh connection', () => run(refresh), { iconOnly: true }), state.view === 'chat' && button('sliders-horizontal', 'Interaction profile', showProfile, { iconOnly: true, disabled: pending() })));
}
function sidebar() {
  const selected = state.brains.find(brain => brain.id === state.brain);
  return element('aside', { class: 'sidebar' },
    element('div', { class: 'sidebar-top' }, element('div', { class: 'brand' }, icon('network'), 'neurons'), element('div', { class: 'edition' }, 'BRAIN CONSOLE / 01')),
    element('div', { class: 'connection' }, element('label', { for: 'brain-selector' }, 'Brain server'), element('select', { id: 'brain-selector', disabled: state.busy, onchange: event => run(() => selectBrain(event.target.value)) }, state.brains.map(brain => element('option', { value: brain.id, selected: brain.id === state.brain }, brain.label))),
      element('div', { class: 'connection-status' }, element('span', { class: `dot ${state.info ? 'online' : 'offline'}` }), state.info ? 'Connected' : 'Unavailable'), element('code', { class: 'endpoint' }, selected ? `${selected.base_url} / ${selected.brain}` : 'No connections')),
    element('nav', { class: 'nav', 'aria-label': 'Workspace' }, element('div', { class: 'nav-group' }, 'Developer tools'), views().map(([view, name, label]) => button(name, label, () => run(() => navigate(view)), { class: state.view === view ? 'active' : '' }))),
    element('div', { class: 'sidebar-footer' }, element('div', { class: 'scope' }, icon('lock-keyhole'), 'Local workspace'), element('div', {}, `${state.info?.version ?? '0.3.0'} / neurons server`)));
}
function renderTurn(turn) {
  return element('article', { class: `turn ${currentTurn()?.id === turn.id ? 'focused' : ''}`, 'data-turn': turn.id },
    element('div', { class: 'speaker' }, icon('user-round'), 'YOU'), element('p', { class: 'question' }, turn.message),
    element('div', { class: 'speaker' }, icon('network'), 'BRAIN', badge(turn.status.replaceAll('_', ' '), turn.status === 'answered' ? '' : 'warn'), turn.trust && badge(turn.trust.error ? 'trust unavailable' : turn.trust.served ? 'served from trust' : `trust: ${turn.trust.claim?.state ?? turn.trust.decision}`, turn.trust.error ? 'warn' : '')),
    element('p', { class: 'answer' }, turn.answer),
    turn.status === 'ambiguous' && element('div', { class: 'source-list' }, turn.matches.map(match => button('arrow-up-right', match.id, () => run(() => send(match.id))))),
    element('div', { class: 'citations' }, turn.evidence.map(fact => button('file-text', fact.id, () => { state.selected = turn.id; state.inspect = 'decision'; render(); }))),
    element('div', { class: 'turn-meta' },
      turn.status === 'answered' && ['accepted', 'rejected', 'lapsed'].map((outcome, index) => button(['check', 'x', 'skip-forward'][index], ['Accept answer', 'Reject answer', 'Skip feedback'][index], () => run(() => settle(turn, outcome)), { iconOnly: true, disabled: !!turn.feedback, class: turn.feedback === outcome ? 'selected' : '' })),
      turn.feedback && badge(turn.feedback), button('scan-search', 'Inspect turn', () => { state.selected = turn.id; state.inspect = 'decision'; render(); }, { iconOnly: true, class: 'ghost' })));
}
function chat() {
  const conversation = currentConversation();
  const sourceFacts = state.knowledge?.facts.filter(fact => fact.type === profile()?.source_type) ?? [];
  const contextFacts = state.knowledge?.facts.filter(fact => !['constraint', 'signal', profile()?.source_type, profile()?.need].includes(fact.type)) ?? [];
  return element('div', { class: 'chat-layout' }, element('section', { class: 'conversation', 'aria-label': 'Chat conversation' },
    element('div', { class: 'conversation-head' }, element('span', { class: 'mono muted' }, conversation ? conversation.id.slice(0, 8) : 'NEW SESSION'), element('div', { class: 'toolbar' }, button('download', 'Export conversation', () => download('conversation.json', conversation), { iconOnly: true, disabled: !conversation }), button('square-pen', 'New conversation', () => { delete state.conversations[state.brain]; state.selected = null; state.episode = null; render(); }, { iconOnly: true, disabled: pending() }))),
    element('div', { class: 'messages', 'aria-live': 'polite' }, conversation?.turns.length ? conversation.turns.map(renderTurn) : element('div', { class: 'empty' }, icon('messages-square'), element('h2', {}, 'What is on your mind?'), element('div', { class: 'eyebrow' }, 'AVAILABLE TOPICS'), sourceFacts.length ? element('div', { class: 'source-list' }, sourceFacts.slice(0, 8).map(fact => element('button', { disabled: state.busy, onclick: () => run(() => send(fact.id)) }, element('span', {}, typeof fact.props.name === 'string' ? fact.props.name : fact.id), icon('arrow-up-right')))) : placeholder('database', state.info ? 'No matching source facts.' : 'Brain unavailable.'))),
    element('form', { class: 'composer', onsubmit: event => { event.preventDefault(); if (!pending()) run(() => send()); } },
      contextFacts.length > 0 && element('details', { class: 'context-picker' }, element('summary', {}, `Context${state.context.size ? ` (${state.context.size})` : ''}`), element('div', { class: 'context-options' }, contextFacts.map(fact => element('label', { class: 'check' }, element('input', { type: 'checkbox', checked: state.context.has(fact.id), disabled: state.busy || pending(), onchange: event => event.target.checked ? state.context.add(fact.id) : state.context.delete(fact.id) }), typeof fact.props.name === 'string' ? fact.props.name : fact.id)))),
      element('label', { for: 'message-input' }, 'Message'), element('textarea', { id: 'message-input', name: 'message', placeholder: 'Ask the selected Brain...', maxlength: 4000, value: state.message, disabled: state.busy || !state.info || pending(), oninput: event => { state.message = event.target.value; }, onkeydown: event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); if (!pending()) run(() => send()); } } }),
      element('div', { class: 'composer-actions' }, element('small', {}, pending() ? 'Feedback pending' : `${sourceFacts.length} source facts`), button('arrow-up', 'Send message', () => run(() => send()), { iconOnly: true, class: 'primary', disabled: !state.info || pending() })))), inspector());
}
function table(headers, rows) {
  return element('table', { class: 'data-table' }, element('thead', {}, element('tr', {}, headers.map(header => element('th', {}, header)))), element('tbody', {}, rows.map(row => element('tr', {}, row.map((cell, index) => element('td', { class: index > 0 && typeof cell === 'number' ? 'numeric' : '' }, typeof cell === 'number' ? numeric(cell) : cell))))));
}
const interactions = createInteractions({ element, icon, badge, api, table });
const brainMap = createBrainMap({ element, icon, badge, api });
function requests(trace = []) {
  return trace.length ? trace.map(item => element('div', { class: 'trace-entry' }, element('div', { class: 'toolbar' }, badge(`${item.method} ${item.status || 'ERR'}`, item.status >= 400 || !item.status ? 'warn' : ''), element('small', { class: 'mono' }, `${item.ms} ms`)), element('code', {}, item.path))) : placeholder('activity', 'No requests recorded.');
}
function inspector() {
  const turn = currentTurn();
  let body;
  if (!turn) body = [element('div', { class: 'metric-row' }, metric(state.knowledge?.facts.length ?? 0, 'FACT NODES'), metric(state.info?.open_episodes ?? 0, 'OPEN EPISODES'), state.trust && metric(Object.values(state.trust.claims ?? {}).reduce((sum, count) => sum + count, 0), 'TRUST CLAIMS')), placeholder('scan-search', 'No turn selected.')];
  else if (state.inspect === 'requests') body = requests([...(turn.trace ?? []), ...(turn.feedback_trace ?? [])]);
  else if (state.inspect === 'episode') body = state.episode ? element('pre', {}, pretty(state.episode)) : placeholder('archive', 'No stored episode selected.');
  else body = [
    turn.source && element('canvas', { id: 'evidence-graph', class: 'graph', 'aria-label': 'Retrieved source and candidate relationship graph', role: 'img' }),
    element('section', { class: 'section' }, element('h3', {}, 'Candidate ranking'), turn.suggestion?.ranked.length ? table(['Candidate', 'Prior', 'Learned', 'Score'], turn.suggestion.ranked.map(item => [item.item, item.prior, item.learned, item.score])) : element('p', { class: 'muted' }, 'No ranked candidates.')),
    turn.suggestion?.vetoed.length > 0 && element('section', { class: 'section' }, element('h3', {}, 'Constraint vetoes'), turn.suggestion.vetoed.map(item => element('div', { class: 'warning' }, element('code', {}, item.item), element('p', {}, item.reason)))),
    turn.trust && element('section', { class: 'section' }, element('h3', {}, 'Trust'), turn.trust.error ? element('div', { class: 'warning' }, `Trust call failed: ${turn.trust.error}`) : table(['Key', 'Decision', 'Claim state', 'Next evidence'], [[turn.trust.key, turn.trust.decision ?? '-', turn.trust.claim?.state ?? '-', turn.trust.claim?.next?.join(', ') || '-']]), element('p', { class: 'muted' }, 'A claim becomes trusted only through grounding (E1) and matured accepts from several subjects, never by being captured.')),
    element('section', { class: 'section' }, element('h3', {}, 'Learning delta'), turn.learned.length ? table(['Target', 'Delta'], turn.learned.map(item => [item.dst, item.delta])) : element('p', { class: 'muted' }, turn.feedback ? 'No weight changes.' : 'No outcome applied.')),
    element('section', { class: 'section' }, element('h3', {}, 'Retrieved facts'), turn.evidence.map(fact => element('details', { class: 'fact-entry' }, element('summary', {}, fact.id), element('pre', {}, pretty(fact))))),
    turn.error && element('div', { class: 'warning' }, pretty(turn.error)),
  ];
  return element('aside', { class: 'inspector', 'aria-label': 'Evidence inspector' }, element('div', { class: 'inspector-head' }, element('h2', {}, 'Evidence'), icon('scan-search')), element('div', { class: 'tabs' }, ['decision', 'requests', 'episode'].map(tab => element('button', { class: state.inspect === tab ? 'active' : '', disabled: state.busy, onclick: () => run(async () => { state.inspect = tab; if (tab === 'episode') state.episode = turn?.episode_id ? await api(`/api/brains/${state.brain}/episodes/${encodeURIComponent(turn.episode_id)}`) : null; }) }, tab[0].toUpperCase() + tab.slice(1)))), element('div', { class: 'inspector-body' }, body));
}
async function previewChanges() {
  state.preview = null; state.imported = null; state.replace = false;
  state.preview = await api(`/api/brains/${state.brain}/seed/preview`, { seed: JSON.parse(state.seed) });
}
async function applySeed() {
  try {
    state.imported = await api(`/api/brains/${state.brain}/seed/import`, { preview_id: state.preview.id, allow_replace: state.replace });
    state.notice = state.imported.status === 'complete' ? 'Import complete.' : '';
    await refresh();
  } finally { state.preview = null; state.replace = false; }
}
async function upload(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  await run(async () => {
    if (file.size > 1024 * 1024) throw new Error('Seed document exceeds 1 MB.');
    state.seed = await file.text(); state.preview = null; state.imported = null; state.replace = false;
  });
}
function seedWorkspace() {
  const preview = state.preview;
  const imported = state.imported;
  const file = element('input', { type: 'file', accept: '.json,application/json', hidden: true, id: 'seed-upload', onchange: upload });
  return element('div', { class: 'split' }, element('section', {},
    element('div', { class: 'editor-head' }, element('h2', {}, 'Seed document'), badge('JSON / v1.0')),
    element('label', { for: 'seed-editor' }, 'Knowledge JSON'), element('textarea', { id: 'seed-editor', class: 'json-editor', spellcheck: false, value: state.seed, disabled: state.busy, oninput: event => { state.seed = event.target.value; state.preview = null; state.imported = null; state.replace = false; const importButton = document.querySelector('[aria-label="Import knowledge"]'); if (importButton) importButton.disabled = true; document.querySelector('#preview-content')?.replaceChildren(placeholder('git-compare-arrows', 'Preview out of date.')); } }),
    file, element('div', { class: 'editor-actions' }, element('div', { class: 'toolbar' }, button('upload', 'Upload JSON', () => file.click()), button('file-json', 'Load example', () => run(async () => { state.seed = pretty(await (await fetch('/examples/support.seed.json')).json()); state.preview = null; state.imported = null; }))), button('scan-line', 'Preview changes', () => run(previewChanges), { class: 'primary', disabled: !state.info }))),
    element('section', { class: 'preview' }, element('h2', {}, imported ? 'Import result' : 'Change preview'), element('div', { id: 'preview-content' },
      preview ? [element('div', { class: 'metric-row' }, metric(preview.operations.length - preview.replacements, 'CREATE'), metric(preview.replacements, 'REPLACE')), preview.warnings.map(warning => element('p', { class: 'warning' }, warning)),
        element('div', { class: 'operations' }, preview.operations.map(operation => element('details', { class: 'operation' }, element('summary', {}, badge(operation.action, operation.action === 'replace' ? 'warn' : ''), ' ', operation.key), element('pre', {}, pretty({ before: operation.before, after: operation.body }))))),
        preview.replacements > 0 && element('label', { class: 'check' }, element('input', { type: 'checkbox', checked: state.replace, disabled: state.busy, onchange: event => { state.replace = event.target.checked; render(); } }), 'Replace existing declarations'),
        button('database-backup', 'Import knowledge', () => run(applySeed), { class: 'primary', disabled: preview.replacements > 0 && !state.replace })]
        : imported ? [element('div', { class: 'metric-row' }, metric(imported.completed.length, 'COMPLETED'), metric(imported.unattempted.length, 'UNATTEMPTED')), badge(imported.status, imported.status === 'partial' ? 'warn' : ''), imported.failed && element('pre', { class: 'warning' }, pretty(imported.failed)), element('div', { class: 'operations' }, imported.completed.map(item => element('div', { class: 'operation' }, badge('done'), ' ', item.key))), element('details', {}, element('summary', {}, 'Request trace'), requests(imported.trace))]
          : placeholder('git-compare-arrows', 'No validated preview.'))));
}
function knowledge() {
  const facts = state.knowledge?.facts ?? [];
  return element('div', { class: 'workspace' }, element('div', { class: 'workspace-head' }, element('div', { class: 'tabs' }, knowledgeTabs().map(tab => element('button', { class: state.knowledgeView === tab ? 'active' : '', disabled: state.busy, onclick: () => { state.knowledgeView = tab; render(); } }, tab[0].toUpperCase() + tab.slice(1)))), element('span', { class: 'mono muted' }, `${facts.length} cached FACT nodes`)),
    state.knowledgeView === 'import' ? seedWorkspace() : explorer.view(state.knowledgeView, true));
}
function activity() {
  return element('div', { class: 'workspace activity-grid' }, element('section', {}, element('div', { class: 'workspace-head' }, element('h2', {}, 'Stored episodes'), badge(`${state.history.length} returned`)), state.history.length ? [...state.history].reverse().map(episode => element('button', { class: 'episode-row', disabled: state.busy, onclick: () => run(async () => { state.episode = await api(`/api/brains/${state.brain}/episodes/${encodeURIComponent(episode.id)}`); }) }, element('code', {}, episode.id), badge(episode.status, episode.status === 'open' ? 'warn' : ''))) : placeholder('archive', 'No episodes stored.')), element('section', { class: 'episode-detail' }, state.episode ? element('pre', {}, pretty(state.episode)) : placeholder('scan-search', 'No episode selected.')));
}
function contracts() {
  const artifacts = [['Brain HTTP API', 'brain.openapi.json'], ['Chat adapter API', 'adapter.openapi.json'], ['Seed document schema', 'seed.schema.json'], ['Interaction profile schema', 'profile.schema.json'], ['Chat request and response schemas', 'interaction.schema.json'], ['Support seed example', '../examples/support.seed.json'], ['Support interaction profile', '../examples/support.profile.json']];
  return element('div', { class: 'workspace' }, artifacts.map(([label, filename]) => element('section', { class: 'artifact' }, element('div', { class: 'artifact-name' }, element('h2', {}, label), element('code', {}, filename.split('/').at(-1))), element('div', { class: 'artifact-actions' }, element('a', { href: `/contracts/${filename}`, target: '_blank', rel: 'noopener', title: `Open ${label}`, 'aria-label': `Open ${label}` }, icon('external-link')), element('a', { href: `/contracts/${filename}`, download: filename.split('/').at(-1), title: `Download ${label}`, 'aria-label': `Download ${label}` }, icon('download'))))));
}
function showProfile() {
  if (state.busy || pending()) return;
  const textarea = element('textarea', { id: 'profile-editor', spellcheck: false, value: pretty(profile()) });
  const error = element('p', { class: 'dialog-error', role: 'alert' });
  const dialog = element('dialog', { 'aria-labelledby': 'profile-heading' }, element('div', { class: 'editor-head' }, element('h2', { id: 'profile-heading' }, 'Interaction profile'), button('x', 'Close profile', () => dialog.close(), { iconOnly: true })), element('label', { for: 'profile-editor' }, 'Profile JSON'), textarea, error,
    element('div', { class: 'toolbar' }, button('download', 'Export profile', () => { try { download('profile.json', JSON.parse(textarea.value)); } catch (failure) { error.textContent = failure.message; } }), button('check', 'Apply profile', async () => {
      try {
        const value = JSON.parse(textarea.value);
        const conversation = await api('/api/conversations', { brain_id: state.brain, profile: value });
        state.profiles[state.brain] = value; state.conversations[state.brain] = conversation; state.selected = null; state.context.clear(); dialog.close(); render();
      } catch (failure) { error.textContent = failure.message; }
    }, { class: 'primary' })));
  dialog.addEventListener('close', () => dialog.remove()); document.body.append(dialog); window.lucide?.createIcons(); dialog.showModal();
}
function drawGraph() {
  const canvas = document.querySelector('#evidence-graph');
  const turn = currentTurn();
  if (!canvas || !turn?.source) return;
  const width = canvas.clientWidth;
  const height = 126;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = width * ratio; canvas.height = height * ratio;
  const context = canvas.getContext('2d'); context.scale(ratio, ratio);
  const candidates = [...(turn.suggestion?.ranked ?? []), ...(turn.suggestion?.vetoed ?? [])].slice(0, 4);
  const sourceX = 25; const sourceY = height / 2; const targetX = width - 25;
  context.strokeStyle = '#adc7b6'; context.lineWidth = 1.5;
  candidates.forEach((item, index) => {
    const targetY = 20 + index * (86 / Math.max(1, candidates.length - 1));
    context.beginPath(); context.moveTo(sourceX, sourceY); context.bezierCurveTo(width / 2, sourceY, width / 2, targetY, targetX, targetY); context.stroke();
    context.fillStyle = item.reason ? '#925d12' : item.item === turn.suggestion.winner?.item ? '#196747' : '#187b87';
    context.beginPath(); context.arc(targetX, targetY, 5, 0, 2 * Math.PI); context.fill();
    context.font = '10px "Plex Mono"'; context.textAlign = 'right';
    const label = item.item.split(':').at(-1); context.fillText(label.length > 22 ? `${label.slice(0, 19)}...` : label, targetX - 10, targetY - 8);
  });
  context.fillStyle = '#202723'; context.beginPath(); context.arc(sourceX, sourceY, 6, 0, 2 * Math.PI); context.fill();
  context.font = '10px "Plex Mono"'; context.textAlign = 'left'; context.fillText('source', sourceX - 15, sourceY + 22);
}
function render() {
  try { sessionStorage.setItem('neurons-console', pretty({ brain: state.brain, view: state.view, conversations: Object.fromEntries(Object.entries(state.conversations).map(([brain, conversation]) => [brain, conversation.id])) })); } catch {}
  const pages = { explorer: () => explorer.view(), connection: () => explorer.view('connection'), episodes: () => explorer.view('episodes'), rules: () => explorer.view('constraints,signals'), interactions: () => interactions.view(), brainmap: () => brainMap.view(), chat, knowledge, activity, contracts };
  root.replaceChildren(element('div', { class: 'shell', 'aria-busy': state.busy }, sidebar(), element('main', { class: 'main' }, heading(),
    state.error && element('div', { class: 'notice', role: 'alert' }, element('p', {}, state.error), button('x', 'Dismiss error', () => { state.error = ''; render(); }, { iconOnly: true, class: 'ghost' })),
    state.notice && element('div', { class: 'notice success', role: 'status' }, element('p', {}, state.notice)), element('div', { class: 'page' }, pages[state.view]()))), state.busy ? element('div', { class: 'loading-line' }) : document.createTextNode(''));
  window.lucide?.createIcons();
  requestAnimationFrame(() => { drawGraph(); const messages = document.querySelector('.messages'); if (messages && currentConversation()?.turns.length) messages.scrollTop = messages.scrollHeight; });
}
window.addEventListener('resize', drawGraph);
try {
  const bootstrap = await api('/api/bootstrap'); Object.assign(state, { session: bootstrap.session, brains: bootstrap.brains, profile: bootstrap.profile, liveDemo: { ...bootstrap.live_demo, reuse_available: bootstrap.reuse_demo?.available === true, client_demo: bootstrap.client_demo === true }, brain: bootstrap.brains[0]?.id ?? '' });
  if (clientDemo()) state.knowledgeView = 'facts';
  await explorer.load();
  try {
    const saved = JSON.parse(sessionStorage.getItem('neurons-console') ?? '{}');
    if (state.brains.some(brain => brain.id === saved.brain)) state.brain = saved.brain;
    if (views().some(([view]) => view === saved.view)) state.view = saved.view;
    for (const [brain, id] of Object.entries(saved.conversations ?? {})) {
      if (!state.brains.some(entry => entry.id === brain) || typeof id !== 'string') continue;
      try {
        const conversation = await api(`/api/conversations/${encodeURIComponent(id)}`);
        if (conversation.brain_id === brain) { state.conversations[brain] = conversation; state.profiles[brain] = conversation.profile; }
      } catch {}
    }
  } catch {}
  state.seed = pretty(await (await fetch('/examples/support.seed.json')).json());
  render(); await run(refresh);
  if (clientDemo()) liveDemo.open();
} catch (error) { root.replaceChildren(element('div', { class: 'boot', role: 'alert' }, element('h1', {}, 'Console unavailable'), element('p', {}, error.message))); }
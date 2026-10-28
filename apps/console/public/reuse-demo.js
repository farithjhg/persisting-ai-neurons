import { createLiveDemo as createRankingDemo } from './live-demo.js';

export function createReuseDemo({ element, icon, api, guided, configuration }) {
  const ranking = createRankingDemo({ element, icon, api, guided, configuration });
  let active;
  return { async open() {
    if (active) return;
    const opener = document.activeElement;
    const dialog = element('dialog', { class: 'demo-dialog reuse-dialog', 'aria-labelledby': 'reuse-title' });
    active = dialog;
    const state = { brain: 'support-demo', identity: 'alice', session: null, snapshot: null, turns: [], fields: {}, dirty: {}, draft: '', busy: false, error: '', notice: '', trace: [], selected: null, change: 'invalidate', total: false };
    let resize;
    const request = (operation, body = {}) => api(`/api/reuse/${operation}`, body);
    const button = (name, label, action, options = {}) => element('button', { type: 'button', title: label, 'aria-label': label, class: options.iconOnly ? 'icon-button' : options.primary ? 'primary' : '', disabled: state.busy || options.disabled, onclick: action }, icon(name), !options.iconOnly && label);
    const badge = (text, style = '') => element('span', { class: `badge ${style}` }, text);
    const close = () => { resize?.disconnect(); if (document.fullscreenElement) document.exitFullscreen().catch(() => {}); dialog.close(); dialog.remove(); active = null; opener?.focus(); };
    const act = async action => {
      if (state.busy) return;
      state.busy = true; state.error = ''; state.notice = ''; render();
      try { await action(); } catch (error) { state.error = error.message; if (error.trace) state.trace = error.trace; try { await refresh(); } catch {} }
      finally { state.busy = false; render(); }
    };
    const refresh = async () => { if (state.session) state.snapshot = await request('state', { conversation_id: state.session.id }); };
    const newSession = async () => {
      state.session = null; state.turns = []; state.snapshot = null; state.selected = null; state.trace = [];
      state.fields = state.brain === 'support-demo' ? { country: 'ES', category: 'standard', order_id: state.identity === 'alice' ? 'ORDER-A' : 'ORDER-B', condition: 'unused' } : { dish: 'ribeye', allergies: '' };
      state.dirty = Object.fromEntries(Object.entries(state.fields).filter(([, value]) => value !== '')); state.draft = '';
      state.session = await request('conversations', { brain_id: state.brain, identity: state.identity });
      state.trace = state.session.trace;
      await refresh();
    };
    const source = async operation => {
      if (operation === 'approve' && !window.confirm('Approve this simulated source evidence and its bounded automatic refresh procedure? Feedback does not grant this authority.')) return;
      const result = await request(operation, { conversation_id: state.session.id, ...(operation === 'approve' ? { confirm: true } : {}) });
      state.snapshot = result; state.trace = result.trace;
      state.notice = operation === 'approve' ? 'Source evidence approved.' : 'Source observations acquired; approval pending.';
    };
    const lifecycle = async operation => {
      const prompt = operation === 'reset' ? 'Delete all data in this selected disposable Brain? Other Brains are unaffected.' : 'Restart this Brain process while preserving its knowledge and session context?';
      if (!window.confirm(prompt)) return;
      const result = await request(operation, { brain_id: state.brain, confirm: true });
      state.trace = [{ kind: 'runtime', operation, status: 200, ms: result.ms }];
      if (operation === 'reset') await newSession();
      else await refresh();
      state.notice = result.cleanup_pending ? 'Reset completed; temporary directory cleanup is pending.' : operation === 'reset' ? 'Selected Brain reset.' : 'Brain restarted. Persisted knowledge retained.';
    };
    const send = async () => {
      const message = state.draft.trim();
      if (!message || !state.session) return;
      for (const [key, value] of Object.entries(state.dirty)) {
        if (!value.trim()) throw new Error(key === 'allergies' ? 'Start a new conversation to withdraw an allergy declaration.' : 'Context fields cannot be cleared. Enter a value or start a new conversation.');
      }
      const fields = { ...state.dirty };
      const turn = await request('chat', { conversation_id: state.session.id, message, fields });
      state.turns.push(turn); state.trace = turn.trace; state.draft = ''; state.dirty = {};
      state.fields = Object.fromEntries(Object.entries(turn.context).map(([key, value]) => [key, value ?? '']));
      await refresh();
    };
    const outcomes = {
      reused: ['Answered from approved knowledge', ''], derived: ['Derived from approved knowledge, then stored', ''], source_refreshed: ['Source re-checked under approved procedure, then answered', ''],
      missing_context: ['Needs information', 'warn'], source_unverified: ['Source could not verify', 'warn'], approval_pending: ['Not answerable yet', 'warn'], acquire_needed: ['Not answerable yet', 'warn'],
      review_required: ['Needs review', 'warn'], allergy_review_required: ['Needs staff review', 'warn'], unsupported_question: ['Question not recognised', 'warn'], context_recorded: ['Context recorded', ''],
    };
    const fieldNames = { allergies: "the guest's allergies", order_id: 'the order ID', country: 'the country', category: 'the category', condition: 'the item condition', dish: 'the dish' };
    const answerText = ({ resolution, guidance }) => {
      if (guidance.code === 'acquire_needed') return 'Nothing approved yet for this question. Click Acquire evidence, then Approve evidence.';
      if (guidance.code === 'approval_pending') return 'Evidence was acquired but is not approved. Click Approve evidence to make it reusable.';
      if (guidance.code === 'review_required') return 'Approved knowledge exists but cannot settle this request, for example because evidence conflicts. Human review required.';
      if (guidance.code === 'allergy_review_required') return 'An allergy was mentioned that this demo cannot verify. No recommendation issued. Start a new conversation so staff can review it.';
      if (guidance.code === 'unsupported_question') return 'This demo does not recognise that wording. Try a suggested question.';
      if (guidance.code === 'context_recorded') return 'Recorded for this conversation. Now ask your question.';
      if (guidance.code === 'missing_context') return `Please provide ${resolution.missing.map(field => fieldNames[field] ?? field).join(', ')} first.`;
      if (guidance.code === 'source_unverified') return state.brain === 'waiter-demo' ? 'The menu cannot verify this right now, for example because allergen data is incomplete. No recommendation issued.' : 'The sources cannot verify this request, for example because the order details do not match. No answer issued.';
      const value = resolution.answer;
      if (typeof value.eligible === 'boolean') return `${value.eligible ? 'Eligible for return.' : 'Not eligible for return under the current policy.'}${value.return_days ? ` Return window: ${value.return_days} days.` : ''}`;
      if (Object.hasOwn(value, 'drink')) return value.drink ? `Recommended pairing: ${value.drink}.` : 'No verified pairing is currently available.';
      if (typeof value.days === 'number') return `Return window: ${value.days} days.`;
      return JSON.stringify(value);
    };
    const ask = question => act(async () => { state.draft = question; await send(); });
    const suggestions = list => element('div', { class: 'reuse-suggestions', 'aria-label': 'Suggested questions' }, list.map(question => element('button', { type: 'button', class: 'reuse-chip', disabled: state.busy || !state.session, onclick: () => ask(question) }, question)));
    const stepGuide = () => {
      const items = state.snapshot?.items ?? [];
      const done = [state.turns.length > 0, items.length > 0, items.some(item => item.published), state.turns.some(turn => turn.guidance.code === 'reused'), (state.snapshot?.revision ?? 1) > 1];
      const labels = ['Ask a question', 'Acquire evidence', 'Approve evidence', 'Ask again: reuse', 'Change a source'];
      const hints = ['Ask a suggested question. Without approved knowledge the Brain refuses instead of guessing.',
        'Click Acquire evidence. Source facts are stored as candidates only; they cannot answer yet.',
        'Click Approve evidence. A trusted approver makes the candidates reusable, with scope and expiry.',
        'Ask twice. The first answer is derived from the approved facts and stored; the repeat is served directly from approved knowledge with 0 model calls and 0 source reads.',
        'Apply a source change. Dependent answers are withdrawn and checked again.'];
      const current = done.indexOf(false);
      return element('section', { class: 'reuse-flow', 'aria-label': 'Demo flow' }, element('ol', {}, labels.map((label, index) => element('li', { class: done[index] ? 'done' : index === current ? 'current' : '', 'aria-current': index === current ? 'step' : null }, icon(done[index] ? 'circle-check' : 'circle'), label))),
        element('p', { class: 'reuse-flow-hint', role: 'status' }, current === -1 ? 'Flow complete. Start a new conversation or reset the Brain to run it again.' : hints[current]));
    };
    const select = (label, options, value, change) => {
      const control = element('select', { 'aria-label': label, disabled: state.busy, onchange: event => change(event.target.value) }, options.map(([key, name]) => element('option', { value: key }, name)));
      control.value = value;
      return element('label', {}, label, control);
    };
    const context = () => {
      const update = key => value => { state.fields[key] = value; state.dirty[key] = value; };
      if (state.brain === 'waiter-demo') return [select('Dish', [['ribeye', 'Ribeye Steak']], state.fields.dish ?? 'ribeye', update('dish')), select('Declared allergies', [['', 'Not declared'], ['dairy', 'Dairy'], ['none', 'Explicitly none known']], state.fields.allergies ?? '', update('allergies'))];
      return [element('label', {}, 'Order ID', element('input', { 'aria-label': 'Order ID', value: state.fields.order_id ?? '', maxlength: 100, disabled: state.busy, oninput: event => update('order_id')(event.target.value) })), select('Country', [['ES', 'Spain']], state.fields.country ?? 'ES', update('country')), select('Category', [['standard', 'Standard']], state.fields.category ?? 'standard', update('category')), select('Item condition', [['unused', 'Unused'], ['used', 'Used']], state.fields.condition ?? 'unused', update('condition'))];
    };
    const feedbackControls = (turn, item) => {
      if (turn.resolution.decision !== 'answer') return null;
      if (turn.feedback) return item.id === turn.feedback_target ? badge(`Feedback: ${turn.feedback}`) : null;
      return element('div', { class: 'toolbar' }, ...[['accepted', 'thumbs-up', 'Helpful'], ['rejected', 'thumbs-down', 'Not helpful']].map(([outcome, symbol, label]) => button(symbol, `${label}: ${item.source.id}`, () => act(async () => {
        const result = await request('feedback', { turn_id: turn.id, knowledge_id: item.id, outcome });
        turn.feedback = outcome; turn.feedback_target = item.id; state.trace = result.trace; await refresh();
      }), { iconOnly: true })));
    };
    const graph = () => {
      const items = state.snapshot?.items ?? [];
      const evidence = new Set(state.turns.at(-1)?.resolution.evidence.map(item => item.id) ?? []);
      const ordered = [...items.filter(item => !evidence.has(item.id)), ...items.filter(item => evidence.has(item.id))].slice(-9);
      const map = element('div', { class: 'reuse-graph', 'aria-label': 'Evidence dependency graph' }, element('img', { class: 'reuse-brain-image', src: '/brain-outline-lateral.svg', alt: '' }));
      const canvas = element('canvas', { 'aria-hidden': 'true' });
      map.append(canvas, element('div', { class: 'reuse-nodes' }, ordered.map(item => element('button', { type: 'button', class: `reuse-node ${evidence.has(item.id) ? 'is-active' : ''}`, 'data-knowledge-id': item.id, 'aria-label': `Inspect ${item.claim.key} ${item.state}`, onclick: () => { state.selected = item.id; render(); } }, element('strong', {}, item.claim.key), element('small', {}, `${item.claim.kind} / ${item.state}`)))));
      const draw = () => {
        if (!map.isConnected) return;
        const bounds = map.getBoundingClientRect();
        canvas.width = Math.max(1, Math.round(bounds.width * devicePixelRatio)); canvas.height = Math.max(1, Math.round(bounds.height * devicePixelRatio));
        const drawing = canvas.getContext('2d'); drawing.scale(devicePixelRatio, devicePixelRatio); drawing.strokeStyle = '#187b87'; drawing.lineWidth = 2;
        for (const item of ordered) for (const dependency of item.claim.dependencies ?? []) {
          const from = [...map.querySelectorAll('[data-knowledge-id]')].find(node => node.dataset.knowledgeId === item.id)?.getBoundingClientRect();
          const to = [...map.querySelectorAll('[data-knowledge-id]')].find(node => node.dataset.knowledgeId === dependency.id)?.getBoundingClientRect();
          if (from && to) { drawing.beginPath(); drawing.moveTo(from.left + from.width / 2 - bounds.left, from.top + from.height / 2 - bounds.top); drawing.lineTo(to.left + to.width / 2 - bounds.left, to.top + to.height / 2 - bounds.top); drawing.stroke(); }
        }
      };
      resize = new ResizeObserver(draw); resize.observe(map); requestAnimationFrame(draw);
      return element('section', { class: 'reuse-section' }, element('h3', {}, 'Evidence dependencies'), map, element('small', {}, `${ordered.length} of ${items.length} observed items`));
    };
    const render = () => {
      resize?.disconnect();
      const title = state.brain === 'support-demo' ? 'E-commerce Returns' : 'Virtual Waiter';
      const latest = state.turns.at(-1);
      const usage = state.total ? state.snapshot?.totals : latest?.usage;
      const candidates = state.snapshot?.items.filter(item => item.state === 'candidate' || item.state === 'unknown') ?? [];
      const selected = state.snapshot?.items.find(item => item.id === state.selected);
      const fields = element('div', { class: 'reuse-context' }, context());
      const chat = element('section', { class: 'reuse-chat', 'aria-label': 'Test conversation' }, element('div', { class: 'reuse-session-bar' }, select('Test identity', [['alice', 'Alice'], ['bob', 'Bob']], state.identity, value => act(async () => { state.identity = value; await newSession(); })), button('message-square-plus', 'New conversation', () => act(newSession), { disabled: !state.session })), fields,
        element('div', { class: 'reuse-messages', 'aria-live': 'polite' }, !state.turns.length && element('div', { class: 'reuse-empty' }, icon('messages-square'), element('h3', {}, 'New conversation'), element('span', { class: 'mono' }, state.session ? `${state.identity} / ${state.session.episode}` : 'Isolated runtime unavailable')),
          state.turns.map(turn => element('article', { class: 'reuse-turn', 'data-decision': turn.resolution.decision, 'data-guidance': turn.guidance.code }, element('p', { class: 'reuse-question' }, turn.message), element('div', { class: 'toolbar' }, badge(outcomes[turn.guidance.code][0], outcomes[turn.guidance.code][1]), element('small', { class: 'mono' }, `${turn.initial.decision} -> ${turn.resolution.decision}`)), element('p', { class: 'reuse-answer' }, answerText(turn)),
            turn.guidance.suggestions && suggestions(turn.guidance.suggestions),
            element('small', {}, `${turn.usage.llm_calls} model calls / ${turn.usage.source_requests} source reads / ${turn.usage.ms} ms`),
            turn.resolution.evidence.length > 0 && element('details', {}, element('summary', {}, `Evidence (${turn.resolution.evidence.length})`), turn.resolution.evidence.map(item => element('div', { class: 'reuse-evidence' }, element('strong', {}, `${item.source.id} / revision ${item.revision}`), element('small', {}, `Valid until ${new Date(item.valid_until * 1000).toISOString()}`), element('code', {}, item.id), feedbackControls(turn, item)))),
            element('details', {}, element('summary', {}, 'Resolution JSON'), element('pre', {}, JSON.stringify(turn.resolution, null, 2)))))),
        state.session?.suggestions && suggestions(state.session.suggestions),
        element('form', { class: 'reuse-composer', onsubmit: event => { event.preventDefault(); act(send); } }, element('textarea', { id: 'reuse-message', 'aria-label': 'Message', rows: 2, maxlength: 4000, disabled: state.busy || !state.session, value: state.draft, placeholder: state.brain === 'support-demo' ? 'Can I return my order?' : 'What drink pairs with Ribeye Steak?', oninput: event => { state.draft = event.target.value; }, onkeydown: event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); act(send); } } }), element('button', { type: 'submit', class: 'primary icon-button', title: 'Send question', 'aria-label': 'Send question', disabled: state.busy || !state.session }, icon('arrow-up'))));
      const changeOptions = state.brain === 'support-demo' ? [['invalidate', 'Invalidate current evidence'], ['short-window', 'Policy: 3-day window'], ['standard-window', 'Policy: 30-day window']] : [['invalidate', 'Invalidate current evidence'], ['unavailable', 'Menu: unavailable'], ['available', 'Menu: available'], ['incomplete', 'Menu: incomplete allergen data']];
      const observer = element('aside', { class: 'reuse-observer', 'aria-label': 'Knowledge reuse inspection' },
        element('section', { class: 'reuse-section' }, element('div', { class: 'toolbar' }, element('h3', {}, 'Measured work'), element('div', { class: 'tabs' }, ...[['This request', false], ['Identity total', true]].map(([label, total]) => element('button', { type: 'button', class: state.total === total ? 'active' : '', onclick: () => { state.total = total; render(); } }, label)))),
          element('div', { class: 'reuse-metrics' }, ...[['llm_calls', 'Model calls'], ['source_requests', 'Source reads'], ['core_resolutions', 'Confirmed resolves'], ['http_requests', 'Brain requests'], ['observations', 'Observations'], ['publications', 'Approvals']].map(([key, label]) => element('div', {}, element('strong', { 'data-metric': key }, usage?.[key] ?? 0), element('small', {}, label)))), element('small', {}, `Resolve attempts: ${usage?.resolution_attempts ?? 0} / unconfirmed: ${usage?.unknown_resolutions ?? 0}`), element('small', {}, `Tokens: ${usage?.input_tokens ?? 0} in / ${usage?.output_tokens ?? 0} out. Provider: none.`), usage?.failures > 0 && element('p', { class: 'reuse-warning' }, `${usage.failures} failed operations / ${usage.unknown_mutations} uncertain mutations`)),
        element('section', { class: 'reuse-section' }, element('div', { class: 'toolbar' }, element('h3', {}, 'Source evidence'), badge('Simulated sources', 'warn')), element('div', { class: 'toolbar' }, button('hard-drive-download', 'Acquire evidence', () => act(() => source('acquire')), { disabled: !state.session }), button('shield-check', 'Approve evidence', () => act(() => source('approve')), { disabled: !state.session || candidates.length === 0 })), element('small', {}, `${candidates.length} pending / source revision ${state.snapshot?.revision ?? 1}`), select('Source change', changeOptions, state.change, value => { state.change = value; }), button('refresh-cw', 'Apply source change', () => act(async () => { if (!window.confirm('Change this simulated source and invalidate its dependent answers?')) return; const result = await request('change-source', { conversation_id: state.session.id, change: state.change, confirm: true }); state.snapshot = result; state.trace = result.trace; state.notice = 'Source changed. Previous dependent answers invalidated.'; }), { disabled: !state.session })),
        graph(), selected && element('section', { class: 'reuse-section' }, element('h3', {}, 'Selected evidence'), element('pre', {}, JSON.stringify(selected, null, 2))),
        element('section', { class: 'reuse-section' }, element('h3', {}, 'Actual operations'), element('ol', { class: 'reuse-trace' }, state.trace.map(event => element('li', {}, element('code', {}, event.kind === 'runtime' ? `Process ${event.operation}` : `${event.method} ${event.path}`), element('small', {}, `${event.status} / ${event.ms} ms${event.complete === false ? ' / incomplete response' : ''}`))))));
      dialog.replaceChildren(element('header', { class: 'demo-header reuse-header' }, element('div', { class: 'demo-brand' }, icon('network'), element('div', {}, element('h2', { id: 'reuse-title' }, title), element('small', {}, 'Neurons / isolated test workspace'))), element('div', { class: 'toolbar' }, button('maximize', 'Toggle fullscreen', () => { if (document.fullscreenElement) document.exitFullscreen().catch(() => {}); else document.documentElement.requestFullscreen().catch(() => {}); }, { iconOnly: true }), button('x', 'Close demo', close, { iconOnly: true }))),
        element('div', { class: 'reuse-toolbar' }, element('div', { class: 'tabs', role: 'tablist', 'aria-label': 'Use case' }, ...[['support-demo', 'E-commerce Returns'], ['waiter-demo', 'Virtual Waiter']].map(([id, label]) => element('button', { type: 'button', role: 'tab', 'aria-selected': state.brain === id, class: state.brain === id ? 'active' : '', disabled: state.busy, onclick: () => act(async () => { state.brain = id; state.change = 'invalidate'; await newSession(); }) }, label))), element('div', { class: 'toolbar' }, button('rotate-cw', 'Restart preserving data', () => act(() => lifecycle('restart')), { iconOnly: true }), button('trash-2', 'Reset selected Brain', () => act(() => lifecycle('reset')), { iconOnly: true }))),
        state.error && element('div', { class: 'notice', role: 'alert' }, state.error), state.notice && element('div', { class: 'notice success', role: 'status' }, state.notice),
        state.session && stepGuide(),
        element('div', { class: 'reuse-layout' }, chat, observer),
        element('footer', { class: 'live-demo-footer' }, element('span', {}, 'Local test identities / simulated sources / no real orders or refunds'), element('div', { class: 'toolbar' }, button('presentation', 'Open guided walkthrough', () => { close(); guided.open(); }), !configuration()?.client_demo && button('list-ordered', 'Open ranking demo', () => { close(); ranking.open(); }))));
      window.lucide?.createIcons();
      if (state.turns.length) { const messages = dialog.querySelector('.reuse-messages'); messages.scrollTop = messages.scrollHeight; }
    };
    dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    document.body.append(dialog); dialog.showModal(); render();
    if (configuration()?.reuse_available) await act(newSession);
  } };
}
const USE_CASES = {
  'support-demo': {
    id: 'support-demo',
    label: 'E-commerce & Support',
    welcome: 'Ask the support Brain',
    placeholder: 'Ask about slow synchronization...',
    setupDesc: 'Load a small support dataset into this isolated E-commerce & Support Brain Server. The setup writes nothing to Support Lab.',
    preview: [
      ['issue:slow-sync', 'Application sync is slow'],
      ['solution:restart-app', 'Restart the application'],
      ['solution:rebuild-cache', 'Rebuild cache from the service'],
      ['environment:offline', 'No network connection'],
    ],
    prompts: [
      'Synchronization is slow. What can I try?',
      "I'm offline. Can I rebuild the cache?",
      'Which option should I try first?',
    ],
  },
  'waiter-demo': {
    id: 'waiter-demo',
    label: 'Virtual Waiter',
    welcome: 'Ask the Virtual Waiter Brain',
    placeholder: 'Ask what drink pairs with the Ribeye Steak or mention a dairy allergy...',
    setupDesc: 'Load restaurant dishes, sommelier drink pairings, and an allergen rule into this dedicated Virtual Waiter Brain Server.',
    preview: [
      ['dish:ribeye-steak', 'Ribeye Steak'],
      ['drink:flat-white', 'Flat White Coffee (contains dairy)'],
      ['drink:malbec', 'Malbec Reserve'],
      ['drink:oat-latte', 'Oat Milk Latte (dairy-free)'],
      ['allergen:dairy', 'Dairy allergy'],
    ],
    prompts: [
      'What drink pairs best with the Ribeye Steak?',
      'I have a dairy allergy. What drink do you recommend with the Ribeye Steak?',
      'Which pairing should I order with the steak?',
    ],
  },
};

export function createLiveDemo({ element, icon, api, guided, configuration = () => ({ available: true }) }) {
  let active;
  return { async open() {
    if (active) return;
    const opener = document.activeElement;
    const dialog = element('dialog', { class: 'demo-dialog live-demo-dialog', 'aria-labelledby': 'live-demo-title' });
    active = dialog;
    const state = { brainId: 'support-demo', brain: null, conversation: null, turns: [], events: [], flowIndex: -1, flowPlaying: false, selectedNeuron: null, draft: '', busy: false, error: '', latest: null };
    let ownFullscreen = false;
    let fullscreenButton;
    let flowTimer;
    let stopBrainMap = () => {};
    const button = (symbol, label, action, className = '') => element('button', { type: 'button', title: label, 'aria-label': label, class: className, disabled: state.busy, onclick: action }, icon(symbol), label);
    const updateFullscreenButton = () => {
      if (!fullscreenButton) return;
      const isFullscreen = document.fullscreenElement === document.documentElement;
      const label = isFullscreen ? 'Exit fullscreen' : 'Enter fullscreen';
      fullscreenButton.setAttribute('aria-label', label);
      fullscreenButton.title = label;
      fullscreenButton.replaceChildren(icon(isFullscreen ? 'minimize' : 'maximize'));
      window.lucide?.createIcons();
    };
    const fullscreenChanged = () => updateFullscreenButton();
    const fullscreen = async () => {
      try {
        if (document.fullscreenElement) { await document.exitFullscreen(); ownFullscreen = false; }
        else { await document.documentElement.requestFullscreen(); ownFullscreen = true; }
      } catch { state.error = 'Fullscreen is unavailable in this browser.'; render(); }
    };
    const close = () => {
      stopFlow(); stopBrainMap();
      document.removeEventListener('fullscreenchange', fullscreenChanged);
      if (ownFullscreen && document.fullscreenElement) document.exitFullscreen().catch(() => {});
      dialog.close(); dialog.remove(); active = null; if (opener?.isConnected) opener.focus();
    };
    function stopFlow() {
      clearInterval(flowTimer);
      flowTimer = null;
      state.flowPlaying = false;
    }
    function beginFlow(events) {
      stopFlow();
      state.events = events;
      state.flowIndex = events.length ? 0 : -1;
      if (events.length < 2) return;
      state.flowPlaying = true;
      flowTimer = setInterval(() => {
        if (state.flowIndex >= state.events.length - 1) stopFlow();
        else state.flowIndex += 1;
        render();
      }, 700);
    }
    function replayFlow() {
      if (!state.events.length) return;
      if (state.flowPlaying) { stopFlow(); render(); return; }
      state.flowIndex = 0;
      state.flowPlaying = true;
      flowTimer = setInterval(() => {
        if (state.flowIndex >= state.events.length - 1) stopFlow();
        else state.flowIndex += 1;
        render();
      }, 700);
      render();
    }
    function selectFlowEvent(index) {
      stopFlow();
      state.flowIndex = index;
      render();
    }
    const request = async (path, body) => {
      const response = await api(path, body);
      return response;
    };
    const act = async action => {
      if (state.busy) return;
      state.busy = true; state.error = ''; render();
      try { await action(); } catch (error) { state.error = error.message; if (error.trace) state.events = error.trace.map(item => ({ ...item, group: 'Failed interaction' })); }
      finally { state.busy = false; render(); }
    };
    const snapshot = async () => {
      state.brain = await request(`/api/demo/state?brain_id=${encodeURIComponent(state.brainId)}`);
    };
    const newConversation = async ({ preserveFlow = false } = {}) => {
      if (!preserveFlow) {
        stopFlow();
        state.events = [];
        state.flowIndex = -1;
      }
      state.conversation = await request('/api/demo/conversations', { brain_id: state.brainId });
      state.turns = [];
      state.latest = null;
      state.draft = '';
      await snapshot();
    };
    const selectBrainServer = async id => {
      if (state.brainId === id) return;
      stopFlow();
      state.brainId = id;
      state.selectedNeuron = null;
      state.events = [];
      state.flowIndex = -1;
      state.turns = [];
      state.latest = null;
      state.draft = '';
      await snapshot();
      if (state.brain.ready) await newConversation({ preserveFlow: true });
    };
    const setup = async () => {
      const result = await request('/api/demo/setup', { brain_id: state.brainId });
      beginFlow(result.trace.map(item => ({ ...item, group: 'Brain setup' })));
      state.brain = result.state;
      await newConversation({ preserveFlow: true });
    };
    const send = async value => {
      const message = (value ?? state.draft).trim();
      if (!message || !state.conversation || pending()) return;
      state.draft = '';
      const turn = await request('/api/demo/chat', { conversation_id: state.conversation.id, message });
      state.turns.push(turn);
      state.latest = turn;
      beginFlow([{ kind: 'customer', operation: 'Question submitted', group: 'Question', status: 'ok', ms: 0 }, ...turn.trace.map(item => ({ ...item, group: 'Question' }))]);
      await snapshot();
    };
    const pending = () => state.turns.find(turn => turn.status === 'answered' && !turn.feedback);
    const feedback = async (turn, outcome) => {
      const updated = await request('/api/demo/feedback', { turn_id: turn.id, outcome });
      state.turns[state.turns.findIndex(item => item.id === turn.id)] = updated;
      state.latest = updated;
      beginFlow([{ kind: 'customer', operation: `Feedback: ${outcome}`, group: 'Feedback', status: 'ok', ms: 0 }, ...(updated.feedback_trace ?? []).map(item => ({ ...item, group: 'Feedback' }))]);
      await snapshot();
    };
    const reset = async () => {
      if (!window.confirm('Restart the isolated demo Brain? Its demo data, episodes, and learned weights will be discarded. Support Lab is not affected.')) return;
      const result = await request('/api/demo/reset', { confirm: true, brain_id: state.brainId });
      state.brain = result;
      beginFlow(result.trace.map(item => ({ ...item, group: 'New empty Brain' })));
      state.latest = null;
      await newConversation({ preserveFlow: true });
    };
    const displayPath = path => path.split('/').map(segment => {
      try { return decodeURIComponent(segment).replaceAll('/', '%2F'); } catch { return segment; }
    }).join('/');
    const traceLabel = event => event.kind === 'anthropic'
      ? `Anthropic / ${event.operation}`
      : event.kind === 'customer' ? `Customer / ${event.operation}` : `${event.method} ${displayPath(event.path)}`;
    const traceComponent = event => event.kind === 'customer' ? 'customer' : event.kind === 'anthropic' ? 'llm' : event.path?.includes('/admin/') ? 'admin' : 'brain';
    const flowNode = (id, name, role, symbol, current) => element('div', { class: `live-flow-node ${current === id ? 'is-current' : ''}`, 'data-live-component': id }, icon(symbol), element('strong', {}, name), element('small', {}, role));

    const brainNodePositions = {
      'issue:slow-sync': [18, 48], 'solution:restart-app': [50, 19], 'solution:rebuild-cache': [50, 68],
      'environment:offline': [82, 68], 'constraint:environment': [82, 18], 'signal:accepted': [18, 87], 'signal:rejected': [82, 87],
      'dish:ribeye-steak': [18, 48], 'drink:flat-white': [50, 68], 'drink:malbec': [50, 19], 'drink:oat-latte': [50, 44],
      'allergen:dairy': [82, 68], 'constraint:allergens': [82, 18],
    };
    const positionFor = (neuron, index) => brainNodePositions[neuron.id] ?? [[16, 24], [44, 45], [80, 78]][index % 3];
    const neuronLabel = neuron => neuron.props.name ?? ({ 'constraint:environment': 'Offline constraint', 'constraint:allergens': 'Allergen safety rule', 'signal:accepted': 'Accepted feedback signal', 'signal:rejected': 'Rejected feedback signal' }[neuron.id] ?? neuron.id.split(':').slice(1).join(':').replaceAll('-', ' '));
    const mapNeuronLabel = neuron => ({ 'issue:slow-sync': 'Slow sync', 'solution:restart-app': 'Restart app', 'solution:rebuild-cache': 'Rebuild cache', 'environment:offline': 'Offline', 'constraint:environment': 'Offline rule', 'signal:accepted': 'Accept signal', 'signal:rejected': 'Reject signal', 'dish:ribeye-steak': 'Ribeye Steak', 'drink:flat-white': 'Flat White', 'drink:malbec': 'Malbec', 'drink:oat-latte': 'Oat Latte', 'allergen:dairy': 'Dairy allergy', 'constraint:allergens': 'Allergen rule' }[neuron.id] ?? neuronLabel(neuron));

    function neuronsForFlowEvent(event) {
      if (!event) return [];
      const roles = state.latest?.activity?.roles ?? {};
      if (event.kind === 'anthropic' && event.operation === 'Interpret question') return Object.entries(roles).filter(([, values]) => values.includes('question topic') || values.includes('explicit context')).map(([id]) => id);
      if (event.kind === 'anthropic' && event.operation === 'Compose grounded answer') return Object.entries(roles).filter(([, values]) => values.includes('question topic') || values.includes('selected candidate') || values.includes('explicit context')).map(([id]) => id);
      const factMatch = event.path?.match(/\/admin\/facts\/([^/]+)/);
      if (factMatch) {
        try { return [decodeURIComponent(factMatch[1])]; } catch { return []; }
      }
      if (event.path?.endsWith('/suggest')) return Object.entries(roles).filter(([, values]) => values.includes('ranked candidate') || values.includes('vetoed candidate') || values.includes('applied constraint')).map(([id]) => id);
      if (event.group === 'Feedback') return Object.entries(roles).filter(([, values]) => values.includes('learning signal')).map(([id]) => id);
      if (event.path?.endsWith('/record')) return Object.entries(roles).filter(([, values]) => values.includes('question topic') || values.includes('explicit context')).map(([id]) => id);
      return [];
    }

    function drawBrainConnections(map, canvas, graph) {
      const bounds = map.getBoundingClientRect();
      const ratio = window.devicePixelRatio || 1;
      canvas.width = Math.round(bounds.width * ratio);
      canvas.height = Math.round(bounds.height * ratio);
      const context = canvas.getContext('2d');
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      context.clearRect(0, 0, bounds.width, bounds.height);
      const positions = new Map(graph.neurons.map((neuron, index) => [neuron.id, positionFor(neuron, index)]));
      for (const edge of graph.synapses) {
        const source = positions.get(edge.src);
        const target = positions.get(edge.dst);
        if (!source || !target) continue;
        const incompatible = edge.rel === 'incompatible_with' || edge.rel === 'has_allergen';
        context.beginPath();
        context.moveTo(bounds.width * source[0] / 100, bounds.height * source[1] / 100);
        context.lineTo(bounds.width * target[0] / 100, bounds.height * target[1] / 100);
        context.strokeStyle = incompatible ? '#a63737' : '#4c8c72';
        context.globalAlpha = incompatible ? 0.75 : 0.5;
        context.lineWidth = incompatible ? 2 : 1.5;
        context.setLineDash(incompatible ? [4, 4] : []);
        context.stroke();
      }
      context.globalAlpha = 1;
      context.setLineDash([]);
    }

    function renderTrace() {
      const events = state.events.slice(-10).reverse();
      return events.length ? element('ol', { class: 'live-trace' }, events.map(event => element('li', { class: event.status === 'error' || event.status >= 400 ? 'is-error' : '' },
        element('span', { class: 'live-trace-dot' }), element('div', {}, element('strong', { title: event.path ?? traceLabel(event) }, traceLabel(event)), element('small', {}, `${event.group ? `${event.group} / ` : ''}${event.status === 'ok' ? 'OK' : event.status || 'pending'} / ${event.ms} ms${event.usage ? ` / ${event.usage.input_tokens} in, ${event.usage.output_tokens} out` : ''}`)))))
        : element('p', { class: 'live-muted' }, 'No interaction requests yet.');
    }

    function renderGraph() {
      const graph = state.brain?.graph;
      if (!graph?.neurons.length) return element('div', { class: 'live-empty-graph' }, icon('network'), element('strong', {}, 'An empty Brain'), element('span', {}, '0 Neurons / 0 FACT links'));
      const activity = state.brain.activity;
      const active = new Set(state.latest ? activity.active_ids : []);
      const flowing = new Set(neuronsForFlowEvent(state.events[state.flowIndex]));
      const map = element('div', { class: 'live-brain-map', 'aria-label': 'Interactive Neurons graph' },
        element('img', { class: 'live-brain-backdrop', src: '/brain-outline-lateral.svg', alt: '', 'aria-hidden': 'true' }),
        element('canvas', { class: 'live-brain-connections', role: 'img', 'aria-label': 'FACT connections between Neurons' }),
        graph.neurons.map((neuron, index) => {
          const [x, y] = positionFor(neuron, index);
          const count = activity.usage[neuron.id] ?? 0;
          const isActive = active.has(neuron.id);
          const isFlowing = flowing.has(neuron.id);
          const symbol = neuron.type === 'issue' ? 'circle-dot' : neuron.type === 'solution' ? 'wrench' : neuron.type === 'environment' ? 'wifi-off' : neuron.type === 'signal' ? 'git-branch' : 'shield-check';
          const label = mapNeuronLabel(neuron);
          return element('button', { type: 'button', class: `live-neuron live-map-node ${isActive ? 'is-active' : ''} ${isFlowing ? 'is-flowing' : ''} ${state.selectedNeuron === neuron.id ? 'is-selected' : ''}`, 'data-neuron': neuron.id, 'data-position': index, 'data-used-count': count, 'aria-pressed': state.selectedNeuron === neuron.id, 'aria-label': `Inspect ${label}; ${isActive ? 'active now' : 'not active now'}; used ${count} times`, onclick: () => { state.selectedNeuron = neuron.id; render(); } },
            element('span', { class: 'live-neuron-dot' }, icon(symbol)), element('span', { class: 'live-map-node-name' }, label), element('small', { class: 'live-map-node-state' }, isFlowing ? 'In this step' : isActive ? 'Active now' : count ? 'Used before' : 'Ready'), element('span', { class: 'live-map-node-count', 'aria-label': `Used ${count} times` }, String(count)),
          );
        }));
      const canvas = map.querySelector('canvas');
      const observer = new ResizeObserver(() => drawBrainConnections(map, canvas, graph));
      observer.observe(map);
      stopBrainMap = () => observer.disconnect();
      requestAnimationFrame(() => drawBrainConnections(map, canvas, graph));
      const selected = graph.neurons.find(neuron => neuron.id === state.selectedNeuron);
      const useHistory = selected ? activity.history[selected.id] ?? [] : [];
      return element('div', { class: 'live-brain-panel' }, map,
        selected && element('section', { class: 'live-neuron-inspector', 'aria-label': 'Neuron usage details' },
          element('div', { class: 'live-neuron-inspector-heading' }, element('div', {}, element('span', { class: 'eyebrow' }, `${selected.type} / NEURON`), element('h4', {}, neuronLabel(selected))), element('button', { type: 'button', class: 'icon-button', title: 'Close Neuron details', 'aria-label': 'Close Neuron details', onclick: () => { state.selectedNeuron = null; render(); } }, icon('x'))),
          element('code', {}, selected.id),
          element('div', { class: 'live-neuron-usage' }, element('strong', {}, String(useHistory.length)), element('span', {}, `interaction${useHistory.length === 1 ? '' : 's'} in this demo`), element('span', { class: `badge ${active.has(selected.id) ? '' : 'warn'}` }, active.has(selected.id) ? 'Active now' : 'Not active now')),
          useHistory.length ? element('ol', { class: 'live-neuron-history' }, useHistory.slice().reverse().map(entry => element('li', {}, element('strong', {}, entry.message), element('small', {}, entry.roles.join(' / ')), element('code', {}, `Conversation ${entry.conversation_id.slice(0, 8)}`)))) : element('p', { class: 'live-muted' }, 'This Neuron has not participated in a question yet.')));
    }

    function renderFlow() {
      const selectedEvent = state.events[state.flowIndex];
      return element('section', { class: 'live-flow-player', 'aria-label': 'Interaction flow replay' },
        element('div', { class: 'live-section-title' }, icon('workflow'), element('h4', {}, 'Interaction flow'), element('span', { class: 'live-flow-step' }, selectedEvent ? `${state.flowIndex + 1} / ${state.events.length}` : 'No activity')),
        element('div', { class: 'live-flow-controls' },
          element('button', { type: 'button', class: 'icon-button', title: state.flowPlaying ? 'Pause flow' : 'Replay flow', 'aria-label': state.flowPlaying ? 'Pause flow' : 'Replay flow', disabled: !state.events.length, onclick: replayFlow }, icon(state.flowPlaying ? 'pause' : 'play')),
          selectedEvent && element('span', {}, traceLabel(selectedEvent)),
          selectedEvent && element('small', {}, `${selectedEvent.group ?? 'Interaction'} / ${selectedEvent.status === 'ok' ? 'OK' : selectedEvent.status || 'pending'} / ${selectedEvent.ms} ms`)),
        selectedEvent?.path && element('details', { class: 'live-flow-raw' }, element('summary', {}, 'Raw encoded request path'), element('code', {}, selectedEvent.path)),
        state.events.length > 0 && element('ol', { class: 'live-flow-events' }, state.events.map((event, index) => element('li', {}, element('button', { type: 'button', class: index === state.flowIndex ? 'is-current' : '', 'aria-current': index === state.flowIndex ? 'step' : null, onclick: () => selectFlowEvent(index), title: event.path ?? traceLabel(event) }, element('span', {}, String(index + 1)), element('strong', {}, traceLabel(event)), element('small', {}, `${event.status === 'ok' ? 'OK' : event.status || 'pending'} / ${event.ms} ms`))))));
    }

    function renderTurn(turn) {
      const feedbackControls = turn.status === 'answered' && !turn.feedback
        ? element('div', { class: 'live-feedback' }, element('span', {}, 'Was this useful?'),
          button('thumbs-up', 'Helpful', () => act(() => feedback(turn, 'accepted'))),
          button('thumbs-down', 'Not helpful', () => act(() => feedback(turn, 'rejected'))),
          button('skip-forward', 'Continue without rating', () => act(() => feedback(turn, 'lapsed'))))
        : turn.feedback && element('span', { class: 'badge' }, `Feedback: ${turn.feedback}`);
      return element('article', { class: `live-turn ${turn.status === 'error' ? 'is-error' : ''}` },
        element('div', { class: 'live-speaker' }, icon('user-round'), 'YOU'), element('p', { class: 'live-question' }, turn.message),
        element('div', { class: 'live-speaker' }, icon('network'), 'NEURONS', element('span', { class: 'badge' }, turn.status.replaceAll('_', ' '))),
        element('p', { class: 'live-answer' }, turn.answer),
        turn.evidence.length > 0 && element('details', { class: 'live-citations' }, element('summary', {}, `Evidence / ${turn.evidence.length} Neurons`), turn.evidence.map(fact => element('details', {}, element('summary', {}, fact.props.name ?? fact.id), element('pre', {}, JSON.stringify(fact, null, 2))))),
        turn.suggestion && element('details', { class: 'live-citations' }, element('summary', {}, 'Brain ranking and constraints'),
          turn.suggestion.ranked.map(item => element('div', { class: 'live-ranked' }, element('code', {}, item.item), element('span', {}, `prior ${item.prior.toFixed(2)} / learned ${item.learned.toFixed(2)} / score ${item.score.toFixed(2)}`))),
          turn.suggestion.vetoed.map(item => element('p', { class: 'live-veto' }, `${item.item}: ${item.reason}`))),
        turn.learned?.length > 0 && element('p', { class: 'live-learning' }, `Learned: ${turn.learned.map(item => `${item.src} -> ${item.dst} ${item.delta > 0 ? '+' : ''}${item.delta}`).join(', ')}`),
        feedbackControls);
    }

    function render() {
      if (!dialog.isConnected) return;
      stopBrainMap();
      const configured = configuration()?.available ?? false;
      const useCase = USE_CASES[state.brainId] ?? USE_CASES['support-demo'];
      const graph = state.brain?.graph;
      const currentEvent = state.events[state.flowIndex];
      const current = currentEvent ? traceComponent(currentEvent) : '';
      const learnedEdges = state.brain?.status?.stats?.learned?.edges ?? 0;
      const conversationBody = !state.brain?.ready
        ? element('div', { class: 'live-setup' }, icon('network'), element('p', { class: 'eyebrow' }, 'INTERACTIVE DEMO / ISOLATED BRAIN'), element('h3', {}, 'Start with an empty Brain.'), element('p', {}, useCase.setupDesc), element('div', { class: 'live-preview-data' }, useCase.preview.map(([id, name]) => element('div', {}, element('code', {}, id), element('span', {}, name)))), button('database', 'Set up sample knowledge', () => act(setup), 'primary'))
        : element('div', { class: 'live-messages', 'aria-live': 'polite' }, state.turns.length ? state.turns.map(renderTurn) : element('div', { class: 'live-welcome' }, icon('messages-square'), element('h3', {}, useCase.welcome), element('p', {}, 'Try a question in your own words.'), element('div', { class: 'live-prompts' }, useCase.prompts.map(text => element('button', { type: 'button', disabled: state.busy || !!pending(), onclick: () => act(() => send(text)) }, text)))));
      const conversation = element('section', { class: 'live-chat-pane', 'aria-label': 'Interactive chatbot' },
        element('div', { class: 'live-pane-heading' }, element('div', {}, element('span', { class: 'eyebrow' }, 'NEURONS / CLIENT DEMO'), element('h3', {}, 'Live conversation')), element('div', { class: 'toolbar' },
          Object.values(USE_CASES).map(item => element('button', { type: 'button', class: state.brainId === item.id ? 'selected' : '', 'aria-pressed': state.brainId === item.id, disabled: state.busy, onclick: () => act(() => selectBrainServer(item.id)) }, icon('server'), `Brain: ${item.label}`)),
          state.brain?.ready && button('square-pen', 'New conversation', () => act(newConversation)), state.brain?.ready && button('rotate-ccw', 'Restart isolated Brain', () => act(reset)))),
        state.error && element('div', { class: 'live-error', role: 'alert' }, state.error),
        !configured && element('div', { class: 'live-error', role: 'status' }, 'Live chat needs ANTHROPIC_API_KEY in the console environment. The isolated Brain can still be inspected.'),
        configured && !configuration()?.workspace_id_configured && element('div', { class: 'live-error', role: 'status' }, 'ANTHROPIC_WORKSPACE_ID is not configured. Anthropic may require it for this API key.'),
        conversationBody,
        state.brain?.ready && element('form', { class: 'live-composer', onsubmit: event => { event.preventDefault(); act(() => send()); } },
          element('label', { for: 'live-message' }, 'Ask a question'), element('textarea', { id: 'live-message', maxlength: 4000, value: state.draft, placeholder: useCase.placeholder, disabled: state.busy || !!pending() || !configured, oninput: event => { state.draft = event.target.value; }, onkeydown: event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); act(() => send()); } } }),
          element('div', { class: 'live-composer-foot' }, element('small', {}, state.busy ? 'Waiting for the real Brain and Anthropic response...' : pending() ? 'Give feedback or continue without rating to ask a follow-up.' : `Sample knowledge / ${graph?.neurons.length ?? 0} Neurons`), element('button', { type: 'submit', class: 'primary', disabled: state.busy || !!pending() || !state.draft.trim(), 'aria-label': 'Send question' }, icon('arrow-up')))));
      const observer = element('aside', { class: 'live-observer', 'aria-label': 'Live system observability' },
        element('div', { class: 'live-pane-heading' }, element('div', {}, element('span', { class: 'eyebrow' }, 'LIVE OBSERVABILITY'), element('h3', {}, 'System activity')), button('presentation', 'Open guided walkthrough', () => { close(); guided.open(); }, 'icon-button')),
        state.brain && element('div', { class: 'live-metrics' }, element('div', {}, element('strong', {}, graph?.neurons.length ?? 0), element('small', {}, 'Neurons')), element('div', {}, element('strong', {}, graph?.synapses.length ?? 0), element('small', {}, 'FACT links')), element('div', {}, element('strong', {}, learnedEdges), element('small', {}, 'Learned links')), element('div', {}, element('strong', {}, state.brain.status?.open_episodes ?? 0), element('small', {}, 'Open episodes'))),
        renderFlow(),
        element('section', { class: 'live-observation-section live-brain-observation' }, element('div', { class: 'live-section-title' }, icon('network'), element('h4', {}, 'Brain Neurons / recent use')), renderGraph()),
        element('section', { class: 'live-architecture', 'aria-label': 'Architecture flow' }, element('div', { class: 'live-section-title' }, icon('workflow'), element('h4', {}, 'Architecture flow')),
          element('div', { class: 'live-flow-grid' }, flowNode('customer', 'Customer', 'typed question / feedback', 'user-round', current), element('span', { class: `live-flow-link ${current === 'customer' ? 'is-current' : ''}` }, icon('arrow-down')), flowNode('application', 'Neurons application', 'orchestrates each request', 'workflow', current),
            element('div', { class: 'live-flow-branches' }, flowNode('admin', 'Admin API', 'setup / declarations', 'settings-2', current), flowNode('llm', 'Anthropic', 'interprets / composes', 'sparkles', current), flowNode('brain', 'Brain Server', 'facts / ranking / learning', 'network', current)),
            element('span', { class: 'live-storage-note' }, 'Persistent Brain data / same isolated server'))),
        element('section', { class: 'live-observation-section' }, element('div', { class: 'live-section-title' }, icon('activity'), element('h4', {}, 'Actual requests')), renderTrace()),
        graph?.constraints.length > 0 && element('section', { class: 'live-observation-section' }, element('div', { class: 'live-section-title' }, icon('shield-check'), element('h4', {}, 'Constraints')), graph.constraints.map(rule => element('p', { class: 'live-rule' }, `${rule.id} / ${rule.shape} / ${rule.enforced ? 'enforced' : 'not enforced'}`))),
        graph?.signals.length > 0 && element('section', { class: 'live-observation-section' }, element('div', { class: 'live-section-title' }, icon('git-branch'), element('h4', {}, 'Learning signals')), graph.signals.map(signal => element('p', { class: 'live-rule' }, `${signal.id} / ${signal.on} / ${signal.delta > 0 ? '+' : ''}${signal.delta}`))),
        state.brain?.trace?.length > 0 && element('details', { class: 'live-snapshot-trace' }, element('summary', {}, `Brain status refresh / ${state.brain.trace.length} calls`), state.brain.trace.map(event => element('code', {}, `${event.method} ${event.path} / ${event.status} / ${event.ms} ms`))));
      fullscreenButton = element('button', { type: 'button', class: 'icon-button', title: 'Enter fullscreen', 'aria-label': 'Enter fullscreen', onclick: fullscreen }, icon('maximize'));
      updateFullscreenButton();
      dialog.replaceChildren(element('header', { class: 'demo-header live-demo-header' }, element('div', { class: 'demo-brand' }, icon('network'), element('div', {}, element('h2', { id: 'live-demo-title' }, 'Neurons'), element('p', {}, 'Ask. Observe. Reuse.'))), element('div', { class: 'toolbar' }, element('span', { class: 'badge' }, `Live / ${state.brain?.brain ?? 'starting'}${state.brain?.base_url ? ` @ ${new URL(state.brain.base_url).port}` : ''}`), fullscreenButton, button('x', 'Close demo', close))),
        element('div', { class: 'live-demo-layout' }, conversation, observer),
        element('footer', { class: 'live-demo-footer' }, element('span', {}, 'Brain knowledge and learning stay visible; Anthropic only interprets and phrases answers.'), element('span', {}, 'Restart affects this isolated demo Brain only.')));
      window.lucide?.createIcons();
      const messages = dialog.querySelector('.live-messages');
      if (messages && state.turns.length) messages.scrollTop = messages.scrollHeight;
      dialog.querySelector('#live-message')?.focus({ preventScroll: true });
    }

    dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    document.body.append(dialog);
    document.addEventListener('fullscreenchange', fullscreenChanged);
    dialog.showModal();
    render();
    try {
      await snapshot();
      if (state.brain.ready) await newConversation();
      render();
    } catch (error) {
      state.error = error.message;
      render();
    }
  } };
}
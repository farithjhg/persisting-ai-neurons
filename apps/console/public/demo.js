export const chapters = [
  { id: 'architecture', label: 'Architecture' }, { id: 'setup', label: 'Setup' },
  { id: 'use', label: 'First use' }, { id: 'context', label: 'Context' },
  { id: 'learn', label: 'Learning' }, { id: 'reuse', label: 'Reuse' },
];

export const scenes = [
  { chapter: 'architecture', title: 'Meet Neurons', seconds: 8, before: 'architecture', after: 'architecture', focus: 'brain', caption: 'One Brain Server. Connected Neurons. Your application brings the request; the Brain supplies structured decisions and retained learning.' },
  { chapter: 'architecture', title: 'Separate responsibilities', seconds: 7, before: 'architecture', after: 'architecture', focus: 'application', caption: 'The application interprets language and presents answers. An optional LLM stays outside the Brain; this recorded scenario makes no model calls.' },
  { chapter: 'setup', title: 'Give the Brain a topic', seconds: 8, before: 'architecture', after: 'neurons', from: 'admin', to: 'brain', auth: 'Admin token', focus: 'knowledge', caption: 'Topic: support for slow synchronization. Admin HTTP requests create four Neurons: the issue, two solutions, and offline context.' },
  { chapter: 'setup', title: 'Connect the Neurons', seconds: 7, before: 'neurons', after: 'connections', from: 'admin', to: 'brain', auth: 'Admin token', focus: 'knowledge', caption: 'Three FACT connections encode two possible solutions and the fact that rebuilding cloud cache is incompatible with being offline.' },
  { chapter: 'setup', title: 'Declare the rules of learning', seconds: 8, before: 'connections', after: 'knowledge', from: 'admin', to: 'brain', auth: 'Admin token', focus: 'rules', caption: 'Two more Neurons declare an offline constraint and an accepted-feedback signal. The signal adds +0.20 when an accepted suggestion is learned on closure.' },
  { chapter: 'setup', title: 'Ready for more than one conversation', seconds: 6, before: 'knowledge', after: 'knowledge', from: 'brain', to: 'storage', focus: 'storage', caption: 'Knowledge lives in the Brain, separate from a chat transcript. The diagram shows internal persistence conceptually; the HTTP evidence shows the successful setup.' },
  { chapter: 'use', title: 'A customer needs help', seconds: 6, before: 'knowledge', after: 'knowledge', from: 'customer', to: 'application', focus: 'application', chat: 'question', caption: 'The customer asks about slow synchronization. The application maps the request to the existing issue Neuron instead of asking the Brain to understand free text.' },
  { chapter: 'use', title: 'Open an episode', seconds: 6, before: 'knowledge', after: 'request', from: 'application', to: 'brain', auth: 'Brain token', focus: 'episodes', chat: 'question', caption: 'An authenticated HTTP request opens a new episode. This interaction now has its own identity, context, records, suggestions, and outcomes.' },
  { chapter: 'use', title: 'Activate the issue Neuron', seconds: 6, before: 'request', after: 'episode', from: 'application', to: 'brain', auth: 'Brain token', focus: 'episodes', chat: 'question', caption: 'The application records issue:sync. Highlighted Neurons indicate the entities involved in this walkthrough, not biological firing or an engine activation log.' },
  { chapter: 'use', title: 'Evaluate the connected solutions', seconds: 8, before: 'episode', after: 'ranking', from: 'application', to: 'brain', auth: 'Brain token', focus: 'rules', chat: 'question', caption: 'The application supplies two candidates: restart at 0.50 and cloud-cache rebuild at 0.60. With no learned contribution yet, rebuild ranks first.' },
  { chapter: 'use', title: 'Return a decision, not generated prose', seconds: 6, before: 'ranking', after: 'ranking', from: 'brain', to: 'application', auth: 'HTTP 200 / JSON', focus: 'application', chat: 'question', caption: 'The Brain returns the ranked candidates and score breakdown. The application, not the Brain, turns that structured result into the message shown to the customer.' },
  { chapter: 'use', title: 'The first suggestion reaches the customer', seconds: 6, before: 'ranking', after: 'ranking', from: 'application', to: 'customer', focus: 'customer', chat: 'initial-answer', caption: 'The scripted application suggests rebuilding cloud cache. This is the first result, before offline context or any outcome has been recorded.' },
  { chapter: 'context', title: 'The situation changes', seconds: 6, before: 'ranking', after: 'ranking', from: 'customer', to: 'application', focus: 'application', chat: 'offline', caption: 'The customer says they are offline. New context needs to become a structured episode record; a sentence in the chat is not enough by itself.' },
  { chapter: 'context', title: 'The constraint Neuron matters now', seconds: 8, before: 'ranking', after: 'constraint', from: 'application', to: 'brain', auth: 'Brain token', focus: 'rules', chat: 'offline', caption: 'The application records offline context and requests another suggestion. The supported constraint follows the blocked_by connection and excludes cloud-cache rebuild.' },
  { chapter: 'context', title: 'A veto beats a higher prior', seconds: 7, before: 'constraint', after: 'constraint', from: 'brain', to: 'application', auth: 'HTTP 200 / JSON', focus: 'rules', chat: 'offline', caption: 'The response contains the veto and its reason. Restart remains eligible at 0.50. The higher 0.60 prior cannot override this evaluated constraint.' },
  { chapter: 'context', title: 'A context-appropriate response', seconds: 6, before: 'constraint', after: 'constraint', from: 'application', to: 'customer', focus: 'customer', chat: 'safe-answer', caption: 'The application now suggests restarting the app. No external action was executed; these messages illustrate how a client can present recorded Brain results.' },
  { chapter: 'learn', title: 'Ask for an explicit outcome', seconds: 6, before: 'constraint', after: 'constraint', from: 'customer', to: 'application', focus: 'application', chat: 'accepted', caption: 'The customer accepts the suggestion. Acceptance is explicit feedback, not proof that the underlying problem was solved.' },
  { chapter: 'learn', title: 'Record feedback before learning', seconds: 7, before: 'constraint', after: 'feedback', from: 'application', to: 'brain', auth: 'Brain token', focus: 'episodes', chat: 'accepted', caption: 'The accepted outcome is attached to the restart suggestion. The episode is still open. No learned weight has changed yet.' },
  { chapter: 'learn', title: 'Close the episode. Strengthen the connection.', seconds: 9, before: 'feedback', after: 'learning', from: 'application', to: 'brain', auth: 'Brain token', focus: 'learning', chat: 'accepted', caption: 'Closure applies the declared signal: +0.20 to the learned issue-to-restart connection. Original FACT Neurons and their initial relationship weights stay unchanged.' },
  { chapter: 'learn', title: 'Keep the outcome beyond the chat', seconds: 6, before: 'learning', after: 'learning', from: 'brain', to: 'storage', focus: 'storage', chat: 'accepted', caption: 'The closed episode and learned connection belong to the Brain. This is a graph-weight update, not LLM training or a rewritten knowledge fact.' },
  { chapter: 'reuse', title: 'A fresh conversation. The same Brain.', seconds: 7, before: 'learning', after: 'learning', from: 'customer', to: 'application', focus: 'application', chat: 'new-question', caption: 'The conversation starts over without the earlier transcript or offline context. The same Brain still has its six FACT Neurons and learned connection.' },
  { chapter: 'reuse', title: 'Reuse the Neurons and retained learning', seconds: 9, before: 'learning', after: 'new-session', from: 'application', to: 'brain', auth: 'Brain token', focus: 'learning', chat: 'new-question', caption: 'A fresh episode receives the same issue and initial candidate scores. Both options are eligible; the retained +0.20 now makes restart score 0.70.' },
  { chapter: 'reuse', title: 'A different ranking, with evidence', seconds: 7, before: 'new-session', after: 'new-session', from: 'brain', to: 'application', auth: 'HTTP 200 / JSON', focus: 'application', chat: 'new-question', caption: 'Restart now outranks cloud-cache rebuild, 0.70 to 0.60, without resubmitting the old transcript. The prior stayed at 0.50; the learned contribution explains the change.' },
  { chapter: 'reuse', title: 'Neurons: set up once, learn, reuse', seconds: 9, before: 'new-session', after: 'new-session', from: 'application', to: 'customer', focus: 'customer', chat: 'new-answer', caption: 'Persistent memory can also survive sessions. Neurons makes the connections, supported constraints, explicit outcomes, and learned score updates inspectable together.' },
];

const comparisons = {
  architecture: ['A dedicated Brain holds knowledge, episodes and learning.', 'Context and retrieved notes inform an agent; the application still coordinates behavior.'],
  setup: ['Declare typed Neurons, connections, a supported rule and a learning signal.', 'Store the same knowledge as notes. Structured rules and updates require additional logic.'],
  use: ['Return candidates with prior, learned contribution and final score.', 'Retrieved notes can inform a choice; a plain memory store does not compute this ranking.'],
  context: ['Evaluate the declared offline constraint and return a veto.', 'A prompt can carry an offline warning. Independent enforcement needs a validation layer.'],
  learn: ['Apply the declared +0.20 signal on episode closure.', 'Save feedback as a note, or implement a separate learner to update decision scores.'],
  reuse: ['Reuse learned weights without replaying the earlier transcript.', 'Persistent notes can also be reused. Equivalent decision machinery can be built on top.'],
};
const components = {
  customer: ['Customer', 'user-round', 'External user', 'The customer supplies a question, context and feedback. Chat in this presentation is scripted; it is not a live model conversation.'],
  admin: ['Admin / integration', 'settings-2', 'Knowledge setup', 'A trusted integration declares Neurons, FACT connections, constraints and signals over HTTP/JSON using the separate admin token.'],
  application: ['Agent / application', 'workflow', 'Interpret and orchestrate', 'The client interprets the request, supplies candidate IDs and priors, records context, and presents structured Brain results.'],
  llm: ['Optional LLM', 'sparkles', 'External / not called', 'An application may use an LLM for interpretation or wording. No LLM is inside the Brain or called by this recorded scenario.'],
  brain: ['Brain Server', 'network', 'One service / HTTP + JSON', 'The Brain exposes authenticated administration and episode APIs. The logical components shown here run within one service, not separate microservices.'],
  storage: ['Persistent storage', 'database', 'Graph + episodes', 'FACT knowledge, episodes and LEARNED connections persist outside the application conversation. This story verifies a new session, not a server restart.'],
  knowledge: ['Knowledge', 'network', 'FACT Neurons + links', 'Four domain Neurons and two declaration Neurons form the six-node FACT layer. Initial relationship weights stay unchanged during learning.'],
  episodes: ['Episodes', 'list-tree', 'Context + outcomes', 'Each episode has its own records, suggestions and outcomes. A new episode does not automatically inherit the previous offline context.'],
  rules: ['Ranking + constraints', 'shield-check', 'Scores + vetoes', 'The engine ranks supplied candidates and evaluates supported declared constraints. Scores are not probabilities; unsupported constraint kinds are not silently enforced.'],
  learning: ['Learning', 'git-branch', 'Signals on close', 'Explicit feedback and a declared signal produce a learned connection update on close, without training a language model.'],
};
const neuronLayout = [
  ['issue:sync', 'Slow sync', 17, 40, 'circle-dot'], ['solution:restart', 'Restart', 53, 20, 'rotate-cw'],
  ['solution:rebuild', 'Cloud cache', 53, 70, 'cloud'], ['context:offline', 'Offline', 86, 70, 'wifi-off'],
  ['constraint:offline', 'Offline rule', 86, 20, 'shield-check'], ['signal:accepted', 'Accept signal', 17, 85, 'git-branch'],
];
const offsets = scenes.map((scene, index) => scenes.slice(0, index).reduce((total, item) => total + item.seconds * 1000, 0));
export const duration = scenes.reduce((total, scene) => total + scene.seconds * 1000, 0);

export function createPlayback(changed, { schedule = setTimeout, cancel = clearTimeout, now = () => performance.now() } = {}) {
  let time = 0;
  let playing = false;
  let speed = 1;
  let anchor = now();
  let timer;
  const advance = () => {
    const current = now();
    if (playing) time = Math.min(duration, time + Math.max(0, current - anchor) * speed);
    anchor = current;
    if (time >= duration) playing = false;
  };
  const arm = () => { cancel(timer); if (playing) timer = schedule(() => { advance(); changed(); arm(); }, 50); };
  const update = action => { advance(); action(); changed(); arm(); };
  return {
    get state() {
      const index = Math.max(0, offsets.findLastIndex(offset => offset <= time));
      return { index, time, playing, speed, progress: Math.min(1, (time - offsets[index]) / (scenes[index].seconds * 1000)), completed: time === duration };
    },
    seek(value) { if (Number.isFinite(Number(value))) update(() => { playing = false; time = Math.max(0, Math.min(duration, Number(value))); }); },
    go(index) { this.seek(offsets[Math.max(0, Math.min(scenes.length - 1, index))]); },
    toggle() { update(() => { if (time === duration) time = 0; playing = !playing; }); },
    speed(value) { if ([0.5, 1, 2].includes(Number(value))) update(() => { speed = Number(value); }); },
    pause() { update(() => { playing = false; }); },
    dispose() { cancel(timer); playing = false; },
  };
}

export function sceneState(recording, playback) {
  const scene = scenes[playback.index];
  const applied = playback.progress >= 0.62;
  return { scene, applied, step: recording.steps.find(step => step.id === (applied ? scene.after : scene.before)) };
}

export function createDemo({ element, icon }) {
  let recording;
  let active;
  return { async open() {
    if (active) return;
    const opener = document.activeElement;
    const dialog = element('dialog', { class: 'demo-dialog', 'aria-labelledby': 'demo-title' });
    active = dialog;
    let playback;
    let selected = null;
    let renderKey = '';
    let ownFullscreen = false;
    let fullscreenError = '';
    let stopDrawing = () => {};
    let sceneArea, captionTitle, captionText, timeline, playButton, previousButton, nextButton, timeLabel, fullButton, comparison;
    let chapterButtons = [];
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    const control = (symbol, label, action) => element('button', { type: 'button', class: 'icon-button', title: label, 'aria-label': label, onclick: action }, icon(symbol));
    const setControl = (button, symbol, label) => {
      if (button.getAttribute('aria-label') !== label) { button.setAttribute('aria-label', label); button.title = label; button.replaceChildren(icon(symbol)); window.lucide?.createIcons(); }
    };
    const inspect = id => { selected = id; playback.pause(); };
    const resume = () => { selected = null; playback.toggle(); };
    const close = () => {
      playback?.dispose(); stopDrawing();
      document.removeEventListener('visibilitychange', visibility);
      document.removeEventListener('fullscreenchange', fullscreenChanged);
      motion.removeEventListener('change', motionChanged);
      if (ownFullscreen && document.fullscreenElement) document.exitFullscreen().catch(() => {});
      dialog.close(); dialog.remove(); active = null;
      if (opener?.isConnected) opener.focus();
    };
    const visibility = () => { if (document.hidden) playback?.pause(); };
    const motionChanged = () => { renderKey = ''; playback?.pause(); };
    const fullscreenChanged = () => { if (fullButton) setControl(fullButton, document.fullscreenElement ? 'minimize' : 'maximize', document.fullscreenElement ? 'Exit fullscreen' : 'Enter fullscreen'); };
    const fullscreen = async () => {
      try {
        if (document.fullscreenElement) { await document.exitFullscreen(); ownFullscreen = false; }
        else { await document.documentElement.requestFullscreen(); ownFullscreen = true; }
      } catch { fullscreenError = 'Fullscreen is unavailable in this browser.'; renderKey = ''; update(); }
    };
    dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    dialog.addEventListener('keydown', event => {
      if (!playback || ['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON'].includes(event.target.tagName)) return;
      if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') { event.preventDefault(); selected = null; playback.go(playback.state.index + (event.key === 'ArrowRight' ? 1 : -1)); }
      if (event.code === 'Space') { event.preventDefault(); resume(); }
    });
    document.addEventListener('visibilitychange', visibility);
    document.addEventListener('fullscreenchange', fullscreenChanged);
    motion.addEventListener('change', motionChanged);
    document.body.append(dialog);
    dialog.append(element('header', { class: 'demo-header' }, element('h2', { id: 'demo-title' }, 'Neurons'), control('x', 'Close demo', close)), element('p', { class: 'demo-loading', role: 'status' }, 'Loading the recorded walkthrough...'));
    dialog.showModal(); window.lucide?.createIcons();

    function buildPlayer() {
      fullButton = control('maximize', 'Enter fullscreen', fullscreen);
      fullButton.disabled = !document.fullscreenEnabled;
      playButton = control('play', 'Play demo', resume);
      previousButton = control('skip-back', 'Previous scene', () => { selected = null; playback.go(playback.state.index - 1); });
      nextButton = control('skip-forward', 'Next scene', () => { selected = null; playback.go(playback.state.index + 1); });
      timeline = element('input', { type: 'range', min: 0, max: duration, step: 50, value: 0, 'aria-label': 'Demo timeline', oninput: event => { selected = null; playback.seek(Number(event.target.value)); } });
      timeLabel = element('output', { class: 'demo-time', 'aria-label': 'Playback position' });
      captionTitle = element('h3', { id: 'demo-scene-title' });
      captionText = element('p', { class: 'demo-subtitle' });
      sceneArea = element('div', { class: 'demo-scene-area' });
      comparison = element('section', { class: 'demo-comparison', 'aria-label': 'Memory comparison' });
      chapterButtons = chapters.map(chapter => element('button', { type: 'button', 'aria-label': `Chapter: ${chapter.label}`, onclick: () => { selected = null; playback.go(scenes.findIndex(scene => scene.chapter === chapter.id)); } }, chapter.label));
      dialog.replaceChildren(
        element('header', { class: 'demo-header' }, element('div', { class: 'demo-brand' }, icon('network'), element('div', {}, element('h2', { id: 'demo-title' }, 'Neurons'), element('p', {}, 'A Brain that connects, learns, and remembers.'))),
          element('div', { class: 'toolbar' }, element('span', { class: 'badge' }, 'Recorded walkthrough'), fullButton, control('x', 'Close demo', close))),
        element('nav', { class: 'demo-chapters', 'aria-label': 'Demo chapters' }, chapterButtons),
        element('div', { class: 'demo-scroll' },
          element('div', { class: 'demo-scene-heading' }, element('div', {}, element('span', { class: 'demo-topic' }, 'SUPPORT / SLOW SYNCHRONIZATION'), captionTitle), element('span', { class: 'demo-recorded-label' }, 'Recorded Brain responses / scripted client conversation')),
          sceneArea,
          element('div', { class: 'demo-caption', 'aria-live': 'off' }, icon('captions'), captionText), comparison,
          element('p', { class: 'demo-footnote' }, 'Activation highlights involved Neurons, not neural-network firing. Internal flows are conceptual. Playback makes no Brain requests. Advanced agent memory can implement similar decision machinery.')),
        element('footer', { class: 'demo-controls' }, element('div', { class: 'demo-scrubber' }, timeline, timeLabel),
          element('div', { class: 'demo-transport' }, element('div', { class: 'toolbar' }, control('rotate-ccw', 'Restart demo', () => { selected = null; playback.seek(0); }), previousButton, playButton, nextButton),
            element('span', { class: 'demo-play-status', role: 'status' }),
            element('div', { class: 'demo-speed' }, element('label', { for: 'demo-speed' }, 'Speed'), element('select', { id: 'demo-speed', 'aria-label': 'Playback speed', onchange: event => playback.speed(event.target.value) }, [0.5, 1, 2].map(value => element('option', { value, selected: value === 1 }, `${value}x`)))))));
      window.lucide?.createIcons();
    }

    function component(id) {
      const [name, symbol, role] = components[id];
      return element('button', { type: 'button', class: `demo-component demo-component-${id}`, 'data-component': id, 'aria-label': `Inspect ${name}`, onclick: () => inspect(id) }, icon(symbol), element('strong', {}, name), element('small', {}, role));
    }

    function architecture(step, scene, applied) {
      const nodes = new Set(step.graph.neurons.map(neuron => neuron.id));
      const blocked = !!step.ranking?.vetoed.length;
      const learned = step.status.stats.learned?.edges ?? 0;
      const engaged = new Set(step.episode ? ['issue:sync'] : []);
      if (step.ranking) { engaged.add('solution:restart'); engaged.add('solution:rebuild'); }
      if (blocked) { engaged.add('context:offline'); engaged.add('constraint:offline'); }
      if (learned) engaged.add('signal:accepted');
      const network = element('div', { class: 'demo-neuron-field' }, element('canvas', { class: 'demo-network-canvas', 'aria-label': 'Neuron connections', role: 'img' }),
        nodes.size === 0 && element('div', { class: 'demo-empty-brain' }, icon('network'), element('strong', {}, 'An empty Brain'), element('span', {}, '0 Neurons / no learned connections')),
        neuronLayout.filter(([id]) => nodes.has(id)).map(([id, label, , , symbol]) => element('button', { type: 'button', class: `demo-neuron ${engaged.has(id) ? 'engaged' : ''} ${blocked && id === 'solution:rebuild' ? 'vetoed' : ''}`, 'data-neuron': id, title: id, 'aria-label': `Inspect Neuron: ${label}`, onclick: () => inspect(id) }, element('span', { class: 'demo-neuron-dot' }, icon(symbol)), element('span', { class: 'demo-neuron-label' }, label))));
      const stats = step.status.stats;
      const stage = element('section', { class: 'demo-stage', 'aria-label': 'Neurons system architecture', 'data-focus': scene.focus, 'data-applied': applied },
        element('canvas', { class: 'demo-flow-canvas', 'aria-label': 'Communication flow between components', role: 'img' }),
        ...['customer', 'admin', 'application', 'llm'].map(component),
        element('section', { class: 'demo-brain', 'data-component': 'brain', 'aria-label': 'Brain Server components' },
          element('button', { type: 'button', class: 'demo-brain-title', 'aria-label': 'Inspect Brain Server', onclick: () => inspect('brain') }, icon('network'), element('span', {}, 'Brain Server'), element('small', {}, 'HTTP / JSON')),
          element('button', { type: 'button', class: 'demo-knowledge-label', 'data-component': 'knowledge', 'aria-label': 'Inspect Knowledge', onclick: () => inspect('knowledge') }, 'Neurons / FACT knowledge'), network,
          element('div', { class: 'demo-brain-modules' }, ['episodes', 'rules', 'learning'].map(id => element('button', { type: 'button', 'data-component': id, 'aria-label': `Inspect ${components[id][0]}`, class: scene.focus === id ? 'is-active' : '', onclick: () => inspect(id) }, icon(components[id][1]), element('span', {}, components[id][0])))),
          element('div', { class: 'demo-brain-counts', 'aria-label': 'Recorded Brain counts' }, element('span', {}, `${stats.fact?.nodes ?? 0} Neurons`), element('span', {}, `${stats.fact?.edges ?? 0} FACT links`), element('strong', {}, `${learned} learned link${learned === 1 ? '' : 's'}`))),
        component('storage'),
        element('div', { class: 'demo-channel-label' }, scene.auth ?? (scene.to === 'storage' ? 'Internal persistence / conceptual' : scene.from ? 'Application interaction / scripted' : 'Authenticated HTTP / JSON')));
      stage.querySelector(`[data-component="${scene.focus}"]`)?.classList.add('is-active');
      if (scene.from) stage.querySelector(`[data-component="${scene.from}"]`)?.classList.add('is-sending');
      if (scene.to) stage.querySelector(`[data-component="${scene.to}"]`)?.classList.add('is-receiving');
      return stage;
    }

    function conversation(scene, applied) {
      const fresh = scene.chapter === 'reuse';
      const turns = [{ speaker: 'Customer', text: 'Synchronization is slow. What can I try?', kind: 'customer' }];
      if (!fresh && ['initial-answer', 'offline', 'safe-answer', 'accepted'].includes(scene.chat)) turns.push({ speaker: 'Application', text: 'Try rebuilding the cloud cache.', kind: 'application' });
      if (['offline', 'safe-answer', 'accepted'].includes(scene.chat)) turns.push({ speaker: 'Customer', text: 'I am offline right now.', kind: 'customer' });
      if (['safe-answer', 'accepted'].includes(scene.chat)) turns.push({ speaker: 'Application', text: 'Then restart the app. Cache rebuilding is blocked while offline.', kind: 'application' });
      if (scene.chat === 'accepted') turns.push({ speaker: 'Customer', text: 'I accept the restart suggestion.', kind: 'customer' });
      if (scene.chat === 'new-answer') turns.push({ speaker: 'Application', text: 'Try restarting the app first.', kind: 'application' });
      return element('section', { class: 'demo-chat', 'aria-label': 'Scripted client conversation' },
        element('div', { class: 'demo-panel-heading' }, icon('messages-square'), element('h4', {}, fresh ? 'Conversation 02' : 'Conversation 01'), fresh && element('span', { class: 'badge' }, 'Fresh context')),
        fresh && element('p', { class: 'demo-context-reset' }, 'Previous transcript: not supplied'),
        element('div', { class: 'demo-chat-turns' }, turns.map((turn, index) => {
          const arriving = index === turns.length - 1 && (scene.from === 'customer' || scene.to === 'customer') && !applied;
          return element('div', { class: `demo-chat-turn ${turn.kind} ${arriving ? 'arriving' : ''}` }, element('small', {}, turn.speaker), element('p', {}, arriving ? '...' : turn.text));
        })), element('small', { class: 'demo-script-label' }, 'Scripted messages / recorded Brain decisions'));
    }

    function panel(step, scene, applied) {
      if (selected) {
        const neuron = step.graph.neurons.find(entry => entry.id === selected);
        const entry = neuron ? [neuron.props.name ?? selected, 'circle-dot', `Neuron / ${neuron.type}`, 'This is a recorded FACT Neuron. Highlighting shows its involvement in the scenario; it is not a biological or language-model neuron.'] : components[selected];
        return element('aside', { class: 'demo-action-panel demo-inspection', 'aria-label': 'Component inspection' },
          element('div', { class: 'demo-panel-heading' }, icon(entry[1]), element('h4', {}, entry[0]), control('x', 'Close inspection', () => { selected = null; renderKey = ''; update(); })),
          element('span', { class: 'badge' }, entry[2]), element('p', {}, entry[3]),
          neuron && element('pre', {}, JSON.stringify(neuron, null, 2)),
          element('button', { type: 'button', class: 'primary', onclick: resume }, icon('play'), 'Resume walkthrough'));
      }
      const stats = step.status.stats;
      const score = value => Number(value).toFixed(2);
      const names = { 'solution:restart': 'Restart app', 'solution:rebuild': 'Cloud cache' };
      const evidence = recording.steps.find(entry => entry.id === scene.after);
      return element('aside', { class: 'demo-action-panel', 'aria-label': 'Scenario activity' },
        scene.chat ? conversation(scene, applied) : element('section', { class: 'demo-setup', 'aria-label': 'Brain setup' }, element('div', { class: 'demo-panel-heading' }, icon('settings-2'), element('h4', {}, 'Configure a support Brain')),
          element('dl', {}, element('dt', {}, 'Topic'), element('dd', {}, 'Slow synchronization'), element('dt', {}, 'FACT Neurons'), element('dd', {}, `${stats.fact?.nodes ?? 0} / 6`), element('dt', {}, 'Connections'), element('dd', {}, `${stats.fact?.edges ?? 0} / 3`)),
          ...[['neurons', 'Four domain Neurons'], ['connections', 'Three FACT connections'], ['knowledge', 'Constraint + learning signal']].map(([id, label]) => {
            const complete = id === 'neurons' ? (stats.fact?.nodes ?? 0) >= 4 : id === 'connections' ? (stats.fact?.edges ?? 0) === 3 : (stats.fact?.nodes ?? 0) === 6;
            return element('div', { class: `demo-setup-task ${complete ? 'complete' : ''}` }, icon(complete ? 'circle-check' : 'circle'), label);
          })),
        element('section', { class: 'demo-live-state', 'aria-label': 'Recorded Brain state' },
          element('div', { class: 'demo-panel-heading' }, icon('activity'), element('h4', {}, 'Recorded Brain state'), element('span', { class: 'badge' }, step.episode?.status ?? 'Ready')),
          element('div', { class: 'demo-state-line' }, element('span', {}, 'Episode'), element('code', {}, step.episode?.id ?? 'Not opened')),
          element('div', { class: 'demo-state-line' }, element('span', {}, 'Learned connections'), element('strong', {}, stats.learned?.edges ?? 0)),
          step.ranking && element('div', { class: 'demo-scoreboard' }, element('small', {}, step.id === 'learning' ? 'Last ranking / before close' : 'Candidate scores / not probabilities'),
            step.ranking.ranked.map(candidate => element('div', { class: 'demo-score' }, element('span', {}, names[candidate.item]), element('strong', {}, score(candidate.score)), element('meter', { min: 0, max: 1, value: candidate.score, 'aria-label': `${names[candidate.item]} score` }), element('small', {}, `${score(candidate.prior)} prior + ${score(candidate.learned)} learned`))),
            step.ranking.vetoed.map(candidate => element('div', { class: 'demo-veto' }, icon('shield-x'), `${names[candidate.item]} / VETOED`))),
          step.learned.length > 0 && element('div', { class: 'demo-learned-change' }, icon('git-branch'), element('strong', {}, '+0.20'), element('span', {}, 'Retained on the restart connection'))),
        element('details', { class: 'demo-evidence' }, element('summary', {}, `Recorded HTTP evidence / ${scene.after}`), element('p', {}, 'Captured scene outcome. Animation timing and internal paths are illustrative.'), element('pre', {}, JSON.stringify(evidence.trace, null, 2))),
        fullscreenError && element('p', { role: 'alert' }, fullscreenError));
    }

    function update() {
      if (!dialog.isConnected || !playback) return;
      const state = playback.state;
      const { scene, step, applied } = sceneState(recording, state);
      timeline.value = state.time;
      timeline.setAttribute('aria-valuetext', `${formatTime(state.time)} of ${formatTime(duration)}: ${scene.title}`);
      timeLabel.textContent = `${formatTime(state.time)} / ${formatTime(duration)}`;
      previousButton.disabled = state.index === 0;
      nextButton.disabled = state.index === scenes.length - 1;
      setControl(playButton, state.playing ? 'pause' : 'play', state.playing ? 'Pause demo' : 'Play demo');
      dialog.querySelector('.demo-play-status').textContent = state.completed ? 'Complete' : state.playing ? 'Playing' : 'Paused';
      chapterButtons.forEach((button, index) => { if (chapters[index].id === scene.chapter) button.setAttribute('aria-current', 'step'); else button.removeAttribute('aria-current'); });
      const key = `${state.index}:${applied}:${selected}:${motion.matches}`;
      if (renderKey !== key) {
        renderKey = key;
        const focused = sceneArea.contains(document.activeElement) ? document.activeElement.getAttribute('aria-label') : null;
        stopDrawing();
        captionTitle.textContent = scene.title;
        captionText.textContent = scene.caption;
        sceneArea.dataset.scene = String(state.index);
        sceneArea.dataset.state = step.id;
        sceneArea.dataset.applied = String(applied);
        const stage = architecture(step, scene, applied);
        sceneArea.replaceChildren(element('div', { class: 'demo-stage-shell' }, stage), panel(step, scene, applied));
        const messages = sceneArea.querySelector('.demo-chat-turns');
        if (messages) messages.scrollTop = messages.scrollHeight;
        comparison.replaceChildren(...comparisons[scene.chapter].map((text, index) => element('div', {}, element('strong', {}, index === 0 ? 'With Neurons' : 'Basic memory + context'), element('p', {}, text))));
        window.lucide?.createIcons();
        if (focused) ([...sceneArea.querySelectorAll('[aria-label]')].find(node => node.getAttribute('aria-label') === focused) ?? sceneArea.querySelector('[aria-label="Close inspection"]') ?? playButton).focus({ preventScroll: true });
        stopDrawing = drawArchitecture(stage, step, scene, () => playback.state, motion.matches);
      }
      sceneArea.querySelector('.demo-stage')?.classList.toggle('is-playing', state.playing && !motion.matches);
      stopDrawing.draw?.();
    }

    try {
      if (!recording) {
        const response = await fetch('/examples/demo.recording.json');
        if (!response.ok) throw new Error('Recording unavailable.');
        const loaded = await response.json();
        const ids = new Set(scenes.flatMap(scene => [scene.before, scene.after]));
        if (loaded.schema_version !== '2.0' || loaded.mode !== 'recorded' || !Array.isArray(loaded.steps) || [...ids].some(id => !loaded.steps.some(step => step.id === id && step.status?.stats && step.graph?.neurons && step.graph?.synapses))) throw new Error('Recording incompatible.');
        recording = loaded;
      }
      if (!dialog.isConnected) return;
      playback = createPlayback(update);
      buildPlayer(); update();
    } catch {
      if (dialog.isConnected) {
        dialog.replaceChildren(element('header', { class: 'demo-header' }, element('h2', { id: 'demo-title' }, 'Demo unavailable'), control('x', 'Close demo', close)), element('p', { class: 'demo-loading', role: 'alert' }, 'The recording could not be loaded. Close and reopen the demo to retry.'));
        window.lucide?.createIcons();
      }
    }
  } };
}

function formatTime(milliseconds) { const seconds = Math.floor(milliseconds / 1000); return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`; }

function drawArchitecture(stage, step, scene, state, reduced) {
  const flowCanvas = stage.querySelector('.demo-flow-canvas');
  const networkCanvas = stage.querySelector('.demo-network-canvas');
  const prepare = canvas => {
    const ratio = window.devicePixelRatio || 1;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) { canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio); }
    const context = canvas.getContext('2d');
    context.setTransform(ratio, 0, 0, ratio, 0, 0); context.clearRect(0, 0, width, height);
    return { context, width, height };
  };
  const draw = () => {
    if (!stage.isConnected) return;
    const current = state();
    const { context, width } = prepare(flowCanvas);
    const bounds = stage.getBoundingClientRect();
    const port = (id, side) => {
      const box = stage.querySelector(`[data-component="${id}"]`).getBoundingClientRect();
      return [box.left - bounds.left + (side === 'left' ? 0 : side === 'right' ? box.width : box.width / 2), box.top - bounds.top + (side === 'top' ? 0 : side === 'bottom' ? box.height : box.height / 2)];
    };
    const narrow = width < 760;
    const wires = narrow ? [
      ['customer', 'application', 'bottom', 'top'], ['admin', 'brain', 'right', 'right'], ['application', 'brain', 'bottom', 'top'], ['application', 'llm', 'right', 'left'], ['brain', 'storage', 'bottom', 'top'],
    ] : [
      ['customer', 'application', 'right', 'left'], ['admin', 'brain', 'right', 'left'], ['application', 'brain', 'right', 'left'], ['application', 'llm', 'top', 'bottom'], ['brain', 'storage', 'right', 'left'],
    ];
    for (const [from, to, exit, entry] of wires) {
      const start = port(from, exit);
      const end = port(to, entry);
      let bendStart;
      let bendEnd;
      if (narrow && from === 'admin') { const outside = width - 5; bendStart = [outside, start[1]]; bendEnd = [outside, end[1]]; }
      else if (from === 'admin') { const bottom = bounds.height - 32; start.splice(0, 2, ...port(from, 'bottom')); end.splice(0, 2, ...port('brain', 'bottom')); bendStart = [start[0], bottom]; bendEnd = [end[0], bottom]; }
      else if (exit === 'top' || exit === 'bottom') { const middle = (start[1] + end[1]) / 2; bendStart = [start[0], middle]; bendEnd = [end[0], middle]; }
      else { const middle = (start[0] + end[0]) / 2; bendStart = [middle, start[1]]; bendEnd = [middle, end[1]]; }
      const forward = scene.from === from && scene.to === to;
      const backward = scene.from === to && scene.to === from;
      const active = forward || backward;
      context.strokeStyle = active ? '#167b65' : '#b5c4bf'; context.lineWidth = active ? 3 : 1.5;
      context.setLineDash(to === 'llm' ? [5, 5] : []);
      context.beginPath(); context.moveTo(...start); context.bezierCurveTo(...bendStart, ...bendEnd, ...end); context.stroke(); context.setLineDash([]);
      if (active) {
        const fraction = reduced ? 0.5 : Math.min(1, Math.max(0, (current.progress - 0.08) / 0.54));
        const progress = backward ? 1 - fraction : fraction;
        const point = [0, 1].map(axis => (1 - progress) ** 3 * start[axis] + 3 * (1 - progress) ** 2 * progress * bendStart[axis] + 3 * (1 - progress) * progress ** 2 * bendEnd[axis] + progress ** 3 * end[axis]);
        context.fillStyle = '#167b65'; context.beginPath(); context.arc(...point, 6, 0, Math.PI * 2); context.fill();
        const target = backward ? start : end;
        const angle = backward ? Math.atan2(start[1] - bendStart[1], start[0] - bendStart[0]) : Math.atan2(end[1] - bendEnd[1], end[0] - bendEnd[0]);
        context.beginPath(); context.moveTo(...target); context.lineTo(target[0] - 9 * Math.cos(angle - 0.5), target[1] - 9 * Math.sin(angle - 0.5)); context.lineTo(target[0] - 9 * Math.cos(angle + 0.5), target[1] - 9 * Math.sin(angle + 0.5)); context.closePath(); context.fill();
      }
    }
    const network = prepare(networkCanvas);
    const nodePosition = id => { const node = neuronLayout.find(entry => entry[0] === id); return [network.width * node[2] / 100, network.height * node[3] / 100 - 8]; };
    const link = (src, dst, color, weight, dashed = false, offset = 0) => {
      const start = nodePosition(src); const end = nodePosition(dst);
      network.context.strokeStyle = color; network.context.lineWidth = weight; network.context.setLineDash(dashed ? [4, 4] : []);
      network.context.beginPath(); network.context.moveTo(start[0], start[1] + offset); network.context.lineTo(end[0], end[1] + offset); network.context.stroke(); network.context.setLineDash([]);
    };
    for (const edge of step.graph.synapses) link(edge.src, edge.dst, edge.rel === 'blocked_by' && step.ranking?.vetoed.length ? '#bb4141' : '#a2b8af', 1.5);
    if (step.status.stats.learned?.edges) link('issue:sync', 'solution:restart', '#13775f', 4, false, -6);
    if (!reduced && current.playing && step.episode) {
      const source = nodePosition('issue:sync');
      network.context.strokeStyle = '#167b65'; network.context.lineWidth = 2;
      network.context.beginPath(); network.context.arc(...source, 19 + (current.progress * 36) % 14, 0, Math.PI * 2); network.context.stroke();
    }
  };
  const observer = new ResizeObserver(draw);
  observer.observe(stage); draw();
  const stop = () => observer.disconnect();
  stop.draw = draw;
  return stop;
}
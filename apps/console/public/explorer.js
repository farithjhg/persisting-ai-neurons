export function createExplorer(ui) {
  const { element, icon, button, badge, pretty, run, api, render, download } = ui;
  const stores = new Map();
  let catalog = [];
  let schemas = {};
  const groups = { connection: 'Connection', facts: 'Facts', relationships: 'Relationships', constraints: 'Constraints', signals: 'Signals', episodes: 'Episodes', query: 'Query', knowledge: 'Reusable knowledge', trust: 'Trust' };
  const credentials = { brain: ['Brain token', 'NEURONS_BRAIN_TOKEN'], admin: ['Admin token', 'NEURONS_ADMIN_TOKEN'], connector: ['Connector token', 'NEURONS_CONNECTOR_TOKEN'], verifier: ['Verifier token', 'NEURONS_VERIFIER_TOKEN'], none: ['No token', null] };
  const templates = {
    OpenEpisode: { kind: 'test', context: {} }, RecordInput: { kind: 'context', data: {}, mentions: [] },
    SuggestInput: { need: 'item', for: 'source:example', candidates: [{ item: 'item:example', prior: 1 }] },
    CommitInput: { item: 'item:example', qty: 1 }, SettleInput: { outcome: 'accepted' }, CloseInput: { outcome: 'done' },
    FactInput: { type: 'item', props: { name: 'Example' } }, SynapseInput: { weight: 1, props: {} },
    ConstraintInput: { shape: 'path', expect: 'absent', paths: [['incompatible_with']], record: 'context', owner: 'usecase:console', engine: 'constraint/v1' },
    SignalInput: { on: 'accepted', relation: 'recommends', delta: 0.2 },
    KnowledgeObserveInput: { subject: 'console:test', event: { event_id: crypto.randomUUID(), source: { id: 'console:policy', revision: '1' }, observed_at: Date.now() / 1000, claim: { key: 'returns.policy', kind: 'fact', value: { days: 30 } } } },
    KnowledgeResolveInput: { subject: 'console:test', request: { key: 'returns.policy', context: {} } },
    KnowledgePublishInput: { id: 'knowledge:replace-with-observed-id', valid_until: Date.now() / 1000 + 3600, scope: 'subject' },
    KnowledgeRevokeInput: { id: 'knowledge:replace-with-observed-id' },
    KnowledgeFeedbackInput: { event_id: crypto.randomUUID(), id: 'knowledge:replace-with-observed-id', subject: 'console:test', outcome: 'accepted' },
  };
  const store = () => {
    if (!stores.has(ui.brain())) stores.set(ui.brain(), { selected: {}, drafts: {}, ids: {}, history: [], successful: new Set(), result: null, resultTab: 'response' });
    return stores.get(ui.brain());
  };
  const resolveSchema = schema => schema?.$ref ? schemas[schema.$ref.split('/').at(-1)] : schema;
  const selectedOperation = scope => catalog.find(item => item.id === store().selected[scope]) ?? catalog.find(item => scope === 'all' || scope.split(',').includes(item.group));
  function draftFor(operation) {
    const state = store();
    if (!state.drafts[operation.id]) {
      const body = templates[operation.body_schema?.$ref?.split('/').at(-1)] ?? {};
      state.drafts[operation.id] = { path: {}, query: {}, raw: operation.method === 'GET' ? '' : pretty(body), mode: 'form', auth: 'auto', sendKey: operation.keyed, key: operation.keyed ? crypto.randomUUID() : '', extraQuery: '{}' };
    }
    const draft = state.drafts[operation.id];
    for (const parameter of operation.parameters.filter(item => item.in === 'path' && item.name !== 'brain')) {
      if (draft.path[parameter.name] === undefined) draft.path[parameter.name] = state.ids[parameter.name] ?? (parameter.name === 'id' ? state.ids[operation.group] : '') ?? '';
    }
    return draft;
  }
  function choose(operation, scope, path) {
    store().selected[scope] = operation.id;
    if (path) Object.assign(draftFor(operation).path, path);
    render();
  }
  function scalarField(label, value, changed, options = {}) {
    const id = `op-${label.replace(/[^a-zA-Z0-9_-]/g, '-')}`;
    const attributes = { id, disabled: ui.busy(), value, oninput: event => changed(event.target.value) };
    let control;
    if (options.values) control = element('select', { ...attributes, oninput: undefined, onchange: event => changed(event.target.value) }, options.values.map(item => element('option', { value: item, selected: String(value) === String(item) }, item || 'Not set')));
    else control = element(options.json ? 'textarea' : 'input', { ...attributes, type: options.number ? 'number' : 'text', step: options.number ? 'any' : undefined, class: options.json ? 'field-json' : '', spellcheck: false, list: options.list });
    return element('div', { class: 'op-field' }, element('label', { for: id }, label), control);
  }
  function bodyFields(operation, draft) {
    if (operation.method === 'GET') return null;
    const schema = resolveSchema(operation.body_schema);
    let body;
    try { body = JSON.parse(draft.raw || '{}'); } catch { draft.mode = 'json'; }
    if (!body || Array.isArray(body) || typeof body !== 'object') draft.mode = 'json';
    const editor = () => element('div', {}, element('label', { for: 'operation-body' }, 'Request body'), element('textarea', { id: 'operation-body', class: 'operation-json', value: draft.raw, disabled: ui.busy(), spellcheck: false, oninput: event => { draft.raw = event.target.value; } }));
    const set = (key, value, type) => {
      try { body = JSON.parse(draft.raw || '{}'); } catch { return; }
      if (value === '') delete body[key];
      else if (type === 'json') {
        draft.fieldErrors ??= {};
        try { body[key] = JSON.parse(value); delete draft.fieldErrors[key]; } catch { draft.fieldErrors[key] = true; return; }
      } else body[key] = type === 'number' || type === 'integer' ? Number(value) : type === 'boolean' ? value === 'true' : value;
      draft.raw = pretty(body);
    };
    const properties = schema?.properties ?? {};
    return element('section', { class: 'op-section' }, element('div', { class: 'editor-head' }, element('h3', {}, 'Payload'), element('div', { class: 'tabs' }, ['form', 'json'].map(mode => element('button', { type: 'button', disabled: ui.busy(), class: draft.mode === mode ? 'active' : '', onclick: () => { draft.mode = mode; draft.fieldErrors = {}; render(); } }, mode === 'form' ? 'Form' : 'JSON')))),
      draft.mode === 'json' || !Object.keys(properties).length ? editor() : element('div', { class: 'payload-fields' }, Object.entries(properties).map(([key, rawSchema]) => {
        const field = resolveSchema(rawSchema);
        const complex = field.type === 'object' || field.type === 'array' || (!field.type && !field.enum);
        const value = body[key] === undefined ? '' : complex ? pretty(body[key]) : String(body[key]);
        return scalarField(`body.${key}`, value, value => set(key, value, complex ? 'json' : field.type), { json: complex, number: field.type === 'number' || field.type === 'integer', values: field.enum ? ['', ...field.enum] : field.type === 'boolean' ? ['', 'true', 'false'] : undefined });
      })),
      button('rotate-ccw', 'Reset payload example', () => { draft.raw = pretty(templates[operation.body_schema?.$ref?.split('/').at(-1)] ?? {}); draft.fieldErrors = {}; render(); }, { class: 'ghost' }));
  }
  function buildInput(operation, draft) {
    if (draft.mode === 'form' && Object.keys(draft.fieldErrors ?? {}).length) throw new Error('Invalid JSON in a payload field. Correct it before executing.');
    const query = Object.fromEntries(Object.entries(draft.query).filter(([, value]) => value !== ''));
    if (operation.parameters.some(parameter => parameter.name === 'props.<key>')) Object.assign(query, JSON.parse(draft.extraQuery || '{}'));
    return { operation_id: operation.id, path: { ...draft.path }, query, auth: draft.auth,
      ...(operation.method !== 'GET' && draft.raw !== '' ? { raw_body: draft.raw } : {}),
      ...(draft.sendKey ? { idempotency_key: draft.key } : {}),
    };
  }
  function capture(operation, result) {
    const state = store();
    const body = result.response.body;
    if (result.response.status < 200 || result.response.status >= 300 || !body || typeof body !== 'object') return;
    if (operation.group === 'episodes') {
      if (body.id) state.ids.episode = body.id;
      if (body.episode) state.ids.episode = body.episode;
      if (typeof body.suggestion === 'string') state.ids.suggestion = body.suggestion;
      if (body.commitment?.id) state.ids.commitment = body.commitment.id;
    } else if (body.id) {
      state.ids[operation.group] = body.id;
      if (operation.group === 'facts') state.ids.fact = body.id;
    }
  }
  async function execute(operation, input) {
    const state = store();
    const result = await api(`/api/brains/${encodeURIComponent(ui.brain())}/execute`, input);
    result.input = input;
    state.result = result; state.resultTab = 'response'; state.history.unshift(result);
    state.history = state.history.slice(0, 50);
    if (result.response.status >= 200 && result.response.status < 300) state.successful.add(operation.id);
    capture(operation, result);
    return result;
  }
  function confirm(operation, input) {
    if (operation.method === 'GET') return run(() => execute(operation, input));
    const connection = ui.connection();
    const guard = operation.method === 'DELETE' ? 'Confirm deletion' : operation.method === 'PUT' ? 'Allow replacing existing declarations' : 'Confirm write';
    const allowed = element('input', { type: 'checkbox', id: 'confirm-operation' });
    const executeButton = element('button', { type: 'button', class: 'primary', disabled: true, onclick: () => {
      dialog.close();
      run(() => execute(operation, { ...input, confirm_write: true, confirm_replace: operation.method === 'PUT', confirm_delete: operation.method === 'DELETE' }));
    } }, icon('play'), 'Execute confirmed request');
    allowed.addEventListener('change', () => { executeButton.disabled = !allowed.checked; });
    const dialog = element('dialog', { 'aria-labelledby': 'confirm-title' }, element('div', { class: 'editor-head' }, element('h2', { id: 'confirm-title' }, 'Confirm Brain mutation'), button('x', 'Cancel operation', () => dialog.close(), { iconOnly: true })),
      element('p', {}, `${connection.label} / ${connection.brain}`), element('code', { class: 'request-route' }, `${operation.method} ${operation.path}`),
      element('p', { class: 'warning' }, operation.method === 'PUT' ? 'Existing properties may be replaced, not merged.' : operation.method === 'DELETE' ? 'This deletes stored data. Cascade may also remove relationships.' : 'This request can change the episode or learned weights.'),
      element('pre', { class: 'confirmation-payload' }, pretty(input)), element('label', { class: 'check' }, allowed, guard),
      element('div', { class: 'editor-actions' }, executeButton));
    dialog.addEventListener('close', () => dialog.remove()); document.body.append(dialog); window.lucide?.createIcons(); dialog.showModal();
  }
  function executeClick(operation, draft) {
    let input;
    try { input = buildInput(operation, draft); } catch (error) { return run(() => { throw error; }); }
    return confirm(operation, input);
  }
  async function loadExisting(operation, draft) {
    if (!draft.path.id) throw new Error('Enter the resource ID first.');
    const read = catalog.find(item => item.method === 'GET' && item.path === operation.path) ?? catalog.find(item => item.method === 'GET' && item.group === operation.group);
    const response = await execute(read, { operation_id: read.id, path: read.path.includes('{id}') ? { id: draft.path.id } : {}, auth: 'auto' });
    if (response.response.status !== 200) return;
    let body = response.response.body;
    if (operation.group === 'signals') body = body.signals.find(item => item.id === draft.path.id || item.id === `signal:${draft.path.id}`);
    if (!body) throw new Error('Resource was not found.');
    const copy = { ...body };
    for (const key of ['id', 'layer', 'out', 'in', 'enforced']) delete copy[key];
    if (copy.src === null) delete copy.src;
    draft.raw = pretty(copy); draft.fieldErrors = {};
  }
  function inputPanel(scope, operation) {
    const draft = draftFor(operation);
    const state = store();
    const options = catalog.filter(item => scope === 'all' || scope.split(',').includes(item.group));
    const pathFields = operation.parameters.filter(parameter => parameter.in === 'path' && parameter.name !== 'brain');
    const queryFields = operation.parameters.filter(parameter => parameter.in === 'query' && parameter.name !== 'props.<key>');
    return element('section', { class: 'operation-input' },
      element('label', { for: 'operation-select' }, 'Operation'), element('select', { id: 'operation-select', disabled: ui.busy(), onchange: event => choose(catalog.find(item => item.id === event.target.value), scope) }, Object.entries(groups).map(([group, label]) => element('optgroup', { label }, options.filter(item => item.group === group).map(item => element('option', { value: item.id, selected: item.id === operation.id }, `${item.method} ${item.summary}`))))),
      element('code', { class: 'request-route' }, `${operation.method} ${operation.path}`),
      element('div', { class: 'operation-flags' }, badge(credentials[operation.auth][0]), operation.keyed && badge('Idempotency-Key'), operation.method === 'PUT' && badge('Replaces', 'warn'), operation.method === 'DELETE' && badge('Deletes', 'error')),
      pathFields.length > 0 && element('section', { class: 'op-section' }, element('h3', {}, 'Path parameters'), pathFields.map(parameter => scalarField(`path.${parameter.name}`, draft.path[parameter.name], value => { draft.path[parameter.name] = value; }, { list: 'resource-ids' }))),
      queryFields.length > 0 && element('section', { class: 'op-section' }, element('h3', {}, 'Query parameters'), queryFields.map(parameter => scalarField(`query.${parameter.name}`, draft.query[parameter.name] ?? '', value => { draft.query[parameter.name] = value; }, { values: parameter.schema.enum ? ['', ...parameter.schema.enum] : parameter.schema.type === 'boolean' ? ['', 'true', 'false'] : undefined }))),
      operation.parameters.some(parameter => parameter.name === 'props.<key>') && scalarField('Context filters JSON', draft.extraQuery, value => { draft.extraQuery = value; }, { json: true }),
      bodyFields(operation, draft),
      operation.method === 'PUT' && operation.path.endsWith('/{id}') && button('download', 'Load existing declaration', () => run(() => loadExisting(operation, draft))),
      element('section', { class: 'op-section' }, scalarField('Authentication', draft.auth, value => { draft.auth = value; }, { values: ['auto', 'brain', 'admin', 'connector', 'verifier', 'none'] }),
        element('label', { class: 'check' }, element('input', { type: 'checkbox', checked: draft.sendKey, disabled: ui.busy(), onchange: event => { draft.sendKey = event.target.checked; render(); } }), 'Send Idempotency-Key'),
        draft.sendKey && element('div', { class: 'key-input' }, scalarField('Idempotency-Key', draft.key, value => { draft.key = value; }), button('rotate-cw', 'Generate new idempotency key', () => { draft.key = crypto.randomUUID(); render(); }, { iconOnly: true }))),
      element('div', { class: 'editor-actions' }, button('play', 'Execute request', () => executeClick(operation, draft), { class: 'primary' }), button('download', 'Export request example', () => {
        try {
          const input = buildInput(operation, draft);
          download('brain-request.json', { connection: ui.connection(), execute: input, method: operation.method, route: operation.path, authorization: credentials[operation.auth][1] ? `Bearer <${credentials[operation.auth][1]}>` : null });
        } catch (error) { run(() => { throw error; }); }
      }, { iconOnly: true })),
      Object.keys(state.ids).length > 0 && element('details', { class: 'captured-ids' }, element('summary', {}, 'Returned IDs'), element('pre', {}, pretty(state.ids))),
      element('datalist', { id: 'resource-ids' }, [...new Set([...(ui.facts() ?? []).map(fact => fact.id), ...Object.values(state.ids)])].map(id => element('option', { value: id }))),
      element('details', { class: 'schema-details' }, element('summary', {}, 'Request schema'), element('pre', {}, pretty(resolveSchema(operation.body_schema) ?? { type: 'null' }))));
  }
  function dataTable(headers, rows) {
    return element('div', { class: 'table-scroll' }, element('table', { class: 'data-table' }, element('thead', {}, element('tr', {}, headers.map(header => element('th', {}, header)))), element('tbody', {}, rows.map(row => element('tr', {}, row.map(cell => element('td', {}, cell)))))));
  }
  function inspectFact(id, scope) {
    const operation = catalog.find(item => item.method === 'GET' && item.group === 'facts' && item.path.endsWith('/{id}'));
    if (scope === 'all' || scope === 'facts') store().selected[scope] = operation.id;
    draftFor(operation).path.id = id;
    return run(() => execute(operation, { operation_id: operation.id, path: { id } }));
  }
  function summary(body, scope) {
    if (!body || typeof body !== 'object') return null;
    const pieces = [];
    if (body.stats) pieces.push(dataTable(['Layer', 'Nodes', 'Edges'], Object.entries(body.stats).map(([name, stats]) => [name, stats.nodes, stats.edges])));
    if (body.facts) pieces.push(element('section', { class: 'result-section' }, element('h3', {}, `Facts: ${body.facts.length} returned / ${body.total} matching`), dataTable(['ID', 'Type', ''], body.facts.map(fact => [element('code', {}, fact.id), fact.type, button('scan-search', `Inspect ${fact.id}`, () => inspectFact(fact.id, scope), { iconOnly: true })]))));
    if (body.out) pieces.push(element('section', { class: 'result-section' }, element('h3', {}, 'FACT relationships'), dataTable(['Direction', 'Relation', 'Fact', 'Weight'], [...body.out.map(edge => ['out', edge.rel, button('arrow-up-right', edge.dst, () => inspectFact(edge.dst, scope)), edge.weight]), ...body.in.map(edge => ['in', edge.rel, button('arrow-up-right', edge.src, () => inspectFact(edge.src, scope)), edge.weight])])));
    for (const [name, rows] of [['constraints', body.constraints], ['signals', body.signals]]) if (rows) pieces.push(element('section', { class: 'result-section' }, element('h3', {}, name), dataTable(['ID', 'State'], rows.map(item => [item.id, name === 'constraints' ? badge(item.enforced ? 'Enforced' : 'NOT ENFORCED', item.enforced ? '' : 'warn') : `${item.on}: ${item.delta}`]))));
    if (body.enforced !== undefined) pieces.push(badge(body.enforced ? 'Enforced' : 'NOT ENFORCED', body.enforced ? '' : 'warn'));
    if (body.episodes) pieces.push(dataTable(['Episode', 'Status', 'Outcome'], body.episodes.map(episode => [episode.id, episode.status, episode.outcome ?? ''])));
    if (body.ranked) pieces.push(element('section', { class: 'result-section' }, element('h3', {}, 'Candidate ranking'), dataTable(['Item', 'Prior', 'Learned', 'Score'], body.ranked.map(item => [item.item, item.prior, item.learned, item.score]))));
    if (body.vetoed?.length) pieces.push(element('section', { class: 'result-section' }, element('h3', {}, 'Vetoes'), body.vetoed.map(item => element('p', { class: 'warning' }, `${item.item}: ${item.reason}`))));
    if (body.conflicts?.length) pieces.push(element('section', { class: 'result-section' }, element('h3', {}, 'Conflicts'), element('pre', {}, pretty(body.conflicts))));
    if (body.learned) pieces.push(element('section', { class: 'result-section' }, element('h3', {}, 'Learning deltas'), dataTable(['Source', 'Relation', 'Target', 'Delta'], body.learned.map(item => [item.src, item.relation, item.dst, item.delta]))));
    if (body.replayed) pieces.push(badge('Idempotent replay'));
    return pieces;
  }
  function prepareAgain(scope, result) {
    const operation = catalog.find(item => item.id === result.operation_id);
    if (scope !== 'all' && !scope.split(',').includes(operation.group)) return;
    store().selected[scope] = operation.id;
    const input = result.input;
    Object.assign(draftFor(operation), { path: { ...input.path }, query: { ...input.query }, raw: input.raw_body ?? '', sendKey: input.idempotency_key !== undefined, key: input.idempotency_key ?? '', auth: input.auth ?? 'auto', mode: 'json', fieldErrors: {} });
    render();
  }
  function outputPanel(scope) {
    const state = store();
    const result = state.result;
    return element('section', { class: 'operation-output' }, element('div', { class: 'editor-head' }, element('h2', {}, 'Execution result'), result && button('download', 'Export execution', () => download('brain-execution.json', result), { iconOnly: true })),
      element('div', { class: 'tabs' }, ['response', 'request', 'history'].map(tab => element('button', { type: 'button', disabled: ui.busy(), class: state.resultTab === tab ? 'active' : '', onclick: () => { state.resultTab = tab; render(); } }, tab[0].toUpperCase() + tab.slice(1)))),
      state.resultTab === 'history' ? element('div', { class: 'execution-history' }, state.history.length ? state.history.map(entry => element('button', { class: 'execution-row', type: 'button', disabled: ui.busy(), onclick: () => { state.result = entry; state.resultTab = 'response'; render(); } }, badge(entry.response.status || 'ERR', entry.response.status >= 400 || !entry.response.status ? 'error' : ''), element('code', {}, `${entry.request.method} ${entry.request.path}`), element('small', {}, `${entry.ms} ms`))) : element('p', { class: 'muted' }, 'No executions.'))
        : !result ? element('div', { class: 'placeholder' }, icon('activity'), element('p', {}, 'No operation executed.'))
          : element('div', { class: 'result-content', 'data-execution-id': result.id, 'data-status': result.response.status },
            element('div', { class: 'execution-meta' }, badge(`HTTP ${result.response.status || 'NO RESPONSE'}`, result.response.status >= 400 || !result.response.status ? 'error' : ''), badge(result.effect, result.effect === 'unknown' ? 'warn' : ''), element('span', { class: 'mono' }, `${result.ms} ms`)),
            element('code', { class: 'request-route' }, `${result.request.method} ${result.request.path}`),
            result.effect === 'unknown' && element('p', { class: 'warning' }, 'Unknown write outcome. Inspect the Brain before retrying.'),
            state.resultTab === 'request' ? element('pre', { class: 'raw-response' }, pretty(result.request)) : [summary(result.response.body, scope), element('details', { class: 'response-headers' }, element('summary', {}, 'Response headers'), element('pre', {}, pretty(result.response.headers))), element('h3', {}, 'Complete response'), element('pre', { class: 'raw-response', id: 'operation-response' }, pretty(result.response.body))],
            button('copy', 'Prepare same request', () => prepareAgain(scope, result))));
  }
  return {
    async load() {
      const [operations, contract] = await Promise.all([api('/api/operations'), fetch('/contracts/brain.openapi.json').then(response => response.json())]);
      catalog = operations.operations; schemas = contract.components.schemas;
    },
    view(scope = 'all', embedded = false) {
      const operation = selectedOperation(scope);
      if (!operation) return element('div', { class: 'workspace' }, 'Operation catalog unavailable.');
      const successful = store().successful;
      return element('div', { class: embedded ? 'explorer' : 'workspace explorer' }, element('div', { class: 'workspace-head' }, element('h2', {}, scope === 'all' ? 'Native Brain API' : scope.split(',').map(group => groups[group]).join(' / ')), badge(`${successful.size} / ${catalog.length} successful operations this session`)), element('div', { class: 'operation-layout' }, inputPanel(scope, operation), outputPanel(scope)));
    },
  };
}
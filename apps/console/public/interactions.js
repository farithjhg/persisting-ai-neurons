// Interactions: an agent's live MCP calls on a local brain (the journal), grouped by episode, plus learned weights.
// Read-only. Polls /api/interactions while the view is open and redraws only its own subtree.
import { episodes, learningSummary, duration, sourceLabel } from './interactions-model.js';

const POLL_MS = 2000;
const short = tool => tool.replace(/^brain_/, '').replace(/_episode$/, '');
const clock = ts => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const stamp = ts => new Date(ts * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
const plural = (count, word) => `${count} ${word}${count === 1 ? '' : 's'}`;
// A suggestion teaches the brain only once settled: accepted / rejected can teach, pending may still, lapsed never will.
const FATE = { accepted: ['settled: accepted', ''], rejected: ['settled: rejected', ''], pending: ['not settled yet', 'warn'], lapsed: ['lapsed: taught nothing', 'error'] };
const fixed = value => typeof value === 'number' ? value.toFixed(3) : String(value ?? '');

export function createInteractions({ element, icon, badge, api, table }) {
  const state = { entries: [], learned: [], hygiene: null, learnedError: null, next: 0, source: null, exists: false, configured: true, selected: null, live: true, error: '', timer: null, container: null };

  async function poll() {
    if (state.inflight) return;
    state.inflight = true;
    try {
      const result = await api(`/api/interactions?after=${state.next}`);
      state.configured = result.configured !== false;
      state.source = result.brain ? `${result.brain}/${result.journal}` : null;
      state.exists = !!result.exists;
      if (result.reset) state.entries = [];
      const changed = result.entries.length > 0 || result.reset || JSON.stringify(result.learned) !== JSON.stringify(state.learned) || JSON.stringify(result.hygiene ?? null) !== JSON.stringify(state.hygiene) || state.error;
      state.hygiene = result.hygiene ?? null;
      state.entries.push(...result.entries);
      state.learned = result.learned ?? [];
      if (result.learned_error !== state.learnedError) { state.learnedError = result.learned_error ?? null; draw(); }
      state.next = result.next ?? 0;
      state.error = '';
      if (changed || !state.container?.childElementCount) draw();
    } catch (error) { state.error = error.message; draw(); }
    finally { state.inflight = false; }
  }
  function schedule() {
    clearTimeout(state.timer);
    if (!state.live || !state.container?.isConnected) { state.timer = null; return; }
    state.timer = setTimeout(async () => { await poll(); schedule(); }, POLL_MS);
  }

  const code = text => element('code', {}, text);
  function fate(id, group) {
    const suggestion = group?.suggestions.find(item => item.id === id);
    if (!suggestion) return null;
    const [label, tone] = FATE[suggestion.fate] ?? [suggestion.fate, ''];
    return badge(label, tone);
  }
  function summary(entry, group) {
    const args = entry.args ?? {}; const result = entry.result ?? {}; const error = entry.error ?? {};
    if (!entry.ok) {
      if (error.code === 'vetoed') return element('div', { class: 'ix-veto' }, element('strong', {}, `${error.item ?? args.item} vetoed`), element('p', {}, error.reason ?? error.error ?? ''));
      return element('p', { class: 'ix-error' }, `${error.code ?? 'error'}${error.error ? `: ${error.error}` : ''}`);
    }
    switch (entry.tool) {
      case 'brain_open_episode': return element('p', {}, 'Opened ', code(result.id ?? ''), ` (${result.kind ?? args.kind})`);
      case 'brain_record': return element('p', {}, `Recorded ${args.kind}: `, (args.mentions ?? []).map(code), (result.conflicts ?? []).length ? badge(`${result.conflicts.length} conflicts`, 'warn') : null);
      case 'brain_commit': return element('p', {}, 'Committed ', code(args.item ?? ''), args.qty ? ` x${args.qty}` : '');
      case 'brain_withdraw': return element('p', {}, 'Withdrew ', code(args.commitment ?? ''));
      case 'brain_suggest': return element('div', {},
        element('p', {}, `Suggested ${args.need ?? ''}${args.for ? ` for ${args.for}` : ''}: `, result.winner ? code(result.winner.item) : element('em', {}, 'no winner'), ' ', fate(result.suggestion, group)),
        (result.ranked ?? []).length ? table(['Candidate', 'Prior', 'Learned', 'Score'], result.ranked.map(item => [item.item, item.prior ?? 0, item.learned ?? 0, item.score ?? 0])) : null,
        (result.vetoed ?? []).map(item => element('div', { class: 'ix-veto' }, element('strong', {}, `${item.item} vetoed`), element('p', {}, item.reason ?? ''))));
      case 'brain_settle': return element('p', {}, 'Settled ', code(args.suggestion ?? ''), ' as ', badge(args.outcome ?? '', args.outcome === 'accepted' ? '' : 'warn'));
      case 'brain_close_episode': return element('div', {},
        element('p', {}, `Closed as ${args.outcome ?? ''}. `, (result.learned ?? []).length ? `Learned ${result.learned.length} weight change(s):` : 'Nothing learned.'),
        (result.learned ?? []).length ? table(['Link', 'Signal', 'Delta'], result.learned.map(item => [`${item.src} -${item.relation}-> ${item.dst}`, item.signal, item.delta])) : null);
      case 'brain_get_episode': return element('p', {}, 'Read ', code(args.episode ?? ''), result.status ? ` (${result.status})` : '');
      case 'brain_status': return element('p', {}, 'Read brain status');
      case 'initialize': return element('p', {}, `Session started: ${(result.tools ?? []).length} tools offered`);
      case 'brain_advance_episode': return element('p', {}, 'Advanced', args.to_task ? ` to ${args.to_task}` : '');
      default: return entry.args ? element('p', { class: 'muted' }, code(JSON.stringify(entry.args).slice(0, 160))) : element('p', { class: 'muted' }, 'Details not journaled for this tool.');
    }
  }
  function call(entry, group) {
    return element('li', { class: `ix-call ${entry.ok ? '' : entry.error?.code === 'vetoed' ? 'vetoed' : 'failed'}` },
      element('div', { class: 'ix-meta' }, element('span', { class: 'mono' }, clock(entry.ts)), badge(short(entry.tool), entry.ok ? '' : entry.error?.code === 'vetoed' ? 'warn' : 'error'), element('small', { class: 'mono muted' }, `${fixed(entry.ms).replace(/0+$/, '').replace(/\.$/, '')} ms`), entry.source ? badge(`by ${entry.source}`, 'source') : null),
      element('div', { class: 'ix-body' }, summary(entry, group), element('details', {}, element('summary', {}, 'Raw'), element('pre', {}, JSON.stringify(entry, null, 2)))));
  }

  function content() {
    if (!state.configured) return [element('div', { class: 'placeholder' }, icon('eye-off'), element('p', {}, 'Interactions are off in client-demo mode.'))];
    const groups = episodes(state.entries);
    const selected = groups.find(group => group.id === state.selected) ?? groups[0];
    const vetoes = state.entries.filter(entry => entry.error?.code === 'vetoed').length;
    const learning = learningSummary(groups);
    return [
      element('div', { class: 'workspace-head' },
        element('div', {}, element('p', { class: 'muted' }, 'Every MCP tool call the agent made on this brain, newest episode first. Read from the brain directory; no token, no lock.')),
        element('div', { class: 'toolbar' }, badge(state.live ? 'Live' : 'Paused', state.live ? '' : 'warn'), badge(plural(state.entries.length, 'call')), badge(vetoes === 1 ? '1 veto' : `${vetoes} vetoes`, vetoes ? 'warn' : ''), learning.lapsed ? badge(`${learning.lapsed} of ${learning.total} suggestions lapsed`, 'error') : null,
          element('button', { type: 'button', onclick: () => { state.live = !state.live; draw(); schedule(); } }, icon(state.live ? 'pause' : 'play'), state.live ? 'Pause' : 'Resume'))),
      element('p', { class: 'mono muted ix-source' }, state.source ?? ''),
      state.error ? element('div', { class: 'notice', role: 'alert' }, element('p', {}, state.error)) : null,
      learning.total ? learningNotice(learning) : null,
      !state.exists ? element('div', { class: 'placeholder' }, icon('radio'), element('p', {}, 'No journal yet. It appears with the first tool call from python -m examples.repo_brain.mcp (or neurons.mcp --journal).')) :
      element('div', { class: 'activity-grid ix-grid' },
        element('section', {}, element('h3', {}, 'Episodes'), groups.map(group => element('button', { class: `episode-row ${group === selected ? 'selected' : ''}`, onclick: () => { state.selected = group.id; draw(); } },
          element('span', { class: 'ix-episode' }, element('span', {}, code(group.id), element('small', { class: 'muted' }, ` ${plural(group.calls.length, 'call')}`)),
            element('small', { class: 'muted' }, `${stamp(group.first)} · ${duration(group.duration)} · ${sourceLabel(group.sources)}`)),
          element('span', { class: 'toolbar' }, group.vetoes ? badge(`${group.vetoes} vetoed`, 'warn') : null, group.suggestions.some(item => item.fate === 'lapsed') ? badge(`${group.suggestions.filter(item => item.fate === 'lapsed').length} lapsed`, 'error') : null, group.status ? badge(group.outcome ? `${group.status}: ${group.outcome}` : group.status, group.status === 'open' ? 'warn' : '') : null)))),
        element('section', { class: 'episode-detail' }, selected ? [element('h3', {}, selected.id, selected.kind ? element('small', { class: 'muted' }, ` ${selected.kind}`) : null),
          element('p', { class: 'muted' }, `${stamp(selected.first)} · ${duration(selected.duration)} · ${sourceLabel(selected.sources)}`),
          element('ol', { class: 'ix-timeline' }, selected.calls.map(entry => call(entry, selected)))] : null)),
      hygieneSection(),
      element('section', { class: 'section ix-learned' }, element('h3', {}, 'Learned weights'),
        state.learnedError ? element('div', { class: 'notice', role: 'alert' }, element('p', {}, state.learnedError)) : null,
        state.learned.length ? table(['Link', 'Weight now', 'Stored', 'Evidence', 'Updated'], state.learned.map(edge => [`${edge.src} -${edge.rel}-> ${edge.dst}`, fixed(edge.effective), fixed(edge.weight), edge.evidence ? `+${edge.evidence['+'] ?? 0} / -${edge.evidence['-'] ?? 0}` : '', edge.updated_at ? clock(edge.updated_at) : '']))
          : element('p', { class: 'muted' }, 'No learned weights yet: a close turns settled suggestions into them.'),
        element('p', { class: 'muted' }, 'Weight now is what the brain ranks with today: the stored weight decayed by age since its last update. Read by the brain itself, opened read-only.')),
    ];
  }
  // Why learning is starved, in one line: only settled suggestions teach.
  function learningNotice(l) {
    const settled = l.accepted + l.rejected;
    const text = `${settled} of ${l.total} suggestions were settled (accepted ${l.accepted}, rejected ${l.rejected}); ${l.lapsed} lapsed and ${l.pending} still open. Only a settled suggestion teaches the brain: run the suggested check with the check runner, or brain_settle it, before the episode closes.`;
    return element('div', { class: `notice ${l.lapsed > settled ? 'ix-starved' : 'ix-learning'}` }, element('p', {}, element('strong', {}, 'Learning: '), text));
  }
  function hygieneSection() {
    const report = state.hygiene;
    if (!report) return null;
    const l = report.learning ?? {};
    const share = l.taught_share == null ? 'no settled suggestions yet' : `${Math.round(l.taught_share * 100)}% of ${l.settled} settled suggestions taught something`;
    return element('section', { class: 'section ix-hygiene' },
      element('h3', {}, 'Brain health ', badge(report.ok ? 'sound' : 'needs attention', report.ok ? '' : 'warn')),
      element('p', {}, `Learning: ${share} (accepted ${l.accepted ?? 0}, rejected ${l.rejected ?? 0}, lapsed ${l.lapsed ?? 0}, pending ${l.pending ?? 0}).`),
      report.findings.length ? element('ul', { class: 'ix-findings' }, report.findings.map(f => element('li', {},
        badge(f.kind.replace(/_/g, ' '), f.severity === 'warn' ? 'warn' : ''), ' ', code(f.subject), ` ${f.detail}`)))
        : element('p', { class: 'muted' }, 'No findings.'),
      report.tools && Object.keys(report.tools.tools).length ? element('div', {}, element('h4', {}, `Tools (${report.tools.sessions} sessions recorded)`),
        table(['Tool', 'Offered in sessions', 'Calls', 'Errors'], Object.entries(report.tools.tools).map(([name, t]) => [name, String(t.offered), String(t.calls),
          Object.entries(t.errors).map(([code, n]) => `${code} ${n}`).join(', ')]))) : null,
      element('p', { class: 'muted' }, 'Read-only checks of what the brain holds and how its tools are used (neurons/hygiene.py); nothing is changed.'));
  }
  function draw() {
    if (!state.container) return;
    state.container.replaceChildren(...content().filter(Boolean));
    window.lucide?.createIcons();
  }
  return {
    view() {
      state.container = element('div', { class: 'workspace ix', 'data-view': 'interactions' });
      draw();
      queueMicrotask(async () => { await poll(); schedule(); });
      return state.container;
    },
  };
}

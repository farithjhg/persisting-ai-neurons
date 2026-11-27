// What the Interactions view shows, computed from journal entries alone (no DOM), so it can be tested in Node.
//
// An episode groups its calls and says when it ran, who made the calls (the agent, or a program such as the edit hook,
// which the journal marks with `source`), and what became of each suggestion: a suggestion teaches the brain only when
// it is settled, so one that is still open when the episode closes "lapsed" and taught nothing.

export const NO_EPISODE = '(no episode)';

// The fate of each suggestion in one episode's calls: accepted | rejected | pending (episode still open) | lapsed.
function suggestions(calls, closed) {
  const settled = new Map();
  for (const entry of calls) {
    if (entry.tool === 'brain_settle' && entry.ok && entry.args?.suggestion) settled.set(entry.args.suggestion, entry.args.outcome);
  }
  return calls.filter(entry => entry.tool === 'brain_suggest' && entry.ok && entry.result?.suggestion).map(entry => ({
    id: entry.result.suggestion,
    need: entry.args?.need ?? null,
    for: entry.args?.for ?? null,
    winner: entry.result.winner?.item ?? entry.result.winner ?? null,
    fate: settled.get(entry.result.suggestion) ?? (closed ? 'lapsed' : 'pending'),
  }));
}

export function episodes(entries) {
  const groups = new Map();
  for (const entry of entries) {
    const id = entry.episode ?? NO_EPISODE;
    if (!groups.has(id)) groups.set(id, { id, calls: [], vetoes: 0, status: id === NO_EPISODE ? '' : 'open', outcome: null, first: entry.ts, last: entry.ts, kind: null, sources: {} });
    const group = groups.get(id);
    group.calls.push(entry);
    group.first = Math.min(group.first, entry.ts);
    group.last = Math.max(group.last, entry.ts);
    const source = entry.source ?? 'agent';
    group.sources[source] = (group.sources[source] ?? 0) + 1;
    if (entry.error?.code === 'vetoed') group.vetoes += 1;
    if (entry.tool === 'brain_open_episode' && entry.ok) group.kind = entry.result?.kind ?? entry.args?.kind ?? null;
    if (entry.tool === 'brain_close_episode' && entry.ok) { group.status = 'closed'; group.outcome = entry.args?.outcome ?? null; group.learned = entry.result?.learned ?? []; }
  }
  for (const group of groups.values()) {
    group.suggestions = suggestions(group.calls, group.status === 'closed');
    group.duration = group.last - group.first;
  }
  return [...groups.values()].sort((a, b) => b.last - a.last);
}

// Over all episodes: how many suggestions were settled (and so could teach), and how many lapsed.
export function learningSummary(groups) {
  const counts = { accepted: 0, rejected: 0, pending: 0, lapsed: 0, total: 0 };
  for (const group of groups) for (const s of group.suggestions) { counts[s.fate] = (counts[s.fate] ?? 0) + 1; counts.total += 1; }
  return counts;
}

// "45 s", "22 min", "3 h 5 min", "2 d 4 h".
export function duration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  if (h < 24) return m % 60 ? `${h} h ${m % 60} min` : `${h} h`;
  const d = Math.floor(h / 24);
  return h % 24 ? `${d} d ${h % 24} h` : `${d} d`;
}

// Calls by source, agent first: "12 agent", "9 agent · 3 hook".
export function sourceLabel(sources) {
  return Object.entries(sources).sort(([a], [b]) => (a === 'agent' ? -1 : b === 'agent' ? 1 : a.localeCompare(b)))
    .map(([source, count]) => `${count} ${source}`).join(' · ');
}

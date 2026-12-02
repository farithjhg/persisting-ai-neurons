import { createInteractions } from './interactions.js';
import { createBrainMap } from './brain-map.js';

// The repo brain, read from its directory: what agents asked it (Interactions, with the lessons it keeps) and what it
// knows (Brain map). Read-only; every request carries the console session.
const root = document.querySelector('#app');
const state = { session: '', brain: '', view: 'interactions', error: '' };
const views = [['interactions', 'radio', 'Interactions', 'Agent interactions'], ['brainmap', 'orbit', 'Brain map', 'Brain map']];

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
const badge = (label, style = '') => element('span', { class: `badge ${style}` }, label);
const numeric = value => Number(value).toFixed(3);

async function api(path) {
  const response = await fetch(path, { headers: { 'X-Console-Session': state.session } });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error ?? `Request failed (${response.status})`);
  return result;
}
function table(headers, rows) {
  return element('table', { class: 'data-table' }, element('thead', {}, element('tr', {}, headers.map(header => element('th', {}, header)))), element('tbody', {}, rows.map(row => element('tr', {}, row.map((cell, index) => element('td', { class: index > 0 && typeof cell === 'number' ? 'numeric' : '' }, typeof cell === 'number' ? numeric(cell) : cell))))));
}
const interactions = createInteractions({ element, icon, badge, api, table });
const brainMap = createBrainMap({ element, icon, badge, api });

function sidebar() {
  return element('aside', { class: 'sidebar' },
    element('div', { class: 'sidebar-top' }, element('div', { class: 'brand' }, icon('network'), 'neurons'), element('div', { class: 'edition' }, 'REPO BRAIN')),
    element('nav', { class: 'nav', 'aria-label': 'Views' }, views.map(([view, name, label]) => element('button', { type: 'button', title: label, 'aria-label': label, class: state.view === view ? 'active' : '', onclick: () => { state.view = view; render(); } }, icon(name), label))),
    element('div', { class: 'sidebar-footer' }, element('div', { class: 'scope' }, icon('lock-keyhole'), 'Read-only'), element('code', { class: 'endpoint' }, state.brain || 'no brain')));
}
function render() {
  try { sessionStorage.setItem('neurons-console', state.view); } catch {}
  const [, , , title] = views.find(([view]) => view === state.view);
  root.replaceChildren(element('div', { class: 'shell' }, sidebar(), element('main', { class: 'main' },
    element('header', { class: 'topbar' }, element('div', {}, element('div', { class: 'eyebrow' }, `Local brain / ${state.view}`), element('h1', {}, title))),
    state.error && element('div', { class: 'notice', role: 'alert' }, element('p', {}, state.error)),
    element('div', { class: 'page' }, state.view === 'brainmap' ? brainMap.view() : interactions.view()))));
  window.lucide?.createIcons();
}
try {
  Object.assign(state, await api('/api/bootstrap'));
  try { const saved = sessionStorage.getItem('neurons-console'); if (views.some(([view]) => view === saved)) state.view = saved; } catch {}
  render();
} catch (error) { root.replaceChildren(element('div', { class: 'boot', role: 'alert' }, element('h1', {}, 'Console unavailable'), element('p', {}, error.message))); }

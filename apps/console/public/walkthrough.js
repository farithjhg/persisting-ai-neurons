export const chapters = [
  { id: 'idea', label: 'The idea' }, { id: 'first', label: 'First question' }, { id: 'acquire', label: 'Acquire' },
  { id: 'approve', label: 'Approve' }, { id: 'reuse', label: 'Reuse' }, { id: 'change', label: 'Source change' }, { id: 'safety', label: 'Safety' },
];

const alice = text => ({ speaker: 'Alice', kind: 'customer', text });
const guest = text => ({ speaker: 'Guest', kind: 'customer', text });
const app = text => ({ speaker: 'Application', kind: 'application', text });
const policy = { label: 'Return policy', detail: '30 days / Spain, standard' };
const order = { label: 'Order A', detail: 'Delivered 7 days ago / Alice only' };
const procedure = { label: 'Refresh procedure', detail: 'Bounded source re-check' };
const eligibility = { label: 'Alice: eligible', detail: 'Derived / until return deadline' };
const asked = [alice('Can I return my order?')];
const refused = [...asked, app('Nothing approved yet for this question.')];
const answered = [...asked, app('Eligible for return. Return window: 30 days.')];

export const scenes = [
  { chapter: 'idea', title: 'Less model work, same or better answers', active: ['brain'], metrics: null, chat: [], knowledge: {},
    caption: 'Every repeated question normally costs model calls and source queries. The Brain keeps verified answers so repeats are served from approved knowledge, with provenance and an expiry.' },
  { chapter: 'idea', title: 'Who does what', active: ['customer', 'application', 'sources', 'brain', 'approver', 'llm'], metrics: null, chat: [], knowledge: {},
    caption: 'The application talks to the customer. Source systems hold the truth: orders, policies, menus. The Brain keeps knowledge in two states, candidate and approved; only approved knowledge answers. An optional LLM stays outside the Brain, and this demo calls none.' },
  { chapter: 'first', title: 'Alice asks a question', active: ['customer', 'application', 'brain'], flow: 'Customer -> Application -> Brain', metrics: { model: '0', sources: '0' }, chat: asked, knowledge: {},
    caption: 'Alice asks whether she can return her order. The application sends the question and her order context to the Brain.' },
  { chapter: 'first', title: 'The Brain refuses to guess', active: ['brain', 'application'], flow: 'Brain -> Application', metrics: { model: '0', sources: '0' }, chat: refused, knowledge: {},
    caption: 'No approved knowledge exists for this question, so the Brain says it cannot answer. It never invents a policy.' },
  { chapter: 'acquire', title: 'Acquire evidence from the sources', active: ['sources', 'brain'], flow: 'Source systems -> Brain', metrics: { model: '0', sources: 'read' }, chat: refused, knowledge: { candidates: [policy, order, procedure] },
    caption: 'The integration reads the return policy and Alice\'s order and records them as candidates, each with its source and revision.' },
  { chapter: 'acquire', title: 'Candidates cannot answer', active: ['brain', 'application'], flow: 'Brain -> Application', metrics: { model: '0', sources: '0' }, chat: [...refused, alice('Can I return my order?'), app('Evidence was acquired but is not approved.')], knowledge: { candidates: [policy, order, procedure] },
    caption: 'Observing something is not the same as trusting it. Acquired facts stay unusable until someone with authority approves them.' },
  { chapter: 'approve', title: 'A trusted approver publishes', active: ['approver', 'brain'], flow: 'Approver -> Brain', metrics: { model: '0', sources: '0' }, chat: refused, knowledge: { approved: [policy, order, procedure] },
    caption: 'Approval sets who may reuse the knowledge and until when. For authoritative sources this can be an automatic backend rule; uncertain material, such as model output, needs a person. Customer feedback never grants approval.' },
  { chapter: 'reuse', title: 'First answer: derived, then stored', active: ['brain', 'application'], flow: 'Brain -> Application', metrics: { model: '0', sources: '0' }, chat: answered, knowledge: { approved: [policy, order, procedure, eligibility] },
    caption: 'The approved procedure derives Alice\'s eligibility from the approved policy and order, then stores it as approved knowledge bound to her order and her return deadline. The sources are not read again.' },
  { chapter: 'reuse', title: 'Ask again: served from the Brain', active: ['brain', 'application', 'customer'], flow: 'Brain -> Application -> Customer', metrics: { model: '0', sources: '0' }, chat: [...answered, alice('Can I return my order?'), app('Eligible for return. Return window: 30 days.')], knowledge: { approved: [policy, order, procedure, eligibility] }, highlight: 'Alice: eligible',
    caption: 'Same answer and same evidence, with 0 model calls and 0 source reads. Repeated reasoning is replaced by approved, attributable knowledge.' },
  { chapter: 'reuse', title: 'Each customer gets their own answer', active: ['brain', 'sources'], flow: 'Brain -> Source systems', metrics: { model: '0', sources: 'checked' }, chat: [{ speaker: 'Bob', kind: 'customer', text: 'Can I return my order?' }, app('Not eligible for return under the current policy. Return window: 30 days.')], knowledge: { approved: [policy, procedure, eligibility, { label: 'Bob: not eligible', detail: 'Order delivered 45 days ago' }] },
    caption: 'Alice\'s answer is never reused for Bob. The approved procedure checks Bob\'s own order, delivered 45 days ago, and stores a separate answer for him.' },
  { chapter: 'change', title: 'The policy changes: 30 to 3 days', active: ['sources', 'brain'], flow: 'Source systems -> Brain', metrics: { model: '0', sources: '0' }, chat: answered, knowledge: { approved: [procedure], withdrawn: [policy, order, eligibility] },
    caption: 'When a source changes, every approved answer that depended on it is withdrawn immediately. Nothing stale can be reused.' },
  { chapter: 'change', title: 'Next question: checked again', active: ['brain', 'sources', 'application'], flow: 'Brain -> Source systems -> Brain', metrics: { model: '0', sources: 'checked' }, chat: [...answered, alice('Can I return my order?'), app('Not eligible for return under the current policy. Return window: 3 days.')], knowledge: { approved: [procedure, { label: 'Return policy', detail: '3 days / revision 2' }, { label: 'Order A', detail: 'Re-read / revision 2' }, { label: 'Alice: not eligible', detail: 'Derived from revision 2' }], withdrawn: [policy, order, eligibility] },
    caption: 'The approved procedure re-reads the policy and Alice\'s order at the new revision. Her 7-day-old order is no longer eligible, so the answer is derived again instead of being served stale.' },
  { chapter: 'safety', title: 'Virtual Waiter: missing context means a question', active: ['customer', 'application', 'brain'], flow: 'Brain -> Application', metrics: { model: '0', sources: '0' }, chat: [guest('What drink pairs with Ribeye Steak?'), app('Please provide the guest\'s allergies first.')], knowledge: { approved: [{ label: 'Menu', detail: 'Drinks, allergens, availability' }, procedure] },
    caption: 'Even with an approved menu, a pairing requires declared allergies. The Brain asks for the missing information instead of guessing.' },
  { chapter: 'safety', title: 'The allergy is respected and remembered', active: ['customer', 'application', 'brain'], flow: 'Brain -> Application', metrics: { model: '0', sources: '0' }, chat: [guest('I have a dairy allergy.'), app('Recorded for this conversation. Now ask your question.'), guest('What drink pairs with Ribeye Steak?'), app('Recommended pairing: Malbec Reserve.')], knowledge: { approved: [{ label: 'Menu', detail: 'Drinks, allergens, availability' }, procedure, { label: 'Pairing for dairy allergy', detail: 'Malbec Reserve' }] },
    caption: 'The dairy declaration stays in the session, so the dairy drink is excluded and follow-up questions do not need to repeat it.' },
  { chapter: 'safety', title: 'Incomplete data: no recommendation', active: ['sources', 'brain', 'application'], flow: 'Source systems -> Brain', metrics: { model: '0', sources: 'checked' }, chat: [guest('What drink pairs with Ribeye Steak?'), app('The menu cannot verify this right now. No recommendation issued.')], knowledge: { approved: [procedure, { label: 'Menu', detail: 'Re-read / allergen data incomplete' }], withdrawn: [{ label: 'Menu', detail: 'Previous revision' }, { label: 'Pairing for dairy allergy', detail: 'Depended on the old menu' }] },
    caption: 'If the menu\'s allergen information becomes incomplete, the old menu and pairing are withdrawn. The re-read menu cannot support a safe pairing, so the Brain withholds the recommendation instead of reusing an old one.' },
  { chapter: 'safety', title: 'Now try it live', active: ['brain'], metrics: null, chat: [], knowledge: {},
    caption: 'Close this walkthrough and run the same steps in DEMO. The step guide at the top shows what to do next, and every request is real.' },
];

const components = [
  ['customer', 'Customer', 'user-round', 'Asks questions'], ['application', 'Application', 'workflow', 'Talks to the customer'],
  ['sources', 'Source systems', 'database', 'Orders, policies, menus'], ['approver', 'Approver', 'user-check', 'Grants reuse authority'],
  ['llm', 'Optional LLM', 'sparkles', 'Outside the Brain / not called'],
];
export const sceneSeconds = 8;

export function createWalkthrough({ element, icon }) {
  let active;
  return { open() {
    if (active) return;
    const opener = document.activeElement;
    let index = 0;
    let timer;
    const dialog = element('dialog', { class: 'demo-dialog walkthrough-dialog', 'aria-labelledby': 'walkthrough-title' });
    active = dialog;
    const control = (symbol, label, action, disabled = false) => element('button', { type: 'button', class: 'icon-button', title: label, 'aria-label': label, disabled, onclick: action }, icon(symbol));
    const stop = () => { clearTimeout(timer); timer = null; };
    const close = () => { stop(); dialog.close(); dialog.remove(); active = null; if (opener?.isConnected) opener.focus(); };
    const go = next => { index = Math.max(0, Math.min(scenes.length - 1, next)); if (timer) schedule(); render(); };
    const schedule = () => { clearTimeout(timer); timer = setTimeout(() => { if (index === scenes.length - 1) { stop(); render(); } else go(index + 1); }, sceneSeconds * 1000); };
    const toggle = () => { if (timer) stop(); else { if (index === scenes.length - 1) index = 0; schedule(); } render(); };
    const card = (item, state) => element('li', { class: `walkthrough-item ${state}` }, element('strong', {}, item.label), element('small', {}, item.detail));
    const render = () => {
      const scene = scenes[index];
      const focused = dialog.contains(document.activeElement) ? document.activeElement.getAttribute('aria-label') : null;
      const { candidates = [], approved = [], withdrawn = [] } = scene.knowledge;
      const component = ([id, name, symbol, role]) => element('div', { class: `walkthrough-component ${scene.active.includes(id) ? 'is-active' : ''}`, 'data-component': id }, icon(symbol), element('strong', {}, name), element('small', {}, role));
      const stage = element('section', { class: 'walkthrough-stage', 'aria-label': 'System diagram' },
        element('div', { class: 'walkthrough-row' }, components.slice(0, 2).map(component)),
        element('div', { class: `walkthrough-brain ${scene.active.includes('brain') ? 'is-active' : ''}`, 'data-component': 'brain' },
          element('div', { class: 'walkthrough-brain-title' }, icon('network'), element('strong', {}, 'Brain'), element('small', {}, 'Reusable knowledge')),
          element('div', { class: 'walkthrough-states' },
            element('div', {}, element('h4', {}, 'Candidates'), element('small', {}, 'Observed, cannot answer'), candidates.length ? element('ul', {}, candidates.map(item => card(item, 'candidate'))) : element('p', { class: 'muted' }, 'None')),
            element('div', {}, element('h4', {}, 'Approved'), element('small', {}, 'Can answer until expiry'), approved.length ? element('ul', {}, approved.map(item => card(item, item.label === scene.highlight ? 'approved is-used' : 'approved'))) : element('p', { class: 'muted' }, 'None')),
            withdrawn.length > 0 && element('div', {}, element('h4', {}, 'Withdrawn'), element('small', {}, 'Source changed'), element('ul', {}, withdrawn.map(item => card(item, 'withdrawn')))))),
        element('div', { class: 'walkthrough-row' }, components.slice(2).map(component)),
        scene.flow && element('p', { class: 'walkthrough-flow' }, icon('arrow-right'), scene.flow));
      const side = element('aside', { class: 'walkthrough-side', 'aria-label': 'Conversation and measured work' },
        element('h4', {}, 'Conversation'), scene.chat.length ? element('div', { class: 'walkthrough-chat' }, scene.chat.map(line => element('div', { class: `demo-chat-turn ${line.kind}` }, element('small', {}, line.speaker), element('p', {}, line.text)))) : element('p', { class: 'muted' }, 'No messages yet.'),
        scene.metrics && element('div', { class: 'walkthrough-metrics' }, element('div', {}, element('strong', {}, scene.metrics.model), element('small', {}, 'Model calls')), element('div', {}, element('strong', {}, scene.metrics.sources), element('small', {}, 'Source reads'))));
      dialog.replaceChildren(
        element('header', { class: 'demo-header' }, element('div', { class: 'demo-brand' }, icon('network'), element('div', {}, element('h2', { id: 'walkthrough-title' }, 'How knowledge reuse works'), element('p', {}, 'Illustrated walkthrough / no requests are sent'))),
          control('x', 'Close walkthrough', close)),
        element('nav', { class: 'demo-chapters', 'aria-label': 'Walkthrough chapters' }, chapters.map(chapter => element('button', { type: 'button', 'aria-label': `Chapter: ${chapter.label}`, 'aria-current': chapter.id === scene.chapter ? 'step' : null, onclick: () => go(scenes.findIndex(item => item.chapter === chapter.id)) }, chapter.label))),
        element('div', { class: 'walkthrough-body' }, element('h3', { id: 'walkthrough-scene-title' }, scene.title), element('p', { class: 'walkthrough-caption' }, scene.caption), element('div', { class: 'walkthrough-layout' }, stage, side)),
        element('footer', { class: 'walkthrough-controls' }, element('div', { class: 'toolbar' }, control('skip-back', 'Previous scene', () => go(index - 1), index === 0), control(timer ? 'pause' : 'play', timer ? 'Pause walkthrough' : 'Play walkthrough', toggle), control('skip-forward', 'Next scene', () => go(index + 1), index === scenes.length - 1)),
          element('output', { class: 'mono', 'aria-label': 'Scene position' }, `${index + 1} / ${scenes.length}`)));
      window.lucide?.createIcons();
      if (focused) (dialog.querySelector(`[aria-label="${focused}"]`) ?? dialog.querySelector('[aria-label="Close walkthrough"]'))?.focus({ preventScroll: true });
    };
    dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    dialog.addEventListener('keydown', event => {
      if (event.key === 'ArrowRight') { event.preventDefault(); go(index + 1); }
      if (event.key === 'ArrowLeft') { event.preventDefault(); go(index - 1); }
    });
    document.body.append(dialog); render(); dialog.showModal();
  } };
}

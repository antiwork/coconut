// The parts of the interface that a sentence can change (the one Decisions call, docs/exact.md "POST /v1/decide").
// Each element has an id, a plain name, other names a person may say, and the operations it allows. The decision
// model chooses from these ids; it generates no interface. The local matcher below is the demo's decision, with no Mac.
// The one bar applies `tab_bar`, `text_size` and `reset_all` (app.ts, layoutChange); the service's port names the rest.

export const OPERATIONS = ['hide', 'show', 'move_first', 'move_last', 'bigger', 'smaller', 'compact', 'roomy', 'as_list', 'as_cards', 'one_column', 'recolor', 'reset_all'] as const;
export type Operation = (typeof OPERATIONS)[number];
// The colors that `recolor` takes, as the page's tokens name them (page.css).
export const COLORS = ['green', 'blue', 'purple', 'orange', 'pink', 'red'] as const;

// `look` names a field of the layout's `look` map, and `values` the value that each operation sets there ('' clears it).
export interface Element { id: string; name: string; says: string[]; ops: Operation[]; tab?: string; look?: string; values?: Partial<Record<Operation, string>> }

const TAB_OPS: Operation[] = ['hide', 'show', 'move_first', 'move_last'];
const SEEN: Operation[] = ['hide', 'show'];

// `tab` is the kind of a tab in the arrangement (exact/app.ts, KINDS), or `search` for the system search tab.
export const ELEMENTS: Element[] = [
  { id: 'tab_inbox', name: 'the Inbox tab', says: ['inbox', 'to-dos tab', 'cards tab'], ops: TAB_OPS, tab: 'inbox' },
  { id: 'tab_chats', name: 'the Chats tab', says: ['chats', 'chat tab', 'conversations', 'messages tab'], ops: TAB_OPS, tab: 'chats' },
  { id: 'tab_pages', name: 'the Pages tab', says: ['pages', 'pages tab', 'library'], ops: TAB_OPS, tab: 'pages' },
  { id: 'tab_grow', name: 'the Grow tab (finance)', says: ['grow', 'finance', 'revenue tab'], ops: TAB_OPS, tab: 'finance' },
  { id: 'tab_support', name: 'the Support tab', says: ['support', 'help desk'], ops: TAB_OPS, tab: 'support' },
  { id: 'tab_ship', name: 'the Ship tab (product)', says: ['ship', 'product tab'], ops: TAB_OPS, tab: 'product' },
  { id: 'tab_search', name: 'the Search tab', says: ['search', 'magnifying glass'], ops: TAB_OPS, tab: 'search' },
  { id: 'tab_bar', name: 'the tab bar at the bottom; hide leaves only the Inbox and the Ask Coconut bar', says: ['tab bar', 'tabs at the bottom', 'one bar'], ops: SEEN },
  { id: 'ask_bar', name: 'the Ask Coconut bar above the tab bar', says: ['ask coconut', 'ask bar', 'the bar at the bottom', 'prompt bar'], ops: SEEN },
  { id: 'inbox_hint', name: 'the hint line under the Inbox cards ("Swipe right to dismiss")', says: ['hint', 'swipe hint', 'instructions', 'the help line', 'swipe right to dismiss'], ops: SEEN },
  { id: 'inbox_options', name: 'the answer options on each Inbox card; hide keeps only the recommended option', says: ['options', 'choices', 'answers', 'recommended', 'only the recommended'], ops: SEEN, look: 'inbox.options', values: { hide: 'recommended', show: '' } },
  { id: 'inbox_cards', name: 'how the Inbox shows its cards: a stack of one card at a time, or a plain list of all cards', says: ['cards', 'stack', 'list', 'one at a time', 'all cards'], ops: ['as_list', 'as_cards'] },
  { id: 'chat_rows', name: 'the rows of the chat list: compact (one line each) or roomy (more space)', says: ['rows', 'chat list', 'denser', 'tighter', 'more space', 'airy'], ops: ['compact', 'roomy', 'show'], look: 'chats.rows', values: { compact: 'compact', roomy: 'roomy', show: '' } },
  { id: 'chat_preview', name: 'the preview line of each chat row (the last message); hide shows only the names', says: ['preview', 'last message', 'message preview', 'snippet', 'only the names', 'just the names'], ops: SEEN },
  { id: 'chat_faces', name: 'the faces (avatars) in the chat list', says: ['faces', 'avatars', 'icons in the chat list', 'pictures', 'photos'], ops: ['hide', 'show', 'bigger', 'smaller'], look: 'chats.faces', values: { bigger: 'big', smaller: '' } },
  { id: 'chat_unread', name: 'the unread chats; move_first puts them at the top of the chat list', says: ['unread', 'new messages', 'not read'], ops: ['move_first', 'move_last', 'show'], look: 'chats.order', values: { move_first: 'unread', move_last: '', show: '' } },
  { id: 'page_color', name: 'the color of the open page: its chart, its numbers and its links', says: ['color', 'colour', 'theme', 'accent', 'blue', 'purple', 'orange', 'pink', 'red', 'green'], ops: ['recolor'], look: 'page.color' },
  { id: 'page_numbers', name: 'the big numbers (tiles) at the top of the open page', says: ['numbers', 'figures', 'tiles', 'totals', 'metrics'], ops: ['bigger', 'smaller', 'one_column'], look: 'page.numbers', values: { bigger: 'big', smaller: 'small', one_column: 'one' } },
  { id: 'page_density', name: 'the space of the open page: compact or roomy', says: ['page', 'spacing', 'denser', 'tighter', 'more space'], ops: ['compact', 'roomy', 'show'], look: 'page.density', values: { compact: 'compact', roomy: 'roomy', show: '' } },
  { id: 'page_chart', name: 'the chart of the open page; move_first puts it above the rest of the page', says: ['chart', 'graph', 'plot'], ops: ['move_first', 'move_last'], look: 'page.chart', values: { move_first: 'first', move_last: '' } },
  { id: 'you_spend', name: 'the Spend row in You', says: ['spend', 'cost', 'usage'], ops: SEEN },
  { id: 'text_size', name: 'the size of all text', says: ['text', 'font', 'letters', 'type size'], ops: ['bigger', 'smaller'] },
];

export const elementOf = (id: string): Element | undefined => ELEMENTS.find((e) => e.id === id);

// The words that name an operation, for the fallback only. A word that is common in a question or a request for work
// ("default", "start", "end", "add") names no operation alone: a reset names the look, and "add" is "add back".
const OP_WORDS: [Operation, RegExp][] = [
  ['reset_all', /\b(show everything|put everything back|undo all|(reset|restore) (the )?(layout|look|screen|app|everything|text size)|back to (the )?(normal|default) (layout|look|text size))\b/i],
  ['compact', /\b(compact|denser|tighter)\b/i],
  ['roomy', /\b(roomy|more space|airy)\b/i],
  ['as_list', /\b(as a list|in a list)\b/i],
  ['recolor', /\b(blue|purple|orange|pink|red|green)\b/i],
  ['move_first', /\b(first|leftmost|front|primero|primera|al principio)\b/i],
  ['move_last', /\b(last|rightmost|ultimo|último|ultima|última|al final)\b/i],
  ['bigger', /\b(bigger|larger|increase|grande|mas grande|más grande|aumentar)\b/i],
  ['smaller', /\b(smaller|tiny|decrease|pequeña|pequeño|mas chica|más chica|reducir)\b/i],
  ['hide', /\b(hide|remove|get rid|don'?t show|do not show|no quiero|ocultar|oculta|quitar|quita|sacar|saca|esconde)\b/i],
  ['show', /\b(show|bring back|put back|add back|mostrar|muestra|vuelve|agrega)\b/i],
];

export interface Decision {
  element: string; operation: string; isLayout: number; color: string;
  probabilities: { element: number; operation: number }; ms: number; source: string;
}

// A question is never a change of the look ("What is our default refund policy?"); a request that ends with a
// question mark ("Can you make the text bigger?") still is.
const asks = (t: string): boolean => /^(how|what|why|when|who|whom|whose|which|where|is|are|was|were|do|does|did|has|have)\b/i.test(t)
  || (t.endsWith('?') && !/^(can|could|would|will|please)\b/i.test(t));

// The fallback: a keyword table, not a model. It takes no measurable time (a data source of Exact has no clock).
export const matchLocally = (sentence: string, source: string): Decision => {
  const s = ` ${sentence.toLowerCase()} `;
  const operation = asks(sentence.trim()) ? 'none' : OP_WORDS.find(([, re]) => re.test(s))?.[0] ?? 'none';
  let element = 'none';
  if (operation !== 'reset_all') {
    let best = 0;
    for (const e of ELEMENTS) {
      for (const w of e.says) {
        if (s.includes(w) && w.length > best) {
          best = w.length;
          element = e.id;
        }
      }
    }
  }
  // An operation that the element does not allow is no change of the look ("show the text of the invoice").
  const allowed = elementOf(element)?.ops.includes(operation as Operation) ?? false;
  const isLayout = operation === 'reset_all' || allowed ? 1 : 0;
  return {
    element: isLayout ? element : 'none', operation: isLayout ? operation : 'none', isLayout,
    probabilities: { element: element === 'none' ? 0 : 1, operation: operation === 'none' ? 0 : 1 },
    ms: 0, source, color: COLORS.find((c) => s.includes(c)) ?? 'none',
  };
};

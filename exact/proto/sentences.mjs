// PROTOTYPE (branch proto-live-layout): the test list. Each sentence has the expected element and operation
// ("none none" for a sentence that is not a change of the interface). Run: bun exact/proto/sentences.mjs
import { decideLayout } from './decide.mjs';

export const SENTENCES = [
  ['hide the pages tab', 'tab_pages', 'hide'],
  ['put search first', 'tab_search', 'move_first'],
  ['hide the ask coconut bar', 'ask_bar', 'hide'],
  ['show everything again', 'none', 'reset_all'],
  ['make the text bigger', 'text_size', 'bigger'],
  ['hide spend in the agent view', 'you_spend', 'hide'],
  ['move chats to the end', 'tab_chats', 'move_last'],
  ['I never use Pages, get rid of it', 'tab_pages', 'hide'],
  ['the swipe instructions on the inbox annoy me', 'inbox_hint', 'hide'],
  ['too much text in the chat list, just the names please', 'chat_preview', 'hide'],
  ['I want the conversations to be the first tab', 'tab_chats', 'move_first'],
  ['I can barely read anything', 'text_size', 'bigger'],
  ['can you make it cleaner', 'none', 'none'],
  ['no avatars', 'chat_faces', 'hide'],
  ['bring back the pages tab', 'tab_pages', 'show'],
  ['oculta la pestaña de páginas', 'tab_pages', 'hide'],
  ['pon la búsqueda primero', 'tab_search', 'move_first'],
  ['letra más grande por favor', 'text_size', 'bigger'],
  ['quita las caras de la lista de chats', 'chat_faces', 'hide'],
  ['vuelve todo como estaba', 'none', 'reset_all'],
  ['what did Support do today', 'none', 'none'],
  ['show me the revenue for November', 'none', 'none'],
  ['remind me to call Sahil tomorrow', 'none', 'none'],
  ['¿cuánto gastamos esta semana?', 'none', 'none'],
];

if (import.meta.main) {
  let right = 0;
  const rows = [];
  for (const [sentence, element, operation] of SENTENCES) {
    const d = await decideLayout(sentence);
    const ok = d.operation === operation && (operation === 'reset_all' || operation === 'none' || d.element === element);
    if (ok) right += 1;
    rows.push({ sentence, expected: `${operation} ${element}`, got: `${d.operation} ${d.element}`, isLayout: d.isLayout, pElement: d.probabilities.element, pOperation: d.probabilities.operation, ms: d.ms, source: d.source, ok });
  }
  console.table(rows.map((r) => ({ ...r, sentence: r.sentence.slice(0, 44) })));
  console.log(`${right}/${SENTENCES.length} right`);
}

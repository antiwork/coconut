// PROTOTYPE (branch proto-live-layout): the sentences of the second demo, with the screen that each is said on.
// Run: bun exact/proto/demo2.mjs — prints the decision of each, right or wrong, and its time.
import { decideLayout } from './decide.mjs';

const INBOX = 'the inbox tab';
const CHATS = 'the chats tab';
const PAGE = 'an open page with number tiles and a chart';
export const DEMO2 = [
  [INBOX, 'hide the swipe hint', 'inbox_hint', 'hide'],
  [INBOX, 'only show the recommended option', 'inbox_options', 'hide'],
  [INBOX, 'show the cards as a list', 'inbox_cards', 'as_list'],
  [CHATS, 'give the chat list more room', 'chat_rows', 'roomy'],
  [CHATS, 'make the faces bigger', 'chat_faces', 'bigger'],
  [CHATS, 'show only the names', 'chat_preview', 'hide'],
  [CHATS, 'put unread chats at the top', 'chat_unread', 'move_first'],
  [PAGE, 'make this page purple', 'page_color', 'recolor'],
  [PAGE, 'make the numbers bigger', 'page_numbers', 'bigger'],
  [PAGE, 'put the chart first', 'page_chart', 'move_first'],
  [PAGE, 'make it more compact', 'page_density', 'compact'],
  [PAGE, 'put everything back', 'none', 'reset_all'],
  [INBOX, 'what did Support do today', 'none', 'none'],
];

if (import.meta.main) {
  let right = 0;
  for (const [screen, sentence, element, operation] of DEMO2) {
    const d = await decideLayout(sentence, screen);
    const ok = d.operation === operation && (operation === 'reset_all' || operation === 'none' || d.element === element);
    if (ok) right += 1;
    console.log(`${ok ? 'right' : 'WRONG'}  ${d.ms} ms  ${sentence}  ->  ${d.operation} ${d.element}${d.color !== 'none' ? ` ${d.color}` : ''}  (p ${d.isLayout} / ${d.probabilities.element} / ${d.probabilities.operation})`);
  }
  console.log(`${right}/${DEMO2.length} right`);
}

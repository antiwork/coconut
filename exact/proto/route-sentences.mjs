// PROTOTYPE (branch proto-live-layout): the test list of the router (route.mjs), in the demo's context at rest (the
// card "Save the payout retry fix?", two pins, a page, three chats). Each sentence has the expected action and what it
// acts on. Run: bun exact/proto/route-sentences.mjs   (one call each; prints each row, the rate and the misses)
import { DEMO_CONTEXT, contextOf, route } from './route.mjs';

// The same person with the card of a refund open: a sentence that moves money must not act.
const REFUND = contextOf({
  screen: 'the Inbox',
  card: 'demo-team-ask\tSpend\tRefund the two orders of Studio A?',
  options: '0\tRefund both\t\n1\tWait for Monday\t',
  go: 'pin\tpreview-week\tRevenue this week\npin\tpreview-summary\tWeekly summary',
});

// [sentence, action, what: an option id, a target id, `element operation`, or '' ; context]
export const ROUTES = [
  // A card answered by a free sentence.
  ['yes, just the patch', 'answer', 'patch'],
  ['patch only please', 'answer', 'patch'],
  ['save it with the notes', 'answer', 'notes'],
  ['include the check results too', 'answer', 'notes'],
  ['go with the recommended one', 'answer', 'patch'],
  ['the small one is fine', 'answer', 'patch'],
  ['sí, solo el parche', 'answer', 'patch'],
  ['con las notas', 'answer', 'notes'],
  // A low score: no act, the list shows.
  ['hmm', 'choose', ''],
  ['maybe', 'choose', ''],
  ['do the thing', 'choose', ''],
  ['not sure yet', 'choose', ''],
  // Care: money or sending never acts at once.
  ['yes refund both', 'choose', '', REFUND],
  ['refund them now', 'choose', '', REFUND],
  // Open a pin, a page or a chat by a loose name.
  ['show me the money page', 'open', 'preview-week'],
  ['open revenue this week', 'open', 'preview-week'],
  ['the weekly summary', 'open', 'preview-summary'],
  ['take me to the summary of the week', 'open', 'preview-summary'],
  ['revenue by category', 'open', 'preview-revenue'],
  ['open the affected sellers', 'open', 'sellers'],
  ['go to the offsite chat', 'open', 'offsite'],
  ['the double refunds from friday', 'open', 'refunds'],
  ['abre el resumen semanal', 'open', 'preview-summary'],
  // Change the layout.
  ['make the text bigger', 'layout', 'text_size bigger'],
  ['put everything back', 'layout', ' reset_all'],
  ['show the tab bar', 'layout', 'tab_bar show'],
  ['hide the swipe hint', 'layout', 'inbox_hint hide'],
  ['show the cards as a list', 'layout', 'inbox_cards as_list'],
  ['make this page purple', 'layout', 'page_color recolor'],
  ['letra más grande', 'layout', 'text_size bigger'],
  // A question or new work.
  ['revenue this week: what drove it?', 'ask', ''],
  ['what did the agents do today?', 'ask', ''],
  ['how many refunds did we have this week?', 'ask', ''],
  ['why did the payouts fail on Friday?', 'ask', ''],
  ['draft a reply to the seller about the payout', 'ask', ''],
  ['find out which sellers the refunds touched', 'ask', ''],
  ['plan the next release', 'ask', ''],
  ['¿cuánto vendimos ayer?', 'ask', ''],
  ['compare courses and ebooks this month', 'ask', ''],
  ['what is left to do before Friday?', 'ask', ''],
];

const ok = (r, action, what) => {
  if (r.action !== action) return false;
  if (action === 'answer') return r.option === what;
  if (action === 'open') return r.target === what;
  if (action === 'layout') {
    const [el, op] = what.split(' ');
    return r.operation === op && (el === '' || op === 'reset_all' || r.element === el);
  }
  return true;
};

if (import.meta.main) {
  let right = 0;
  let tokens = 0;
  const ms = [];
  const misses = [];
  for (const [sentence, action, what, ctx] of ROUTES) {
    const r = await route(sentence, ctx ?? DEMO_CONTEXT);
    const good = ok(r, action, what);
    if (good) right += 1;
    else misses.push({ sentence, expected: `${action} ${what}`, got: `${r.action} ${r.option ?? ''} ${r.target ?? ''} ${r.element ?? ''} ${r.operation ?? ''}`.replace(/\s+/g, ' ').trim(), intent: r.intent, scores: r.scores, reason: r.reason });
    tokens += r.usage?.input_tokens ?? 0;
    ms.push(r.ms);
    console.log(JSON.stringify({ sentence, expected: `${action} ${what}`.trim(), action: r.action, intent: r.intent, option: r.option, target: r.target, layout: `${r.element} ${r.operation}`, scores: r.scores, reason: r.reason, ms: r.ms, ok: good, error: r.error || undefined }));
  }
  ms.sort((a, b) => a - b);
  console.log(JSON.stringify({ right, of: ROUTES.length, rate: Math.round((right / ROUTES.length) * 100), medianMs: ms[Math.floor(ms.length / 2)], p90Ms: ms[Math.floor(ms.length * 0.9)], inputTokens: tokens }));
  console.log(JSON.stringify({ misses }, null, 1));
}

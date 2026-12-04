// PROTOTYPE (branch proto-live-layout, never main): the one router of the bar.
//
// One Decisions call (gpt-6-luna) per Enter, and per pause in typing, asks every question at once: the intent, the
// option of the open card, the pin, page or chat that the words name, the change of the layout (decide.mjs), and
// whether the sentence needs the person's care. The rules below turn the answers into one action. A low score never
// acts: it shows the plain list. The agent is not a question: it follows from the space.
//
//   bun exact/proto/route.mjs "yes, just the patch"      prints the route for the demo's context as JSON
//
// The context comes from the app: the open card, and the person's pins, pages and conversations.
// The key comes only from keyOf() of decide.mjs. It is never printed, logged or put in a URL.
import { bodyOf, keyOf } from './decide.mjs';

const MODEL = 'gpt-6-luna';
// The bars of the rules. An intent, an option or a target under its bar shows the list; care over its bar never acts.
export const BARS = { intent: 0.55, option: 0.6, target: 0.5, layout: 0.5, care: 0.5 };
export const INTENTS = {
  answer_card: 'answer the open card: choose one of its options, agree, refuse or say which way to go',
  open: 'go to one of the person\'s pins, pages or chats: show, open or go to a named place; a bare name of a place also means go there',
  layout: 'change how the app looks or is arranged: hide, show, move, resize or recolor a part of the app (tabs, bars, cards, text size) or the look of a page (its color, density, columns), or undo such changes',
  edit_page: 'change what the open page says or holds: add, remove, move or rewrite one of its sections, warnings, tables, sentences or numbers',
  ask: 'ask a question or give new work: about data, agents, the day, numbers, or a task to do; a question that names a page is still a question',
  none: 'none of these, or too vague to tell',
};

const lines = (s) => String(s ?? '').split('\n').filter((l) => l.trim() !== '').map((l) => l.split('\t'));
// The context as the app sends it: tab-separated lines.
export const contextOf = ({ card = '', options = '', go = '', screen = '' }) => {
  const [ref = '', topic = '', title = ''] = lines(card)[0] ?? [];
  return {
    screen,
    card: ref === '' ? null : { ref, topic, title, options: lines(options).map(([id, label, detail = '', rec = '']) => ({ id, label, detail: rec === 'recommended' ? `${detail} Recommended.`.trim() : detail })) },
    go: lines(go).map(([kind, id, name]) => ({ kind, id, name })).filter((g) => g.id && g.name),
  };
};

const goValue = (g) => `${g.kind}:${g.id}`;

export const routeBodyOf = (sentence, ctx) => {
  const base = bodyOf(sentence, ctx.screen);
  const told = [
    ctx.card ? `The open card, about ${ctx.card.topic}, asks: "${ctx.card.title}". Its options: ${ctx.card.options.map((o) => `"${o.label}"${o.detail ? ` (${o.detail})` : ''}`).join('; ')}.` : 'No card is open.',
    ctx.go.length ? `The person's places: ${ctx.go.map((g) => `${g.kind} "${g.name}"`).join('; ')}.` : 'The person has no pins.',
  ].join('\n');
  const input = [...base.input.slice(0, -1), { role: 'developer', content: [{ type: 'input_text', text: told }] }, base.input[base.input.length - 1]];
  const questions = [
    { type: 'choice', name: 'intent', instructions: 'What does the person want the app to do with this message?',
      choices: Object.entries(INTENTS).filter(([k]) => k !== 'edit_page' || ctx.screen === 'a page').map(([value, description]) => ({ value, description })) },
    ...(ctx.card ? [{ type: 'choice', name: 'card_option', instructions: 'If the message answers the open card, which of its options does it choose? Choose none when it chooses no option or is unclear.',
      choices: [...ctx.card.options.map((o) => ({ value: o.id, description: `${o.label}${o.detail ? `: ${o.detail}` : ''}` })), { value: 'none', description: 'no option, or unclear' }] }] : []),
    ...(ctx.go.length ? [{ type: 'choice', name: 'target', instructions: 'If the message asks to go to a place, which one does it describe, even loosely (money means revenue)? When two places fit, choose the pin. Choose none when it names no place.',
      choices: [...ctx.go.map((g) => ({ value: goValue(g), description: `${g.kind}: ${g.name}` })), { value: 'none', description: 'no place' }] }] : []),
    ...base.questions,
    { type: 'predicate', name: 'needs_care', instructions: 'Would doing what the message asks move money, refund, pay, delete something, or send a message to someone outside, so the person should confirm it first?' },
  ];
  return { ...base, input, questions };
};

const answerOf = (r, name) => (Array.isArray(r?.answers) ? r.answers.find((a) => a?.name === name) : undefined);
const pick = (r, name) => {
  const a = answerOf(r, name);
  if (!a || a.type !== 'choice') return { value: 'none', p: 0 };
  const hit = Array.isArray(a.probabilities) ? a.probabilities.find((p) => p.value === a.choice) : undefined;
  return { value: a.choice, p: typeof hit?.probability === 'number' ? hit.probability : typeof a.confidence === 'number' ? a.confidence : 0 };
};
const yes = (r, name) => {
  const a = answerOf(r, name);
  return typeof a?.probability === 'number' ? a.probability : 0;
};
const round2 = (x) => Math.round(x * 100) / 100;

// The rules: from the answers to one action. The reason says why the list shows.
export const actionOf = (r, ctx) => {
  const intent = pick(r, 'intent');
  const option = pick(r, 'card_option');
  const target = pick(r, 'target');
  const element = pick(r, 'element');
  const operation = pick(r, 'operation');
  const color = pick(r, 'color');
  const isLayout = yes(r, 'is_layout_change');
  const care = yes(r, 'needs_care');
  const scores = { intent: round2(intent.p), option: round2(option.p), target: round2(target.p), layout: round2(isLayout), care: round2(care) };
  const out = { intent: intent.value, option: 'none', target: '', targetKind: '', targetName: '', element: element.value, operation: operation.value, color: color.value, scores, reason: '' };
  const g = ctx.go.find((x) => goValue(x) === target.value);
  // A question acts on nothing, so it needs no bar: its answer is a new page that the person can leave.
  if (intent.value === 'ask') return { ...out, action: 'ask' };
  if (intent.p < BARS.intent || intent.value === 'none') return { ...out, action: 'choose', reason: 'unsure' };
  if (intent.value === 'answer_card') {
    if (!ctx.card || option.value === 'none' || option.p < BARS.option) return { ...out, action: 'choose', reason: 'unsure' };
    if (care >= BARS.care) return { ...out, option: option.value, action: 'choose', reason: 'care' };
    return { ...out, option: option.value, action: 'answer' };
  }
  if (intent.value === 'open') {
    if (!g || target.p < BARS.target) return { ...out, action: 'choose', reason: 'unsure' };
    return { ...out, action: 'open', target: g.id, targetKind: g.kind, targetName: g.name };
  }
  if (intent.value === 'edit_page') return { ...out, action: ctx.screen === 'a page' ? 'edit' : 'choose', reason: ctx.screen === 'a page' ? '' : 'unsure' };
  if (intent.value === 'layout') {
    if (isLayout < BARS.layout || operation.value === 'none') return { ...out, action: 'choose', reason: 'unsure' };
    return { ...out, action: 'layout' };
  }
  return { ...out, action: 'ask' };
};

export const route = async (sentence, ctx) => {
  const key = keyOf();
  if (!key) return { action: 'choose', reason: 'no key', ms: 0, error: 'no key' };
  const t0 = performance.now();
  try {
    const reply = await fetch('https://api.openai.com/v1/decisions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${key}` },
      body: JSON.stringify(routeBodyOf(sentence, ctx)),
    });
    const text = (await reply.text()).replace(/sk-[A-Za-z0-9_*.-]+/g, 'sk-[masked]');
    const ms = Math.round(performance.now() - t0);
    const json = JSON.parse(text);
    if (!reply.ok) return { action: 'choose', reason: 'error', ms, error: `HTTP ${reply.status}: ${json?.error?.message ?? ''}`.slice(0, 200) };
    return { ...actionOf(json, ctx), ms, usage: json.usage ?? null, error: '' };
  } catch (error) {
    return { action: 'choose', reason: 'error', ms: Math.round(performance.now() - t0), error: String(error?.message ?? error).slice(0, 200) };
  }
};

// The context of the demo person at rest: the top card, two pins, the other pages and three conversations.
export const DEMO_CONTEXT = contextOf({
  screen: 'the Inbox',
  card: 'demo-retry\tReleases\tSave the payout retry fix?',
  options: 'patch\tPatch only\tSave the small patch for direct review.\trecommended\nnotes\tPatch with notes\tSave a Markdown file with the patch and its check results.',
  go: 'pin\tpreview-week\tRevenue this week\npin\tpreview-summary\tWeekly summary\npage\tpreview-revenue\tRevenue by category\nchat\tsellers\tFind the affected sellers\nchat\trefunds\tFriday refunds sent twice\nchat\toffsite\tPlan the team offsite',
});

if (import.meta.main) {
  const sentence = process.argv.slice(2).join(' ');
  if (process.env.ROUTE_RAW === '1') {
    const reply = await fetch('https://api.openai.com/v1/decisions', {
      method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${keyOf()}` }, body: JSON.stringify(routeBodyOf(sentence, DEMO_CONTEXT)),
    });
    const text = (await reply.text()).replace(/sk-[A-Za-z0-9_*.-]+/g, 'sk-[masked]');
    console.log(text.slice(0, 4000));
  } else console.log(JSON.stringify(await route(sentence, DEMO_CONTEXT)));
}

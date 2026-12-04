// PROTOTYPE (branch proto-live-layout, never main): map one sentence to one change of the interface.
//
//   bun exact/proto/decide.mjs "hide the pages tab"      prints the decision as JSON
//   bun exact/proto/decide.mjs --serve [port]            serves POST /decide on 127.0.0.1 (default 8790)
//   bun exact/proto/decide.mjs --body "hide the pages tab"   prints the request body, with no key and no call
//
// The key comes only from OPENAI_API_KEY or from ~/.config/coconut-proto/openai.env (one line OPENAI_API_KEY=...).
// The key is never printed, logged or put in a URL. Without a key the answer comes from the local keyword matcher and
// says so (`source: "fallback (no key)"`).
import { readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { COLORS, ELEMENTS, OPERATIONS, matchLocally } from './layout-map.ts';

const MODEL = 'gpt-6-luna';
const API = 'https://api.openai.com/v1/decisions';

export const keyOf = () => {
  if (process.env.OPENAI_API_KEY) return process.env.OPENAI_API_KEY.trim();
  try {
    // One line: `OPENAI_API_KEY=<key>` or the bare key.
    const lines = readFileSync(join(homedir(), '.config/coconut-proto/openai.env'), 'utf8').split('\n').map((l) => l.trim());
    const named = lines.find((l) => l.startsWith('OPENAI_API_KEY='));
    if (named) return named.slice('OPENAI_API_KEY='.length).trim().replace(/^["']|["']$/g, '');
    return lines.find((l) => l.startsWith('sk-')) ?? '';
  } catch {
    return '';
  }
};

const OP_NOTES = {
  hide: 'take the part off the screen',
  show: 'put a hidden part back on the screen',
  move_first: 'move a part to the first place or the top: a tab to the left of the tab bar, the unread chats to the top, the chart above the page',
  move_last: 'move a part to the last place or the bottom',
  bigger: 'make a part larger: the text, the faces, the numbers',
  smaller: 'make a part smaller: the text, the faces, the numbers',
  reset_all: 'undo every change of the interface: show everything again, the normal order and size',
  compact: 'less space: smaller rows or a denser page',
  roomy: 'more space: taller rows or an airier page',
  as_list: 'show the cards as a plain list of all cards',
  as_cards: 'show the cards as a stack, one card at a time',
  one_column: 'put the tiles of the page in one column, one under the other',
  recolor: 'change the color of the page',
};

// One request with three questions. The developer message holds the map, so the questions stay short.
// `screen` names what the person looks at (for example `chats`), so a short sentence such as "just the names" has its
// place. It is a hint, not a rule.
export const bodyOf = (sentence, screen = '') => ({
  model: MODEL,
  input: [
    { role: 'developer', content: [{ type: 'input_text', text:
      'You read one message that a person sends to the Coconut iPhone app (English or Spanish). The app can change '
      + 'only these parts of its own interface, and only with these operations:\n'
      + ELEMENTS.map((e) => `- ${e.id}: ${e.name} (also: ${e.says.join(', ')}); operations: ${e.ops.join(', ')}`).join('\n')
      + '\nA question about work, agents, data or the day is not a request to change the interface.' }] },
    ...(screen ? [{ role: 'developer', content: [{ type: 'input_text', text: `The person now looks at ${screen}.` }] }] : []),
    { role: 'user', content: [{ type: 'input_text', text: sentence }] },
  ],
  questions: [
    { type: 'predicate', name: 'is_layout_change', instructions: 'Is the message a request to change how the app\'s interface looks or is arranged (hide, show, move or resize a part of the screen, or undo such changes)?' },
    { type: 'choice', name: 'element', instructions: 'Which part of the interface does the message name? Choose none when it names no part, or asks to undo all changes.',
      choices: [...ELEMENTS.map((e) => ({ value: e.id, description: e.name })), { value: 'none', description: 'no part of the interface, or all of them' }] },
    { type: 'choice', name: 'operation', instructions: 'Which operation does the message ask for?',
      choices: [...OPERATIONS.map((o) => ({ value: o, description: OP_NOTES[o] })), { value: 'none', description: 'no change of the interface' }] },
    { type: 'choice', name: 'color', instructions: 'For recolor: which color does the message name?',
      choices: [...COLORS.map((c) => ({ value: c })), { value: 'none', description: 'no color' }] },
  ],
});

const answerOf = (answers, name) => (Array.isArray(answers) ? answers.find((a) => a?.name === name) : undefined);
const probOf = (answer) => {
  if (!answer || answer.type === 'refusal') return 0;
  const hit = Array.isArray(answer.probabilities) ? answer.probabilities.find((p) => p.value === answer.choice) : undefined;
  return typeof hit?.probability === 'number' ? hit.probability : typeof answer.confidence === 'number' ? answer.confidence : 0;
};

export const decideLayout = async (sentence, screen = '') => {
  const key = keyOf();
  if (!key) return { ...matchLocally(sentence, 'fallback (no key)'), raw: null };
  const t0 = performance.now();
  let reply;
  try {
    reply = await fetch(API, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${key}` },
      body: JSON.stringify(bodyOf(sentence, screen)),
    });
  } catch (error) {
    return { ...matchLocally(sentence, `fallback (network: ${String(error?.message ?? error).slice(0, 80)})`), raw: null };
  }
  const ms = Math.round(performance.now() - t0);
  // An error message of OpenAI can quote part of the key: every `sk-…` word is masked before anything is printed.
  const text = (await reply.text().catch(() => '')).replace(/sk-[A-Za-z0-9_*.-]+/g, 'sk-[masked]');
  let raw = null;
  try {
    raw = JSON.parse(text);
  } catch {
    raw = { text: text.slice(0, 300) };
  }
  if (!reply.ok) return { ...matchLocally(sentence, `fallback (HTTP ${reply.status}: ${String(raw?.error?.message ?? raw?.text ?? '').slice(0, 160)})`), raw, httpMs: ms };
  const pred = answerOf(raw?.answers, 'is_layout_change');
  const el = answerOf(raw?.answers, 'element');
  const op = answerOf(raw?.answers, 'operation');
  const isLayout = typeof pred?.probability === 'number' ? pred.probability : 0;
  const operation = op?.type === 'choice' ? op.choice : 'none';
  const element = el?.type === 'choice' ? el.choice : 'none';
  const col = answerOf(raw?.answers, 'color');
  const color = col?.type === 'choice' ? col.choice : 'none';
  const yes = isLayout >= 0.5 && operation !== 'none' && (operation === 'reset_all' || element !== 'none');
  return {
    element: yes ? element : 'none', operation: yes ? operation : 'none', isLayout,
    probabilities: { element: probOf(el), operation: probOf(op) }, ms, source: MODEL, color, raw,
  };
};

const serve = (port) => {
  const cors = { 'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': 'Content-Type', 'Access-Control-Allow-Methods': 'POST, OPTIONS' };
  Bun.serve({
    hostname: '127.0.0.1',
    port,
    async fetch(request) {
      if (request.method === 'OPTIONS') return new Response(null, { headers: cors });
      const asked = Date.now();
      const where = new URL(request.url).pathname;
      // The one bar (answer.mjs): the top of a page, and layer 2.
      // The router (route.mjs): one call for the whole intent, at Enter and at a pause in typing (`peek`).
      if (request.method === 'POST' && where === '/route') {
        const { route, contextOf } = await import('./route.mjs');
        const ask = await request.json().catch(() => ({}));
        const out = await route(String(ask.sentence ?? ''), contextOf(ask));
        const { usage, ...rest } = out;
        console.log(JSON.stringify({ where, asked, done: Date.now(), peek: ask.peek === true, sentence: ask.sentence, ...rest, inputTokens: usage?.input_tokens ?? 0, cachedTokens: usage?.input_tokens_details?.cached_tokens ?? 0 }));
        return Response.json(out, { headers: cors });
      }
      if (request.method === 'POST' && ['/top', '/fill', '/edit'].includes(where)) {
        const a = await import('./answer.mjs');
        const ask = await request.json().catch(() => ({}));
        const out = where === '/top' ? a.pageTop(String(ask.id ?? ''))
          : where === '/edit' ? await a.editPage(String(ask.page ?? ''), String(ask.sentence ?? ''), String(ask.markdown ?? ''))
          : await a.fillAnswer(String(ask.question ?? ''), String(ask.page ?? ''));
        console.log(JSON.stringify({ where, asked, done: Date.now(), file: out.file, ask: { ...ask, markdown: ask.markdown ? `${String(ask.markdown).length} chars` : undefined }, ms: out.ms, usage: out.usage, error: out.error }));
        return Response.json(out, { headers: cors });
      }
      if (request.method !== 'POST' || where !== '/decide') return new Response('not found', { status: 404, headers: cors });
      const { sentence, screen } = await request.json().catch(() => ({}));
      const decision = await decideLayout(String(sentence ?? ''), String(screen ?? ''));
      const { raw: _raw, ...out } = decision;
      console.log(JSON.stringify({ sentence, ...out }));
      return Response.json(out, { headers: cors });
    },
  });
  console.log(`decide: 127.0.0.1:${port}/decide (${keyOf() ? MODEL : 'no key: fallback matcher'})`);
};

if (import.meta.main) {
  const [first, ...rest] = process.argv.slice(2);
  if (first === '--serve') serve(Number(rest[0] ?? 8790));
  else if (first === '--body') console.log(JSON.stringify(bodyOf(rest.join(' ')), null, 2));
  else console.log(JSON.stringify(await decideLayout([first, ...rest].join(' '))));
}

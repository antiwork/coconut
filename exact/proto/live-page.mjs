// PROTOTYPE (branch proto-live-layout, never main): a page that fills as sentences arrive.
//
// Layer 1 (Decisions API, gpt-6-luna, about 150 ms) decides for one sentence: a new block or a change of a block, which
// kind of block, where it goes, and for a change which block and which change. The app shows an empty frame at once.
// Layer 2 (Responses API, gpt-6-luna with no reasoning, strict JSON) writes the content of the new block.
//
// The kinds are the parts that the Exact app already draws: number tiles (TileView), a chart of bars (BarChart), a
// list of rows, and a callout (a short coloured title over one or two sentences, as the page guide's callout).
import { keyOf } from './decide.mjs';

export const KINDS = {
  tile: 'one to three headline numbers, such as revenue this week or a count',
  chart: 'a breakdown of one total into named parts, each with a number, such as revenue by category',
  list: 'several items without numbers to compare, such as names, steps or things to do',
  callout: 'one fact that needs attention: a risk, a warning, a decision or a tip, in one or two sentences',
};
export const CHANGES = {
  bigger: 'make the block larger or more visible',
  smaller: 'make the block smaller',
  remove: 'remove the block from the page',
  move_up: 'move the block one place up',
  move_down: 'move the block one place down',
};

const post = async (path, body) => {
  const key = keyOf();
  if (!key) return { error: 'no key' };
  const t0 = performance.now();
  try {
    const reply = await fetch(`https://api.openai.com/v1/${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${key}` },
      body: JSON.stringify(body),
    });
    const text = (await reply.text()).replace(/sk-[A-Za-z0-9_*.-]+/g, 'sk-[masked]');
    const ms = Math.round(performance.now() - t0);
    const json = JSON.parse(text);
    return reply.ok ? { json, ms } : { error: `HTTP ${reply.status}: ${json?.error?.message ?? ''}`.slice(0, 200), ms };
  } catch (error) {
    return { error: String(error?.message ?? error).slice(0, 200) };
  }
};

const describe = (blocks) => blocks.map((b, i) => `${b.id}: block ${i + 1} of ${blocks.length}, a ${b.kind} titled "${b.title}"`).join('\n');

// Layer 1: one request, five questions. `blocks` is the page as it is: [{id, kind, title}].
export const decideBodyOf = (sentence, blocks) => ({
  model: 'gpt-6-luna',
  input: [
    { role: 'developer', content: [{ type: 'input_text', text:
      'A person builds a page by saying one sentence at a time. Each sentence either adds a new block to the page or '
      + 'changes a block that is there. The kinds of block:\n'
      + Object.entries(KINDS).map(([k, d]) => `- ${k}: ${d}`).join('\n')
      + `\nThe page now has ${blocks.length === 0 ? 'no blocks.' : `these blocks, top to bottom:\n${describe(blocks)}`}` }] },
    { role: 'user', content: [{ type: 'input_text', text: sentence }] },
  ],
  questions: [
    { type: 'choice', name: 'action', instructions: 'Does the sentence add a new block with new facts, or change how a block that is already there looks or where it is?',
      choices: [{ value: 'new_block', description: 'the sentence brings new facts or numbers' }, { value: 'change_block', description: 'the sentence asks to change a block that is there, without new facts' }, { value: 'none', description: 'neither' }] },
    { type: 'choice', name: 'kind', instructions: 'For a new block: which kind of block shows these facts best?',
      choices: Object.entries(KINDS).map(([value, description]) => ({ value, description })) },
    { type: 'choice', name: 'place', instructions: 'For a new block: where does it go?',
      choices: [{ value: 'end', description: 'under the other blocks (the usual place)' }, { value: 'top', description: 'above all other blocks, when the sentence says first or top' }] },
    // A choice needs two values at least, so a page with no block asks no target.
    ...(blocks.length === 0 ? [] : [{ type: 'choice', name: 'target', instructions: 'For a change: which block does the sentence name? "The first one" is block 1; "it" or "that" is the last block.',
      choices: [...blocks.map((b, i) => ({ value: b.id, description: `block ${i + 1}: a ${b.kind} titled "${b.title}"` })), { value: 'none', description: 'no block' }] }]),
    { type: 'choice', name: 'change', instructions: 'For a change: which change?',
      choices: [...Object.entries(CHANGES).map(([value, description]) => ({ value, description })), { value: 'none', description: 'no change' }] },
  ],
});

const pick = (answers, name) => {
  const a = Array.isArray(answers) ? answers.find((x) => x?.name === name) : undefined;
  if (!a || a.type !== 'choice') return { value: 'none', p: 0 };
  const hit = Array.isArray(a.probabilities) ? a.probabilities.find((x) => x.value === a.choice) : undefined;
  return { value: a.choice, p: hit?.probability ?? a.confidence ?? 0 };
};

export const decidePage = async (sentence, blocks) => {
  const r = await post('decisions', decideBodyOf(sentence, blocks));
  if (r.error) return { action: 'none', error: r.error, ms: r.ms ?? 0 };
  const out = { ms: r.ms };
  for (const name of ['action', 'kind', 'place', 'target', 'change']) {
    const { value, p } = pick(r.json.answers, name);
    out[name] = value;
    out[`p_${name}`] = p;
  }
  return out;
};

// Layer 2: the content of one block, in strict JSON. Each kind has its own schema.
const obj = (properties) => ({ type: 'object', properties, required: Object.keys(properties), additionalProperties: false });
const SCHEMAS = {
  tile: obj({ title: { type: 'string' }, tiles: { type: 'array', items: obj({ label: { type: 'string' }, value: { type: 'string' }, note: { type: 'string' } }) } }),
  chart: obj({ title: { type: 'string' }, bars: { type: 'array', items: obj({ label: { type: 'string' }, value: { type: 'number' } }) } }),
  list: obj({ title: { type: 'string' }, items: { type: 'array', items: { type: 'string' } } }),
  callout: obj({ title: { type: 'string' }, tone: { type: 'string', enum: ['note', 'tip', 'important', 'warning', 'caution'] }, text: { type: 'string' } }),
};
const RULES = {
  tile: 'One to three tiles. A label of at most 24 characters; a value that is only the number with its unit, short ($95k, 6%, 212); a note of a few words or empty.',
  chart: 'One bar for each named part, in the order said, with its number. The title says what the numbers count.',
  list: 'One short item for each thing said, at most eight.',
  callout: 'The tone: warning for a risk, caution for harm, important for a decision, tip for advice, note for a plain fact. The text is one or two short sentences.',
};

export const fillBodyOf = (sentence, kind, page) => ({
  model: 'gpt-6-luna',
  reasoning: { effort: 'none' },
  input: [
    { role: 'developer', content: `Write the content of one ${kind} block of a page from the person's sentence. Use only the facts of the sentence; invent no number. The title has at most 5 words, in sentence case. ${RULES[kind]}${page ? `\nThe page so far: ${page}` : ''}` },
    { role: 'user', content: sentence },
  ],
  text: { format: { type: 'json_schema', name: `${kind}_block`, schema: SCHEMAS[kind], strict: true } },
});

export const fillBlock = async (sentence, kind, page) => {
  if (!SCHEMAS[kind]) return { error: `unknown kind ${kind}` };
  const r = await post('responses', fillBodyOf(sentence, kind, page));
  if (r.error) return { error: r.error, ms: r.ms ?? 0 };
  const part = (r.json.output ?? []).flatMap((o) => (o.type === 'message' ? o.content ?? [] : [])).find((c) => c.type === 'output_text' || c.type === 'refusal');
  if (!part || part.type === 'refusal') return { error: part?.refusal ?? 'no output', ms: r.ms };
  try {
    return { content: JSON.parse(part.text), ms: r.ms, usage: r.json.usage };
  } catch {
    return { error: 'not JSON', ms: r.ms };
  }
};

if (import.meta.main) {
  const blocks = [];
  for (const s of process.argv.slice(2)) {
    const d = await decidePage(s, blocks);
    console.log(JSON.stringify({ sentence: s, layer1: d }));
    if (d.action === 'new_block') {
      const f = await fillBlock(s, d.kind, blocks.map((b) => b.title).join(', '));
      console.log(JSON.stringify({ layer2: f }));
      blocks.push({ id: `b${blocks.length + 1}`, kind: d.kind, title: f.content?.title ?? d.kind });
    }
  }
}

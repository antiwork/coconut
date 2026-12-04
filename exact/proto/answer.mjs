// PROTOTYPE (branch proto-live-layout, never main): the answer of the one bar, and the edit of a page.
//
// The router (route.mjs, Decisions API) decides what the words want. For a question, a slower model (Responses API,
// FILL_MODEL) writes the answer's blocks in strict JSON; the app shows one spinner until they come. The facts are the
// open page's own words (its file), so the model invents no number. For an edit of the open page, the same model
// rewrites the page's Markdown, and the app gives it to the open page.
//
//   bun exact/proto/answer.mjs "revenue this week: what drove it?"   prints the top of a page and layer 2 as JSON
//
// The key comes only from keyOf() of decide.mjs. It is never printed, logged or put in a URL.
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { keyOf } from './decide.mjs';

// The model names come from the provider's model list (developers.openai.com/api/docs/models, read 2026-12-03).
const FILL_MODEL = 'gpt-6.1-terra';
const PAGES = join(dirname(fileURLToPath(import.meta.url)), '..', 'assets', 'demo', 'pages');
// The pages that the app bundles cannot change. An edit writes the page's Markdown here, one file for each page, and
// this file is the page's words from then on. Remove the folder to start again from the bundled pages.
export const EDITED = join(homedir(), '.config', 'coconut-proto', 'pages');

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

// The words of a page of the demo: the markdown that the page file holds (its `coconut-markdown` script).
export const pageWords = (id) => {
  if (!/^[a-z0-9-]{1,60}$/.test(id)) return '';
  try {
    return readFileSync(join(EDITED, `${id}.md`), 'utf8');
  } catch { /* Not edited yet: the bundled file. */ }
  try {
    const html = readFileSync(join(PAGES, `${id}.html`), 'utf8');
    const m = html.match(/<script type="application\/json" id="coconut-markdown">([\s\S]*?)<\/script>/);
    return m ? JSON.parse(m[1]) : '';
  } catch {
    return '';
  }
};

// The top blocks of a page: its figures as tiles (a table of one row gives a figure for each column; a table of two
// columns gives one for each row), and its first sentence.
export const pageTop = (id) => {
  const words = pageWords(id);
  const cells = (l) => l.split('|').slice(1, -1).map((c) => c.trim());
  const tables = words.split(/\n(?!\|)/).map((b) => b.split('\n').filter((l) => l.trim().startsWith('|')).map(cells)).filter((t) => t.length >= 3);
  const figures = tables.flatMap((t) => (t.length === 3 ? t[0].map((label, i) => [label, t[2][i] ?? ''])
    : t[0].length === 2 ? t.slice(2) : []));
  return {
    id,
    tiles: figures.slice(0, 3).map(([label, value], i) => ({ id: `${id}-${i}`, label, value, note: '', to: '' })),
    line: words.split('\n').find((l) => /^[A-Za-z]/.test(l.trim()))?.trim() ?? '',
  };
};

// The answer: every block in one strict JSON answer. A list may be empty: the app shows only the blocks that came.
const obj = (properties) => ({ type: 'object', properties, required: Object.keys(properties), additionalProperties: false });
const SCHEMA = obj({
  text: { type: 'string' },
  tiles: { type: 'array', items: obj({ label: { type: 'string' }, value: { type: 'string' } }) },
  chart_title: { type: 'string' },
  bars: { type: 'array', items: obj({ label: { type: 'string' }, value: { type: 'number' } }) },
  question: { type: 'string' },
  options: { type: 'array', items: obj({ label: { type: 'string' }, recommended: { type: 'boolean' } }) },
});

export const fillBodyOf = (question, facts) => ({
  model: FILL_MODEL,
  input: [
    { role: 'developer', content: 'You answer a question of a person in the Coconut app, as blocks of a small page. Use only the facts below; invent no number. '
      + 'text: two or three short sentences, at most 200 characters in all. tiles: two headline numbers that answer the question, or none; a label of at most 16 characters, a value of only the number with its unit. '
      + 'chart_title: at most 5 words. bars: four named parts with their numbers when a total splits into parts, else none. '
      + 'question: one decision for the person at the end, or empty when none is needed, at most 60 characters. options: two for the question, each label at most 28 characters, one recommended; none without a question.'
      + `\nThe facts:\n${facts}` },
    { role: 'user', content: question },
  ],
  text: { format: { type: 'json_schema', name: 'answer_blocks', schema: SCHEMA, strict: true } },
});

export const fillAnswer = async (question, pageId) => {
  const facts = pageWords(pageId) || 'Revenue this week is $95,000, up 6% on last week, with 1,284 orders and 12 refunds. Two large payouts wait for review.';
  const r = await post('responses', fillBodyOf(question, facts));
  if (r.error) return { error: r.error, ms: r.ms ?? 0, model: FILL_MODEL };
  const part = (r.json.output ?? []).flatMap((o) => (o.type === 'message' ? o.content ?? [] : [])).find((c) => c.type === 'output_text' || c.type === 'refusal');
  if (!part || part.type === 'refusal') return { error: part?.refusal ?? 'no output', ms: r.ms, model: FILL_MODEL };
  try {
    return { content: JSON.parse(part.text), ms: r.ms, model: FILL_MODEL, usage: r.json.usage ?? null, error: '' };
  } catch {
    return { error: 'not JSON', ms: r.ms, model: FILL_MODEL };
  }
};

// The edit of a page: the page's Markdown (the one the app shows now, else the file's) and one sentence give the new
// Markdown. Chart blocks stay as they are unless the sentence names them. The facts are the page's own. The new
// Markdown goes to the page's file (EDITED). With no sentence, the given Markdown goes back to the file: that is Undo.
const EDIT_SCHEMA = obj({ markdown: { type: 'string' }, summary: { type: 'string' } });
const keep = (pageId, markdown) => {
  mkdirSync(EDITED, { recursive: true });
  const file = join(EDITED, `${pageId}.md`);
  writeFileSync(file, markdown);
  return file;
};
export const editPage = async (pageId, sentence, markdown) => {
  if (!/^[a-z0-9-]{1,60}$/.test(pageId)) return { error: 'No such page.', ms: 0 };
  if (sentence === '') {
    if (!markdown) return { error: 'Nothing to restore.', ms: 0 };
    return { markdown, summary: 'Restored', before: '', file: keep(pageId, markdown), ms: 0, error: '' };
  }
  const before = markdown || pageWords(pageId);
  if (!before) return { error: 'This page has no Markdown to edit.', ms: 0 };
  const r = await post('responses', {
    model: FILL_MODEL,
    input: [
      { role: 'developer', content: 'You edit one page of the Coconut app. The page is GitHub Markdown; a ```chart block holds JSON that draws a chart. '
        + 'Do what the person asks and change nothing else. Keep every chart block and table exact unless the person names it. Use only facts that the page has; invent no number. '
        + 'Return the whole new page in markdown, and in summary one short line of what changed (at most 50 characters).' },
      { role: 'developer', content: `The page now:
${before}` },
      { role: 'user', content: sentence },
    ],
    text: { format: { type: 'json_schema', name: 'page_edit', schema: EDIT_SCHEMA, strict: true } },
  });
  if (r.error) return { error: r.error, ms: r.ms ?? 0 };
  const part = (r.json.output ?? []).flatMap((o) => (o.type === 'message' ? o.content ?? [] : [])).find((c) => c.type === 'output_text');
  try {
    const out = JSON.parse(part?.text ?? '');
    return { markdown: out.markdown, summary: out.summary, before, file: keep(pageId, out.markdown), ms: r.ms, model: FILL_MODEL, usage: r.json.usage ?? null, error: '' };
  } catch {
    return { error: 'not JSON', ms: r.ms };
  }
};

if (import.meta.main) {
  const q = process.argv.slice(2).join(' ');
  console.log(JSON.stringify({ top: pageTop('preview-week') }));
  console.log(JSON.stringify({ layer2: await fillAnswer(q, 'preview-week') }));
}

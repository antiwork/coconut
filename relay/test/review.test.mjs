// The review desk of the relay (src/review.js), with a storage and limits in memory: node --test test/
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { test } from 'node:test';
import { handleReview, ReviewDesk } from '../src/review.js';

const KEY = 'four plain review words';
const TOKEN = 'ab'.repeat(32);
const LINK = 'coconut://pair/' + 'a2b3c4d5'.repeat(30);
const hash = (text) => createHash('sha256').update(text).digest('hex');

// One relay with one desk. `most` is how many requests of one IP each limit lets through.
function relay({ secrets = true, most = 1000, vars = {} } = {}) {
  const stored = new Map();
  const writes = [];
  const storage = {
    get: async (name) => stored.get(name),
    put: async (name, value) => { writes.push(JSON.stringify(value)); stored.set(name, value); },
  };
  const used = new Map();
  const limiter = (name) => ({
    limit: async ({ key }) => {
      used.set(name + key, (used.get(name + key) || 0) + 1);
      return { success: used.get(name + key) <= most };
    },
  });
  const env = { REVIEW_LINKS: limiter('links'), REVIEW_LIMIT: limiter('other'), ...vars };
  if (secrets) Object.assign(env, { REVIEW_KEY_HASH: hash(KEY), REVIEW_HOST_TOKEN_HASH: hash(TOKEN) });
  const desk = new ReviewDesk({ storage }, env);
  env.REVIEW = { idFromName: (name) => name, get: () => ({ fetch: (url, init) => desk.fetch(new Request(url, init)) }) };
  const call = (method, path, { body, token, ip = '192.0.2.1' } = {}) => handleReview(new Request('https://relay' + path, {
    method, body: body === undefined ? undefined : JSON.stringify(body),
    headers: { 'cf-connecting-ip': ip, ...(token ? { authorization: 'Bearer ' + token } : {}) },
  }), env);
  return {
    env, desk, stored, writes,
    ask: (key = KEY, options) => call('POST', '/v1/review/links', { body: { key }, ...options }),
    poll: (wait = 0, token = TOKEN) => call('GET', `/v1/review/requests?wait=${wait}`, { token }),
    answer: (id, body, token = TOKEN) => call('POST', `/v1/review/requests/${id}`, { body, token }),
    health: () => call('GET', '/v1/review/health'),
    call,
  };
}

// The Mac side: polls until one request comes, and answers it.
async function serve(r, body = { link: LINK }) {
  const polled = await r.poll(2);
  assert.equal(polled.status, 200);
  const { requests } = await polled.json();
  assert.equal(requests.length, 1);
  return r.answer(requests[0].id, body);
}

test('another path is not a review route', async () => {
  const r = relay();
  assert.equal(await r.call('GET', '/v1/rendezvous/abc'), null);
  assert.equal(await r.call('GET', '/v1/review/links/' + '0'.repeat(32)), null);
  assert.equal((await r.call('GET', '/v1/review/links')).status, 405);
});

test('without the secrets each route is off', async () => {
  for (const vars of [{}, { REVIEW_KEY_HASH: hash(KEY) }, { REVIEW_HOST_TOKEN_HASH: hash(TOKEN) },
    { REVIEW_KEY_HASH: 'not a hash', REVIEW_HOST_TOKEN_HASH: hash(TOKEN) }]) {
    const r = relay({ secrets: false, vars });
    for (const response of [await r.ask(), await r.poll(), await r.answer('0'.repeat(32), { link: LINK }), await r.health()]) {
      assert.equal(response.status, 503);
      assert.deepEqual(await response.json(), { error: 'off' });
    }
  }
});

test('a wrong key and a wrong host token get 401', async () => {
  const r = relay();
  await r.poll();
  assert.equal((await r.ask('wrong')).status, 401);
  assert.equal((await r.ask(42)).status, 401);
  assert.equal((await r.call('POST', '/v1/review/links')).status, 401);
  assert.equal((await r.poll(0, 'cd'.repeat(32))).status, 401);
  assert.equal((await r.poll(0, KEY)).status, 401);
  assert.equal((await r.answer('0'.repeat(32), { link: LINK }, 'cd'.repeat(32))).status, 401);
  // The review key is no host token, and the host token is no review key.
  assert.equal((await r.ask(TOKEN)).status, 401);
  assert.equal(r.desk.pending.size, 0);
});

test('a person gets the link that the review Mac makes', async () => {
  const r = relay();
  assert.equal((await r.poll()).status, 204);
  const [asked, answered] = await Promise.all([r.ask(), serve(r)]);
  assert.equal(answered.status, 204);
  assert.equal(asked.status, 200);
  assert.equal(asked.headers.get('cache-control'), 'no-store');
  assert.deepEqual(await asked.json(), { link: LINK });
  assert.equal(r.desk.pending.size, 0);
});

test('a waiting poll wakes for a request, and a request goes to one poll only', async () => {
  const r = relay();
  await r.poll();
  const waiting = r.poll(5);
  const asked = r.ask();
  const polled = await waiting;
  const { requests } = await polled.json();
  assert.equal(requests.length, 1);
  assert.equal((await r.poll()).status, 204);
  await r.answer(requests[0].id, { link: LINK });
  assert.equal((await asked).status, 200);
  // The person no longer waits.
  assert.equal((await r.answer(requests[0].id, { link: LINK })).status, 404);
});

test('a Mac that could not make a link, and an answer that is no link', async () => {
  const r = relay();
  await r.poll();
  const [asked] = await Promise.all([r.ask(), serve(r, { error: 'no' })]);
  assert.equal(asked.status, 502);
  assert.deepEqual(await asked.json(), { error: 'failed' });
  for (const body of [{ link: 'https://example.com/' }, { link: 'coconut://pair/short' }, {}, 'text']) {
    assert.equal((await r.answer('0'.repeat(32), body)).status, 400);
  }
});

test('a Mac that never polled, or polled long ago, is offline at once', async () => {
  const r = relay();
  const never = await r.ask();
  assert.equal(never.status, 503);
  assert.deepEqual(await never.json(), { error: 'offline' });
  await r.poll();
  r.stored.set('seen', Date.now() - 91 * 1000);
  assert.equal((await r.ask()).status, 503);
  assert.equal(r.stored.get('hour'), undefined);
});

test('a Mac that does not answer in time is offline', async () => {
  const r = relay({ vars: { REVIEW_ANSWER_SECONDS: '0.05' } });
  await r.poll();
  const asked = await r.ask();
  assert.equal(asked.status, 503);
  assert.deepEqual(await asked.json(), { error: 'offline' });
  assert.equal(r.desk.pending.size, 0);
});

test('the queue takes 8 open requests', async () => {
  const r = relay({ vars: { REVIEW_ANSWER_SECONDS: '0.2' } });
  await r.poll();
  const open = Array.from({ length: 8 }, () => r.ask());
  await new Promise(resolve => setTimeout(resolve, 20));
  const ninth = await r.ask();
  assert.equal(ninth.status, 429);
  assert.deepEqual(await ninth.json(), { error: 'busy' });
  for (const response of await Promise.all(open)) assert.equal(response.status, 503);
});

test('the limits of the hour and of the day', async () => {
  const hourly = relay({ vars: { REVIEW_HOURLY: '2', REVIEW_ANSWER_SECONDS: '0.01' } });
  await hourly.poll();
  await hourly.ask();
  await hourly.ask();
  const third = await hourly.ask();
  assert.equal(third.status, 429);
  assert.deepEqual(await third.json(), { error: 'limit' });
  // A new hour starts a new count.
  hourly.stored.set('hour', { start: Date.now() - 3601 * 1000, used: 2 });
  assert.equal((await hourly.ask()).status, 503);
  const daily = relay({ vars: { REVIEW_DAILY: '1', REVIEW_ANSWER_SECONDS: '0.01' } });
  await daily.poll();
  await daily.ask();
  assert.equal((await daily.ask()).status, 429);
});

test('the limit of one IP comes before the key', async () => {
  const r = relay({ most: 2 });
  await r.poll();
  assert.equal((await r.ask('wrong')).status, 401);
  assert.equal((await r.ask('wrong')).status, 401);
  const third = await r.ask();
  assert.equal(third.status, 429);
  assert.deepEqual(await third.json(), { error: 'limit' });
  assert.equal((await r.ask('wrong', { ip: '192.0.2.2' })).status, 401);
});

test('health says when the review Mac last polled', async () => {
  const r = relay();
  assert.deepEqual(await (await r.health()).json(), { ok: false, seen: null, age: null });
  await r.poll();
  const fresh = await (await r.health()).json();
  assert.equal(fresh.ok, true);
  assert.ok(fresh.age <= 1 && Math.abs(fresh.seen - Date.now() / 1000) <= 2);
  r.stored.set('seen', Date.now() - 120 * 1000);
  const old = await (await r.health()).json();
  assert.equal(old.ok, false);
  assert.equal(old.age, 120);
});

test('no link reaches a log or the storage', async (t) => {
  const lines = [];
  for (const name of ['log', 'info', 'warn', 'error', 'debug']) {
    t.mock.method(console, name, (...words) => lines.push(words.join(' ')));
  }
  const r = relay();
  await r.poll();
  const [asked] = await Promise.all([r.ask(), serve(r)]);
  assert.equal((await asked.json()).link, LINK);
  await r.health();
  const token = LINK.slice('coconut://pair/'.length);
  for (const text of [...lines, ...r.writes, JSON.stringify([...r.stored])]) {
    assert.ok(!text.includes(token) && !text.includes(KEY) && !text.includes(TOKEN));
  }
  assert.equal(lines.length, 0);
});

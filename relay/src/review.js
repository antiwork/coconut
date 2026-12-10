import { createHash, timingSafeEqual } from 'node:crypto';
import { readBytes } from './tunnel.js';

// The review desk gives an App Review person a pairing link of the review Mac (docs/review-instance.md). That Mac has
// no open port, so it asks this relay for work and answers it. A request for a link waits here until the Mac answers.
//
// - `POST /v1/review/links` with the body `{"key": "<review key>"}` asks for a link. It waits up to 20 seconds for the
//   review Mac. It answers 200 `{"link": "coconut://pair/<token>"}`, 401 for a wrong key, 429 `{"error": "limit"}` or
//   `{"error": "busy"}`, 502 `{"error": "failed"}` when the Mac could not make a link, and 503 `{"error": "offline"}`
//   when the Mac did not answer.
// - `GET /v1/review/requests?wait=s` with `Authorization: Bearer <host token>` is the long poll of the review Mac. It
//   answers 200 `{"requests": [{"id": "<id>"}]}`, or 204 when no request comes within s seconds (0 to 25). A request
//   goes to one poll only.
// - `POST /v1/review/requests/<id>` with the host token and `{"link": ...}` or `{"error": true}` answers one request:
//   204, or 404 when the person no longer waits.
// - `GET /v1/review/health` says when the review Mac last polled: `{"ok": true, "seen": <Unix seconds>, "age": <s>}`.
//   `ok` is true while the age is under 90 seconds.
//
// The secrets `REVIEW_KEY_HASH` and `REVIEW_HOST_TOKEN_HASH` hold the SHA-256 of the review key and of the host token,
// as 64 hex characters. Without both, each route answers 503 `{"error": "off"}`: to turn the desk off, delete a secret.
//
// This is the one place where the relay sees a secret in plain text: the link holds the one-time pairing code of the
// review Mac. The owner accepted that for the review space only (relay/README.md). So a link lives only in the memory
// of the two open requests. The relay never stores it and never logs it: this file has no `console` call.

const LINK = /^coconut:\/\/pair\/[a-z2-7]{160,1200}$/;
const MAX_WAIT = 25;
const ANSWER_SECONDS = 20;
const MAX_QUEUE = 8;
// The review Mac polls again at once after each answer, so a poll is never older than MAX_WAIT seconds while it runs.
const SEEN_SECONDS = 90;
const HOUR = 3600 * 1000;

const noStore = { 'Cache-Control': 'no-store' };
const json = (status, body) => Response.json(body, { status, headers: noStore });
const sha256 = (text) => createHash('sha256').update(text).digest();

// True when the SHA-256 of the text is the stored hash. A missing or malformed hash matches nothing.
function matches(text, stored) {
  if (typeof text !== 'string' || !/^[a-f0-9]{64}$/.test(stored || '')) return false;
  return timingSafeEqual(sha256(text), Buffer.from(stored, 'hex'));
}

async function readJSON(request, limit) {
  const bytes = await readBytes(request, limit);
  if (bytes === null) return null;
  try {
    const value = JSON.parse(bytes.toString('utf8'));
    return value && typeof value === 'object' ? value : null;
  } catch { return null; }
}

// Handles the review routes of the Worker. It returns null for any other path.
export async function handleReview(request, env) {
  const url = new URL(request.url);
  const match = /^\/v1\/review\/(links|health|requests)(?:\/([a-f0-9]{32}))?$/.exec(url.pathname);
  if (!match || (match[2] && match[1] !== 'requests')) return null;
  const [, route, id] = match;
  const methods = { links: 'POST', health: 'GET', requests: id ? 'POST' : 'GET' };
  if (request.method !== methods[route]) return new Response(null, { status: 405 });
  const ip = request.headers.get('cf-connecting-ip') || 'unknown';
  const limit = route === 'links' ? env.REVIEW_LINKS : env.REVIEW_LIMIT;
  if (!(await limit.limit({ key: ip })).success) return json(429, { error: 'limit' });
  if (![env.REVIEW_KEY_HASH, env.REVIEW_HOST_TOKEN_HASH].every(hash => /^[a-f0-9]{64}$/.test(hash || ''))) {
    return json(503, { error: 'off' });
  }
  const desk = env.REVIEW.get(env.REVIEW.idFromName('desk'));
  if (route === 'health') return desk.fetch('https://review/health');
  if (route === 'links') {
    const body = await readJSON(request, 1024);
    if (!matches(body?.key, env.REVIEW_KEY_HASH)) return json(401, { error: 'key' });
    return desk.fetch('https://review/links', { method: 'POST' });
  }
  const token = /^Bearer ([a-f0-9]{64})$/.exec(request.headers.get('authorization') || '');
  if (!matches(token?.[1], env.REVIEW_HOST_TOKEN_HASH)) return json(401, { error: 'token' });
  if (!id) {
    const wait = Math.min(MAX_WAIT, Math.max(0, Math.floor(Number(url.searchParams.get('wait')) || 0)));
    return desk.fetch(`https://review/requests?wait=${wait}`);
  }
  const body = await readJSON(request, 4096);
  if (!body || (body.error === undefined && !LINK.test(body.link || ''))) return new Response(null, { status: 400 });
  return desk.fetch(`https://review/requests/${id}`, {
    method: 'POST', body: JSON.stringify(body.error === undefined ? { link: body.link } : { error: true }),
  });
}

// The one desk of the relay. The open requests live only in memory: each one is an open HTTP request, which keeps the
// object awake. Storage holds two things, and neither has a link: when the review Mac last polled, and the counts of
// the hour and of the day.
export class ReviewDesk {
  constructor(ctx, env) {
    this.ctx = ctx;
    this.hourly = Number(env.REVIEW_HOURLY) || 30;
    this.daily = Number(env.REVIEW_DAILY) || 200;
    this.answerSeconds = Number(env.REVIEW_ANSWER_SECONDS) || ANSWER_SECONDS;
    // id -> { taken, settle }. `settle` ends the request of the person with the answer of the Mac.
    this.pending = new Map();
    // Open polls of the review Mac that wait for a request.
    this.waiters = new Set();
  }

  // Counts one request in the window of this name. It returns false, and counts nothing, when the window is full.
  async count(name, length, most) {
    const now = Date.now();
    let window = await this.ctx.storage.get(name);
    if (!window || now - window.start >= length) window = { start: now, used: 0 };
    if (window.used >= most) return false;
    await this.ctx.storage.put(name, { start: window.start, used: window.used + 1 });
    return true;
  }

  async fetch(request) {
    const url = new URL(request.url);
    if (url.pathname === '/health') {
      const seen = await this.ctx.storage.get('seen');
      const age = seen ? Math.max(0, Math.floor((Date.now() - seen) / 1000)) : null;
      return json(200, { ok: age !== null && age < SEEN_SECONDS, seen: seen ? Math.floor(seen / 1000) : null, age });
    }
    if (url.pathname === '/links') return this.link();
    if (url.pathname === '/requests') return this.poll(Number(url.searchParams.get('wait')));
    const entry = this.pending.get(url.pathname.slice('/requests/'.length));
    if (!entry) return new Response(null, { status: 404 });
    entry.settle(await request.json());
    return new Response(null, { status: 204 });
  }

  // The request of a person: wait for the answer of the review Mac.
  async link() {
    const seen = await this.ctx.storage.get('seen');
    // A Mac that does not poll makes no link, so the person hears it at once and the request counts for no limit.
    if (!seen || Date.now() - seen >= SEEN_SECONDS * 1000) return json(503, { error: 'offline' });
    if (this.pending.size >= MAX_QUEUE) return json(429, { error: 'busy' });
    if (!(await this.count('hour', HOUR, this.hourly)) || !(await this.count('day', 24 * HOUR, this.daily))) {
      return json(429, { error: 'limit' });
    }
    const id = [...crypto.getRandomValues(new Uint8Array(16))].map(byte => byte.toString(16).padStart(2, '0')).join('');
    const answer = await new Promise(resolve => {
      const settle = (value) => { clearTimeout(timer); this.pending.delete(id); resolve(value); };
      const timer = setTimeout(() => settle(null), this.answerSeconds * 1000);
      this.pending.set(id, { taken: false, settle });
      for (const wake of this.waiters) wake();
    });
    if (!answer) return json(503, { error: 'offline' });
    if (!answer.link) return json(502, { error: 'failed' });
    return json(200, { link: answer.link });
  }

  // The requests that no poll took yet. Each goes to one poll only, so the Mac makes one link for it.
  take() {
    const fresh = [...this.pending].filter(([, entry]) => !entry.taken);
    for (const [, entry] of fresh) entry.taken = true;
    return fresh.map(([id]) => ({ id }));
  }

  // The long poll of the review Mac.
  async poll(seconds) {
    await this.ctx.storage.put('seen', Date.now());
    let requests = this.take();
    if (!requests.length && seconds > 0) {
      await new Promise(resolve => {
        const wake = () => { clearTimeout(timer); this.waiters.delete(wake); resolve(); };
        const timer = setTimeout(wake, seconds * 1000);
        this.waiters.add(wake);
      });
      requests = this.take();
    }
    return requests.length ? json(200, { requests }) : new Response(null, { status: 204, headers: noStore });
  }
}

import { createHash, timingSafeEqual } from 'node:crypto';

// Pages that a person marked public. This is the one place where the relay holds readable text, so the rules are strict:
//
// - A Mac sends the HTML of one page only after a member of the space marked that page public in the app. The Mac sends
//   no other page, and it deletes the copy when the page is no longer public (backend/coconut/public_pages.py).
// - `PUT /v1/rooms/<room>/published/<slug>/<key>` with `Authorization: Bearer <member token>` and `{html}` stores the page:
//   200. `DELETE` on the same path removes it: 204. The token must be the token of a member of the room (the same
//   check as `GET /v1/rooms/<room>/members`). The first room to store a page under a slug owns that slug: 409 for another
//   room. 413 for a page over MAX_HTML or a slug with MAX_PAGES pages.
// - `GET https://<slug>.<PUBLIC_DOMAIN>/<key>` shows the page to anyone who has the link. There is no list of pages, and
//   no index at the root of a slug: a page is found only by its link. The answer says noindex.
// - The page is the file of kit/ (backend/coconut/page_index.py): a sandboxed frame, no network load, and the policy below.

export const MAX_HTML = 1500 * 1024;
export const MAX_PAGES = 100;
const SLUG = /^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$/;
// A host of the domain that a custom domain of another Worker answers before the route: no space may store pages there.
export const RESERVED_SLUGS = new Set(['www']);
const KEY = /^[a-z0-9][a-z0-9-]{0,63}$/;
const HEX64 = /^[a-f0-9]{64}$/;
const POLICY = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; "
  + "frame-src 'none'; form-action 'none'; base-uri 'none'";
const PAGE_HEADERS = {
  'Content-Type': 'text/html; charset=utf-8',
  'Content-Security-Policy': POLICY,
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
  'X-Robots-Tag': 'noindex, nofollow',
  'Cache-Control': 'public, max-age=60',
};
const status = code => new Response(null, { status: code });
const ROUTE = /^\/v1\/rooms\/([a-f0-9]{64})\/published\/([^/]+)\/([^/]+)$/;

// `verify(request, room)` answers whether the Bearer token of the request belongs to a member of the room.
export async function handlePublished(request, env, verify) {
  const url = new URL(request.url);
  const domain = env.PUBLIC_DOMAIN;
  const host = (request.headers.get('host') || url.hostname).toLowerCase();
  if (domain && host.endsWith('.' + domain)) {
    const slug = host.slice(0, -domain.length - 1);
    if (!['GET', 'HEAD'].includes(request.method)) return status(405);
    const key = url.pathname.slice(1);
    if (!SLUG.test(slug) || !KEY.test(key)) return status(404);
    return site(env, slug).fetch(new Request('https://site/page/' + key, { method: request.method }));
  }
  const match = ROUTE.exec(url.pathname);
  if (!match) return null;
  const [, room, slug, key] = match;
  if (!['PUT', 'DELETE'].includes(request.method)) return status(405);
  if (!SLUG.test(slug) || RESERVED_SLUGS.has(slug) || !KEY.test(key)) return status(400);
  if (!/^Bearer [a-f0-9]{64}$/.test(request.headers.get('authorization') || '')) return status(401);
  if (!(await verify(request, room))) return status(401);
  const length = Number(request.headers.get('content-length') || 0);
  if (length > MAX_HTML * 2) return status(413);
  const body = request.method === 'PUT' ? await request.text() : '';
  if (body.length > MAX_HTML * 2) return status(413);
  return site(env, slug).fetch(new Request('https://site/page/' + key, {
    method: request.method, body: request.method === 'PUT' ? body : undefined, headers: { 'x-room': room },
  }));
}

const site = (env, slug) => env.PUBLISHED.get(env.PUBLISHED.idFromName(slug));

// One Durable Object for each slug: its room and its pages.
export class PublishedSite {
  constructor(ctx) {
    this.ctx = ctx;
    this.sql = ctx.storage.sql;
    this.sql.exec('CREATE TABLE IF NOT EXISTS pages (key TEXT PRIMARY KEY, html TEXT NOT NULL, at INTEGER NOT NULL)');
    this.sql.exec('CREATE TABLE IF NOT EXISTS owner (one INTEGER PRIMARY KEY CHECK (one = 1), room TEXT NOT NULL)');
  }

  owner() { return this.sql.exec('SELECT room FROM owner').toArray()[0]?.room; }

  async fetch(request) {
    const key = new URL(request.url).pathname.slice('/page/'.length);
    if (request.method === 'GET' || request.method === 'HEAD') {
      const row = this.sql.exec('SELECT html FROM pages WHERE key = ?', key).toArray()[0];
      if (!row) return status(404);
      return new Response(request.method === 'HEAD' ? null : row.html, { headers: PAGE_HEADERS });
    }
    const room = request.headers.get('x-room');
    if (!HEX64.test(room || '')) return status(400);
    const owner = this.owner();
    if (owner && owner !== room) return status(409);
    if (request.method === 'DELETE') {
      this.sql.exec('DELETE FROM pages WHERE key = ?', key);
      if (!this.sql.exec('SELECT 1 FROM pages LIMIT 1').toArray().length) this.sql.exec('DELETE FROM owner');
      return status(204);
    }
    let html;
    try { html = JSON.parse(await request.text()).html; } catch { return status(400); }
    if (typeof html !== 'string' || !html) return status(400);
    if (Buffer.byteLength(html) > MAX_HTML) return status(413);
    const known = this.sql.exec('SELECT 1 FROM pages WHERE key = ?', key).toArray().length;
    if (!known && this.sql.exec('SELECT count(*) AS n FROM pages').one().n >= MAX_PAGES) return status(413);
    this.sql.exec('INSERT OR IGNORE INTO owner (one, room) VALUES (1, ?)', room);
    this.sql.exec('INSERT INTO pages (key, html, at) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET html = excluded.html, at = excluded.at',
      key, html, Date.now());
    return Response.json({ ok: true }, { headers: { 'Cache-Control': 'no-store' } });
  }
}

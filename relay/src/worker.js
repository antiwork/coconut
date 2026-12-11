import { createHash, timingSafeEqual } from 'node:crypto';
export { PushDevice } from './device.js';
import { handleTunnel } from './tunnel.js';
export { Tunnel } from './tunnel.js';
import { handleRendezvous } from './rendezvous.js';
export { Rendezvous } from './rendezvous.js';
import { handleRoom } from './room.js';
export { Room } from './room.js';
import { handleReview } from './review.js';
export { ReviewDesk } from './review.js';
import { handlePublished } from './published.js';
export { PublishedSite } from './published.js';

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (path === '/health' && request.method === 'GET') return Response.json({ ok: true, version: 1 });
    try {
      const tunnel = await handleTunnel(request, env);
      if (tunnel) return tunnel;
      const rendezvous = await handleRendezvous(request, env);
      if (rendezvous) return rendezvous;
      // A page that a member marked public (src/published.js). A member token is checked as the room checks it.
      const published = await handlePublished(request, env, async (original, id) => {
        const check = await handleRoom(new Request(`https://relay/v1/rooms/${id}/members`, {
          method: 'GET', headers: { authorization: original.headers.get('authorization') } }), env);
        return check?.status === 200;
      });
      if (published) return published;
      const room = await handleRoom(request, env);
      if (room) return room;
      const review = await handleReview(request, env);
      if (review) return review;
      // The 24 KB body cap applies to the push routes only.
      if (Number(request.headers.get('content-length') || 0) > 24000) return new Response(null, { status: 413 });
      const chunks = [];
      let size = 0;
      if (request.body) {
        const reader = request.body.getReader();
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          size += value.length;
          if (size > 24000) { await reader.cancel(); return new Response(null, { status: 413 }); }
          chunks.push(Buffer.from(value));
        }
      }
      const text = Buffer.concat(chunks).toString('utf8');
      if (request.method === 'POST' && ['/v1/challenge', '/v1/register'].includes(path)) {
        const rate = await env.REGISTRATION_LIMIT.limit({ key: request.headers.get('cf-connecting-ip') || 'unknown' });
        if (!rate.success) return new Response(null, { status: 429, headers: { 'Retry-After': '60' } });
        const input = JSON.parse(text);
        if (typeof input.key_id !== 'string' || !/^[A-Za-z0-9+/]{43}=$/.test(input.key_id)) {
          return new Response(null, { status: 400 });
        }
        const id = createHash('sha256').update(input.key_id).digest('hex');
        return env.DEVICES.get(env.DEVICES.idFromName(id)).fetch(new Request(request.url, {
          method: request.method, headers: { 'content-type': 'application/json', 'x-route-id': id }, body: text,
        }));
      }
      // A Mac sends a notification (POST /send) with the send token. The phone revokes its route (DELETE) with the
      // manage token.
      const match = /^\/v1\/routes\/([a-f0-9]{64})(\/send)?$/.exec(path);
      const allowed = { '/send': ['POST'] }[match?.[2]] ?? ['DELETE'];
      if (match && allowed.includes(request.method)) {
        if (!/^Bearer [a-f0-9]{64}$/.test(request.headers.get('authorization') || '')) return new Response(null, { status: 401 });
        const rate = await env.DELIVERY_LIMIT.limit({ key: request.headers.get('cf-connecting-ip') || 'unknown' });
        if (!rate.success) return new Response(null, { status: 429 });
        return env.DEVICES.get(env.DEVICES.idFromName(match[1])).fetch(new Request(request.url, {
          method: request.method, headers: request.headers, body: text || undefined,
        }));
      }
      // The operator runs the alarm of one push object by its Durable Object ID (from the Cloudflare API), so a
      // registration made before the retention limit gets one. The route exists only while the ADMIN_TOKEN secret does.
      const sweep = /^\/v1\/admin\/devices\/([a-f0-9]{64})\/sweep$/.exec(path);
      if (sweep && request.method === 'POST' && env.ADMIN_TOKEN) {
        const given = createHash('sha256').update(request.headers.get('authorization') || '').digest();
        const wanted = createHash('sha256').update('Bearer ' + env.ADMIN_TOKEN).digest();
        if (!timingSafeEqual(given, wanted)) return new Response(null, { status: 401 });
        return env.DEVICES.get(env.DEVICES.idFromString(sweep[1])).fetch(new Request('https://device/sweep', { method: 'POST' }));
      }
      return new Response(null, { status: 404 });
    } catch { return new Response(null, { status: 400 }); }
  },
};

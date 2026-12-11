// The push registration of the relay (src/device.js), with a storage in memory and fakes for App Attest and APNs:
// node --test test/
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { test } from 'node:test';
import { PushDevice, RETENTION } from '../src/device.js';

const TOKEN = 'ab'.repeat(32);
const DEVICE = randomUUID();
const KEY = Buffer.alloc(32, 7).toString('base64');

function device({ apns = { status: 200 } } = {}) {
  const stored = new Map();
  let alarm = null;
  const storage = {
    get: async (key) => stored.get(key),
    put: async (key, value) => {
      if (typeof key === 'object') for (const [k, v] of Object.entries(key)) stored.set(k, v);
      else stored.set(key, value);
    },
    delete: async (keys) => { for (const key of [keys].flat()) stored.delete(key); },
    list: async ({ prefix, limit = Infinity }) => new Map([...stored].filter(([key]) => key.startsWith(prefix)).slice(0, limit)),
    setAlarm: async (time) => { alarm = time; },
    getAlarm: async () => alarm,
  };
  const env = { APP_BUNDLE_IDS: 'com.example.app' };
  const sent = [];
  const object = new PushDevice({ storage }, env, () => ({ publicKey: 'pk', environment: 'production', signCount: 0 }),
    async (_env, registration) => { sent.push(registration.token); return apns; });
  const call = (method, path, body, token) => object.fetch(new Request('https://relay' + path, {
    method, body: body === undefined ? undefined : JSON.stringify(body),
    headers: { 'x-route-id': 'f'.repeat(64), ...(token ? { authorization: 'Bearer ' + token } : {}) },
  })).then((reply) => reply.json());
  const register = async () => {
    const { challenge } = await call('POST', '/v1/challenge', {});
    const payload = Buffer.from(JSON.stringify({ app_id: 'com.example.app', challenge, device_id: DEVICE,
      encryption_key: KEY, environment: 'production', token: TOKEN })).toString('base64');
    return call('POST', '/v1/register', { payload, attestation: 'x' });
  };
  const send = (token) => {
    const id = randomUUID();
    const expires = Math.floor(Date.now() / 1000) + 3600;
    const envelope = { version: 1, id, keyId: stored.get('registration').keyId ?? '0'.repeat(64), expires,
      encapsulatedKey: Buffer.alloc(32).toString('base64'), ciphertext: Buffer.alloc(32).toString('base64') };
    return call('POST', '/v1/routes/x/send', { id, expires, collapse_id: 'e'.repeat(64), envelope }, token);
  };
  return { stored, call, register, send, sent, object, alarm: () => alarm };
}

// What of a registration names the phone: none of it may stay after it ends.
const personal = (stored) => JSON.stringify([...stored]).match(new RegExp(`${TOKEN}|${DEVICE}|"identity"|"keyId"`, 'g'));

test('a registration sends and holds the token', async () => {
  const relay = device();
  const route = await relay.register();
  assert.equal((await relay.send(route.send_token)).status, 200);
  assert.deepEqual(relay.sent, [TOKEN]);
  assert.ok(relay.stored.get('registration').active <= Date.now());
});

test('unpair erases the token, the device ID and the identity, and a send then answers 410', async () => {
  const relay = device();
  const route = await relay.register();
  await relay.send(route.send_token);
  assert.deepEqual(await relay.call('DELETE', '/v1/routes/x', undefined, 'cd'.repeat(32)), { error: 'Unauthorized' });
  assert.deepEqual(await relay.call('DELETE', '/v1/routes/x', undefined, route.manage_token), { revoked: true });
  assert.equal(personal(relay.stored), null);
  assert.deepEqual([...relay.stored.keys()], ['registration']);
  assert.deepEqual(await relay.send(route.send_token), { status: 410, reason: 'Unregistered' });
  assert.deepEqual(await relay.call('DELETE', '/v1/routes/x', undefined, route.manage_token), { revoked: true });
  assert.deepEqual(relay.sent, [TOKEN]);
  // The challenge says the routing key has no identity, so the phone attests a new key.
  assert.equal((await relay.call('POST', '/v1/challenge', {})).registered, false);
});

test('a token that APNs refuses is erased', async () => {
  const relay = device({ apns: { status: 410, reason: 'Unregistered' } });
  const route = await relay.register();
  assert.equal((await relay.send(route.send_token)).status, 410);
  assert.equal(personal(relay.stored), null);
});

test('a route that an older relay turned off is erased at its next send', async () => {
  const relay = device();
  const route = await relay.register();
  relay.stored.get('registration').enabled = false;
  assert.equal((await relay.send(route.send_token)).status, 410);
  assert.equal(personal(relay.stored), null);
});

test('a registration with no send for the retention time is erased by the alarm', async () => {
  const relay = device();
  const route = await relay.register();
  const registration = relay.stored.get('registration');
  assert.ok(relay.alarm() > Date.now());
  // The reply of the registration keeps the alarm short until it expires.
  relay.stored.get('registration-reply').expires = 0;
  await relay.object.alarm();
  assert.ok(personal(relay.stored));
  assert.equal(relay.alarm(), registration.active + RETENTION);
  registration.active = Date.now() - RETENTION - 1;
  await relay.object.alarm();
  assert.equal(personal(relay.stored), null);
  assert.equal((await relay.send(route.send_token)).status, 410);
});

test('a registration from before the limit starts its time at the first alarm', async () => {
  const relay = device();
  await relay.register();
  delete relay.stored.get('registration').active;
  relay.stored.get('registration-reply').expires = 0;
  await relay.object.alarm();
  const { active } = relay.stored.get('registration');
  assert.ok(Date.now() - active < 1000);
  assert.equal(relay.alarm(), active + RETENTION);
});

test('a sweep gives an old registration its retention time and erases a route an older relay turned off', async () => {
  const kept = device();
  await kept.register();
  delete kept.stored.get('registration').active;
  kept.stored.get('registration-reply').expires = 0;
  await kept.call('POST', '/sweep');
  assert.equal(kept.alarm(), kept.stored.get('registration').active + RETENTION);
  const off = device();
  await off.register();
  off.stored.get('registration').enabled = false;
  await off.call('POST', '/sweep');
  assert.equal(personal(off.stored), null);
});

import { sign } from 'node:crypto';

const tokens = new Map();
// One request to APNs. The provider token of each environment is kept for 45 minutes, as APNs asks.
async function post(env, environment, deviceToken, headers, payload) {
  const production = environment === 'production';
  const key = production ? env.APNS_PRODUCTION_KEY : env.APNS_DEVELOPMENT_KEY;
  const keyID = production ? env.APNS_PRODUCTION_KEY_ID : env.APNS_DEVELOPMENT_KEY_ID;
  if (!key || !keyID) return { status: 503, reason: 'PushNotConfigured' };
  const now = Math.floor(Date.now() / 1000);
  const cacheKey = `${environment}:${keyID}`;
  let entry = tokens.get(cacheKey);
  if (!entry || now - entry.issued >= 2700 || entry.key !== key) {
    const header = Buffer.from(JSON.stringify({ alg: 'ES256', kid: keyID })).toString('base64url');
    const claims = Buffer.from(JSON.stringify({ iss: env.APPLE_TEAM_ID, iat: now })).toString('base64url');
    const data = `${header}.${claims}`;
    const signature = sign('sha256', Buffer.from(data), { key, dsaEncoding: 'ieee-p1363' });
    entry = { token: `${data}.${signature.toString('base64url')}`, issued: now, key };
    tokens.set(cacheKey, entry);
  }
  const body = JSON.stringify(payload);
  if (Buffer.byteLength(body) > 4096) return { status: 413, reason: 'PayloadTooLarge' };
  try {
    const host = production ? 'api.push.apple.com' : 'api.sandbox.push.apple.com';
    const response = await fetch(`https://${host}/3/device/${deviceToken}`, {
      method: 'POST', body, signal: AbortSignal.timeout(12000), redirect: 'manual',
      headers: { authorization: `bearer ${entry.token}`, ...headers },
    });
    if (response.status >= 300 && response.status < 400) return { status: 503, reason: 'UnexpectedRedirect' };
    const result = response.status === 200 ? {} : await response.json();
    const reason = result.reason ?? (response.status === 200 ? 'Accepted' : 'Rejected');
    if (reason === 'ExpiredProviderToken') tokens.delete(cacheKey);
    return { status: response.status, reason };
  } catch { return { status: 503, reason: 'TransportUnavailable' }; }
}

export async function sendAPNs(env, registration, envelope, collapse, notificationID, expires) {
  // The app sets and clears no badge number yet, so badge 0 clears a stale one. The true count comes with a build that sets it.
  const payload = { aps: { alert: { title: 'Coconuts', body: 'Open Coconuts to read this update.' },
    'mutable-content': 1, sound: 'default', 'thread-id': collapse, badge: 0 }, coconut_encrypted: envelope };
  return post(env, registration.environment, registration.token, {
    // A route that the relay stored before it kept the topic has none: it takes APP_BUNDLE_ID.
    'apns-topic': registration.topic ?? env.APP_BUNDLE_ID, 'apns-push-type': 'alert', 'apns-priority': '10', 'apns-id': notificationID,
    'apns-collapse-id': collapse, 'apns-expiration': String(expires) }, payload);
}

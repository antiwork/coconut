// Notifications of the Exact app: the registration of its APNs token with the Mac (PUT /v1/device/push), in the body
// of the Swift app (PushRegistration, ios/Coconut/PushNotifications.swift). The token comes from @exact/push
// (`subscribePush()`), which this binary does not link: the grant `device.push` and the package need a new binary, so
// nothing calls this yet. A `relay` route needs App Attest (@exact/attestation, a grant too); without it the Mac sends
// with its own APNs key and the topic com.gumroad.coconut.exact (scripts/push.py configure --topic).

export type PushSubscription = { apple?: { deviceToken: string; appId: string } | null };
// GET /v1/push/config: whether the Mac seals notifications for the relay (backend/coconut/push_relay.py).
export type PushConfig = { configured: boolean; relay_url?: string; sender_public_key?: string };
export type RelayRoute = { route_id: string; send_token: string; public_key: string };
type Write = (method: string, path: string, body: unknown) => Promise<unknown>;

// `environment` is the one of the build's profile: @exact/push does not say it, and a token of the other one fails.
export const registerPush = async (write: Write, subscription: PushSubscription, config: PushConfig,
  environment: 'development' | 'production', relay?: RelayRoute): Promise<{ registered: boolean; configured: boolean }> => {
  const token = subscription.apple?.deviceToken ?? '';
  if (!/^[0-9a-fA-F]{32,512}$/.test(token) || token.length % 2) throw new Error('This iPhone has no notification token.');
  // A Mac without the relay refuses a route (push.py registration), so the route goes only to a Mac that has it.
  const route = relay && config.configured ? { relay } : {};
  return (await write('PUT', '/v1/device/push', { token: token.toLowerCase(), environment, enabled: true, ...route })) as
    { registered: boolean; configured: boolean };
};

// Notifications turned off: the Mac forgets the token.
export const unregisterPush = (write: Write): Promise<unknown> => write('DELETE', '/v1/device/push', {});

# Coconut relay

A Cloudflare Worker that delivers encrypted notifications through APNs and forwards the encrypted phone-to-Mac tunnel. It also holds the sealed one-time setup that a Mac sends to an iPhone for a pairing code (`docs/relay-transport.md`, "Pairing code from the iPhone"), and the sealed log that the Macs of a space share (`docs/team-log.md`). Users need no Apple key, Developer account or relay account. The relay sees routing IDs, timing and sizes, never content.

## Secrets

Store these with Wrangler. Use an APNs key restricted to Coconut's bundle ID.

- `APNS_PRODUCTION_KEY` and `APNS_PRODUCTION_KEY_ID` serve TestFlight and App Store builds.
- `APNS_DEVELOPMENT_KEY` and `APNS_DEVELOPMENT_KEY_ID` serve development builds.

The APNs key never enters installation packages or iPhone registration responses.

- `REVIEW_KEY_HASH` and `REVIEW_HOST_TOKEN_HASH` turn the review desk on (below). Each is a SHA-256 as 64 hex
  characters. Without both, each route of the desk answers 503.

## The review desk

`src/review.js` gives an App Review person a pairing link of the review Mac (`docs/review-instance.md`): the routes
`/v1/review/links`, `/v1/review/requests` and `/v1/review/health`. That Mac has no open port, so it asks the relay
for requests and answers them.

This is the one exception to the rules below. The answer of the review Mac is a pairing link in plain text, and the
link holds a one-time pairing code. The owner accepted that on 2026-12-10 for the review space only: that Mac has
sample pages and an agent with no tools, and no data of a customer. The relay keeps a link only in the memory of the
two open requests, and never stores or logs it. Do not use these routes for another Mac, and add no other plain-text
route.

```sh
npm test     # the tests of the desk
```

## Deploy

```sh
cd relay
npm ci
npm run deploy
```

## Rules

- Do not enable request-body logging.
- Do not add a plaintext field to the relay contract. The Mac encrypts each preview and its routing IDs; the iPhone decrypts them. The review desk above is the one exception.

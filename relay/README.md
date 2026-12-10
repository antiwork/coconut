# Coconuts relay

A Cloudflare Worker that delivers encrypted notifications through APNs and forwards the encrypted phone-to-Mac tunnel. It also holds the sealed one-time setup that a Mac sends to an iPhone for a pairing code (`docs/relay-transport.md`, "Pairing code from the iPhone"), and the sealed log that the Macs of a space share (`docs/team-log.md`). Users need no Apple key, Developer account or relay account. The relay sees routing IDs, timing and sizes, never content.

## Secrets

Store these with Wrangler. Use an APNs key restricted to Coconuts' bundle ID.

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

## Public pages

`src/published.js` serves a page that a member marked public in the app: `https://<space>.workcoconut.com/<page key>`
opens for anyone with the link. It is the second exception to the rules below, and it holds only the HTML of pages that
a member chose (`backend/coconut/public_pages.py`).

- The Mac sends a page with `PUT /v1/rooms/<room>/published/<slug>/<key>` and the member token of the space, and deletes
  it with `DELETE`. A page that its agent made private, or that is gone, is deleted at the next pass.
- The first space to store a page under a slug owns it (409 for another space). A space that has no page left gives it up.
- No list, no index at the root of a slug: a page is found by its link only. The answer says `noindex` and sets the
  same content security policy as the file on the Mac (no network load, no outside file).
- At most 1.5 MB for a page and 100 pages for a slug.
- `wrangler.toml` routes `*.workcoconut.com/*` to this Worker. The zone and its wildcard DNS record must exist in the
  same Cloudflare account first: a route to a zone the account lacks fails the whole deploy, and with it the push relay.
  `workcoconut.com` and `www.workcoconut.com` are custom domains of the site Worker and win over the route, so the
  relay refuses the slug `www`.

```sh
npm test     # the tests of the desk and of the public pages
```

## Deploy

```sh
cd relay
npm ci
npm run deploy
```

## Rules

- Do not enable request-body logging.
- Do not add a plaintext field to the relay contract. The Mac encrypts each preview and its routing IDs; the iPhone decrypts them. The review desk above and the public pages (a page that a member made public) are the only exceptions.

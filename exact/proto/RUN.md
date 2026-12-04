# Try the live layout prototype

This is a prototype on the branch `proto-live-layout`. It never goes to `main`.

## Before you start

1. Put the OpenAI key in `~/.config/coconut-proto/openai.env`. Write one line: the bare key, or `OPENAI_API_KEY=<key>`.
   Without the file, the prototype uses a keyword matcher and says "fallback (no key)".
2. Install Rust and the Exact checkout once (see `exact/AGENTS.md`). The commands below expect `EXACT` to name the
   checkout and the Rust tools on `PATH`:

```sh
export PATH=/opt/homebrew/opt/rustup/bin:$HOME/.cargo/bin:$PATH
export EXACT=<the Exact checkout>
```

## Start it

1. In one terminal, start the decision server. It listens on 127.0.0.1:8790 only.

```sh
cd exact/proto
bun decide.mjs --serve
```

2. In a second terminal, start the web host.

```sh
cd exact
bun exact.mjs web --port 5391
```

3. Open http://127.0.0.1:5391/ in Chrome. For a phone's size, use the device toolbar at 390 x 844.
4. Tap "Try the demo", then "Maker".

## Use it

1. Tap the Ask Coconut bar.
2. Type a sentence that starts with `/ui `, for example `/ui hide the pages tab`. Send it.
3. The bar shows what changed, the time of the model and the time until the screen changed.

A chat's composer takes `/ui ` sentences too. Use it after you hide the Ask Coconut bar.

Sentences to try: `/ui pon la búsqueda primero`, `/ui no avatars`, `/ui make the text bigger`,
`/ui the swipe instructions on the inbox annoy me`, `/ui what did Support do today` (nothing changes),
`/ui show everything again`.

## Other commands

- `bun exact/proto/decide.mjs "hide the pages tab"`: one decision as JSON, with the raw answer of the model.
- `bun exact/proto/decide.mjs --body "hide the pages tab"`: the request body, with no call and no key.
- `bun exact/proto/sentences.mjs`: the test list of 24 sentences, right or wrong, with the time of each.

The demo keeps the layout in the browser. To start again from the beginning, clear the site data of 127.0.0.1:5391.

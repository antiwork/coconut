#!/bin/sh
# Runs `bun exact.mjs <arguments>` in exact/ with the bundle id in COCONUT_EXACT_BUNDLE_ID in place of the id of
# app.json, for a build signed by your own Apple team (docs/exact.md, "Build for your own phone"). Exact reads the id
# only from app.json, so this script changes app.json for the build and puts it back after it, also after a failure.
set -eu
id=${COCONUT_EXACT_BUNDLE_ID:?Set COCONUT_EXACT_BUNDLE_ID to a bundle id of your own Apple team.}
echo "$id" | grep -Eqx '[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+' || { echo "Not a bundle id: $id" >&2; exit 2; }
cd "$(dirname "$0")/../exact"
saved=$(mktemp)
cp app.json "$saved"
trap 'status=$?; cp "$saved" app.json; rm -f "$saved"; exit $status' EXIT
trap 'exit 130' INT TERM HUP
# Replaces each "<app.id>" string (the top-level id and app.id) and keeps every other byte.
bun -e 'const fs = require("fs"), text = fs.readFileSync("app.json", "utf8");
const id = JSON.stringify(JSON.parse(text).app.id);
fs.writeFileSync("app.json", text.split(id).join(JSON.stringify(process.argv[1])))' "$id"
bun exact.mjs "$@"

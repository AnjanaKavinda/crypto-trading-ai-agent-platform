// #614 B0a: the web image serves index.html, *.mjs and *.css with
// "Cache-Control: no-cache" (revalidated with ETag / Last-Modified), so a
// rebuild never mixes old and new modules. The nginx map is read from the
// config the Dockerfile installs and applied to the served paths.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const root = new URL("../../apps/web/", import.meta.url);
const read = (path) => readFile(new URL(path, root), "utf8");

// The nginx map, evaluated like nginx does: regex entries in order, else default.
function cacheControlFor(conf, uri) {
  const block = /map \$uri \$desk_cache_control \{([\s\S]*?)\n\}/.exec(conf)?.[1];
  assert.ok(block, "the map is defined");
  let fallback = "";
  for (const line of block.split("\n").map((item) => item.trim()).filter(Boolean)) {
    const [, key, value] = /^(\S+)\s+"([^"]*)";$/.exec(line) ?? [];
    if (key === "default") fallback = value;
    else if (key?.startsWith("~") && new RegExp(key.slice(1)).test(uri)) return value;
  }
  return fallback;
}

test("B0a: served HTML, modules and styles are no-cache (revalidated); API responses are left alone", async () => {
  const conf = await read("nginx/cache-control.conf");
  const dockerfile = await read("Dockerfile");
  assert.match(dockerfile, /^COPY apps\/web\/nginx\/cache-control\.conf \/etc\/nginx\/conf\.d\/00-desk-cache\.conf$/m, "installed at http level");
  assert.match(conf, /^add_header Cache-Control \$desk_cache_control;$/m);
  assert.match(conf, /^etag on;$/m, "revalidation uses ETag (nginx also sends Last-Modified)");
  for (const uri of ["/", "/index.html", "/desk.html", "/styles.css", "/src/app.mjs", "/src/desk-layout.mjs", "/src/vendor/lightweight-charts/lightweight-charts.standalone.production.mjs"]) {
    assert.equal(cacheControlFor(conf, uri), "no-cache", uri);
  }
  // An empty value means nginx adds no header.
  for (const uri of ["/api/research/spot/symbols", "/api/research/readiness", "/src/vendor/lightweight-charts/LICENSE"]) {
    assert.equal(cacheControlFor(conf, uri), "", uri);
  }
  assert.doesNotMatch(conf, /no-store|max-age/, "revalidate, never a long cache");
});

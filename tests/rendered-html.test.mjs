/**
 * Production-render smoke tests. These load the built Worker directly, so every
 * route is verified without requiring a browser or external network access.
 */
import assert from "node:assert/strict";
import test from "node:test";

async function render(pathname = "/") {
  const workerUrl = new URL("../dist/server/index.js", import.meta.url);
  workerUrl.searchParams.set("test", `${process.pid}-${Date.now()}-${pathname}`);
  const { default: worker } = await import(workerUrl.href);

  return worker.fetch(
    new Request(`http://localhost${pathname}`, {
      headers: { accept: "text/html" },
    }),
    {
      ASSETS: {
        fetch: async () => new Response("Not found", { status: 404 }),
      },
    },
    {
      waitUntil() {},
      passThroughOnException() {},
    },
  );
}

test("server-renders the global intelligence dashboard", async () => {
  const response = await render();
  assert.equal(response.status, 200);
  assert.match(response.headers.get("content-type") ?? "", /^text\/html\b/i);

  const html = await response.text();
  assert.match(html, /<title>Global Intelligence Network<\/title>/i);
  assert.match(html, /GLOBAL INTELLIGENCE/);
  assert.match(html, /LAST SEARCH ACTIVITY/);
  assert.match(html, /LIVE API DATA ONLY/);
  assert.match(html, /RUN SEARCH/);
  assert.match(html, /Search live intelligence records/);
  assert.match(html, /Interactive world geographic map/);
  assert.match(html, /Open Asia/);
  assert.match(html, /Open Intelligence Control Center/);
  assert.match(html, /Every 12 hours/);
  assert.doesNotMatch(html, /Demo history|HISTORICAL DEMO SNAPSHOT/i);
  assert.doesNotMatch(html, /DEMO INTELLIGENCE DATA|seeded examples/i);
  assert.doesNotMatch(html, /Your site is taking shape|Building your site|vinext-starter/i);
});

for (const [pathname, heading] of [
  ["/settings", "Intelligence Control Center"],
  ["/agents", "Agent Command Center"],
  ["/decisions", "Decision History"],
]) {
  test(`server-renders ${pathname}`, async () => {
    const response = await render(pathname);
    assert.equal(response.status, 200);
    assert.match(response.headers.get("content-type") ?? "", /^text\/html\b/i);
    assert.match(await response.text(), new RegExp(heading, "i"));
  });
}

test("server-renders governance controls with explicit connection semantics", async () => {
  const [settings, agents, decisions] = await Promise.all([
    render("/settings").then((response) => response.text()),
    render("/agents").then((response) => response.text()),
    render("/decisions").then((response) => response.text()),
  ]);
  assert.match(settings, /Save configuration/);
  assert.match(settings, /CHECKING GOVERNANCE/);
  assert.match(agents, /Send command/);
  assert.match(agents, /Open audit history/);
  assert.match(decisions, /Export audit log/);
  assert.match(decisions, /Search decisions/);
});

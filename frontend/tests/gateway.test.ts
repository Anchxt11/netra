// Run with: npm test. The two fixes NETRA carries out itself: when they are offered, and what is said about them.
import { test } from "node:test";
import assert from "node:assert/strict";
import { gatewayFromApi } from "../src/data/backend/gateway.ts";
import type { GatewayFixWire, GatewayWire } from "../src/data/backend/types.ts";
import type { Incident } from "../src/data/types.ts";
import { CRIE_ID, effectSentence, fixesFor, gatewayAction, inForce, offered, targetOf } from "../src/lib/gateway.ts";

const NOW = Date.parse("2026-12-27T10:00:00Z");
const at = (minutes: number) => new Date(NOW + minutes * 60_000).toISOString();

const fix = (over: Partial<GatewayFixWire> = {}): GatewayFixWire => ({
  id: 1, site: "juice-shop", address: "172.30.0.10", action: "block", incident_id: 7, suggested_by: null, approved_by: "analyst",
  approved_at: at(-5), expires_at: at(55), in_force_at: at(-5), ended_at: null, ended_by: null, stopped: 1204, ...over,
});
const wire = (fixes: GatewayFixWire[] = [], status: "connected" | "offline" = "connected"): GatewayWire => ({
  sites: [{ site: "juice-shop", version: "1.0", never_touch: [], slow_rate: "30r/m", last_seen_at: at(0), status }], fixes,
});
const incident = (hosts: string[], ips: string[]) => ({ id: "I1", status: "open", entities: { users: [], hosts, ips } }) as unknown as Incident;
const attack = incident(["juice-shop"], ["172.30.0.10"]);

test("the fixes are offered only where a connected gateway can carry them out", () => {
  assert.deepEqual(targetOf(attack, gatewayFromApi(wire())), { site: "juice-shop", addresses: ["172.30.0.10"], left: 0 });
  assert.equal(targetOf(attack, null), null); // the simulated feed, or an API without gateways
  assert.equal(targetOf(attack, gatewayFromApi(wire([], "offline"))), null);
  assert.equal(targetOf(incident(["web-01"], ["10.0.0.1"]), gatewayFromApi(wire())), null); // another site
  assert.equal(targetOf(incident(["juice-shop"], []), gatewayFromApi(wire())), null); // nobody to stop
  const many = incident(["juice-shop"], Array.from({ length: 80 }, (_, i) => `10.0.0.${i}`));
  const target = targetOf(many, gatewayFromApi(wire()));
  assert.deepEqual([target?.addresses.length, target?.left], [50, 30]); // the panel says that 30 are left
});

test("only CRIE's own two actions are carried out; the rest stay advice", () => {
  assert.equal(gatewayAction(CRIE_ID.slow), "slow");
  assert.equal(gatewayAction(CRIE_ID.block), "block");
  assert.equal(gatewayAction("reset_credentials"), undefined);
});

test("a fix counts as in force until it is undone or its time is up", () => {
  const state = gatewayFromApi(wire([fix(), fix({ id: 2, address: "a", expires_at: at(-1) }), fix({ id: 3, address: "b", ended_at: at(-1), ended_by: "analyst" })]));
  assert.deepEqual(inForce(state, NOW).map((f) => f.id), [1]);
  assert.deepEqual(fixesFor(attack, state, NOW).active.map((f) => f.id), [1]);
  const over = gatewayFromApi(wire([fix({ id: 5, ended_at: at(-1), ended_by: "time" }), fix({ id: 4, ended_at: at(-9), ended_by: "analyst" })]));
  assert.equal(fixesFor(attack, over, NOW).ended?.id, 5); // the newest
  assert.deepEqual(fixesFor(incident(["forge"], ["172.30.0.10"]), state, NOW), { active: [], ended: undefined }); // same address, other site
});

test("slow first, then block; and both again once nothing is in force", () => {
  const [slow, block] = gatewayFromApi(wire([fix({ action: "slow" }), fix({ id: 2 })])).fixes;
  assert.deepEqual(offered("open", [], []), ["slow", "block"]);
  assert.deepEqual(offered("open", ["slow"], []), ["block"]); // CRIE's own card has the other
  assert.deepEqual(offered("approved", [], [slow]), ["block"]);
  assert.deepEqual(offered("approved", ["block"], [slow]), []); // CRIE's card has it
  assert.deepEqual(offered("approved", [], []), ["slow", "block"]); // undone, or its hour was up
  assert.deepEqual(offered("approved", [], [slow, block]), []);
  assert.deepEqual(offered("expired", [], []), []);
});

test("the effect is said in plain words before approving", () => {
  const t = { site: "juice-shop", addresses: ["172.30.0.10"], left: 0 };
  assert.equal(
    effectSentence(t, { hours: 24, requests: 1412, failed: 1398, accounts: 0 }),
    "In the last 24 hours 172.30.0.10 made 1,412 requests to juice-shop, 1,398 refused or failed. Nobody signed in from there.",
  );
  assert.match(effectSentence(t, { hours: 24, requests: 1, failed: 0, accounts: 1 }), /made 1 request to .* 1 account signed in from there, so this may affect real people too\.$/);
  assert.match(effectSentence({ ...t, addresses: ["a", "b", "c"] }, { hours: 24, requests: 9, failed: 0, accounts: 2 }), /these 3 addresses made 9 requests/);
});

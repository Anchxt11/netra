// The simulated feed's gateway keeps the real one's promises (docs/GATEWAY.md).
import { test } from "node:test";
import assert from "node:assert/strict";
import { MockGateway } from "../src/data/mockGateway.ts";
import { createRng } from "../src/data/rng.ts";

function setup() {
  let told = 0;
  const gateway = new MockGateway(createRng(1), () => undefined, () => (told += 1));
  const approve = (action: "slow" | "block", minutes = 60) =>
    gateway.approve({ incidentId: "0001", site: "web-01", addresses: ["203.0.113.7"], action, minutes, byModel: false });
  return { gateway, approve, told: () => told };
}

test("a fix is in force only once the gateway says so, and then it stops requests", async () => {
  const { gateway, approve, told } = setup();
  const { fixes } = await approve("block");
  assert.equal(fixes[0].inForceAt, null);
  gateway.tick(Date.now());
  assert.equal(gateway.state().fixes[0].inForceAt, null);
  const later = Date.now() + 2000;
  gateway.tick(later);
  assert.equal(gateway.state().fixes[0].inForceAt, new Date(later).toISOString());
  for (let s = 1; s < 30; s++) gateway.tick(later + s * 1000);
  assert.ok(gateway.state().fixes[0].stopped > 0);
  assert.ok(told() > 2); // the dashboard heard about it each time
});

test("a block takes the place of a slow-down, and undo ends it once", async () => {
  const { gateway, approve } = setup();
  await approve("slow");
  const block = (await approve("block")).fixes[0];
  assert.deepEqual(gateway.state().fixes.map((f) => [f.action, f.endedAt === null]), [["block", true], ["slow", false]]);
  assert.equal((await gateway.undo(block.id)).endedBy, "analyst");
  await assert.rejects(gateway.undo(block.id), /already ended/);
});

test("a fix ends by itself", async () => {
  const { gateway, approve } = setup();
  const [fix] = (await approve("slow", 5)).fixes;
  gateway.tick(Date.now() + 6 * 60_000);
  const [ended] = gateway.state().fixes;
  assert.deepEqual([ended.endedBy, ended.endedAt], ["time", fix.expiresAt]);
});

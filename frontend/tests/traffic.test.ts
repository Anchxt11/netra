// Run with: npm test. The live monitor on the real backend: every event counts, a few are shown.
import { test } from "node:test";
import assert from "node:assert/strict";
import { TrafficMeter, feedEvent } from "../src/data/backend/traffic.ts";
import { mergeFeed } from "../src/lib/feed.ts";
import type { EnrichedEvent } from "../src/data/backend/types.ts";

let n = 0;
const ev = (over: Partial<EnrichedEvent>): EnrichedEvent => ({
  event_id: `e${++n}`,
  event_ts: new Date(Date.UTC(2026, 9, 7, 10, 0, n)).toISOString(),
  ip: "198.51.100.7",
  event_type: "http_request",
  method: "GET",
  path: "/products/41",
  http_status: 200,
  rule_hits: [],
  ...over,
});

test("every event counts, normal or flagged, and the second starts over after a flush", () => {
  const m = new TrafficMeter();
  m.addEvents([ev({}), ev({}), ev({ path: "/.env", http_status: 404, rule_hits: ["web_scan"] })], 4);
  m.addAi(ev({ event_type: "data_transfer", user: "r.mehta", bytes_out: 277_000_000 }), 0.81);
  const { second, events } = m.flush(Date.UTC(2026, 9, 7, 10, 1, 0));
  assert.deepEqual([second.normal, second.rule, second.ai], [6, 1, 1]); // 2 seen + 4 dropped, 1 rule, 1 AI
  assert.equal(events.length, 4);
  assert.deepEqual(events.find((e) => e.flag?.by === "rule")?.flag, { by: "rule", label: "SCAN" });
  assert.equal(events.find((e) => e.flag?.by === "ai")?.what, "r.mehta sent 277 MB");
  assert.equal(m.flush(0).second.normal, 0);
});

test("an event the AI flags after it was shown gets its tag, and is still there once", () => {
  const m = new TrafficMeter();
  const [first, odd, last] = [ev({}), ev({ path: "/api/Users/7" }), ev({})];
  m.addEvents([first, odd, last]);
  m.addAi(odd, 0.97); // in the same second
  const shown = m.flush(0).events;
  assert.deepEqual(shown.map((e) => [e.id, e.flag?.label]), [[last.event_id, undefined], [odd.event_id, "AI 0.97"], [first.event_id, undefined]]);

  m.addAi(first, 0.61); // a second later
  const later = mergeFeed(m.flush(0).events, shown, 40);
  assert.deepEqual(later.map((e) => [e.id, e.flag?.label]), [[last.event_id, undefined], [odd.event_id, "AI 0.97"], [first.event_id, "AI 0.61"]]);
  assert.equal(mergeFeed(later, [], 2).length, 2);
});

test("an event that a rule and the AI both flagged keeps the rule's tag", () => {
  const m = new TrafficMeter();
  const probe = ev({ path: "/.env", rule_hits: ["web_scan"] });
  m.addEvents([probe]);
  m.addAi(probe, 0.99);
  const { second, events } = m.flush(0);
  assert.deepEqual([second.rule, second.ai], [1, 1]);
  assert.deepEqual(events.map((e) => e.flag?.label), ["SCAN"]);
});

test("the feed says what happened in plain words", () => {
  assert.equal(feedEvent(ev({ event_type: "login", status: "failure", user: "maria.silva" })).what, "login failed for maria.silva");
  assert.equal(feedEvent(ev({ event_type: "process_start", user: "admin1", process: "cat /etc/shadow" })).what, "admin1 ran cat /etc/shadow");
  assert.equal(feedEvent(ev({ path: "/search?q=lamp" })).what, "GET /search?q=lamp · 200");
});

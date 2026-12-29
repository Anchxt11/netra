// The simulated feed's gateway: the two fixes NETRA can carry out itself (docs/GATEWAY.md), played out in this tab.
// It keeps the real one's promises: in force a moment after a person approves, for an hour, undone with one click.
// Nothing is really blocked: there is no site behind it.
import type { Ctx } from "./catalog";
import type { Rng } from "./rng";
import type { GatewayControl } from "./source";
import type { GatewayEffect, GatewayFix, GatewayState, Incident } from "./types";

const SITES = ["web-01", "web-02", "auth-01"]; // db-01 has no visitors, so no gateway stands in front of it
const IN_FORCE_AFTER_MS = 1800; // about what the real one takes
const TRIES_FOR_MS = 4 * 60_000; // an attacker keeps trying for a while, then gives up
const ANALYST = "analyst"; // the simulated feed has no accounts
const iso = (t: number) => new Date(t).toISOString();

/** What the addresses did, from the numbers their incident already shows. */
function effectOf(incident: Incident, c: Ctx): GatewayEffect {
  const gotIn = incident.signals.some((s) => /^(BF-4|ATO-|EX-)/.test(s.ruleId));
  const of = (requests: number, failed: number, accounts = gotIn ? 1 : 0): GatewayEffect => ({ hours: 24, requests, failed, accounts });
  switch (incident.attackType) {
    case "brute_force":
      return of(c.failures + 14, c.failures + 9);
    case "credential_stuffing":
      return of(c.accounts * 6 + 21, c.accounts * 6 + 8);
    case "web_scan":
      return of(Math.round((c.errors / c.errorPct) * 100), c.errors);
    case "http_flood": // some of these addresses are shared by real visitors
      return of(c.rateX * 214 * 60, Math.round(c.rateX * 214 * 60 * 0.06), 2);
    default:
      return of(c.apiRequests + c.pages, 3);
  }
}

export class MockGateway implements GatewayControl {
  private fixes: GatewayFix[] = []; // newest first
  private effects = new Map<string, GatewayEffect>(); // a decided incident is gone, but its numbers may be asked again
  private nextId = 1;
  private r: Rng;
  private find: (address: string) => { incident: Incident; ctx: Ctx } | undefined;
  private onChange: () => void;

  constructor(r: Rng, find: MockGateway["find"], onChange: () => void) {
    this.r = r;
    this.find = find;
    this.onChange = onChange;
  }

  state(): GatewayState {
    const active = this.fixes.filter((f) => !f.endedAt);
    return {
      sites: SITES.map((site) => ({ site, connected: true, slowRate: "30r/m" })),
      fixes: structuredClone([...active, ...this.fixes.filter((f) => f.endedAt)]),
    };
  }

  reset() {
    this.fixes = [];
    this.effects.clear();
  }

  /** Once a second. */
  tick(now: number) {
    let changed = false;
    for (const f of this.fixes) {
      if (f.endedAt) continue;
      if (Date.parse(f.expiresAt) <= now) {
        f.endedAt = f.expiresAt;
        f.endedBy = "time";
      } else if (!f.inForceAt) {
        if (now - Date.parse(f.approvedAt) < IN_FORCE_AFTER_MS) continue;
        f.inForceAt = iso(now);
      } else {
        const tries = now - Date.parse(f.inForceAt) < TRIES_FOR_MS ? this.r.int(0, f.action === "block" ? 6 : 4) : 0;
        if (tries === 0) continue;
        f.stopped += tries;
      }
      changed = true;
    }
    if (changed) this.onChange();
  }

  async effect(_site: string, addresses: string[]): Promise<GatewayEffect> {
    const key = addresses.join();
    const live = this.find(addresses[0]);
    if (live) this.effects.set(key, effectOf(live.incident, live.ctx));
    return this.effects.get(key) ?? { hours: 24, requests: 0, failed: 0, accounts: 0 };
  }

  async approve({ site, addresses, action, minutes, byModel }: Parameters<GatewayControl["approve"]>[0]) {
    const now = Date.now();
    const fixes = addresses.map((address) => {
      const before = this.fixes.find((f) => !f.endedAt && f.site === site && f.address === address);
      if (before) this.end(before, now); // a block takes the place of a slow-down
      const fix: GatewayFix = {
        id: this.nextId++,
        site,
        address,
        action,
        suggestedBy: byModel ? "simulated" : null,
        approvedBy: ANALYST,
        approvedAt: iso(now),
        expiresAt: iso(now + minutes * 60_000),
        inForceAt: null,
        endedAt: null,
        endedBy: null,
        stopped: 0,
      };
      this.fixes.unshift(fix);
      return fix;
    });
    this.onChange();
    return { fixes: structuredClone(fixes), refused: [] };
  }

  async undo(id: number): Promise<GatewayFix> {
    const fix = this.fixes.find((f) => f.id === id && !f.endedAt);
    if (!fix) throw new Error("it has already ended.");
    this.end(fix, Date.now());
    this.onChange();
    return structuredClone(fix);
  }

  private end(fix: GatewayFix, now: number) {
    fix.endedAt = iso(now);
    fix.endedBy = ANALYST;
  }
}

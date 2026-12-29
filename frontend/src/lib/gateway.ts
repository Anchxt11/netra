// The two fixes NETRA can carry out itself, at a site's gateway (docs/GATEWAY.md). Everything else on the
// dashboard's fix cards is advice that a person carries out.
import type { GatewayEffect, GatewayFix, GatewayState, Incident } from "../data/types";

export type GatewayAction = GatewayFix["action"];

/** CRIE's own action ids for the same two fixes: approving one of these cards does it. */
const BY_CRIE: Record<string, GatewayAction> = { rate_limit_traffic: "slow", block_source_ip: "block" };
export const CRIE_ID: Record<GatewayAction, string> = { slow: "rate_limit_traffic", block: "block_source_ip" };
export const DO: Record<GatewayAction, string> = { slow: "Slow down", block: "Block" };
export const DONE: Record<GatewayAction, string> = { slow: "Slowed down", block: "Blocked" };
export const MINUTES = 60;

export const gatewayAction = (actionId: string): GatewayAction | undefined => BY_CRIE[actionId];

/** Where a fix for this incident would act: the connected site it happened on, and the addresses behind it. */
export interface Target {
  site: string;
  addresses: string[];
  /** How many of the incident's addresses a fix would not reach. */
  left: number;
}

const AT_ONCE = 50; // the API takes no more

export function targetOf(incident: Incident, gateway: GatewayState | null): Target | null {
  const site = gateway?.sites.find((s) => s.connected && incident.entities.hosts.includes(s.site));
  const addresses = incident.entities.ips.slice(0, AT_ONCE);
  return site && addresses.length > 0 ? { site: site.site, addresses, left: incident.entities.ips.length - addresses.length } : null;
}

export const inForce = (gateway: GatewayState | null, now: number): GatewayFix[] =>
  (gateway?.fixes ?? []).filter((f) => !f.endedAt && Date.parse(f.expiresAt) > now);

/** This incident's fixes: in force now, or else the last one that ended. */
export function fixesFor(incident: Incident, gateway: GatewayState | null, now: number): { active: GatewayFix[]; ended?: GatewayFix } {
  const mine = (f: GatewayFix) => incident.entities.hosts.includes(f.site) && incident.entities.ips.includes(f.address);
  const active = inForce(gateway, now).filter(mine);
  const ended = active.length > 0 ? undefined : gateway?.fixes.find((f) => f.endedAt && mine(f)); // newest first
  return { active, ended };
}

/**
 * The buttons on the gateway card: both, or only the step up from slow to block. `onCards`: what can be approved on
 * CRIE's own cards right now, so it isn't offered twice.
 */
export function offered(status: Incident["status"], onCards: GatewayAction[], active: GatewayFix[]): GatewayAction[] {
  if (status === "expired" || active.some((f) => f.action === "block")) return [];
  const left: GatewayAction[] = active.length > 0 ? ["block"] : ["slow", "block"];
  return left.filter((a) => !onCards.includes(a));
}

const count = (n: number, one: string) => `${n.toLocaleString("en-US")} ${n === 1 ? one : `${one}s`}`;
export const who = (addresses: string[]) => (addresses.length === 1 ? addresses[0] : `these ${addresses.length} addresses`);

/** What else comes from there, said before anyone approves: one address can be many people. */
export function effectSentence(t: Target, e: GatewayEffect): string {
  const did = `In the last ${e.hours} hours ${who(t.addresses)} made ${count(e.requests, "request")} to ${t.site}, ${e.failed.toLocaleString("en-US")} refused or failed.`;
  return e.accounts === 0
    ? `${did} Nobody signed in from there.`
    : `${did} ${count(e.accounts, "account")} signed in from there, so this may affect real people too.`;
}

export const stoppedText = (f: GatewayFix) => `${count(f.stopped, "request")} stopped`;

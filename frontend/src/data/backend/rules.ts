// The backend's rules (rules/sigma/*.yaml), and how each one shows on the dashboard.
// Attack types, points and sentences are the dashboard's own (docs/HOW_IT_WORKS.md, "From alerts to incidents").
// Thresholds in the sentences are the rules' own. Severity comes from the backend's alert.
import type { AttackType, Severity } from "../types";
export { isAiCode } from "../../lib/ai.ts";

export type RuleKey = "ip" | "user" | "site";

export interface BackendRule {
  /** Short label in the escalation list. */
  code: string;
  attackType: AttackType;
  /** Points for the first hit. Repeats add up to the same again (see `rulePoints`). */
  points: number;
  /** Which part of the event says "same attack": one address, one account, or the whole site (a flood hits every web host). */
  key: RuleKey;
}

export const BACKEND_RULES: Record<string, BackendRule> = {
  brute_force: { code: "BF", attackType: "brute_force", points: 20, key: "ip" },
  credential_stuffing: { code: "CS", attackType: "credential_stuffing", points: 20, key: "ip" },
  // Many accounts at one host, whatever the address: a campaign no single address gives away.
  distributed_stuffing: { code: "DIST", attackType: "credential_stuffing", points: 30, key: "site" },
  suspicious_login: { code: "ADM", attackType: "admin_abuse", points: 15, key: "user" },
  privilege_escalation: { code: "SUDO", attackType: "admin_abuse", points: 20, key: "user" },
  malicious_process: { code: "PROC", attackType: "admin_abuse", points: 30, key: "user" },
  data_exfiltration: { code: "EXF", attackType: "data_exfiltration", points: 30, key: "user" },
  web_scan: { code: "SCAN", attackType: "web_scan", points: 20, key: "ip" },
  // One probe of an internal or cloud-metadata address is already serious: 30 points, like exfiltration.
  ssrf_metadata_probe: { code: "SSRF", attackType: "ssrf", points: 30, key: "ip" },
  // One flood comes from many addresses at every web host, so it is one attack on the site.
  excessive_requests: { code: "RATE", attackType: "http_flood", points: 15, key: "site" },
  http_flood: { code: "FLOOD", attackType: "http_flood", points: 25, key: "site" },
};

/** suspicious_ip never opens an incident: it adds to the open incident of that address. */
export const WATCHLIST_RULE = "suspicious_ip";
export const WATCHLIST = { code: "IOC", points: 15 };

/** A model's alert (rule_id null). Shown as the AI engine only when it is a real model. */
export const AI = { code: "ATDE", points: 20 };
/**
 * The web model (ml/web): it judges visitors to the lab's shop. More points than ATDE because it flagged 8 of 292
 * harmless visits in its exam (docs/ML_WEB.md), where most of ATDE's flags are false alarms.
 */
export const AI_WEB = { code: "WEB", points: 30 };
export const isWebModel = (model: string | null | undefined) => /^web-/.test(String(model));
/** The backend's placeholder scorer is hand-written weights, not a model: never call it AI. */
export const isRealModel = (model: string | null | undefined) => Boolean(model) && !/dummy/i.test(String(model));

/** The backend's severity words, on our 1 to 5 scale. */
export const SEVERITY: Record<string, Severity> = { low: 2, medium: 3, high: 4, critical: 5 };
export const severityOf = (word: string): Severity => SEVERITY[word.toLowerCase()] ?? 3;

/**
 * A rule that keeps firing is stronger evidence than one hit, but never more than twice
 * its base points. Without this, an attack the backend sees with only one rule could never
 * leave WATCH (attention under 30).
 */
export function rulePoints(base: number, hits: number): number {
  return Math.round(base * Math.min(2, 1 + (hits - 1) / 10));
}

/** A login source that failed on this many different accounts is stuffing, not guessing one password. */
export const STUFFING_ACCOUNTS = 3;

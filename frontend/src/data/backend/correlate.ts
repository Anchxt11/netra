// Correlation: the backend sends one alert per rule per event; the dashboard shows incidents.
// This groups alerts into incidents (same attack, same source), turns them into signals with
// plain sentences, and expires each incident when its window runs out.
// Pure and clock-free (callers pass `now`), so tests/correlate.test.ts can drive it.
import type { AttackType, Incident, Severity, SignalLevel } from "../types";
import { formatBytes, SCENARIOS } from "../catalog.ts";
import { AI, AI_WEB, BACKEND_RULES, isAiCode, isRealModel, isWebModel, rulePoints, severityOf, STUFFING_ACCOUNTS, WATCHLIST, WATCHLIST_RULE } from "./rules.ts";
import { aiSentence, attackTypeOfClass, namedClass, type ModelView } from "./model.ts";
import type { CrieRequest } from "./crie.ts";
import type { AlertRow, EnrichedEvent } from "./types";

const EVENT_CACHE = 20_000; // enriched events kept to look up an alert's address, account and host
const WAIT_FOR_EVENT_MS = 3_000; // an alert can arrive before its event: wait this long, then go without
const HISTORY_MS = 60_000; // an alert older than this comes from a reload: its event is not on its way any more
const LOGIN_MEMORY_MS = 10 * 60_000; // failed logins remembered per address
const BRUTE_FORCE_WINDOW_MS = 60_000; // the backend rule's own window (rules/sigma/brute_force.yaml)
const BRUTE_FORCE_COUNT = 5; // and its own count: fewer failures than this can be someone who mistyped
const DISTRIBUTED_RULE = "distributed_stuffing"; // counts accounts across every address
const DISTRIBUTED_WINDOW_MS = 60_000; // its own window (rules/sigma/distributed_stuffing.yaml)
const EVENT_IDS_PER_SIGNAL = 10;

/** Signals this grouping step derives from the events themselves (shown like rules: they are rules, ours). */
const DERIVED = {
  spray: { ruleId: "spray", code: "SPRAY", points: 30 }, // one campaign, many accounts
  loggedIn: { ruleId: "logged_in", code: "IN", points: 30 }, // a login that worked, from an attacking address
};

interface SignalDraft {
  ruleId: string; // backend rule id, or "model"
  code: string;
  base: number;
  hits: number;
  firstTs: number;
  lastTs: number;
  severity: Severity;
  eventIds: string[];
  last?: EnrichedEvent;
  bytes: number; // exfiltration: total sent
  model?: string;
  view?: ModelView; // the AI engine's latest class, score and reasons
}

interface Draft {
  id: string;
  key: string;
  attackType: AttackType;
  createdAt: number;
  staleBy: number;
  signals: Map<string, SignalDraft>;
  users: Set<string>;
  ips: Set<string>;
  swept: Set<string>; // those of `ips` with no alert about them, only a failed login during a spread-out campaign
  hosts: Set<string>;
  rows: number[]; // the backend's incident row ids (one per alert)
}

/** The recent past in the order it happened, so that a reload ends up as if it had been watched live. */
export function inOrder(events: EnrichedEvent[], alerts: AlertRow[]): ({ event: EnrichedEvent } | { alert: AlertRow })[] {
  return [
    ...events.map((event) => ({ at: Date.parse(event.event_ts), item: { event } })),
    ...alerts.map((alert) => ({ at: Date.parse(alert.created_ts), item: { alert } })),
  ]
    .sort((a, b) => a.at - b.at)
    .map((x) => x.item);
}

export interface CorrelatorOutput {
  upsert(incident: Incident): void;
  /** Merged into incident `into`: gone without expiring. */
  remove(id: string, into: string): void;
  expire(id: string): void;
}

const iso = (ms: number) => new Date(ms).toISOString();
const addresses = (n: number) => (n === 1 ? "1 address" : `${n} addresses`);
const times = (n: number) => (n > 1 ? ` (${n} times)` : "");
const known = (v: string | undefined) => (v && v !== "-" ? v : undefined);
const clip = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

export class Correlator {
  private readonly out: CorrelatorOutput;
  private readonly events = new Map<string, EnrichedEvent>();
  private readonly seen = new Set<string>();
  private pending: { row: AlertRow; since: number }[] = [];
  private readonly open = new Map<string, Draft>(); // by grouping key
  private readonly byId = new Map<string, Draft>();
  private readonly failures = new Map<string, { user: string; at: number; host?: string }[]>(); // failed logins by address
  private readonly decided = new Map<string, number[]>(); // rows of approved incidents: a later approval is logged too
  private next = 1;

  constructor(out: CorrelatorOutput) {
    this.out = out;
  }

  /** Enriched events, from the live stream or GET /events/recent. */
  addEvents(batch: EnrichedEvent[], now: number) {
    for (const ev of batch) {
      if (!ev?.event_id || this.events.has(ev.event_id)) continue; // a reconnect sends the recent past again
      this.events.set(ev.event_id, ev);
      const user = known(ev.user);
      if (ev.event_type === "login" && ev.status === "failure" && ev.ip && user) {
        const list = this.failures.get(ev.ip) ?? [];
        list.push({ user, at: Date.parse(ev.event_ts) || now, host: ev.host });
        this.failures.set(ev.ip, list);
      }
      if (ev.event_type === "login" && ev.status === "success" && ev.ip && user) this.loggedIn(ev, user, now);
    }
    for (const id of this.events.keys()) {
      if (this.events.size <= EVENT_CACHE) break;
      this.events.delete(id);
    }
    // Alerts that were waiting for these events.
    const waiting = this.pending;
    this.pending = [];
    for (const p of waiting) {
      if (this.eventOf(p.row)) this.process(p.row, now);
      else this.pending.push(p);
    }
  }

  /** One alert (one row of the backend's incidents table). Returns false for an alert_id already seen. */
  addAlert(row: AlertRow, now: number): boolean {
    if (!row?.alert_id || this.seen.has(row.alert_id)) return false;
    this.seen.add(row.alert_id);
    if (row.status && row.status !== "open") return true; // decided before this reload: it counts, but opens nothing again
    const history = now - (Date.parse(row.created_ts) || now) > HISTORY_MS; // waiting would only put it after newer ones
    if (history || !row.rule_id || this.eventOf(row) || !row.event_ids?.length) this.process(row, now);
    else this.pending.push({ row, since: now });
    return true;
  }

  /** Once a second: alerts that waited long enough, and incidents whose window ran out. */
  tick(now: number) {
    const waiting = this.pending;
    this.pending = [];
    for (const p of waiting) {
      if (now - p.since >= WAIT_FOR_EVENT_MS) this.process(p.row, now);
      else this.pending.push(p);
    }
    this.runOut(now);
    this.followCampaigns();
    for (const [ip, list] of this.failures) {
      const kept = list.filter((f) => now - f.at < LOGIN_MEMORY_MS);
      if (kept.length) this.failures.set(ip, kept);
      else this.failures.delete(ip);
    }
  }

  private runOut(at: number) {
    for (const d of [...this.open.values()]) {
      if (d.staleBy > at) continue;
      this.open.delete(d.key);
      this.byId.delete(d.id);
      this.out.expire(d.id);
    }
  }

  /** A cached enriched event (for the live feed). */
  event(id: string | undefined): EnrichedEvent | undefined {
    return id ? this.events.get(id) : undefined;
  }

  /** The backend rows behind one of our incidents (to record decisions against). */
  rowsOf(incidentId: string): number[] {
    return this.byId.get(incidentId)?.rows ?? this.decided.get(incidentId) ?? [];
  }

  /** CRIE's input for one open incident (contracts/LIVE_API.md 4.7): its attack, rules, the AI's view and who is involved. */
  crieInput(incidentId: string): CrieRequest | undefined {
    const d = this.byId.get(incidentId);
    if (!d) return undefined;
    const signals = [...d.signals.values()];
    const ai = signals.find((s) => isAiCode(s.code));
    const rules = signals.filter((s) => !isAiCode(s.code) && (s.ruleId in BACKEND_RULES || s.ruleId === WATCHLIST_RULE));
    const view = ai?.view;
    const named = namedClass(view?.cls);
    const technique = SCENARIOS[d.attackType].mitre.id;
    return {
      incident_id: d.id,
      attack_type: d.attackType,
      mitre_technique: technique || null,
      severity: Math.max(...signals.map((s) => s.severity)),
      detected_by: ai && rules.length ? "both" : ai ? "ai" : "rule",
      rules: [...new Set(rules.map((s) => s.ruleId))],
      model: view
        ? {
            attack_family: named ?? "UNKNOWN",
            confidence: view.probability ?? null,
            is_unknown: !named,
            if_score: view.score ?? null,
            top3: (view.reasons ?? []).slice(0, 3).map((r) => r.feature),
          }
        : null,
      context: { src_ips: [...d.ips], usernames: [...d.users], hosts: [...d.hosts], dst_ip: null, domain: null },
    };
  }

  /** An analyst approved a fix: the incident is decided, like the mock's. If the attack goes on, a new one opens. */
  close(incidentId: string) {
    const d = this.byId.get(incidentId);
    if (!d) return;
    this.open.delete(d.key);
    this.byId.delete(d.id);
    this.decided.set(d.id, d.rows);
  }

  // ------------------------------------------------------------------ grouping

  private eventOf(row: AlertRow): EnrichedEvent | undefined {
    const id = row.event_ids?.[0];
    return id ? this.events.get(id) : undefined;
  }

  /** The event, or else what the alert itself says about its source (contracts/LIVE_API.md 5.1). */
  private sourceOf(row: AlertRow): EnrichedEvent | undefined {
    const ev = this.eventOf(row);
    if (ev) return ev;
    const ip = known(row.ip ?? undefined);
    const user = known(row.user ?? undefined);
    const host = known(row.host ?? undefined);
    if (!ip && !user && !host) return undefined;
    return { event_id: row.event_ids?.[0] ?? row.alert_id, event_ts: row.created_ts, ip, user, host };
  }

  private process(row: AlertRow, now: number) {
    const ev = this.sourceOf(row);
    const ts = Date.parse(row.created_ts) || now;
    const severity = severityOf(row.severity ?? "medium");
    // A reload replays hours in one go: an incident whose window had run out by then can't take this alert.
    this.runOut(Math.min(ts, now));

    if (!row.rule_id) return this.model(row, ev, ts, severity);

    // A watch-listed address adds to an incident; on its own it opens none.
    if (row.rule_id === WATCHLIST_RULE) {
      const draft = this.findBySource(ev);
      if (!draft) return;
      this.addSignal(draft, WATCHLIST_RULE, WATCHLIST.code, WATCHLIST.points, ts, severity, row, ev);
      return this.publish(draft);
    }

    const rule = BACKEND_RULES[row.rule_id];
    if (!rule) return; // a rule this dashboard does not know yet
    // Without its event we cannot tell which attack this belongs to (an old alert after a reload).
    // It still counts in DETECTIONS / MIN; it just opens no incident of its own.
    if (!ev && rule.key !== "site") return;

    let type = rule.attackType;
    let key: string;
    const ip = ev?.ip ?? "unknown";
    const account = known(ev?.user);
    const user = account ?? "unknown";
    // This rule counts over every address, so its alert names whoever failed last: maybe someone who just mistyped.
    // The campaign's addresses are in the failed logins.
    const spread = row.rule_id === DISTRIBUTED_RULE;
    const guessing = this.open.get(`brute_force:${ip}`) ?? this.findCampaign(ip);

    if (row.rule_id === "suspicious_login" && guessing) {
      // A failed admin login inside a password attack is part of that attack.
      type = guessing.attackType;
      key = guessing.key;
    } else if (spread) {
      key = this.campaignKey(ev);
    } else if (type === "brute_force" || type === "credential_stuffing") {
      // One address failing on many accounts is stuffing; many such addresses are one campaign.
      // Decided by the accounts, not the rule's name: an address can trip brute_force first and only
      // then move on to more accounts.
      const accounts = ev?.ip ? this.accountsFrom(ev.ip, Math.min(ts, now)) : 0;
      const campaign = this.findCampaign(ip);
      if (campaign) {
        type = "credential_stuffing";
        key = campaign.key;
      } else if (type === "credential_stuffing" || accounts >= STUFFING_ACCOUNTS) {
        type = "credential_stuffing";
        key = this.campaignKey(ev);
        const solo = this.open.get(`brute_force:${ip}`);
        const existing = this.open.get(key);
        if (solo && existing) this.merge(solo, existing);
        else if (solo) this.rekey(solo, key, "credential_stuffing");
      } else {
        type = "brute_force";
        key = `brute_force:${ip}`;
      }
    } else if (type === "data_exfiltration" && account && this.open.has(`admin_abuse:${account}`)) {
      // An admin who ran suspicious commands and then moved data out: one story, not two.
      type = "admin_abuse";
      key = `admin_abuse:${user}`;
    } else {
      // Grouped by account; with no known account (e.g. lab downloads without a login), by address,
      // so attacks from different sources never merge under "unknown".
      const by = rule.key === "user" ? (account ?? `ip ${ip}`) : rule.key === "ip" ? ip : "site";
      key = `${type}:${by}`;
    }

    if (!spread) this.nameUnusual(ip, key, type);
    const draft = this.open.get(key) ?? this.create(type, key, ts);
    this.addSignal(draft, row.rule_id, rule.code, rule.points, ts, severity, row, spread && ev ? { ...ev, ip: undefined, user: undefined } : ev);
    if (draft.attackType === "credential_stuffing") {
      if (spread) this.addCampaign(draft);
      else if (ev?.ip) for (const f of this.failures.get(ev.ip) ?? []) draft.users.add(f.user);
      this.derive(draft, DERIVED.spray, ts, severity, ev, false);
    }
    this.publish(draft);
  }

  /**
   * A model's alert. On an event a rule flagged, it joins that rule's incident and gives it the model's
   * score and reasons. On its own, it joins an open incident from the same source, or opens an AI-only one
   * for an attack the model names. An unnamed anomaly opens "Unusual activity" only when it comes from the
   * web model, which flagged 3% of harmless visits in its exam. Most of ATDE's flags are false alarms, so its
   * unnamed anomalies open nothing.
   */
  private model(row: AlertRow, ev: EnrichedEvent | undefined, ts: number, severity: Severity) {
    if (!isRealModel(row.model)) return; // the placeholder scorer is not AI
    let draft = (row.rule_flagged ? this.findByEvent(row.event_ids) : undefined) ?? this.findBySource(ev);
    if (!draft) {
      // A flagged event whose rule incident is gone (decided, expired, or from before a reload): nothing to attach to.
      if (row.rule_flagged) return;
      const type = attackTypeOfClass(row.class);
      if (type === "unusual_activity" && !isWebModel(row.model)) return;
      const key = `${type}:${ev?.ip ?? ev?.host ?? "unknown"}`;
      draft = this.open.get(key) ?? this.create(type, key, ts);
    }
    const { code, points } = isWebModel(row.model) ? AI_WEB : AI;
    this.addSignal(draft, "model", code, points, ts, severity, row, ev, row.model ?? undefined);
    const s = draft.signals.get(code);
    if (s) {
      s.view = {
        model: row.model as string,
        cls: row.class,
        probability: row.probability,
        score: row.risk_score ?? row.anomaly_score,
        reasons: row.reasons,
      };
    }
    this.publish(draft);
  }

  /**
   * A successful login from an address that was guessing passwords: the attacker got in.
   * The backend has no rule for this (account_takeover), so the grouping step spots it.
   */
  private loggedIn(ev: EnrichedEvent, user: string, now: number) {
    const ip = ev.ip as string;
    const at = Date.parse(ev.event_ts) || now;
    this.runOut(Math.min(at, now));
    this.followCampaigns();
    const d = this.open.get(`brute_force:${ip}`) ?? this.findCampaign(ip);
    if (this.mistyped(ip, user, d)) {
      this.failures.delete(ip);
      if (!d) return;
      d.ips.delete(ip);
      d.swept.delete(ip);
      d.users.delete(user);
      return this.publish(d);
    }
    if (!d || !d.users.has(user)) return; // only an account they were attacking
    this.derive(d, DERIVED.loggedIn, at, 5, ev, true);
    this.publish(d);
  }

  /**
   * Someone who mistyped their own password and is now in, not an attacker who guessed it: a few failures, all on
   * one account that no other address is trying, and no alert about their address.
   */
  private mistyped(ip: string, user: string, d: Draft | undefined): boolean {
    const own = this.failures.get(ip) ?? [];
    if (!own.length || own.length >= BRUTE_FORCE_COUNT || own.some((f) => f.user !== user) || (d && !d.swept.has(ip))) return false;
    return ![...this.failures].some(([other, list]) => other !== ip && list.some((f) => f.user === user));
  }

  /** A signal the grouping step found by itself (no backend row behind it). */
  private derive(d: Draft, kind: { ruleId: string; code: string; points: number }, ts: number, severity: Severity, ev: EnrichedEvent | undefined, count: boolean) {
    const s = d.signals.get(kind.code) ?? { ...kind, base: kind.points, hits: 0, firstTs: ts, lastTs: ts, severity, eventIds: [], bytes: 0 };
    if (count || s.hits === 0) s.hits += 1;
    s.lastTs = Math.max(s.lastTs, ts);
    s.severity = Math.max(s.severity, severity) as Severity;
    if (ev) {
      s.last = ev;
      s.eventIds = [...s.eventIds, ev.event_id].slice(-EVENT_IDS_PER_SIGNAL);
    }
    d.signals.set(kind.code, s);
  }

  private create(type: AttackType, key: string, ts: number): Draft {
    const draft: Draft = {
      id: String(this.next++).padStart(4, "0"),
      key,
      attackType: type,
      createdAt: ts,
      staleBy: ts + SCENARIOS[type].windowMin * 60_000,
      signals: new Map(),
      users: new Set(),
      ips: new Set(),
      swept: new Set(),
      hosts: new Set(),
      rows: [],
    };
    this.open.set(key, draft);
    this.byId.set(draft.id, draft);
    return draft;
  }

  private addSignal(
    draft: Draft,
    ruleId: string,
    code: string,
    base: number,
    ts: number,
    severity: Severity,
    row: AlertRow,
    ev: EnrichedEvent | undefined,
    model?: string,
  ) {
    const s = draft.signals.get(code) ?? { ruleId, code, base, hits: 0, firstTs: ts, lastTs: ts, severity, eventIds: [], bytes: 0, model };
    s.hits += 1;
    s.firstTs = Math.min(s.firstTs, ts);
    s.lastTs = Math.max(s.lastTs, ts);
    s.severity = Math.max(s.severity, severity) as Severity;
    s.eventIds = [...s.eventIds, ...(row.event_ids ?? [])].slice(-EVENT_IDS_PER_SIGNAL);
    if (ev) {
      s.last = ev;
      if (ruleId === "data_exfiltration") s.bytes += ev.bytes_out ?? 0;
      if (ev.ip) {
        draft.ips.add(ev.ip);
        draft.swept.delete(ev.ip);
      }
      if (known(ev.user)) draft.users.add(ev.user as string);
      if (ev.host) draft.hosts.add(ev.host);
    }
    draft.signals.set(code, s);
    draft.rows.push(row.id);
  }

  /** Fold `from` into `into` (two addresses of one campaign). */
  private merge(from: Draft, into: Draft) {
    for (const s of from.signals.values()) {
      const t = into.signals.get(s.code);
      if (!t) into.signals.set(s.code, s);
      else {
        t.hits += s.hits;
        t.firstTs = Math.min(t.firstTs, s.firstTs);
        t.lastTs = Math.max(t.lastTs, s.lastTs);
        t.severity = Math.max(t.severity, s.severity) as Severity;
        t.eventIds = [...t.eventIds, ...s.eventIds].slice(-EVENT_IDS_PER_SIGNAL);
        t.bytes += s.bytes;
        if (s.lastTs >= t.lastTs) t.last = s.last;
      }
    }
    from.users.forEach((u) => into.users.add(u));
    from.ips.forEach((i) => {
      into.ips.add(i);
      into.swept.delete(i);
    });
    from.hosts.forEach((h) => into.hosts.add(h));
    into.rows.push(...from.rows);
    into.createdAt = Math.min(into.createdAt, from.createdAt);
    this.open.delete(from.key);
    this.byId.delete(from.id);
    this.out.remove(from.id, into.id);
  }

  /**
   * A rule has just named what the web model only called unusual: that incident becomes the named attack (same
   * number, its own clock), or joins it when it is already open.
   */
  private nameUnusual(ip: string, key: string, type: AttackType) {
    const unnamed = this.open.get(`unusual_activity:${ip}`);
    if (!unnamed) return;
    const named = this.open.get(key);
    if (named) return this.merge(unnamed, named);
    this.rekey(unnamed, key, type);
    unnamed.staleBy = unnamed.createdAt + SCENARIOS[type].windowMin * 60_000;
  }

  /** A password-guessing incident that turns out to be stuffing becomes the campaign (same number). */
  private rekey(draft: Draft, key: string, type: AttackType) {
    this.open.delete(draft.key);
    draft.key = key;
    draft.attackType = type;
    this.open.set(key, draft);
  }

  /** One campaign per site. By the login page too: the stream's hosts can share one, and an alert without its event has none. */
  private campaignKey(ev: EnrichedEvent | undefined): string {
    const here = [...this.open.values()].find((d) => d.attackType === "credential_stuffing" && ev?.host && d.hosts.has(ev.host));
    return here?.key ?? `credential_stuffing:${ev?.path ?? "/login"}`;
  }

  /** A campaign goes on after its alert, while its rule stays quiet for a minute: take in who else fails to log in. */
  private followCampaigns() {
    for (const d of [...this.open.values()]) {
      const before = d.ips.size + d.users.size;
      this.addCampaign(d);
      if (d.ips.size + d.users.size > before) this.publish(d);
    }
  }

  /** Every address and account that failed to log in at that site within the distributed rule's window around its alert. */
  private addCampaign(draft: Draft) {
    const spread = draft.signals.get(BACKEND_RULES[DISTRIBUTED_RULE].code);
    if (!spread) return;
    const at = Date.parse(spread.last?.event_ts ?? "") || spread.lastTs;
    const host = spread.last?.host;
    for (const [ip, list] of this.failures) {
      const recent = list.filter((f) => Math.abs(at - f.at) <= DISTRIBUTED_WINDOW_MS && (!host || f.host === host));
      if (!recent.length) continue;
      if (!draft.ips.has(ip)) draft.swept.add(ip);
      draft.ips.add(ip);
      recent.forEach((f) => draft.users.add(f.user));
    }
    for (const ip of [...draft.ips]) this.nameUnusual(ip, draft.key, draft.attackType);
  }

  private findBySource(ev: EnrichedEvent | undefined): Draft | undefined {
    if (!ev) return undefined;
    const user = known(ev.user);
    let best: Draft | undefined;
    for (const d of this.open.values()) {
      if ((ev.ip && d.ips.has(ev.ip)) || (user && d.users.has(user))) {
        if (!best || d.createdAt > best.createdAt) best = d;
      }
    }
    return best;
  }

  private findByEvent(ids: string[] | undefined): Draft | undefined {
    if (!ids?.length) return undefined;
    for (const d of this.open.values()) {
      for (const s of d.signals.values()) if (!isAiCode(s.code) && ids.some((id) => s.eventIds.includes(id))) return d;
    }
    return undefined;
  }

  private findCampaign(ip: string): Draft | undefined {
    for (const d of this.open.values()) if (d.attackType === "credential_stuffing" && d.ips.has(ip)) return d;
    return undefined;
  }

  private accountsFrom(ip: string, now: number): number {
    const list = this.failures.get(ip) ?? [];
    return new Set(list.filter((f) => now - f.at < LOGIN_MEMORY_MS).map((f) => f.user)).size;
  }

  private failuresFrom(ip: string, since: number): number {
    return (this.failures.get(ip) ?? []).filter((f) => f.at >= since).length;
  }

  // ------------------------------------------------------------------ output

  private sentence(s: SignalDraft, d: Draft): string {
    const ev = s.last;
    const ip = ev?.ip ?? "an unknown address";
    const user = known(ev?.user) ?? "an unknown account";
    const host = ev?.host ?? "a server";
    switch (s.ruleId) {
      case "brute_force": {
        const since = d.createdAt - BRUTE_FORCE_WINDOW_MS;
        if (d.attackType === "credential_stuffing") {
          const total = [...d.ips].reduce((sum, a) => sum + this.failuresFrom(a, since), 0);
          const minutes = Math.max(1, Math.ceil((s.lastTs - since) / 60_000));
          return `${total} failed logins in ${minutes} min, 5 or more a minute per address`;
        }
        // The rule needs five; after a reload the dashboard may have seen only the last of them.
        const seen = ev?.ip ? this.failuresFrom(ev.ip, since) : 0;
        return ev?.ip
          ? `${seen >= 5 ? seen : "5 or more"} failed logins for ${user} from ${ip}`
          : `5 or more failed logins from one address within a minute${times(s.hits)}`;
      }
      case DERIVED.spray.ruleId:
        return d.users.size < STUFFING_ACCOUNTS
          ? "Most of the failed logins behind this are too old to be loaded here, so its accounts and addresses are missing"
          : `Failed logins on ${d.users.size} different accounts from ${addresses(d.ips.size)}`;
      case DERIVED.loggedIn.ruleId: {
        if (d.attackType === "brute_force" && ev?.ip) {
          const fails = (this.failures.get(ev.ip) ?? []).filter((f) => f.user === user && f.at >= d.createdAt - BRUTE_FORCE_WINDOW_MS).length;
          return `${user} logged in from ${ip} after ${fails} failed attempts`;
        }
        return `${user} logged in from ${ip}, one of the attacking addresses${s.hits > 1 ? ` (${s.hits} accounts so far)` : ""}`;
      }
      case "credential_stuffing":
        return `Failed logins on 10 or more accounts from ${d.attackType === "credential_stuffing" ? "one address" : ip} within a minute${times(s.hits)}`;
      case DISTRIBUTED_RULE:
        return `Failed logins on 20 or more accounts within a minute, spread across addresses${times(s.hits)}`;
      case "suspicious_login":
        return `Failed login on an admin account (${user})${times(s.hits)}`;
      case "privilege_escalation":
        return `${user} ran a command with sudo on ${host}${times(s.hits)}`;
      case "malicious_process":
        return `Suspicious command on ${host}: ${clip(ev?.process ?? "unknown", 60)}${times(s.hits)}`;
      case "data_exfiltration":
        return s.hits > 1
          ? `${user} sent ${formatBytes(s.bytes)} out in ${s.hits} large transfers`
          : `${user} sent ${formatBytes(s.bytes)} out in one transfer`;
      case "web_scan":
        // After a reload an alert comes without its request: then no example, rather than a made-up one.
        return `${ip} requested sensitive or injection paths${ev?.path ? `, like ${clip(ev.path, 40)}` : ""}${times(s.hits)}`;
      case "ssrf_metadata_probe":
        return `${ip} tried to make the server fetch an internal address${ev?.path ? `: ${clip(ev.path, 60)}` : ""}${times(s.hits)}`;
      case "excessive_requests":
        return `100 or more requests within a minute, from ${addresses(d.ips.size)}`;
      case "http_flood":
        return `200 or more requests within 30 seconds, from ${addresses(d.ips.size)}`;
      case WATCHLIST_RULE:
        return `Traffic from a watch-listed address (${ip})`;
      default:
        // Only the model's own score: an event's risk_score comes from the placeholder scorer.
        return aiSentence(s.view ?? { model: s.model ?? "" }, s.hits);
    }
  }

  private publish(d: Draft) {
    const scenario = SCENARIOS[d.attackType];
    const ordered = [...d.signals.values()].sort((a, b) => a.firstTs - b.firstTs);
    const signals = ordered.map((s) => ({
      id: `${d.id}-${s.code}`,
      ts: iso(s.lastTs),
      ruleId: s.code,
      sentence: this.sentence(s, d),
      points: rulePoints(s.base, s.hits),
      level: (s.severity >= 5 ? "critical" : "suspicious") as SignalLevel,
      eventIds: s.eventIds,
    }));
    const ai = ordered.some((s) => isAiCode(s.code));
    const rule = ordered.some((s) => !isAiCode(s.code));
    const incident: Incident = {
      id: d.id,
      attackType: d.attackType,
      name: d.signals.has(DERIVED.loggedIn.code) ? `${scenario.name}, account taken over` : scenario.name,
      mitre: scenario.mitre,
      severity: Math.max(...ordered.map((s) => s.severity)) as Severity,
      attentionScore: Math.min(100, signals.reduce((sum, s) => sum + s.points, 0)),
      detectedBy: ai && rule ? "both" : ai ? "ai" : "rule",
      createdAt: iso(d.createdAt),
      staleBy: iso(d.staleBy),
      status: "open",
      entities: { users: [...d.users], ips: [...d.ips], hosts: [...d.hosts] },
      signals,
      alerts: d.rows.length,
      fixes: [], // CRIE is not connected: the dashboard shows MITRE's mitigations instead
      fallback: { technique: scenario.mitre.id, mitigations: scenario.mitigations },
    };
    this.out.upsert(incident);
  }
}

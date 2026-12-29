// REST calls to the backend API (api/app/routes on the backend branch). Spec: contracts/API_SPEC.md there.
import type { CrieAnswer, CrieRequest } from "./crie";
import type { AlertRow, EnrichedEvent, FreshnessReport, GatewayFixWire, GatewayWire, JobWire, KpiAlertWire, ModelWire, OpsAlertWire, KpiReport, LoginResponse, ServerHealth } from "./types";

export class ApiError extends Error {
  /** HTTP status, or 0 when the server could not be reached at all. */
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }

  /** The server's own sentence ({"detail": "..."}), when it sent one. */
  get detail(): string | null {
    try {
      const d = (JSON.parse(this.message) as { detail?: unknown }).detail;
      return typeof d === "string" ? d : null;
    } catch {
      return null;
    }
  }
}

async function call<T>(base: string, path: string, init: RequestInit = {}, token?: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${base}${path}`, {
      ...init,
      headers: {
        ...(init.body ? { "content-type": "application/json" } : {}),
        ...(token ? { authorization: `Bearer ${token}` } : {}),
      },
    });
  } catch {
    throw new ApiError(0, `Cannot reach ${base}`);
  }
  if (!res.ok) throw new ApiError(res.status, await res.text().catch(() => res.statusText));
  return (await res.json()) as T;
}

export function createApi(base: string) {
  return {
    base,
    login: (username: string, password: string) =>
      call<LoginResponse>(base, "/auth/login", { method: "POST", body: JSON.stringify({ username, password }) }),
    recentEvents: (token: string, limit = 1000) => call<EnrichedEvent[]>(base, `/events/recent?limit=${limit}`, {}, token),
    recentAlerts: (token: string, limit = 500) => call<AlertRow[]>(base, `/alerts/recent?limit=${limit}`, {}, token),
    /** Public on purpose (the load test polls it). */
    freshness: () => call<FreshnessReport>(base, "/freshness"),
    health: () => call<ServerHealth>(base, "/health"),
    updateIncident: (token: string, id: number, body: { status?: "acknowledged" | "resolved"; notes?: string; related_ids?: number[] }) =>
      call<AlertRow>(base, `/incidents/${id}`, { method: "PATCH", body: JSON.stringify(body) }, token),
    /** The latest KPI reading and the trend behind it (contracts/LIVE_API.md 4.1). 404 on an API without KPIs. */
    kpi: (token: string, minutes = 15) => call<KpiReport>(base, `/kpi?minutes=${minutes}`, {}, token),
    kpiAlerts: (token: string, state: "firing" | "all" = "firing") =>
      call<KpiAlertWire[]>(base, `/kpi/alerts?state=${state}`, {}, token),
    /** The ops service's jobs and firing alerts (contracts/LIVE_API.md 4.4, 4.5). 404 on an API without them. */
    jobs: (token: string) => call<JobWire[]>(base, "/jobs", {}, token),
    opsAlerts: (token: string) => call<OpsAlertWire[]>(base, "/ops/alerts?state=firing", {}, token),
    /** Which models are running (contracts/LIVE_API.md 4.6). 404 on an API without them. */
    models: (token: string) => call<ModelWire[]>(base, "/models", {}, token),
    /** CRIE's top 3 fixes for one incident (contracts/LIVE_API.md 4.7). 503 while CRIE is loading or failed. */
    crieRecommend: (token: string, body: CrieRequest) =>
      call<CrieAnswer>(base, "/crie/recommend", { method: "POST", body: JSON.stringify(body) }, token),
    /** The gateways and their fixes (contracts/LIVE_API.md 4.8). 404 on an API without them. */
    gateway: (token: string) => call<GatewayWire>(base, "/gateway", {}, token),
    gatewayEffect: (token: string, site: string, addresses: string[]) =>
      call<{ hours: number; requests: number; failed: number; accounts: number }>(
        base, `/gateway/effect?${new URLSearchParams([["site", site], ...addresses.map((a) => ["address", a])])}`, {}, token),
    gatewayApprove: (token: string, body: { site: string; addresses: string[]; action: "slow" | "block"; minutes: number; incident_id: number | null; suggested_by: string | null }) =>
      call<{ fixes: GatewayFixWire[]; refused: { address: string; why: string }[] }>(base, "/gateway/fixes", { method: "POST", body: JSON.stringify(body) }, token),
    gatewayUndo: (token: string, id: number) => call<GatewayFixWire>(base, `/gateway/fixes/${id}`, { method: "DELETE" }, token),
    config: (token: string) => call<Record<string, unknown>>(base, "/config", {}, token),
    /** Admin only: 403 for an analyst, 422 for a value the API refuses. */
    putConfig: (token: string, key: string, value: unknown) =>
      call<{ key: string; value: unknown }>(base, `/config/${encodeURIComponent(key)}`, { method: "PUT", body: JSON.stringify({ value }) }, token),
  };
}

export type Api = ReturnType<typeof createApi>;

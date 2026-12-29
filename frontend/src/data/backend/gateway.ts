// The backend's `gateway` message and GET /gateway (contracts/LIVE_API.md 4.8) as the dashboard's own types.
import type { GatewayFix, GatewayState } from "../types";
import type { GatewayFixWire, GatewayWire } from "./types";

export const gatewayFixFromApi = (f: GatewayFixWire): GatewayFix => ({
  id: f.id,
  site: f.site,
  address: f.address,
  action: f.action,
  suggestedBy: f.suggested_by,
  approvedBy: f.approved_by,
  approvedAt: f.approved_at,
  expiresAt: f.expires_at,
  inForceAt: f.in_force_at,
  endedAt: f.ended_at,
  endedBy: f.ended_by,
  stopped: f.stopped,
});

export const gatewayFromApi = (w: GatewayWire): GatewayState => ({
  sites: w.sites.map((s) => ({ site: s.site, connected: s.status === "connected", slowRate: s.slow_rate })),
  fixes: w.fixes.map(gatewayFixFromApi),
});

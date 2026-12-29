import type { FeedEvent } from "../data/types";

/**
 * The live feed's list: newest first, and each event once. The AI flags an event a moment after it was first shown,
 * so an event can come a second time, now with its tag: that one replaces the first.
 */
export function mergeFeed(fresh: FeedEvent[], shown: FeedEvent[], length: number): FeedEvent[] {
  const byId = new Map<string, FeedEvent>();
  for (const e of [...fresh, ...shown]) if (!byId.has(e.id)) byId.set(e.id, e);
  return [...byId.values()].sort((a, b) => Date.parse(b.ts) - Date.parse(a.ts)).slice(0, length);
}

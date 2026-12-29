// AT THE GATEWAY: the two fixes NETRA carries out itself once approved, for the site this incident is on.
// Before: what else comes from that address. After: what is in force, what it stopped, undo, and the step up from
// slowing down to blocking.
import { useEffect, useState } from "react";
import type { GatewayEffect, GatewayFix, Incident } from "../../data/types";
import { Button } from "../../components/Button";
import { GlassCard } from "../../components/GlassCard";
import { DO, DONE, effectSentence, fixesFor, offered, stoppedText, targetOf, who, type GatewayAction } from "../../lib/gateway";
import { formatClock, formatHM } from "../../lib/time";
import { gatewayControl, useNetra } from "../../store/useNetra";
import styles from "./AtGateway.module.css";

function useEffectOf(site: string | undefined, addresses: string): GatewayEffect | "failed" | null {
  const [effect, setEffect] = useState<GatewayEffect | "failed" | null>(null);
  useEffect(() => {
    if (!site) return;
    let current = true;
    setEffect(null);
    gatewayControl()?.effect(site, addresses.split(" ")).then(
      (e) => current && setEffect(e),
      () => current && setEffect("failed"),
    );
    return () => {
      current = false;
    };
  }, [site, addresses]);
  return effect;
}

function InForceRow({ fix, onUndo }: { fix: GatewayFix; onUndo: (id: number) => void }) {
  return (
    <li className={styles.row}>
      <p className={styles.state}>
        <span className={styles.what}>
          {DONE[fix.action]} <span className={styles.address}>{fix.address}</span>
        </span>
        {fix.inForceAt
          ? `In force since ${formatClock(fix.inForceAt)}, until ${formatHM(fix.expiresAt)}. ${stoppedText(fix)}.`
          : "Approved. Waiting for the gateway to confirm."}
      </p>
      <Button variant="reject" className={styles.undo} onClick={() => onUndo(fix.id)}>
        Undo
      </Button>
    </li>
  );
}

/** `onCards`: the ones CRIE itself recommends, approved on its cards. The others are offered here as standard steps,
 *  not as the model's advice. `error`: why the last approval did not go through. */
export function AtGateway({ incident, onCards, busy, error, onApprove }: {
  incident: Incident;
  onCards: GatewayAction[];
  busy: boolean;
  error: string | null;
  onApprove: (action: GatewayAction) => void;
}) {
  const gateway = useNetra((s) => s.gateway);
  const now = useNetra((s) => s.now);
  const undoFix = useNetra((s) => s.undoFix);
  const target = targetOf(incident, gateway);
  const { active, ended } = fixesFor(incident, gateway, now);
  const asking = target !== null && active.length === 0 && incident.status !== "expired";
  const effect = useEffectOf(asking ? target.site : undefined, target?.addresses.join(" ") ?? "");
  if (!asking && active.length === 0 && !ended) return null;
  const offer = target ? offered(incident.status, onCards, active) : [];
  const several = active.length > 1;
  const buttons = (offer.length > 0 || several) && (
    <div className={`${styles.buttons} ${several ? styles.stacked : ""}`}>
      {offer.map((a) => (
        <Button key={a} variant={a === "slow" ? "approve" : "reject"} disabled={busy} onClick={() => onApprove(a)}>
          {DO[a]}
          {active.length > 0 && " instead"}
        </Button>
      ))}
      {several && (
        <Button variant="reject" onClick={() => undoFix(...active.map((f) => f.id))}>
          Undo all
        </Button>
      )}
    </div>
  );

  return (
    <GlassCard className={styles.card}>
      <section className={styles.inner} aria-label="At the gateway">
        <h4 className={styles.title}>At the gateway</h4>
        {active.length > 0 ? (
          <div className={styles.before}>
            <ul className={styles.list} aria-live="polite">
              {active.map((f) => (
                <InForceRow key={f.id} fix={f} onUndo={undoFix} />
              ))}
            </ul>
            {buttons}
          </div>
        ) : (
          <div className={styles.before}>
            <p className={styles.sentence}>
              {ended && (
                <>
                  {DONE[ended.action]} {ended.address} until {formatHM(ended.endedAt!)}
                  {ended.endedBy === "time" ? ", when its time was up" : `, ended by ${ended.endedBy}`}. {stoppedText(ended)}.{" "}
                </>
              )}
              {!asking
                ? null
                : effect === null
                  ? `Checking what else comes from ${who(target.addresses)}...`
                  : effect === "failed"
                    ? `Could not check what else comes from ${who(target.addresses)}. Real people may share it.`
                    : effectSentence(target, effect)}{" "}
              {asking && target.left > 0 && `One fix reaches ${target.addresses.length} addresses: the other ${target.left} stay as they are. `}
              {asking && "A fix lasts 1 hour, and you can undo it."}
            </p>
            {buttons}
          </div>
        )}
        {error && (
          <p className={styles.error} role="alert">
            Not done: {error}
          </p>
        )}
      </section>
    </GlassCard>
  );
}

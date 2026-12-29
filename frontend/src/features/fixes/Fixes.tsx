// RECOMMENDED FIXES: CRIE's top 3 from a fixed list, or MITRE's mitigations when nothing is
// confident enough or CRIE is not ready. Nothing runs without an analyst's approval. Two fixes are carried out by
// NETRA itself, at the site's gateway (AtGateway); a person does the others.
import { useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import type { Fix, Incident, ModelStatus } from "../../data/types";
import { Chip } from "../../components/Chip";
import { FixCard } from "../../components/FixCard";
import { GlassCard } from "../../components/GlassCard";
import { BoxTitle } from "../../components/Panel";
import { DO, gatewayAction, targetOf, type GatewayAction } from "../../lib/gateway";
import { useNetra } from "../../store/useNetra";
import { AtGateway } from "./AtGateway";
import styles from "./Fixes.module.css";

const CRIE_STATE: Record<Exclude<ModelStatus["status"], "ready">, { chip: string; tone: "muted" | "fail"; sentence: string }> = {
  pending: { chip: "CRIE PENDING", tone: "muted", sentence: "The remediation model is not ready yet." },
  training: { chip: "CRIE TRAINING", tone: "muted", sentence: "The remediation model is retraining." },
  failed: { chip: "CRIE FAILED", tone: "fail", sentence: "The remediation model failed to load." },
  offline: { chip: "CRIE OFFLINE", tone: "fail", sentence: "The remediation model stopped responding." },
};

export function MitigationsCard({ incident, crie }: { incident: Incident; crie?: ModelStatus }) {
  const technique = incident.fallback?.technique ?? incident.mitre.id.split(".")[0];
  const mitigations = incident.fallback?.mitigations ?? [];
  const state = crie && crie.status !== "ready" ? CRIE_STATE[crie.status] : null;

  return (
    <GlassCard className={styles.fallback}>
      {state && (
        <Chip tone={state.tone} className={styles.state}>
          {state.chip}
        </Chip>
      )}
      <p className={styles.fallbackText}>
        {state ? state.sentence : "No fix was confident enough."}{" "}
        {technique
          ? `Showing MITRE's standard mitigations for ${technique}.`
          : "The AI engine could not name this attack, so there are no standard mitigations. Investigate before acting."}
      </p>
      {!technique ? null : mitigations.length > 0 ? (
        <ul className={styles.mitigations}>
          {mitigations.map((m) => (
            <li key={m.id}>
              <span className={styles.mid}>{m.id}</span>
              <span>{m.name}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className={styles.pending}>MITIGATIONS PENDING</p>
      )}
    </GlassCard>
  );
}

/** `bare`: no header of its own (inside the fixes overlay, which has one). */
export function Fixes({ incident, bare = false }: { incident: Incident; bare?: boolean }) {
  const crie = useNetra((s) => s.health?.models.find((m) => m.name === "CRIE"));
  const record = useNetra((s) => s.decisions[incident.id]);
  const decide = useNetra((s) => s.decide);
  const carryOut = useNetra((s) => s.carryOut);
  const target = targetOf(incident, useNetra((s) => s.gateway));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const crieReady = !crie || crie.status === "ready";
  const fixes = incident.fixes.filter((f) => !record?.rejected.includes(f.actionId));
  const approvedId = record?.approved?.actionId;
  // Blocking someone doesn't replace the fix itself (reset the password): after a standard step CRIE's cards stay open.
  const standardStep = approvedId !== undefined && !fixes.some((f) => f.actionId === approvedId);
  const settled = incident.status !== "open" && !standardStep;

  const atGateway = (action: GatewayAction, byModel: boolean) => {
    if (!target) return;
    setBusy(true);
    setError(null);
    carryOut(incident.id, target, action, byModel)
      .catch((e: Error) => setError(e.message))
      .finally(() => setBusy(false));
  };
  const actionOf = (f: Fix) => (target ? gatewayAction(f.actionId) : undefined);
  const approve = (f: Fix) => {
    const action = actionOf(f);
    if (action) atGateway(action, true);
    else decide({ incidentId: incident.id, actionId: f.actionId, decision: "approve" });
  };
  const approveLabel = (f: Fix) => {
    const action = actionOf(f);
    return action && DO[action];
  };

  return (
    <section className={styles.fixes} aria-label="Recommended fixes">
      {!bare && (
        <header className={styles.head}>
          <BoxTitle>Recommended fixes</BoxTitle>
        </header>
      )}

      {!crieReady || fixes.length === 0 ? (
        <MitigationsCard incident={incident} crie={crie} />
      ) : (
        <div className={styles.cards}>
          <AnimatePresence initial={false} mode="popLayout">
            {fixes.map((f) => (
              <motion.div
                key={`${incident.id}-${f.actionId}`}
                layout
                className={styles.slot}
                exit={{ opacity: 0, scale: 0.97 }}
                transition={{ duration: 0.2 }}
              >
                <FixCard
                  fix={f}
                  approvedAt={approvedId === f.actionId ? record?.approved?.at : undefined}
                  locked={settled && approvedId !== f.actionId}
                  approveLabel={approveLabel(f)}
                  busy={busy}
                  onApprove={() => approve(f)}
                  onReject={() => decide({ incidentId: incident.id, actionId: f.actionId, decision: "reject" })}
                />
              </motion.div>
            ))}
          </AnimatePresence>
        </div>
      )}
      <AtGateway incident={incident} onCards={crieReady && target && !settled ? fixes.flatMap((f) => gatewayAction(f.actionId) ?? []) : []} busy={busy} error={error} onApprove={(a) => atGateway(a, false)} />
    </section>
  );
}

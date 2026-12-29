// IN FORCE: every fix the gateways are carrying out now, whichever incident it came from. Hidden when there is none.
import { useState } from "react";
import { DONE, inForce, stoppedText } from "../../lib/gateway";
import { formatHM } from "../../lib/time";
import { useNetra } from "../../store/useNetra";
import styles from "./Queue.module.css";

export function InForce() {
  const active = inForce(useNetra((s) => s.gateway), useNetra((s) => s.now));
  const undoFix = useNetra((s) => s.undoFix);
  const [show, setShow] = useState(false);
  if (active.length === 0) return null;

  return (
    <>
      <button type="button" className={`${styles.group} ${styles.inForce}`} aria-expanded={show} aria-controls="in-force-list" onClick={() => setShow((v) => !v)}>
        <span className={styles.groupName}>Fixes in force · {active.length}</span>
        <span className={styles.toggle}>{show ? "Hide" : "Show"}</span>
      </button>
      {show && (
        <ul id="in-force-list" className={`${styles.expiredList} ${styles.inForceList}`}>
          {active.map((f) => (
            <li key={f.id}>
              <span className={styles.expName}>
                {DONE[f.action]} {f.address}
                <small>
                  {f.inForceAt ? stoppedText(f) : "waiting for the gateway"}, until {formatHM(f.expiresAt)}
                </small>
              </span>
              <button type="button" className={styles.undo} aria-label={`Undo: ${f.address}`} onClick={() => undoFix(f.id)}>
                Undo
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

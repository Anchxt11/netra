// An engine explained: what each of its models does, step by step, and an honest model card with measured results.
// Every number shown must come from a run in the repo (docs/ML_EVAL.md and docs/ML_WEB.md name each one).
import { GlassCard } from "../../components/GlassCard";
import { BoxTitle, Panel } from "../../components/Panel";
import styles from "./EnginePage.module.css";

interface Model {
  /** What it watches, when a page explains more than one. */
  name?: string;
  lead: string;
  stages: string[];
  /** The model card: what it is, then how well it does. */
  facts: [label: string, value: string][];
  note: string;
}

export function EnginePage({ title, subtitle, models }: { title: string; subtitle: string; models: Model[] }) {
  return (
    <section className={styles.page}>
      <header className={styles.head}>
        <h1 className={styles.title}>{title}</h1>
        <p className={styles.sub}>{subtitle}</p>
      </header>

      {models.map(({ name, lead, stages, facts, note }) => (
        <div key={lead} className={styles.grid}>
          <GlassCard className={styles.walkthrough}>
            <BoxTitle>{name ?? "How it works"}</BoxTitle>
            <p className={styles.lead}>{lead}</p>
            <ol className={styles.stages}>
              {stages.map((s, i) => (
                <li key={s}>
                  <span className={styles.n}>{String(i + 1).padStart(2, "0")}</span>
                  <span>{s}</span>
                </li>
              ))}
            </ol>
          </GlassCard>

          <Panel title="Model card" corners={["tr", "bl"]} className={styles.card}>
            <dl className={styles.facts}>
              {facts.map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
            <p className={styles.note}>{note}</p>
          </Panel>
        </div>
      ))}
    </section>
  );
}

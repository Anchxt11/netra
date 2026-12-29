// /engines/detection: what the AI engine's two models do and how well they did on data they had never seen.
// Numbers: docs/ML_WEB.md (ml/web/train.py) and docs/ML_EVAL.md (57,758 test rows; ml/atde/eval_replay.py, eval_baselines.py).
import { EnginePage } from "../features/engines/EnginePage";

export function DetectionEngine() {
  return (
    <EnginePage
      title="Detection engine"
      subtitle="What the AI engine adds next to the rules, and how well it did on data it had never seen."
      models={[
        {
          name: "Website visitors",
          lead: "What happens to one visitor of a website.",
          stages: [
            "The gateway reports each request. A visitor is one address and its last five minutes",
            "Every second, that becomes 17 numbers: requests, refusals, accounts tried, pages few people open",
            "The model measures how far they are from the ordinary visits it learned from. It was never shown an attack",
            "Past the alert line, an alert names the three things that stand out most",
            "If a rule already flagged the same address, the AI's evidence joins that incident",
          ],
          facts: [
            ["Model", "Web visitors 1.0.0"],
            ["Exam", "92 attacks, 292 harmless visits"],
            ["Attacks caught", "87%"],
            ["Caught by the rules alone", "43%"],
            ["Attack types written later", "24 of 28 caught"],
            ["Harmless visits flagged", "3%"],
          ],
          note: "Visitors and attacks were new to the model, but all of them are scripts we wrote, so expect more false alarms on a real site. It misses attacks of fewer than five requests, and a scraper that takes its time.",
        },
        {
          name: "Firewall and network logs",
          lead: "What happens to one line of a firewall log.",
          stages: [
            "A log line arrives, from AWS VPC or a Cisco ASA firewall",
            "Isolation Forest scores how unusual it is, against past traffic in the same log",
            "SHAP names the three things that made it stand out",
            "XGBoost can name the attack type, but these logs lack the data it needs, so NETRA says unknown",
            "If a rule already flagged the same address, the AI's evidence joins that incident",
          ],
          facts: [
            ["Model", "ATDE 1.0.0"],
            ["Test rows", "57,758"],
            ["ROC-AUC, Cisco ASA", "0.94"],
            ["ROC-AUC, AWS VPC", "0.50 (chance)"],
            ["Attack rows caught", "68%"],
            ["Flags that were attacks", "15%"],
          ],
          note: "ROC-AUC runs from 0.50 (guessing) to 1.00 (perfect). The model finds real signal in Cisco logs and none in AWS logs, so its flags never open an incident on their own.",
        },
      ]}
    />
  );
}

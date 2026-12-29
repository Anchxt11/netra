// /engines/remediation: how CRIE (model 2) chooses a fix and how well it did on held-out techniques.
// Numbers: docs/ML_EVAL.md, from the outputs saved in CRIE_Model2_Remediation_ML.ipynb.
import { EnginePage } from "../features/engines/EnginePage";

export function RemediationEngine() {
  return (
    <EnginePage
      title="Remediation engine"
      subtitle="How NETRA chooses a fix, and why it never invents one."
      models={[
        {
          lead: "From an incident to a person's decision.",
          stages: [
            "An incident arrives with its MITRE ATT&CK technique",
            "20 vetted fixes are scored: 75% from public knowledge bases, 25% from a trained model",
            "Fixes that are too disruptive for the severity, or missing a detail they need, are left out",
            "The top 3 go to an analyst, each with the sources behind it",
            "When nothing is confident, MITRE's standard mitigations are shown instead",
            "The analyst approves or rejects, and the decision is recorded",
            "Two approved fixes happen by themselves at the site's gateway: slow an address down, or block it, for a while",
          ],
          facts: [
            ["Model", "CRIE"],
            ["Techniques it knows", "697"],
            ["Test techniques", "140"],
            ["A right fix in the top 3", "85%"],
            ["Share of the 3 that were right", "74%"],
          ],
          note: "Right means the public sources (MITRE ATT&CK, Elastic, D3FEND) list that fix. It has not been compared with analysts' own choices. No generative model makes decisions.",
        },
      ]}
    />
  );
}

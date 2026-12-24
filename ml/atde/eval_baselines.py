"""Is model 1 better than something simple? Compares it with three baselines on the held-out test rows.

    python ml/atde/eval_baselines.py

Reads data/replay/ (flows_test.jsonl, labels_test.jsonl) and prints the tables in docs/ML_EVAL.md
("Against simple baselines"). Nothing is trained or changed.

  base rate       the share of malicious rows: the PR-AUC of a coin flip
  one feature     cnt_600s alone, the number of connections from the same address in 10 minutes. It can
                  point either way (busy or quiet addresses), so the better direction is used and named;
                  that one choice is made on the test rows, which slightly favours this baseline
  random flagging flag rows at random, as many as model 1 flags: how many incidents get caught anyway?
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ml.atde.predict import ATDE  # noqa: E402

REPLAY = ROOT / "data" / "replay"
FEATURE = "cnt_600s"
CUTOFF = 0.5  # the live alert line: anomaly score > 0.5 (decision_function < 0)
RANDOM_RUNS = 200


def evaluate(atde: ATDE, rows: pd.DataFrame, stream: str) -> dict:
    X = atde.features(rows[["stream_name", "timestamp", "event_id", "message_sanitized"]], stream)
    rows = rows.loc[X.index].reset_index(drop=True)
    model = atde.iforest[stream]
    score = -model.score_samples(X[list(model.feature_names_in_)].astype("float32"))
    bad = (rows["label_binary"].astype(str).str.lower() == "malicious").to_numpy()
    flagged = score > CUTOFF
    single = X[FEATURE].to_numpy(dtype=float)
    direction = "more" if roc_auc_score(bad, single) >= 0.5 else "fewer"
    single = single if direction == "more" else -single

    incidents: dict[str, list[int]] = {}
    for i, ids in enumerate(rows["incident_ids"]):
        for k in ids:
            incidents.setdefault(k, []).append(i)
    caught = lambda flags: float(np.mean([flags[i].any() for i in incidents.values()]))  # noqa: E731
    rng = np.random.default_rng(0)
    random_caught = float(np.mean([caught(rng.random(len(bad)) < flagged.mean()) for _ in range(RANDOM_RUNS)]))

    return {
        "rows": len(bad), "labels": rows["label_binary"].value_counts().to_dict(), "base": bad.mean(),
        "roc": roc_auc_score(bad, score), "pr": average_precision_score(bad, score),
        "direction": direction, "roc1": roc_auc_score(bad, single), "pr1": average_precision_score(bad, single),
        "flagged": flagged.mean(), "wrong": (flagged & ~bad).sum() / flagged.sum(),
        "incidents": len(incidents), "caught": caught(flagged), "random": random_caught,
    }


def main():
    flows = pd.read_json(REPLAY / "flows_test.jsonl", lines=True)
    labels = pd.read_json(REPLAY / "labels_test.jsonl", lines=True)
    data = flows.merge(labels, on="event_id")
    atde = ATDE(explain=False)
    out = {s: evaluate(atde, d.reset_index(drop=True), s) for s, d in data.groupby("stream_name")}

    print("| stream | rows | malicious (base rate) | model 1 ROC-AUC | `cnt_600s` alone ROC-AUC | model 1 PR-AUC | `cnt_600s` alone PR-AUC |")
    print("|---|---|---|---|---|---|---|")
    for s, r in out.items():
        print(f"| {s} | {r['rows']:,} | {r['base']:.4f} | {r['roc']:.3f} | {r['roc1']:.3f} ({r['direction']} = malicious) | {r['pr']:.3f} | {r['pr1']:.3f} |")
    print("\n| stream | rows flagged | of those, not malicious | incidents | caught by model 1 | caught by random flagging at the same rate |")
    print("|---|---|---|---|---|---|")
    for s, r in out.items():
        print(f"| {s} | {r['flagged']:.1%} | {r['wrong']:.1%} | {r['incidents']} | {r['caught']:.1%} | {r['random']:.1%} |")
    print("\nLabels in the test rows:", {s: r["labels"] for s, r in out.items()})


if __name__ == "__main__":
    main()

# The network model and the fix recommender

NETRA has three models. The one that watches web visitors has a page of its own: [ML_WEB.md](ML_WEB.md). This page is about the other two: what they do, and how well.

## The network model (ATDE)
It reads firewall and network logs, one line per connection: AWS VPC flow logs, and the "Deny" lines of a Cisco ASA firewall. It says when a connection doesn't fit in with the rest.

### How it decides
1. Every line becomes a row of numbers ([`ml/model1/preprocess.py`](../ml/model1/preprocess.py)): port, protocol, packets, bytes, and how many connections, ports and destinations that address had in the last minute, the last ten minutes and, for Cisco, the last hour.
2. An Isolation Forest, an algorithm that looks for rows that are easy to separate from all the others, gives it an anomaly score. Above 0.5 it counts as unusual.
3. The three numbers that raised the score most become the reasons. SHAP, a method that divides a model's answer over its inputs, picks them.
4. Where a log counts packets and bytes in each direction, a second model (XGBoost) names the attack family, if it is at least 90% sure. AWS VPC and Cisco ASA lines don't count them, so their alerts say "anomaly".

### In the pipeline
The `ml-scorer` service ([`ml_scorer/`](../ml_scorer)) runs both detection models, once a second.
- **A line that a rule flagged** gets the model's view attached to the same event.
- **A line that no rule flagged** gets an alert of its own if it is unusual, at most one per address per minute. It adds to an open incident of that address; on its own it opens none.
- **A model alone never raises "critical".** That level stays with the rules, which a person can read.
- **Every score is kept** for two days, in ClickHouse (`ml_scores`).
- **Web requests** go to the web model. They have no ports or packets, so this one leaves them alone.

`make replay` sends recorded lines through it, marked as a replay.

**The risk score** next to an alert ranks the line against past lines of the same log: 0.97 means "more unusual than 97% of them". The reference is 25,218 Cisco lines and 1,466 AWS lines, kept apart from the training and not labelled malicious. It is not the probability of an attack.

**Speed:** about 10,700 lines a second on a laptop with 12 cores, or about 160 a second when the unusual ones get their reasons too (`python -m ml.atde.predict --bench`, 20,000 AWS lines).

**The same answers as in training:** 100 sample lines give exactly the same scores, to 6 decimals ([`tests/test_atde.py`](../tests/test_atde.py)).

### How well it does
57,758 recorded lines that it had never seen, in [`data/replay/`](../data/replay):

| | Cisco ASA | AWS VPC | both |
|---|---|---|---|
| lines | 44,598 | 13,160 | 57,758 |
| of those, malicious | 711 | 3,113 | 3,824 |
| lines it flagged | 9,531 (21.4%) | 8,296 (63.0%) | 17,827 (30.9%) |
| malicious lines among the flagged ones (precision) | 0.0734 | 0.2302 | 0.1464 |
| malicious lines it caught (recall) | 0.9845 | 0.6136 | 0.6825 |
| F1 | 0.1367 | 0.3348 | 0.2411 |
| **incidents it caught** (at least one line flagged) | **577 of 577** | **39 of 44** | 616 of 621 |
| incidents caught by flagging as many lines at random | 26.2% | 97.7% | |

How well it ranks the lines, from 0.5 (guessing) to 1.0 (perfect), against the simplest thing that could work, one count (connections from the same address in ten minutes):

| | Cisco ASA | AWS VPC |
|---|---|---|
| ROC-AUC of the model | 0.942 | 0.499 |
| ROC-AUC of the count alone | 0.973 (fewer = malicious) | 0.542 (more = malicious) |
| PR-AUC of the model | 0.136 | 0.237 |
| PR-AUC of the count alone | 0.280 | 0.322 |
| PR-AUC of guessing (the share of malicious lines) | 0.0159 | 0.2366 |

What this says:
- **Cisco ASA: a real signal.** It caught every incident, where random flagging catches about a quarter. 92.7% of the lines it flagged weren't malicious. The one count ranks lines better still, and it works backwards: the malicious lines come from the quietest addresses.
- **AWS VPC: no better than chance.** Step 4 of [the plan](FUTURE_PLAN.md) trains it again, on more of them.
- **One alert per address per minute** turns the 17,827 flagged lines into 3,662 alerts.
- **A stricter alert line doesn't help.** At the 99th percentile of the reference, recall falls to 0.0281 on Cisco and 0.0003 on AWS.

How to read it: every one of these lines is a blocked connection, labelled "suspicious" (53,934) or "malicious" (3,824). None is labelled harmless, so the numbers say how well the model tells malicious from suspicious, not how often it would be wrong about ordinary traffic. The direction of the one count was picked on these same lines, which slightly favours it.

---

## The fix recommender (CRIE)
For every incident it answers with three fixes, the best first, or says that it isn't sure enough. It chooses from 20, such as "reset credentials", "block source IP" or "add WAF rule".

### How it ranks them
`confidence = 0.75 × evidence + 0.25 × model`

- **Evidence** is what public knowledge bases say helps against the incident's MITRE ATT&CK technique: MITRE ATT&CK's own mitigations, Elastic's detection rules, and MITRE D3FEND.
- **The model** is one logistic regression per fix. It reads the technique's description and its tactic, so it has an opinion about techniques the knowledge bases don't cover.

These two parts are the reasons shown with every fix, and they add up to its confidence.

### When it says it isn't sure
Then the dashboard lists MITRE's standard mitigations for the technique instead. That happens when
- it doesn't know the technique,
- fewer than three fixes are possible (a fix can need an address, an account or a server, and drastic ones need a severe incident),
- the best evidence is below 0.10, or
- the detection model called the event harmless, or couldn't name the attack and no rule did.

### Critical incidents
At the highest severity, at least one of the three contains the attack (block, isolate, lock or disable), if such a fix is possible at all. If none is, the answer says so.

### A person decides
Every answer says that a person has to approve it. Two fixes, slowing an address down and blocking it, are then carried out by the site's gateway ([GATEWAY.md](GATEWAY.md)).

### How well it does
Tested on techniques it wasn't trained on. "Right" means that the public sources list that fix for the technique.

| what was tested | techniques | share of the top 3 that were right (precision@3) | at least one right in the top 3 (hit@3) |
|---|---|---|---|
| **CRIE as it runs** (75% evidence, 25% model) | 140 | 0.743 | **0.850** |
| evidence only | 140 | 0.764 | 0.864 |
| model only | 140 | 0.550 | 0.779 |
| model only, on whole technique families it never saw | 155 | 0.473 | 0.735 |

The evidence and the answers come from the same knowledge bases, so this measures agreement with those sources, not with analysts. Where there is evidence, the model adds nothing to it; it is there for the techniques the sources don't cover. On technique families it never saw, it does hardly better than always naming the three most common fixes.

---

## Run it again
```bash
python ml/atde/eval_replay.py        # the network model on the recorded lines (full report: data/eval_replay.md)
python ml/atde/eval_baselines.py     # against random flagging and the one count
python ml/atde/eval_calibration.py   # against the stricter alert line
```
They need `pip install -r tests/requirements.txt`. The recommender's results are in the outputs saved in its training notebook, [`CRIE_Model2_Remediation_ML.ipynb`](../ml/model2/CRIE_Model2_Remediation_ML.ipynb).

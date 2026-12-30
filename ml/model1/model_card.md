# ATDE model card

**Version:** 1.0.0

**Purpose:** finding unusual connections in firewall and network logs, in two stages.

## Pipeline
1. An Isolation Forest finds unusual network activity.
2. XGBoost sorts unusual activity into an attack family.
3. XGBoost answers with low confidence are marked UNKNOWN.

## Isolation Forest
| log | features |
|---|---|
| AWS VPC flow logs | 17 |
| Cisco ASA | 18 |

An event is unusual when `decision_function < 0`.

## XGBoost
12 features and eight attack classes:
- Backdoor / Persistence
- Credential Attack / Brute Force
- Data Exfiltration
- DoS / Flooding
- Exploitation / RCE
- Fuzzing
- Reconnaissance / Scanning
- Shellcode / Payload Execution

Answers below confidence 0.9 are treated as UNKNOWN. It needs packets and bytes counted in each direction. AWS VPC and Cisco ASA lines do not count them, so for those the family is always UNKNOWN.

## Risk score
`risk_score` (0 to 1) is the share of the same log's reference rows (AWS VPC and Cisco ASA ranked separately) whose Isolation Forest anomaly score is at or below this row's. So 0.97 means "more unusual than 97% of past traffic in that log". It is not a probability of an attack and not XGBoost's confidence. The reference is the validation rows not labelled malicious.

`ml/model1/build_calibration.py` builds it from the validation split only (`calibration.json`, and the `calibration` block in `thresholds.json`). The 99th percentile of the reference (anomaly score 0.662060 for AWS, 0.685800 for Cisco) catches too few attacks on the test split to be the alert line, so alerts use `decision_function < 0`.

## Results
On the held-out test rows, the model separates malicious from suspicious rows on Cisco ASA (ROC-AUC 0.942) and not on AWS VPC (0.499, no better than chance). One simple count does better on both. No test row is labelled harmless. All numbers: [docs/ML_EVAL.md](../../docs/ML_EVAL.md).

## Intended use
Scoring network events as they arrive, in the backend. Web visitors have a model of their own ([docs/ML_WEB.md](../../docs/ML_WEB.md)).

The live features must be built exactly as in training: `preprocess.py` does both. Never hand the model files, or a way to run Python, to a browser.

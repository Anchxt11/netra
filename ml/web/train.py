"""Train the web model on recordings (ml/web/record.py) and test it.

    python ml/web/train.py FOLDER                  train, and compare three kinds of model on the practice attacks
    python ml/web/train.py FOLDER --exam           the same, then the exam
    python ml/web/train.py FOLDER --exam --save    the same, and keep the model in ml/web/bundle

The rules, fixed before the exam was recorded:
  1. Training uses harmless visits from parts 1 and 2, two thirds of them. No attack is ever trained on.
  2. The alert line comes from the other third: the score that 1 in 100 of those visits goes over.
  3. Three kinds of model are compared on part 2's attacks, the practice. The best is kept.
  4. The exam, once: part 3. New visitors, new runs of the same 16 attacks, and 7 attack types that were written
     after the model was finished.
  5. Beside it stand the rules, and two one-number alarms (most requests, most refusals) with the same alert line.
  6. Each unusual kind of harmless visitor is also left out of the training once, to see what the model makes of
     visitors it never learned from.
A visit or an attack run counts as flagged if it goes over the line even once.

What happened before the exam:
  27 December 2026  The first test recording was void: the shop ran out of memory and died before it ended. Its
                    ordinary visits, and only those, showed two mistakes. The recorder saved requests twice, and response
                    times made everyone look strange while an attack slowed the shop. Both were fixed.
  29 December 2026  The first real test, on what is now part 2, trained on part 1 alone. It caught all 32 runs of the
                    attacks built to slip past the rules, but flagged 23 of 232 ordinary visits where 1 in 100 was the
                    aim, and all 81 harmless visitors of a kind it had never seen. Nearly all of the 23 came while a
                    flood made the shop answer everybody with errors, which counted as the visitor's own. Server errors
                    no longer count, that recording became practice, and the exam got a new one.
  29 December 2026  The exam, taken: 76 of 84 attack runs caught, 7 of 315 harmless visits flagged. The model's own
                    reasons showed that it had been too easy. No harmless visitor ever opened an account, wrote a review,
                    tried a discount code or ordered, so the attacks that do gave themselves away by where they went. And
                    a real Chrome, which asks for much that our scripted browsers never asked for, was flagged at once.
                    So the harmless visitors now do all of that and ask for what a real Chrome asks for, and everything
                    was recorded again. The way the model works is the same, but for one mistake: pictures in two newer
                    formats weren't counted as pictures. Two attack types are new since then: abuse_carding and
                    abuse_scraping.
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import joblib
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ml.web.features import MIN_REQUESTS, NAMES, Windows, measure, seconds, vector  # noqa: E402
from ml.web.model import BUNDLE, KINDS, common_places, rare_from  # noqa: E402
from ml.web.record import CORE, EVASION, NEW  # noqa: E402

VERSION = "1.0.0"
FALSE_ALARMS = 0.01
UNUSUAL = ("office", "crawler", "forgetful")  # harmless, and unlike everyone else (lab/visitors)


def load(folder: Path, parts):
    """Visits: one per harmless visitor or attack run, each with its own windows, one a second like the live service."""
    visits = []
    for part in parts:
        for line in open(folder / f"visits-{part}.jsonl", encoding="utf-8"):
            v = json.loads(line)
            visits.append({"ip": v["ip"], "from": seconds(v["start"]), "to": seconds(v["end"]), "kind": v["kind"], "part": part, "attack": False})
        if part == 1:
            continue
        for line in open(folder / f"attacks-{part}.jsonl", encoding="utf-8"):
            v = json.loads(line)
            visits.append({"ip": v["ip"], "from": seconds(v["start"]), "to": seconds(v["end"]) + 5, "kind": v["scenario"], "part": part, "attack": True})
    by_ip = defaultdict(list)
    for v in visits:
        v.update(events=[], rules=set())
        by_ip[v["ip"]].append(v)
    unknown, ids = 0, set()
    for line in (line for part in parts for line in open(folder / f"events-{part}.jsonl", encoding="utf-8")):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e["event_id"] in ids:
            raise SystemExit("a recording holds the same request twice: do not use it")
        ids.add(e["event_id"])
        t = seconds(e["event_ts"])
        v = next((v for v in by_ip.get(e["ip"], ()) if v["from"] - 1 <= t <= v["to"] + 2), None)
        if v is None:
            unknown += 1
            continue
        v["events"].append(e)
        v["rules"].update(e.get("rule_hits") or [])
    print(f"parts {', '.join(map(str, parts))}: {sum(len(v['events']) for v in visits)} requests in {len(visits)} visits and attacks; {unknown} belong to no one")
    visits = [v for v in visits if v["events"]]
    for v in visits:
        v["windows"] = windows_of(v)
    return visits


def windows_of(visit):
    """The visitor's window at the end of every second in which they did something."""
    w, out, last = Windows(), [], None
    for e in sorted(visit["events"], key=lambda e: e["event_ts"]):
        second = int(seconds(e["event_ts"]))
        if last is not None and second != last:
            out.append((last, w.window(visit["ip"])))
        w.add(e)
        last = second
    out.append((last, w.window(visit["ip"])))
    return [(t, x) for t, x in out if len(x) >= MIN_REQUESTS]


def usable(folder: Path, parts):
    for part in parts:
        if not json.loads((folder / f"recording-{part}.json").read_text())["shop_kept_running"]:
            raise SystemExit(f"the shop stopped during part {part}: record it again")


def matrix(visits, rare):
    for v in visits:
        rows = [(t, measure(x, rare)) for t, x in v["windows"]]
        v["t"] = np.array([t for t, _ in rows])
        v["plain"] = [m for _, m in rows]
        v["X"] = np.array([vector(m) for _, m in rows]) if rows else np.zeros((0, len(NAMES)))


def line_for(scores: list[float]) -> float:
    """The score that 1 in 100 of these visits goes over."""
    return float(np.quantile(scores, 1 - FALSE_ALARMS, method="higher"))


def top(v, score) -> float:
    return float(score(v["X"]).max()) if len(v["X"]) else -np.inf


def wilson(k: int, n: int) -> tuple[float, float]:
    """95% range for a share measured on n tries."""
    if not n:
        return 0.0, 1.0
    z, p = 1.96, k / n
    mid, half = (p + z * z / (2 * n)) / (1 + z * z / n), z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return round(float(mid - half), 3), round(float(mid + half), 3)


def split(visits):
    """Two thirds to train on, one third to set the alert line."""
    order = np.random.default_rng(0).permutation(len(visits))
    cut = len(visits) * 2 // 3
    return [visits[i] for i in order[:cut]], [visits[i] for i in order[cut:]]


def fit(kinds, train, calib, others):
    """Train each kind of model. Returns {name: (score, alert line, model)}, the places it calls common, and its training windows.
    Works out the numbers of `others` too: which places count as rare depends on the training visits."""
    common = common_places([{s.place for _, w in v["windows"] for s in w} for v in train])
    matrix([*train, *calib, *others], rare_from(common))
    X = np.concatenate([v["X"][::5] for v in train if len(v["X"])])  # every fifth second: neighbours are near copies
    alarms = {}
    for name in kinds:
        m = KINDS[name]().fit(X)
        alarms[name] = (m.score, line_for([top(v, m.score) for v in calib]), m)
    return alarms, common, X


def main():
    a = argparse.ArgumentParser()
    a.add_argument("folder", type=Path)
    a.add_argument("--exam", action="store_true", help="test on part 3")
    a.add_argument("--save", action="store_true", help="write ml/web/bundle")
    o = a.parse_args()
    if o.save and not o.exam:
        raise SystemExit("--save keeps the model with its exam results: add --exam")
    parts = (1, 2, 3) if o.exam else (1, 2)
    usable(o.folder, parts)
    visits = load(o.folder, parts)
    harmless = [v for v in visits if v["part"] < 3 and not v["attack"]]
    practice = [v for v in visits if v["part"] == 2 and v["attack"]]
    exam = [v for v in visits if v["part"] == 3]
    train, calib = split(harmless)

    alarms, common, X = fit(KINDS, train, calib, practice + exam)
    print(f"train {len(train)} visits ({len(X)} windows), calibrate {len(calib)}; {len(common)} common places")
    for name, col in (("most requests", "requests"), ("most refusals", "refused_share")):
        i = NAMES.index(col)
        s = lambda X, i=i: np.asarray(X)[:, i]
        alarms[name] = (s, line_for([top(v, s) for v in calib]), None)

    def flagged(v, name):
        if name == "the rules":
            return bool(v["rules"])
        score, line, _ = alarms[name]
        return top(v, score) > line

    def share(group, name):
        k = sum(flagged(v, name) for v in group)
        return {"flagged": k, "of": len(group), "share": round(k / len(group), 4) if group else None, "range95": wilson(k, len(group))}

    print("\npractice, on part 2's attacks:")
    for name in [*KINDS, "the rules", "most requests", "most refusals"]:
        s = share(practice, name)
        missed = sorted({v["kind"] for v in practice if not flagged(v, name)})
        print(f"  {name:40s} {s['flagged']}/{s['of']} caught; calibration visits over the line {share(calib, name)['flagged']}/{len(calib)}; missed some of: {', '.join(missed) or 'none'}")
    best = max(KINDS, key=lambda n: share(practice, n)["flagged"])  # a tie keeps the first
    score, line, model = alarms[best]
    print("kept:", best)
    if not o.exam:
        return visits, alarms, best

    core, evasion, new = ([v for v in exam if v["attack"] and v["kind"] in names] for names in (CORE, EVASION, NEW))
    attacks = core + evasion + new
    calm = [v for v in exam if not v["attack"]]
    groups = {"attacks the rules were written for": core, "attacks built to slip past the rules": evasion,
              "attack types written after the model": new, "all attacks": attacks, "harmless visits": calm}
    result = {"model": best, "contenders": {}}
    print("\nTHE EXAM")
    for name in (best, "the rules", "most requests", "most refusals"):
        r = result["contenders"][name] = {g: share(vs, name) for g, vs in groups.items()}
        r["by_kind"] = {k: share([v for v in exam if v["kind"] == k], name) for k in CORE + EVASION + NEW + sorted({v["kind"] for v in calm})}
        print(f"\n{name}")
        for g in groups:
            print(f"  {g:38s} {r[g]['flagged']:3d}/{r[g]['of']:<3d} {r[g]['share']:.1%}  (95% range {r[g]['range95'][0]:.0%} to {r[g]['range95'][1]:.0%})")
        print("  " + ", ".join(f"{k} {x['flagged']}/{x['of']}" for k, x in r["by_kind"].items()))

    either = [v for v in attacks if flagged(v, best) or v["rules"]]
    result["caught by the rules, the model or both"] = share(either, "the rules") | {"flagged": len(either), "of": len(attacks), "share": round(len(either) / len(attacks), 4),
                                                                                     "range95": wilson(len(either), len(attacks))}
    print(f"\nrules and model together: {len(either)}/{len(attacks)} attacks")
    waits = defaultdict(list)
    for v in attacks:
        over = v["t"][score(v["X"]) > line] if len(v["X"]) else []
        if len(over):
            waits[v["kind"]].append(float(over[0] - int(seconds(min(e["event_ts"] for e in v["events"])))))
    result["seconds_to_flag"] = {k: {"median": float(np.median(x)), "worst": max(x)} for k, x in waits.items()}
    print("seconds from first request to flag:", {k: x["median"] for k, x in result["seconds_to_flag"].items()})

    # ROC-AUC per visit: 0.5 is guessing, 1.0 is perfect.
    from sklearn.metrics import roc_auc_score
    result["roc_auc"] = {}
    for name in (best, "most requests", "most refusals"):
        s = alarms[name][0]
        lowest = min(top(v, s) for v in calm + attacks if len(v["X"]))
        pair = [max(top(v, s), lowest - 1) for v in calm + attacks]
        result["roc_auc"][name] = round(float(roc_auc_score([0] * len(calm) + [1] * len(attacks), pair)), 4)
    print("ROC-AUC, all attacks against all harmless visits:", result["roc_auc"])

    saved = {"reference": sorted(round(top(v, score), 4) for v in calib if len(v["X"])), "usual": np.median(X, axis=0).round(6).tolist()}
    result["kinds_left_out"] = {}
    for kind in UNUSUAL:
        them = [v for v in calm if v["kind"] == kind]
        without, c = split([v for v in harmless if v["kind"] != kind])
        s, limit, _ = fit([best], without, c, them)[0][best]
        k = sum(top(v, s) > limit for v in them)
        result["kinds_left_out"][kind] = {"flagged": k, "of": len(them), "range95": wilson(k, len(them))}
    print("harmless visitors flagged when the training had none of their kind:", {k: f"{x['flagged']}/{x['of']}" for k, x in result["kinds_left_out"].items()})

    result["data"] = {"training visits": len(train), "training windows": len(X), "calibration visits": len(calib), "practice attack runs": len(practice),
                      "exam harmless visits": len(calm), "exam attack runs": len(attacks), "requests": sum(len(v["events"]) for v in visits)}
    if o.save:
        BUNDLE.mkdir(exist_ok=True)
        joblib.dump(model, BUNDLE / "web_model.joblib", compress=3)
        site, = {e["host"] for v in train for e in v["events"]}  # one model, one site
        info = {"version": VERSION, "site": site, "kind": best, "trained_at": json.loads((o.folder / "recording-3.json").read_text())["ended"],
                "features": NAMES, "line": line, **saved, "common_places": sorted(common)}
        (BUNDLE / "model.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
        (BUNDLE / "metrics.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
        print("saved to", BUNDLE)
    return visits, alarms, best


if __name__ == "__main__":
    main()

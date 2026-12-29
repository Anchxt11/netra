"""The web model, loaded from ml/web/bundle and asked about one visitor at a time.

    from ml.web.model import WebModel
    WebModel().judge(window)     # window: what ml/web/features.Windows.window(ip) returns

It learned what ordinary visits to the lab's shop look like, and nothing about attacks. `score` says how far a
visitor is from that; `is_anomaly` is true above the line that 1 in 100 ordinary visits crossed in calibration.
"""
import json
from pathlib import Path

import joblib
import numpy as np

from .features import MIN_REQUESTS, NAMES, RARE_BELOW, measure, vector, words

BUNDLE = Path(__file__).resolve().parent / "bundle"


class Distance:
    """How far a visitor is from the nearest ordinary ones: the mean distance to the k closest, after scaling."""

    def __init__(self, k: int = 10):
        self.k = k

    def fit(self, X):
        from sklearn.neighbors import NearestNeighbors
        self.centre = np.median(X, axis=0)
        self.spread = np.maximum(X.std(axis=0), 0.05)  # a feature that never varies must not count for everything
        self.near = NearestNeighbors(n_neighbors=self.k).fit((X - self.centre) / self.spread)
        return self

    def score(self, X):
        return self.near.kneighbors((np.asarray(X) - self.centre) / self.spread)[0].mean(axis=1)


class Forest:
    """Isolation Forest: how few random cuts it takes to separate a visitor from the ordinary ones."""

    def fit(self, X):
        from sklearn.ensemble import IsolationForest
        self.trees = IsolationForest(n_estimators=300, max_samples=1024, random_state=0).fit(X)
        return self

    def score(self, X):
        return -self.trees.score_samples(np.asarray(X))


class Shape:
    """Mahalanobis distance: how far from the centre, allowing for features that move together."""

    def fit(self, X):
        from sklearn.covariance import LedoitWolf
        self.spread = np.maximum(X.std(axis=0), 0.05)
        self.cov = LedoitWolf().fit(X / self.spread)
        return self

    def score(self, X):
        return np.sqrt(self.cov.mahalanobis(np.asarray(X) / self.spread))


KINDS = {"distance to the nearest ordinary visits": Distance, "isolation forest": Forest, "mahalanobis distance": Shape}


def rare_from(common: set[str]):
    return lambda p: p not in common


def common_places(visits: list[set[str]]) -> set[str]:
    """Places at least 1% of the training visits went to."""
    from collections import Counter
    n = Counter(p for v in visits for p in v)
    return {p for p, c in n.items() if c / len(visits) >= RARE_BELOW}


class WebModel:
    def __init__(self, bundle: Path = BUNDLE):
        self.bundle = Path(bundle)
        self.info = json.loads((self.bundle / "model.json").read_text(encoding="utf-8"))
        if self.info["features"] != NAMES:
            raise ValueError("the saved web model was trained on other features: run ml/web/train.py again")
        self.version, self.site = self.info["version"], self.info["site"]
        self.line = float(self.info["line"])
        self.usual = np.asarray(self.info["usual"], dtype=float)      # the median ordinary visitor
        self.reference = np.asarray(self.info["reference"], dtype=float)  # sorted scores of ordinary visits
        self.rare = rare_from(set(self.info["common_places"]))
        self.scorer = joblib.load(self.bundle / "web_model.joblib")

    @property
    def model_id(self) -> str:
        return f"web-{self.version}"

    def judge(self, window) -> dict | None:
        """None when the visitor has made too few requests to say anything."""
        if len(window) < MIN_REQUESTS:
            return None
        plain = measure(window, self.rare)
        x = np.asarray(vector(plain))
        score = float(self.scorer.score(x[None])[0])
        flagged = score > self.line
        return {"score": round(score, 4), "is_anomaly": flagged,
                # the share of ordinary visits that never got this unusual
                "rank": round(float(np.searchsorted(self.reference, score, side="right")) / len(self.reference), 4),
                "reasons": self.reasons(x, plain, score) if flagged else []}

    def reasons(self, x: np.ndarray, plain: dict, score: float, n: int = 3) -> list[dict]:
        """The features that matter most: put each back to the usual value in turn and see how far the score falls.
        One that takes off less than 2% is no reason."""
        tries = np.repeat(x[None], len(x), axis=0)
        np.fill_diagonal(tries, self.usual)
        falls = score - self.scorer.score(tries)
        return [{"feature": NAMES[i], "value": round(float(plain[NAMES[i]]), 4), "contribution": round(float(falls[i]), 4),
                 "sentence": words(NAMES[i], plain[NAMES[i]])} for i in np.argsort(-falls)[:n] if falls[i] > 0.02 * score]

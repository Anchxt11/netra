"""Model 1's attack-type stage (src/xgb_stage.py) on the saved model.
The two sample rows are synthetic probes (not real attacks); they only exercise
the high-confidence and low-confidence code paths."""
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("xgboost")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from xgb_stage import UNKNOWN, XGBStage  # noqa: E402

SAMPLES = json.loads((ROOT / "tests" / "samples.json").read_text())
GOOD = SAMPLES["known"]


@pytest.fixture(scope="module")
def stage():
    return XGBStage(str(ROOT / "ml" / "model1"))


def test_a_known_family(stage):
    r = stage.predict(GOOD)
    assert not r["is_unknown"] and r["attack_family"] in stage.classes and r["confidence"] >= stage.threshold


def test_an_unsure_answer_is_unknown(stage):
    r = stage.predict(SAMPLES["unknown"])
    assert r["is_unknown"] and r["attack_family"] == UNKNOWN and r["confidence"] < stage.threshold


@pytest.mark.parametrize("bad", [
    pytest.param({k: v for k, v in GOOD.items() if k != "src_bytes"}, id="missing feature"),
    pytest.param({**GOOD, "if_score": 0.7}, id="extra feature"),
    pytest.param({**GOOD, "src_bytes": float("nan")}, id="NaN value"),
    pytest.param({**GOOD, "dst_bytes": float("inf")}, id="inf value"),
    pytest.param({**GOOD, "src_packets": -1}, id="negative value"),
    pytest.param({**GOOD, "src_packets": "12"}, id="string value"),
    pytest.param({**GOOD, "proto_udp": 1}, id="bad one-hot"),
    pytest.param([1, 2, 3], id="not a dict"),
])
def test_bad_input_is_refused(stage, bad):
    with pytest.raises(ValueError):
        stage.predict(bad)

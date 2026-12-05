from types import SimpleNamespace

import numpy as np
import pytest

from nvda.data import FEATURES, InvalidData, feature_table, validate
from nvda.model import drift


def reference_model(table):
    labeled = table["label"].dropna()
    return SimpleNamespace(
        reference={
            **table.tail(250)[[*FEATURES, "log_volume"]].to_dict(orient="list"),
            "label_rate": float(labeled.tail(250).mean()),
        },
        manifest={"model_version": "scenario", "validation_metrics": {"brier": 0.25}},
    )


@pytest.mark.parametrize("feature", ["return_1", "return_5", "volatility_10", "range", "intraday", "log_volume"])
@pytest.mark.parametrize("pattern", ["abrupt", "gradual", "recurring"])
def test_distribution_shift_patterns(dataset, feature, pattern):
    table = feature_table(dataset.bars[:300])
    model = reference_model(table)
    recent = table.tail(30).copy()
    spread = max(float(table[feature].std()), 0.001)
    offset = np.full(30, 20 * spread)
    if pattern == "gradual":
        offset = np.linspace(0, 20 * spread, 30)
    if pattern == "recurring":
        # A recurring regime reappears after a clean interval.
        assert not drift(model, table, [])["signals"]
    recent[feature] += offset
    result = drift(model, recent, [])
    assert feature in result["signals"]
    assert result["tests"][feature]["statistic"] >= result["minimum_ks"]


def test_valid_market_volatility_shift(dataset):
    reference = feature_table(dataset.bars[:300])
    model = reference_model(reference)
    bars = []
    close = dataset.bars[299]["close"]
    for index, bar in enumerate(dataset.bars[300:]):
        opening = close
        close = opening * (1.15 if index % 2 else 0.87)
        bars.append({**bar, "open": opening, "close": close,
                     "low": min(opening, close) * 0.98, "high": max(opening, close) * 1.02})
    validate(bars)
    assert "volatility_10" in drift(model, feature_table(bars), [])["signals"]


def test_label_shift_without_probability_error(dataset):
    table = feature_table(dataset.bars[:300])
    model = reference_model(table)
    # Label shift may occur even when the forecasts remain accurate.
    outcomes = [{"model_version": "scenario", "truth": 1, "p": 0.99}] * 30
    result = drift(model, table, outcomes)
    assert "label_rate" in result["signals"]
    assert "brier" not in result["signals"]
    assert "bias" not in result["signals"]


@pytest.mark.parametrize(("field", "value"), [
    ("close", float("inf")), ("close", -float("inf")), ("close", True),
    ("open", "100"), ("volume", None), ("volume", 1.5),
    ("date", None), ("close", 10 ** 400),
])
def test_corruption_is_validation_failure(dataset, field, value):
    bars = [{**bar} for bar in dataset.bars[:5]]
    bars[2][field] = value
    with pytest.raises(InvalidData):
        validate(bars, bars[-1]["date"])


def test_stale_future_missing_and_legal_zero_volume(dataset):
    bars = [{**bar} for bar in dataset.bars[:5]]
    with pytest.raises(InvalidData, match="AS_OF"):
        validate(bars, dataset.bars[5]["date"])
    with pytest.raises(InvalidData, match="AS_OF"):
        validate(bars, dataset.bars[3]["date"])
    missing = [{key: value for key, value in bar.items() if key != "close"} for bar in bars]
    with pytest.raises(InvalidData, match="MISSING"):
        validate(missing)
    for bar in bars:
        bar["volume"] = 0
    assert validate(bars) == bars


@pytest.mark.parametrize("reverse_holdout", [False, True])
def test_frozen_quality_gate_on_predictable_and_reversed_regimes(dataset, tmp_path, reverse_holdout):
    from nvda.model import fit_model
    from nvda.store import Store

    bars = []
    close = 100.0
    for index, original in enumerate(dataset.bars[:360]):
        # Long directional runs make lagged returns predictive in the fit period.
        sign = 1 if (index // 15) % 2 else -1
        if reverse_holdout and index >= 299:
            sign = 1 if index % 2 else -1
        opening = close
        close *= 1 + sign * 0.02
        bars.append({**original, "open": opening, "close": close,
                     "high": max(opening, close) * 1.001,
                     "low": min(opening, close) * 0.999})
    candidate = fit_model(bars, Store(tmp_path / "frozen-gate"))
    assert candidate.manifest["gate"]["passed"] is (not reverse_holdout)

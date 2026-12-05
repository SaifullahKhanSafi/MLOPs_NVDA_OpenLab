
import copy

import pytest

from nvda.data import InvalidData, canonical, feature_table, reconcile, sha256, validate
from nvda.model import training_split


@pytest.mark.parametrize(("field", "value"), [
    ("date", "20220203"), ("date", "2022-02-30"), ("low", 0),
    ("close", None), ("close", float("nan")), ("high", 0.9),
    ("volume", -1), ("volume", 1.2), ("volume", True),
])
def test_validation_rejects_invalid_bars(dataset, field, value):
    bars = copy.deepcopy(dataset.bars[:3])
    bars[-1][field] = value
    with pytest.raises(InvalidData):
        validate(bars)


def test_snapshot_repair_and_order(dataset):
    bars = dataset.bars[:20]
    corrected = [{**bar, "volume": 0} for bar in bars[10:]]
    assert reconcile(bars, corrected) == bars[:10] + corrected
    assert validate(corrected) == corrected
    with pytest.raises(InvalidData):
        validate([bars[0], bars[0]])
    with pytest.raises(InvalidData):
        validate(list(reversed(bars)))
    with pytest.raises(InvalidData):
        validate(bars, "2030-01-01")
    assert sha256(canonical(bars)) == sha256(canonical(list(reversed(bars))))


def test_future_rows_do_not_change_features_or_fitted_label_cutoff(dataset):
    frame = feature_table(dataset.bars[:300])
    extended = feature_table(dataset.bars)
    assert frame.iloc[-1]["date"] == dataset.bars[299]["date"]
    assert frame["label"].isna().sum() == 1
    assert frame.iloc[-1][["return_1", "return_5", "range"]].equals(
        extended.iloc[len(frame) - 1][["return_1", "return_5", "range"]])
    fit, holdout, labeled = training_split(frame)
    assert fit.iloc[-1]["target_date"] < holdout.iloc[0]["date"]
    assert holdout.iloc[-1]["target_date"] == dataset.bars[299]["date"]
    assert len(labeled) == len(frame) - 1
    first = frame.iloc[0]
    assert first["label"] == int(dataset.bars[11]["close"] > dataset.bars[10]["close"])


def test_matured_bias_requires_enough_observed_labels(dataset):
    from types import SimpleNamespace
    from nvda.data import FEATURES
    from nvda.model import drift

    table = feature_table(dataset.bars[:300])
    model = SimpleNamespace(
        reference=table.tail(250)[list(FEATURES)].to_dict(orient="list"),
        manifest={"model_version": "test", "validation_metrics": {"brier": 0.25}},
    )
    outcomes = [{"model_version": "test", "truth": 0, "p": 0.9}] * 30
    assert "bias" not in drift(model, table, outcomes[:29])["signals"]
    detected = drift(model, table, outcomes)
    assert {"bias", "brier"}.issubset(detected["signals"])
    assert "bias" not in drift(model, table, [
        {**row, "model_version": "older"} for row in outcomes
    ])["signals"]


def test_volume_shift_outlier_and_short_window(dataset):
    from types import SimpleNamespace
    from nvda.data import FEATURES
    from nvda.model import drift

    reference = feature_table(dataset.bars[:300])
    model = SimpleNamespace(
        reference=reference.tail(250)[[*FEATURES, "log_volume"]].to_dict(orient="list"),
        manifest={"model_version": "test", "validation_metrics": {"brier": 0.25}},
    )
    assert drift(model, reference.tail(29), [])["distribution_checked"] is False
    assert not drift(model, reference, [])["signals"]
    outlier = reference.copy()
    outlier.loc[outlier.index[-1], "log_volume"] += 10
    assert "log_volume" not in drift(model, outlier, [])["signals"]
    shifted = [{**bar, "volume": bar["volume"] * 100} for bar in dataset.bars[300:]]
    result = drift(model, feature_table(shifted), [])
    assert "log_volume" in result["signals"]

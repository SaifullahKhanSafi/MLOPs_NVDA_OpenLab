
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

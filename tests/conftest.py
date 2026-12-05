
from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from nvda.config import Settings
from nvda.data import write_csv


@pytest.fixture
def dataset(tmp_path):
    rng = np.random.default_rng(70)
    bars = []
    day = date(2022, 1, 3)
    for i in range(410):
        opening = bars[-1]["close"] if bars else 100
        closing = round(float(opening * np.exp(rng.normal(0, 0.01))), 6)
        bars.append({"date": day.isoformat(), "open": opening, "high": max(opening, closing) * 1.01,
                     "low": min(opening, closing) * 0.99, "close": closing,
                     "volume": int(rng.integers(1_000_000, 2_000_000))})
        day += timedelta(days=3 if day.weekday() == 4 else 1)
    path = tmp_path / "nvda.csv"
    write_csv(path, bars[:300])
    settings = Settings("replay", "00072", "test", "https://fixture.invalid", "fixture-only",
                        0.1, 750, path, tmp_path / "evidence")
    return SimpleNamespace(bars=bars, settings=settings)

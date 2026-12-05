
import csv
import hashlib
import json
import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

FIELDS = ("date", "open", "high", "low", "close", "volume")
FEATURES = ("return_1", "return_5", "volatility_10", "range", "intraday", "volume_ratio")


class InvalidData(ValueError):
    pass


def iso_date(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except (TypeError, ValueError):
        pass
    raise InvalidData("INVALID_DATE")


def canonical(bars):
    if not isinstance(bars, list):
        raise InvalidData("CANONICAL_BARS_NOT_ARRAY")
    ordered = sorted(bars, key=lambda row: str(row.get("date", "")) if isinstance(row, dict) else "")
    return json.dumps(ordered, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def validate(bars, as_of=None):
    if not isinstance(bars, list) or not bars:
        raise InvalidData("EMPTY_OR_INVALID_BARS")
    if as_of is not None and len(bars) > 1500:
        raise InvalidData("SNAPSHOT_EXCEEDS_CONTRACT_LIMIT")
    previous = ""
    for row in bars:
        if not isinstance(row, dict) or not all(field in row for field in FIELDS):
            raise InvalidData("MISSING_BAR_FIELDS")
        day = row["date"]
        iso_date(day)
        if day <= previous:
            raise InvalidData("DUPLICATE_OR_UNORDERED_DATE")
        prices = [row[field] for field in FIELDS[1:5]]
        if any(type(value) not in (int, float) or value <= 0 or value > 1.7976931348623157e308 or not math.isfinite(value)
               for value in prices):
            raise InvalidData("INVALID_PRICE")
        opening, high, low, close = prices
        if not (low <= min(opening, close) <= max(opening, close) <= high):
            raise InvalidData("INVALID_OHLC")
        if type(row["volume"]) is not int or row["volume"] < 0:
            raise InvalidData("INVALID_VOLUME")
        previous = day
    if as_of is not None and previous != as_of:
        raise InvalidData("AS_OF_BAR_MISMATCH")
    return bars


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not set(FIELDS).issubset(reader.fieldnames or ()):
            raise InvalidData("INVALID_CSV_HEADER")
        bars = []
        for raw in reader:
            if "Name" in raw and raw["Name"] != "NVDA":
                continue
            try:
                bars.append({
                    "date": raw["date"],
                    **{field: float(raw[field]) for field in FIELDS[1:5]},
                    "volume": int(raw["volume"]),
                })
            except (TypeError, ValueError) as error:
                raise InvalidData("INVALID_CSV_VALUE") from error
    return validate(bars)


def write_csv(path, bars):
    with Path(path).open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(bars)


def feature_table(bars):
    frame = pd.DataFrame(bars)
    close = frame["close"].astype(float)
    log_volume = pd.Series([math.log(bar["volume"] + 1) for bar in bars])
    returns = np.log(close).diff()
    table = pd.DataFrame({
        "date": frame["date"],
        "return_1": returns,
        "return_5": np.log(close).diff(5),
        "volatility_10": returns.rolling(10).std(),
        "range": np.log(frame["high"].astype(float)) - np.log(frame["low"].astype(float)),
        "intraday": np.log(close) - np.log(frame["open"].astype(float)),
        "volume_ratio": log_volume - log_volume.rolling(10).median(),
        "log_volume": log_volume,
    })
    table["target_date"] = frame["date"].shift(-1)
    table["label"] = (close.shift(-1) > close).astype(float).where(table["target_date"].notna())
    return table.dropna(subset=list(FEATURES)).reset_index(drop=True)


def reconcile(history, visible):
    start = visible[0]["date"]
    return [bar for bar in history if bar["date"] < start] + visible

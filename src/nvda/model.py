
import json
import hashlib
import pickle
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.stats import ks_2samp
from sklearn.dummy import DummyClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, brier_score_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from nvda.data import FEATURES, canonical, feature_table, sha256
from nvda.store import atomic, atomic_json

MIN_TRAIN = 120
MIN_HOLDOUT = 40
HOLDOUT = 60
DRIFT_WINDOW = 30
KS_MIN = 0.30
KS_ALPHA = 0.01
PERFORMANCE_WINDOW = 30
BRIER_INCREASE = 0.06
BIAS_LIMIT = 0.23
LABEL_RATE_CHANGE = 0.25
BASELINE_MARGIN = 0.015
INCUMBENT_MARGIN = 0.01


class InsufficientData(ValueError):
    pass


@dataclass(frozen=True)
class Model:
    manifest: dict
    estimator: object
    reference: dict

    def predict(self, table):
        return self.estimator.predict_proba(table[list(FEATURES)])[:, 1]


def evaluate(truth, probabilities):
    direction = np.asarray(probabilities) > 0.5
    return {
        "accuracy": float(accuracy_score(truth, direction)),
        "balanced_accuracy": float(balanced_accuracy_score(truth, direction))
        if len(set(truth)) == 2 else None,
        "brier": float(brier_score_loss(truth, probabilities)),
        "n": len(truth),
    }


def training_split(table):
    labeled = table.dropna(subset=["label"])
    if len(labeled) < MIN_TRAIN + MIN_HOLDOUT + 1:
        raise InsufficientData("Insufficient labeled rows for chronological fit and holdout")
    holdout = labeled.iloc[-min(HOLDOUT, len(labeled) - MIN_TRAIN - 1):]
    fit = labeled[labeled["target_date"] < holdout.iloc[0]["date"]]
    if fit["label"].nunique() != 2:
        raise InsufficientData("The training split requires both classes")
    return fit, holdout, labeled


def fit_model(bars, store, incumbent=None, trigger=None, dvc_revision=None):
    from mlflow.tracking import MlflowClient

    table = feature_table(bars)
    fit, holdout, labeled = training_split(table)
    x_fit, y_fit = fit[list(FEATURES)], fit["label"]
    x_test, y_test = holdout[list(FEATURES)], holdout["label"]
    estimators = {
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=500)),
        "prior": DummyClassifier(strategy="prior"),
    }
    train_prior = y_fit.to_list()
    baseline_probabilities = []
    for i in range(len(holdout)):
        visible = train_prior + labeled[(labeled["target_date"] >= holdout.iloc[0]["date"])
                                       & (labeled["target_date"] <= holdout.iloc[i]["date"])]["label"].to_list()
        baseline_probabilities.append(float(np.clip(np.mean(visible[-60:]), 0.05, 0.95)))
    baseline = evaluate(y_test, baseline_probabilities)
    trial_scores = {}
    for name, estimator in estimators.items():
        estimator.fit(x_fit, y_fit)
        trial_scores[name] = evaluate(y_test, estimator.predict_proba(x_test)[:, 1])

    # Architecture is frozen. The constant prior is an evaluation comparison.
    family = "logistic"
    candidate = estimators[family]
    score = trial_scores[family]
    checks = {"baseline_brier_margin": BASELINE_MARGIN, "incumbent_brier_margin": INCUMBENT_MARGIN,
              "candidate": score, "alternate_models": trial_scores, "causal_prior": baseline,
              "incumbent_overlap": 0, "fit_through": fit.iloc[-1]["target_date"],
              "holdout_start": holdout.iloc[0]["date"], "holdout_through": holdout.iloc[-1]["target_date"]}
    passes = score["brier"] <= baseline["brier"] + BASELINE_MARGIN
    if incumbent:
        fresh = holdout[holdout["date"] > incumbent.manifest["trained_through"]]
        checks["incumbent_overlap"] = len(fresh)
        if len(fresh) >= 12:
            checks["incumbent"] = evaluate(fresh["label"], incumbent.predict(fresh))
            checks["candidate_on_incumbent_window"] = evaluate(
                fresh["label"], candidate.predict_proba(fresh[list(FEATURES)])[:, 1])
            passes &= (checks["candidate_on_incumbent_window"]["brier"]
                       <= checks["incumbent"]["brier"] + INCUMBENT_MARGIN)
    checks["passed"] = bool(passes)
    candidate.fit(labeled[list(FEATURES)], labeled["label"])
    reference = table.tail(250)[[*FEATURES, "log_volume"]].to_dict(orient="list")
    reference["label_rate"] = float(labeled["label"].tail(250).mean())
    artifact = pickle.dumps({"estimator": candidate, "reference": reference}, protocol=5)
    model_hash = sha256(artifact)
    snapshot = canonical(bars)
    data_hash = sha256(snapshot)
    store_path = store.root / "training_data" / f"{data_hash}.json"
    atomic(store_path, snapshot)
    tracking = store.root / "mlruns"
    tracking.mkdir(exist_ok=True)
    client = MlflowClient(tracking_uri=tracking.as_uri())
    experiment = client.get_experiment_by_name("nvda-direction")
    experiment_id = experiment.experiment_id if experiment else client.create_experiment("nvda-direction")
    run = client.create_run(experiment_id, run_name=f"{family}-{model_hash[:12]}")
    run_id = run.info.run_id
    model_path = f"models/{model_hash}/{run_id}/model.pkl"
    manifest = {
        "model_version": f"nvda-{model_hash[:16]}",
        "model_sha256": model_hash,
        "model_path": model_path,
        "trained_through": labeled.iloc[-1]["target_date"],
        "data_sha256": data_hash,
        "dataset_path": store_path.relative_to(store.root).as_posix(),
        "dvc_revision": dvc_revision or f"runtime-sha256:{data_hash}",
        "mlflow_run_id": run_id,
        "validation_metrics": score,
        "gate": checks,
        "trigger": trigger,
    }
    output = store.root / model_path
    atomic(output, artifact)
    atomic_json(output.parent / "manifest.json", manifest)
    try:
        for key, value in {"family": family, "C": 0.1, "features": ",".join(FEATURES),
                           "data_sha256": data_hash, "dvc_revision": manifest["dvc_revision"],
                           "trained_through": manifest["trained_through"],
                           "fit_rows": len(fit), "final_fit_rows": len(labeled),
                           "gate_passed": checks["passed"]}.items():
            client.log_param(run_id, key, value)
        for prefix, metrics in [*trial_scores.items(), ("causal_prior", baseline)]:
            for key, value in metrics.items():
                if value is not None:
                    client.log_metric(run_id, f"{prefix}_{key}", value)
        client.log_artifacts(run_id, str(output.parent))
        client.log_artifact(run_id, str(store_path), artifact_path="training_data")
        client.set_terminated(run_id)
    except Exception:
        client.set_terminated(run_id, status="FAILED")
        raise
    return Model(manifest, candidate, reference)


def load_model(root, manifest):
    artifact = (root / manifest["model_path"]).read_bytes()
    if sha256(artifact) != manifest["model_sha256"]:
        raise ValueError("Serving artifact checksum mismatch")
    contents = pickle.loads(artifact)
    if not {"log_volume", "label_rate"}.issubset(contents["reference"]):
        snapshot = root / manifest["dataset_path"]
        bars = json.loads(snapshot.read_bytes())
        if sha256(canonical(bars)) != manifest["data_sha256"]:
            raise ValueError("Reference snapshot checksum mismatch")
        table = feature_table(bars)
        contents["reference"]["log_volume"] = table.tail(250)["log_volume"].to_list()
        contents["reference"]["label_rate"] = float(table["label"].dropna().tail(250).mean())
    return Model(manifest, **contents)


def get_serving(store):
    pointer = store.get("serving", {})
    for manifest in (pointer.get("current"), pointer.get("previous")):
        if manifest:
            try:
                return load_model(store.root, manifest)
            except (OSError, ValueError, pickle.UnpicklingError, EOFError):
                continue
    return None


def activate(store, candidate, previous=None):
    checked = load_model(store.root, candidate.manifest)
    store.set("serving", {"current": checked.manifest, "previous": previous.manifest if previous else None})
    atomic_json(store.root / "model_manifest.json", checked.manifest)
    return checked


def drift(model, table, matured):
    recent = table.tail(DRIFT_WINDOW)
    monitored = [*FEATURES]
    if model and "log_volume" in model.reference:
        monitored.append("log_volume")
    details = {"window": DRIFT_WINDOW, "reference_rows": len(model.reference[FEATURES[0]]) if model else 0,
               "minimum_ks": KS_MIN, "p_threshold": KS_ALPHA / len(monitored),
               "distribution_checked": bool(model and len(recent) == DRIFT_WINDOW),
               "tests": {}, "signals": [], "matured_window": PERFORMANCE_WINDOW,
               "brier_increase_threshold": BRIER_INCREASE, "bias_limit": BIAS_LIMIT,
               "label_rate_change_threshold": LABEL_RATE_CHANGE}
    if model and len(recent) == DRIFT_WINDOW:
        for feature in monitored:
            statistic, pvalue = ks_2samp(recent[feature], model.reference[feature], method="asymp")
            details["tests"][feature] = {"statistic": float(statistic), "p_value": float(pvalue)}
            if statistic >= KS_MIN and pvalue < details["p_threshold"]:
                details["signals"].append(feature)
    comparable = [row for row in matured if model and row["model_version"] == model.manifest["model_version"]]
    details["matured_count"] = len(comparable)
    if len(comparable) >= PERFORMANCE_WINDOW:
        window = comparable[-PERFORMANCE_WINDOW:]
        truth = [row["truth"] for row in window]
        probability = np.array([row["p"] for row in window])
        details["brier"] = float(brier_score_loss(truth, probability))
        details["reference_brier"] = model.manifest["validation_metrics"]["brier"]
        details["signed_bias"] = float(np.mean(probability - np.array(truth)))
        if "label_rate" in model.reference:
            details["reference_label_rate"] = model.reference["label_rate"]
            details["observed_label_rate"] = float(np.mean(truth))
            if abs(details["observed_label_rate"] - details["reference_label_rate"]) >= LABEL_RATE_CHANGE:
                details["signals"].append("label_rate")
        if details["brier"] > details["reference_brier"] + BRIER_INCREASE:
            details["signals"].append("brier")
        if abs(details["signed_bias"]) > BIAS_LIMIT:
            details["signals"].append("bias")
    return details


def read_pointer(path):
    pointer = Path(f"{path}.dvc")
    if not pointer.is_file():
        return None
    match = re.search(r"(?m)^\s*(?:-\s*)?md5:\s*([0-9a-f]{32})\s*$", pointer.read_text())
    if match and match[1] == hashlib.md5(Path(path).read_bytes()).hexdigest():
        return f"dvc-md5:{match[1]}"
    return None

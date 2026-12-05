
import argparse
import json
import shutil
from pathlib import Path

from mlflow.tracking import MlflowClient

from nvda.model import get_serving
from nvda.store import Store, atomic_json


def export_training(source, output):
    source = source.resolve()
    output = output.resolve()
    store = Store(source)
    model = get_serving(store)
    if model is None:
        raise ValueError("No verified serving model to export")
    client = MlflowClient(tracking_uri=(source / "mlruns").as_uri())
    manifests = []
    for path in sorted(source.glob("models/*/*/manifest.json")):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        run = client.get_run(manifest["mlflow_run_id"])
        for artifact in (manifest["model_path"], manifest["dataset_path"],
                         path.relative_to(source).as_posix()):
            target = output / artifact
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / artifact, target)
        manifests.append({
            "run_id": run.info.run_id,
            "status": run.info.status,
            "started_utc_ms": run.info.start_time,
            "finished_utc_ms": run.info.end_time,
            "params": run.data.params,
            "metrics": run.data.metrics,
            "artifact_paths": [item.path for item in client.list_artifacts(run.info.run_id)],
            "manifest": manifest,
        })
    atomic_json(output / "training_runs.json", manifests)
    atomic_json(output / "model_manifest.json", model.manifest)
    pointer = store.get("serving", {})
    lineage = {}
    for role, manifest in pointer.items():
        if manifest:
            lineage[role] = {key: manifest[key] for key in (
                "model_version", "model_sha256", "model_path", "mlflow_run_id", "trained_through")}
    atomic_json(output / "promotion.json", {
        "serving": model.manifest["model_version"],
        "gate_passed": model.manifest["gate"]["passed"],
        "persisted_lineage": lineage,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export portable MLflow run metadata and artifacts.")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    export_training(args.source, args.output)

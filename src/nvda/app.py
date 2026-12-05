
import json
import logging
import os
import signal
import sqlite3
import sys

from flask import Flask, Response, jsonify
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from nvda.agent import Agent
from nvda.config import Settings
from nvda.data import read_csv
from nvda.model import activate, fit_model, get_serving, read_pointer
from nvda.store import Store


def create_app(agent):
    app = Flask(__name__)

    @app.get("/")
    def overview():
        return jsonify(
            service="NVDA Market Intelligence",
            roll_no=agent.settings.roll,
            model_version=agent.version,
            public_app_url=agent.settings.public_url or None,
            endpoints={
                "health": "/health",
                "readiness": "/ready",
                "latest_prediction": "/prediction/latest",
                "agent_status": "/agent/status",
                "metrics": "/metrics",
            },
        )

    @app.get("/health")
    def health():
        return jsonify(status="ok", roll_no=agent.settings.roll,
                       public_app_url=agent.settings.public_url or None)

    @app.get("/ready")
    def ready():
        try:
            available = agent.model is not None and agent.store.root.is_dir()
            with agent.store.connect() as db:
                db.execute("SELECT 1")
        except (OSError, sqlite3.Error):
            available = False
        return jsonify(ready=available, model_version=agent.version), 200 if available else 503

    @app.get("/prediction/latest")
    def latest():
        row = agent.store.row("prediction", agent.scope)
        return jsonify(json.loads(row["payload"])) if row else (jsonify(error="No attempted prediction"), 404)

    @app.get("/agent/status")
    def status():
        return jsonify(roll_no=agent.settings.roll, model_version=agent.version,
                       public_app_url=agent.settings.public_url or None, **agent.status)

    @app.get("/metrics")
    def metrics():
        return Response(generate_latest(agent.metrics.registry), content_type=CONTENT_TYPE_LATEST)

    return app


def train(settings):
    store = Store(settings.evidence)
    incumbent = get_serving(store)
    if settings.mode == "replay":
        scope = json.dumps([settings.roll, settings.session])
        unsafe = max(store.get(f"{scope}:unsafe_dates", []), default="")
        bars = [bar for bar in store.get(f"{scope}:history", []) if bar["date"] > unsafe]
        if not bars:
            raise ValueError("Replay has no validated visible bars yet")
        candidate = fit_model(bars, store, incumbent, trigger="manual-evaluation")
    else:
        candidate = fit_model(read_csv(settings.dataset), store, incumbent,
                              dvc_revision=read_pointer(settings.dataset))
        if incumbent is None or candidate.manifest["gate"]["passed"]:
            activate(store, candidate, incumbent)
    print(json.dumps(candidate.manifest, indent=2))


def main():
    settings = Settings.environment()
    if sys.argv[1:] == ["train"]:
        train(settings)
        return
    from waitress import serve

    def terminate(*_):
        raise KeyboardInterrupt

    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    signal.signal(signal.SIGTERM, terminate)
    agent = Agent(settings)
    try:
        agent.start()
        serve(create_app(agent), host=os.getenv("APP_BIND_HOST", "127.0.0.1"), port=8000, threads=4)
    finally:
        agent.shutdown()


if __name__ == "__main__":
    main()

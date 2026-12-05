
import json
import time
from dataclasses import replace
from datetime import timedelta

import httpx
import pytest
from mlflow.tracking import MlflowClient

from nvda.agent import Agent
from nvda.app import create_app
from nvda.data import canonical, sha256
from nvda.market import Market
from nvda.model import get_serving, load_model
from nvda.store import Store, now, utc


class Replay:
    def __init__(self, dataset):
        self.dataset = dataset
        self.receipts = {}
        self.posts = []
        self.evidence = {}
        self.lose_one = False
        self.rate_limit = False
        self.expose(300)
        self.calls = 0

    def expose(self, index, phase="OPEN"):
        bars = self.dataset.bars[:index + 1]
        self.session = {"session_id": "test", "symbol": "NVDA", "mode": "REPLAY", "phase": phase,
                        "as_of": bars[-1]["date"], "event_id": f"event-{index}" if phase != "FINISHED" else None,
                        "next_session": self.dataset.bars[index + 1]["date"] if phase != "FINISHED" else None,
                        "deadline_utc": (now() + timedelta(seconds=10)).isoformat(), "poll_seconds": 0.1}
        self.snapshot = {key: self.session[key] for key in ("session_id", "event_id", "as_of")}
        self.snapshot["bars"] = bars

    def handle(self, request):
        self.calls += 1
        assert request.headers["Authorization"] == "Bearer fixture-only"
        if request.url.path == "/v1/session":
            return httpx.Response(200, json=self.session)
        if request.url.path == "/v1/bars":
            assert request.url.params["limit"] == "750"
            return httpx.Response(200, json=self.snapshot)
        payload = json.loads(request.content)
        assert request.headers["Content-Type"] == "application/json"
        assert payload["roll_no"] == "00072"
        receipt = {"receipt_id": f"receipt-{len(self.receipts) + len(self.evidence)}",
                   "accepted_at": utc(), "status": "ACCEPTED"}
        if request.url.path == "/v1/agent-events":
            assert len(request.content) < 65536
            key = payload["evidence_id"]
            if key in self.evidence:
                original, response = self.evidence[key]
                assert request.content == original
                return httpx.Response(200, json=response)
            self.evidence[key] = (request.content, receipt)
            return httpx.Response(201, json=receipt)
        assert request.url.path == "/v1/predictions"
        self.posts.append(request.content)
        if self.rate_limit:
            self.rate_limit = False
            return httpx.Response(429, headers={"Retry-After": "0"})
        key = payload["event_id"]
        if key in self.receipts:
            original, response = self.receipts[key]
            return httpx.Response(200, json=response) if request.content == original else httpx.Response(409)
        assert payload["as_of"] == self.session["as_of"]
        assert payload["target_date"] == self.session["next_session"]
        self.receipts[key] = (request.content, receipt)
        if self.lose_one:
            self.lose_one = False
            raise httpx.ReadTimeout("Simulated loss after upstream acceptance")
        return httpx.Response(201, json=receipt)

    def agent(self):
        return Agent(self.dataset.settings, Market(self.dataset.settings, httpx.MockTransport(self.handle)))


def test_restart_exact_payload_and_delayed_final_label(dataset):
    replay = Replay(dataset)
    replay.lose_one = True
    replay.rate_limit = True
    first = replay.agent()
    first.initialize()
    assert create_app(first).test_client().get("/prediction/latest").status_code == 404
    first.decide(replay.session)
    pending = first.store.row("prediction", first.scope, replay.session["event_id"])
    first.send(pending, 1)
    first.send(first.store.row("prediction", first.scope, pending["id"]), 1)
    assert first.store.row("prediction", first.scope, pending["id"])["receipt"] is None
    first.shutdown()

    agent = replay.agent()
    agent.initialize()
    try:
        deadline = time.monotonic() + 3
        while len(replay.posts) < 3 and time.monotonic() < deadline:
            agent.tick(replay.session)
            time.sleep(0.05)
        agent.tick(replay.session)
        assert len(replay.posts) == 3
        assert len(set(replay.posts)) == 1
        app = create_app(agent).test_client()
        payload = app.get("/prediction/latest").json
        assert payload["status"] == "PREDICTED"
        assert payload["direction"] == ("UP" if payload["probability_up"] > 0.5 else "DOWN")
        assert payload["trained_through"] <= payload["as_of"]
        assert payload["data_sha256"] == sha256(canonical(replay.snapshot["bars"]))
        assert payload["model_sha256"] == agent.model.manifest["model_sha256"]
        assert app.get("/health").json == {"status": "ok", "roll_no": "00072", "public_app_url": None}
        assert app.get("/ready").status_code == 200
        assert app.get("/agent/status").json["last_receipt_id"]
        assert b'nvda_predictions_total{status="PREDICTED"} 1.0' in app.get("/metrics").data
        assert agent.get("matured_performance") is None
        replay.expose(301, "FINISHED")
        agent.tick(replay.session)
        agent.flush_evidence()
        assert agent.finished
        assert agent.get("matured_performance")["n"] == 1
        assert any(json.loads(content)["action"] == "DRIFT_CHECK" for content, _ in replay.evidence.values())
        assert (agent.store.root / "agent_receipts.jsonl").is_file()
    finally:
        agent.shutdown()


def test_identity_mismatch_and_invalid_snapshot(dataset):
    replay = Replay(dataset)
    agent = replay.agent()
    agent.initialize()
    try:
        agent.metrics.drift.set(1)
        agent.update(drift_detected=True)
        replay.snapshot["event_id"] = "wrong"
        agent.tick(replay.session)
        assert not replay.posts
        replay.expose(300)
        replay.snapshot["bars"] = [*replay.snapshot["bars"][:-1],
                                   {**replay.snapshot["bars"][-1], "close": None}]
        bad_hash = sha256(canonical(replay.snapshot["bars"]))
        agent.tick(replay.session)
        body = json.loads(replay.posts[-1])
        assert (body["status"], body["reason_code"], body["direction"], body["probability_up"]) == (
            "ABSTAINED", "INVALID_DATA", None, None)
        assert body["data_sha256"] == bad_hash
        assert body["drift_detected"] is False
        assert agent.status["drift_detected"] is False
        assert not agent.store.rows("retrain", agent.scope, pending=True)
        archived = list((agent.store.root / "snapshots").glob("*.json"))
        assert len(archived) == 2
        assert any(json.loads(path.read_text())["bars"][-1]["close"] is None for path in archived)
        agent.flush_evidence()
        assert any(json.loads(content)["outcome"] == "INVALID_DATA" for content, _ in replay.evidence.values())
        replay.expose(301)
        authoritative = replay.snapshot["bars"]
        replay.snapshot["bars"] = authoritative[-1:]
        agent.tick(replay.session)
        assert agent.training_history() == authoritative[-1:]
        assert json.loads(replay.posts[-1])["reason_code"] == "INSUFFICIENT_DATA"
        replay.expose(302)
        agent.tick(replay.session)
        assert not agent.unsafe_dates
        assert json.loads(replay.posts[-1])["status"] == "PREDICTED"
    finally:
        agent.shutdown()


def test_listener_starts_automatically_and_offline_is_isolated(dataset):
    replay = Replay(dataset)
    agent = replay.agent()
    try:
        agent.start()
        deadline = time.monotonic() + 6
        while not replay.receipts and time.monotonic() < deadline:
            time.sleep(0.02)
        assert replay.receipts
    finally:
        agent.shutdown()
    calls = replay.calls
    offline = Agent(replace(dataset.settings, mode="offline"))
    offline.start()
    assert offline.market is None
    assert offline.status["state"] == "OFFLINE"
    assert replay.calls == calls
    offline.shutdown()


def test_drift_automatically_trains_promotes_and_can_reject(dataset, monkeypatch):
    replay = Replay(dataset)
    agent = replay.agent()
    agent.initialize()
    previous = agent.model
    # Force gate decisions only; the candidate is fitted and logged through real MLflow.
    monkeypatch.setattr("nvda.model.BASELINE_MARGIN", 1.0)
    monkeypatch.setattr("nvda.model.INCUMBENT_MARGIN", 1.0)
    replay.expose(350)
    snapshot = replay.snapshot["bars"]
    replay.snapshot["bars"] = [*snapshot[:-31], *[
        {**bar, "volume": bar["volume"] * (500 if i % 2 else 100000)}
        for i, bar in enumerate(snapshot[-31:])
    ]]
    try:
        agent.tick(replay.session)
        assert agent.status["drift_detected"]
        row, = agent.store.rows("retrain", agent.scope, pending=True)
        sufficient = agent.history
        agent.history = sufficient[-40:]
        agent.train_request(row)
        assert agent.store.rows("retrain", agent.scope, pending=True)
        agent.history = sufficient
        agent.train_request(row)
        promoted = agent.model
        assert promoted.manifest["model_version"] != previous.manifest["model_version"]
        assert get_serving(agent.store).manifest == promoted.manifest
        assert load_model(agent.store.root, promoted.manifest).manifest["trained_through"] == replay.session["as_of"]
        client = MlflowClient(tracking_uri=(agent.store.root / "mlruns").as_uri())
        for model in (previous, promoted):
            assert client.get_run(model.manifest["mlflow_run_id"]).info.status == "FINISHED"

        monkeypatch.setattr("nvda.model.BASELINE_MARGIN", -1.0)
        agent.request_retrain(replay.session["event_id"], ["additional_fixture_signal"], "test-trigger")
        rejected, = agent.store.rows("retrain", agent.scope, pending=True)
        agent.train_request(rejected)
        assert agent.model is promoted
        entries = [json.loads(line) for line in (agent.store.root / "agent_events.jsonl").read_text().splitlines()]
        assert {entry["outcome"] for entry in entries} >= {"BLOCKED", "SERVING", "INCUMBENT_RETAINED"}
        (agent.store.root / promoted.manifest["model_path"]).write_bytes(b"damaged")
        assert get_serving(agent.store).manifest == previous.manifest
    finally:
        agent.shutdown()


def test_latest_prediction_tracks_retry_attempt_order(tmp_path, monkeypatch):
    fixed_time = now()
    monkeypatch.setattr("nvda.store.now", lambda: fixed_time)
    store = Store(tmp_path)
    for event in ("older", "newer"):
        store.enqueue("prediction", "session", event, {"event_id": event})
        store.attempt(store.row("prediction", "session", event), None, False, 0)
    assert store.row("prediction", "session")["id"] == "newer"
    store.attempt(store.row("prediction", "session", "older"), None, False, 0)
    assert Store(tmp_path).row("prediction", "session")["id"] == "older"


def test_replay_requires_private_configuration(monkeypatch):
    from nvda.config import Settings

    monkeypatch.setenv("DATA_MODE", "replay")
    for key in ("MARKET_API_URL", "MARKET_API_TOKEN", "ROLL_NO", "SESSION_ID"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ValueError, match="Replay requires"):
        Settings.environment()


def test_transient_training_failure_remains_retryable(dataset, monkeypatch):
    replay = Replay(dataset)
    agent = replay.agent()
    agent.initialize()
    try:
        agent.history = dataset.bars[:350]
        agent.request_retrain(replay.session["event_id"], ["log_volume"], "fixture-trigger")
        row, = agent.store.rows("retrain", agent.scope, pending=True)
        def fail(*args, **kwargs):
            raise OSError("Temporary tracking failure")
        monkeypatch.setattr("nvda.agent.fit_model", fail)
        original = agent.model
        agent.train_request(row)
        stored = agent.store.row("retrain", agent.scope, row["id"])
        assert stored["terminal"] == 0
        assert stored["attempts"] == 1
        assert stored["retry_at"] > now().timestamp()
        assert agent.model is original
    finally:
        agent.shutdown()


def test_retraining_signal_episode_deduplication_and_recurrence(dataset):
    replay = Replay(dataset)
    agent = replay.agent()
    try:
        agent.history = dataset.bars[:300]
        event = replay.session["event_id"]
        agent.request_retrain(event, ["label_rate"], "first")
        agent.request_retrain(event, ["label_rate"], "repeated")
        assert len(agent.store.rows("retrain", agent.scope)) == 1
        agent.request_retrain(event, ["label_rate", "volatility_10"], "additional")
        assert len(agent.store.rows("retrain", agent.scope)) == 2
        agent.request_retrain(event, [], "clear")
        agent.request_retrain(event, ["label_rate"], "recurring")
        assert len(agent.store.rows("retrain", agent.scope)) == 3
    finally:
        agent.shutdown()


def test_market_uses_server_clock_for_deadline_budget(dataset):
    from email.utils import format_datetime
    server_time = now() + timedelta(hours=2)
    def handle(request):
        return httpx.Response(200, json={}, headers={"Date": format_datetime(server_time)})
    market = Market(dataset.settings, httpx.MockTransport(handle))
    try:
        market.get("session")
        assert abs((market.server_now() - server_time).total_seconds()) < 2
    finally:
        market.close()


def test_public_app_url_configuration_and_discovery(dataset, monkeypatch):
    from nvda.config import Settings

    monkeypatch.setenv("DATA_MODE", "offline")
    monkeypatch.setenv("PUBLIC_APP_URL", "https://nvda.example.org/")
    assert Settings.environment().public_url == "https://nvda.example.org"
    agent = Agent(replace(dataset.settings, mode="offline", public_url="https://nvda.example.org"))
    client = create_app(agent).test_client()
    for endpoint in ("/health", "/agent/status"):
        assert client.get(endpoint).json["public_app_url"] == "https://nvda.example.org"
    for unsafe in ("https://user:secret@example.org", "https://example.org?token=secret", "file:///data"):
        monkeypatch.setenv("PUBLIC_APP_URL", unsafe)
        with pytest.raises(ValueError, match="PUBLIC_APP_URL"):
            Settings.environment()

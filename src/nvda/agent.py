
import json
import logging
import math
import time
import uuid
from datetime import timedelta
from threading import Event, Thread

import httpx

from nvda.data import InvalidData, canonical, feature_table, iso_date, read_csv, reconcile, sha256, validate
from nvda.market import Market, retry_delay
from nvda.metrics import Metrics
from nvda.model import InsufficientData, activate, drift, evaluate, fit_model, get_serving, read_pointer
from nvda.store import Store, atomic, instant, now, utc

LOGGER = logging.getLogger(__name__)


class Agent:
    def __init__(self, settings, market=None):
        self.settings = settings
        self.scope = json.dumps([settings.roll, settings.session])
        self.store = Store(settings.evidence)
        self.metrics = Metrics()
        self.market = (market or Market(settings)) if settings.mode == "replay" else None
        self.stop = Event()
        self.threads = []
        self.model = get_serving(self.store)
        self.history = self.get("history", [])
        self.unsafe_dates = set(self.get("unsafe_dates", []))
        self.status = self.get("status", {
            "last_event_id": None, "state": "STARTING", "last_action": None,
            "drift_detected": None, "last_receipt_id": None,
        })
        self.finished = self.get("finished", False)
        deadline = self.get("evidence_deadline")
        self.evidence_deadline = instant(deadline) if deadline else None
        self.fetch_retry = {}
        self.evidence_retry_at = 0
        self.metrics.drift.set(bool(self.status["drift_detected"]))
        for row in self.store.rows("prediction", self.scope, accepted=True):
            self.metrics.predictions.labels(json.loads(row["payload"])["status"]).inc()
        self.mature()

    def get(self, key, default=None):
        return self.store.get(f"{self.scope}:{key}", default)

    def set(self, key, value):
        self.store.set(f"{self.scope}:{key}", value)

    def update(self, **status):
        self.status = {**self.status, **status}
        self.set("status", self.status)

    @property
    def version(self):
        return self.model.manifest["model_version"] if self.model else None

    def trace(self, event, action, outcome, details=None, *, central=True):
        payload = {
            "schema_version": "1.0", "roll_no": self.settings.roll, "session_id": self.settings.session,
            "event_id": event, "evidence_id": uuid.uuid4().hex, "timestamp_utc": utc(),
            "action": action, "outcome": outcome, "model_version": self.version, "details": details or {},
        }
        if self.market and central:
            self.store.enqueue("evidence", self.scope, payload["evidence_id"], payload)
        self.store.log("agent_events.jsonl", payload)
        return payload["evidence_id"]

    def initialize(self):
        if self.model is None:
            bars = read_csv(self.settings.dataset)
            self.model = activate(self.store, fit_model(
                bars, self.store, dvc_revision=read_pointer(self.settings.dataset)))
            self.trace(None, "PROMOTE", "BOOTSTRAP", self.model.manifest, central=False)
        if self.market and not self.history:
            self.history = read_csv(self.settings.dataset)
        self.update(state="OFFLINE" if not self.market else "FINISHED" if self.finished else "LISTENING")

    def start(self):
        self.initialize()
        if self.market:
            for runner in (self.listen, self.deliver_evidence, self.retrain):
                thread = Thread(target=runner, name=runner.__name__, daemon=True)
                self.threads.append(thread)
                thread.start()

    def shutdown(self):
        self.stop.set()
        for thread in self.threads:
            thread.join(5)
        if self.market:
            self.market.close()

    def fetch(self, path, **kwargs):
        if time.monotonic() < self.fetch_retry.get(path, 0):
            return None, None
        try:
            response = self.market.get(path, **kwargs)
            if response.status_code == 200:
                return response.json(), response.content
            status = response.status_code
            if status in (429, 503):
                self.fetch_retry[path] = time.monotonic() + retry_delay(response, 1)
            if status in (401, 403):
                self.fetch_retry[path] = time.monotonic() + max(30, self.settings.poll)
                self.update(state="AUTH_ERROR", last_action="ERROR")
            self.trace(None, "ERROR", "FETCH_HTTP_ERROR", {"path": path, "http_status": status}, central=False)
        except (httpx.HTTPError, ValueError):
            self.trace(None, "ERROR", "FETCH_TRANSPORT_OR_JSON_ERROR", {"path": path}, central=False)
        return None, None

    def listen(self):
        while not self.stop.is_set() and not self.finished:
            delay = self.settings.poll
            try:
                session, _ = self.fetch("session")
                if session is not None:
                    delay = self.tick(session)
            except Exception as error:
                self.trace(None, "ERROR", "LISTENER_ERROR", {"type": type(error).__name__}, central=False)
                LOGGER.error("Listener error: %s", type(error).__name__)
            self.stop.wait(delay)

    def tick(self, session):
        if (session.get("session_id"), session.get("symbol"), session.get("mode")) != (
                self.settings.session, "NVDA", "REPLAY"):
            self.update(state="IDENTITY_ERROR", last_action="ERROR")
            self.trace(None, "ERROR", "SESSION_IDENTITY_MISMATCH", central=False)
            return self.settings.poll
        phase = session["phase"]
        delay = session.get("poll_seconds")
        if type(delay) not in (int, float) or not math.isfinite(delay) or delay <= 0:
            delay = self.settings.poll
        cutoff = session.get("evidence_deadline_utc")
        if cutoff:
            self.evidence_deadline = instant(cutoff)
            self.set("evidence_deadline", cutoff)
        if phase == "OPEN":
            self.open_event(session)
        elif phase == "CLOSED":
            self.update(state="CLOSED")
            self.recover_receipts(exclude=None)
        elif phase == "WAITING":
            self.update(state="WAITING")
        elif phase == "FINISHED":
            self.finish(session)
        return delay

    def finish(self, session):
        self.recover_receipts(exclude=None)
        snapshot, raw = self.fetch("bars", params={"limit": self.settings.limit})
        if raw is None:
            return
        url_id = sha256(raw)
        atomic(self.store.root / "snapshots" / f"{url_id}.json", raw)
        if not self.matches(session, snapshot):
            return
        try:
            bars = validate(snapshot.get("bars"), session["as_of"])
            canonical(bars)
            self.accept_history(bars)
            self.mature()
        except (ValueError, TypeError):
            self.metrics.invalid.inc()
            self.trace(None, "VALIDATE", "FINAL_SNAPSHOT_INVALID", {"snapshot_sha256": url_id})
        if self.evidence_deadline is None:
            self.evidence_deadline = now() + timedelta(minutes=10)
            self.set("evidence_deadline", self.evidence_deadline.isoformat())
        self.update(state="FINISHED")
        self.set("finished", True)
        self.finished = True

    @staticmethod
    def matches(session, snapshot):
        return isinstance(snapshot, dict) and all(
            key in snapshot and snapshot[key] == session.get(key) for key in ("session_id", "event_id", "as_of")
        )

    def open_event(self, session):
        event = session["event_id"]
        deadline = instant(session["deadline_utc"])
        if (not isinstance(event, str) or not event
                or iso_date(session["next_session"]) <= iso_date(session["as_of"])):
            raise ValueError("Invalid event metadata")
        self.update(state="OPEN", last_event_id=event)
        existing = self.store.row("prediction", self.scope, event)
        if existing is None and self.market.server_now() < deadline:
            self.decide(session)
        row = self.store.row("prediction", self.scope, event)
        while row is not None and not row["receipt"] and not row["terminal"] and not self.stop.is_set():
            remaining = (deadline - self.market.server_now()).total_seconds()
            wait = max(0, row["retry_at"] - now().timestamp())
            if remaining <= wait or wait > min(1.0, self.settings.poll):
                break
            if self.stop.wait(wait):
                break
            self.send(row, max(0.05, (deadline - self.market.server_now()).total_seconds()))
            row = self.store.row("prediction", self.scope, event)
        # Prior attempts may be receipts lost due to a timeout. Keep current submissions first.
        if self.market.server_now() >= deadline or (row is not None and row["receipt"]):
            self.recover_receipts(exclude=event)

    def decide(self, session):
        started = time.monotonic()
        event = session["event_id"]
        snapshot, raw = self.fetch("bars", params={"limit": self.settings.limit})
        if raw is None:
            return
        raw_sha = sha256(raw)
        archive = f"snapshots/{raw_sha}.json"
        atomic(self.store.root / archive, raw)
        self.trace(event, "FETCH", "RECEIVED", {"snapshot": archive, "raw_sha256": raw_sha})
        if not self.matches(session, snapshot):
            self.trace(event, "VALIDATE", "SNAPSHOT_IDENTITY_MISMATCH", {"snapshot": archive})
            return

        as_of = session["as_of"]
        model = self.model
        bars = snapshot.get("bars")
        data_hash, probability, reason, details = None, None, "OK", None
        try:
            data_hash = sha256(canonical(bars))
        except (TypeError, ValueError):
            reason = "INVALID_DATA"
        try:
            validate(bars, as_of)
            if not data_hash:
                raise InvalidData("CANONICAL_SERIALIZATION_FAILED")
        except (InvalidData, OverflowError) as error:
            reason = "INVALID_DATA"
            self.unsafe_dates.add(as_of)
            if isinstance(bars, list):
                for bar in bars:
                    if isinstance(bar, dict):
                        try:
                            iso_date(bar.get("date"))
                            self.unsafe_dates.add(bar["date"])
                        except InvalidData:
                            pass
            self.set("unsafe_dates", sorted(self.unsafe_dates))
            self.metrics.invalid.inc()
            self.trace(event, "VALIDATE", reason, {"error": str(error), "snapshot": archive})
        if reason == "OK":
            self.accept_history(bars)
            matured = self.mature()
            table = feature_table(self.training_history())
            details = drift(model, table, matured)
            if model is None or model.manifest["trained_through"] > as_of:
                reason = "MODEL_UNAVAILABLE"
            elif table.empty or table.iloc[-1]["date"] != as_of:
                reason = "INSUFFICIENT_DATA"
            else:
                try:
                    probability = float(model.predict(table.tail(1))[0])
                except (ValueError, ArithmeticError) as error:
                    self.trace(event, "ERROR", "MODEL_INFERENCE_FAILED", {"type": type(error).__name__})
                if probability is None or not math.isfinite(probability) or not 0 <= probability <= 1:
                    probability, reason = None, "MODEL_UNAVAILABLE"
        detected = bool(details and details["signals"])
        self.metrics.drift.set(detected)
        self.update(drift_detected=detected)
        drift_outcome = "SKIPPED"
        if details:
            drift_outcome = "CLEAR" if details["distribution_checked"] else "INSUFFICIENT_DATA"
        if detected:
            drift_outcome = "DETECTED"
        check = self.trace(event, "DRIFT_CHECK", drift_outcome, details or {"reason": reason})
        if details is not None:
            self.request_retrain(event, details["signals"], check)
        manifest = model.manifest if model and model.manifest["trained_through"] <= as_of else {}
        payload = {
            "schema_version": "1.0", "roll_no": self.settings.roll, "session_id": self.settings.session,
            "event_id": event, "symbol": "NVDA", "as_of": as_of, "target_date": session["next_session"],
            "status": "PREDICTED" if reason == "OK" else "ABSTAINED",
            "direction": None if probability is None else "UP" if probability > 0.5 else "DOWN",
            "probability_up": probability, "model_version": manifest.get("model_version"),
            "model_sha256": manifest.get("model_sha256"), "trained_through": manifest.get("trained_through"),
            "data_sha256": data_hash, "drift_detected": detected, "reason_code": reason,
        }
        self.store.enqueue("prediction", self.scope, event, payload)
        action = "PREDICT" if reason == "OK" else "ABSTAIN"
        self.update(last_action=action)
        self.trace(event, action, reason, {"snapshot": archive, "model_path": manifest.get("model_path")})
        self.metrics.latency.observe(time.monotonic() - started)

    def send(self, row, remaining):
        payload = json.loads(row["payload"])
        kind = row["kind"]
        status, receipt, error, terminal, response = None, None, None, False, None
        try:
            response = self.market.post(kind, payload, remaining)
            status = response.status_code
            if status in (200, 201):
                candidate = response.json()
                if (isinstance(candidate, dict) and candidate.get("status") == "ACCEPTED"
                        and candidate.get("receipt_id") and candidate.get("accepted_at")):
                    receipt = candidate
                else:
                    error = "INVALID_RECEIPT"
            else:
                error = f"HTTP_{status}"
                terminal = status != 429 and status < 500
        except (httpx.HTTPError, ValueError):
            error = "TRANSPORT_OR_RECEIPT_ERROR"
        fallback = min(8, 0.5 * 2 ** min(row["attempts"], 4))
        retry_at = now().timestamp() + retry_delay(response, fallback)
        entry = {"payload": payload, "http_status": status, "receipt": receipt, "timestamp_utc": utc(), "error": error}
        if kind == "prediction":
            self.store.log("predictions.jsonl", {
                **entry, "roll_no": payload["roll_no"], "session_id": payload["session_id"],
                "event_id": payload["event_id"], "attempt_no": row["attempts"] + 1,
            })
        else:
            self.store.log("agent_receipts.jsonl", entry)
        self.store.attempt(row, receipt, terminal, retry_at)
        if kind == "evidence" and status in (429, 503):
            self.evidence_retry_at = retry_at
        if kind == "prediction":
            if receipt:
                self.metrics.predictions.labels(payload["status"]).inc()
                self.update(last_action="SUBMIT", last_receipt_id=receipt["receipt_id"])
                self.trace(payload["event_id"], "SUBMIT", "ACCEPTED", {"receipt_id": receipt["receipt_id"]})
                if self.finished:
                    self.mature()
            else:
                self.metrics.failures.inc()
                self.trace(payload["event_id"], "SUBMIT", error, {"http_status": status}, central=False)
                if status in (401, 403):
                    self.update(state="AUTH_ERROR", last_action="ERROR")

    def recover_receipts(self, exclude):
        for row in self.store.rows("prediction", self.scope, pending=True):
            if row["id"] != exclude and row["attempts"] > 0:
                self.send(row, 0.6)
                break

    def deliver_evidence(self):
        while not self.stop.is_set():
            try:
                self.flush_evidence()
                if self.finished and self.evidence_deadline and self.market.server_now() < self.evidence_deadline:
                    self.recover_receipts(exclude=None)
            except Exception as error:
                LOGGER.error("Evidence delivery error: %s", type(error).__name__)
            self.stop.wait(0.25 if not self.finished else 1)

    def flush_evidence(self):
        for row in self.store.rows("evidence", self.scope, pending=True)[:20]:
            if self.stop.is_set() or now().timestamp() < self.evidence_retry_at:
                break
            remaining = (self.evidence_deadline - self.market.server_now()).total_seconds() if self.evidence_deadline else 3
            if remaining <= 0:
                break
            self.send(row, remaining)

    def accept_history(self, bars):
        self.history = reconcile(self.history, bars)
        self.unsafe_dates.difference_update(bar["date"] for bar in bars)
        self.set("history", self.history)
        self.set("unsafe_dates", sorted(self.unsafe_dates))

    def training_history(self):
        last_unsafe = max(self.unsafe_dates, default="")
        return [bar for bar in self.history if bar["date"] > last_unsafe]

    def mature(self):
        transitions = {left["date"]: (right["date"], int(right["close"] > left["close"]))
                       for left, right in zip(self.history, self.history[1:])}
        rows = []
        accepted = self.store.rows("prediction", self.scope, accepted=True)
        for record in accepted:
            payload = json.loads(record["payload"])
            transition = transitions.get(payload["as_of"])
            if (payload["status"] == "PREDICTED" and transition
                    and payload["as_of"] not in self.unsafe_dates
                    and payload["target_date"] not in self.unsafe_dates
                    and transition[0] == payload["target_date"]):
                rows.append({"event_id": payload["event_id"], "target_date": transition[0],
                             "truth": transition[1], "p": payload["probability_up"],
                             "model_version": payload["model_version"]})
        rows.sort(key=lambda row: row["target_date"])
        self.metrics.matured.set(len(rows))
        if rows:
            scores = evaluate([row["truth"] for row in rows], [row["p"] for row in rows])
            self.metrics.brier.set(scores["brier"])
            self.metrics.accuracy.set(scores["accuracy"])
            self.set("matured_performance", {
                **scores, "accepted_forecast_coverage": sum(
                    json.loads(row["payload"])["status"] == "PREDICTED" for row in accepted
                ) / len(accepted),
            })
        else:
            self.metrics.brier.set(0)
            self.metrics.accuracy.set(0)
            self.set("matured_performance", None)
        return rows

    def request_retrain(self, event, signals, check):
        active = set(self.get("drift_signals", []))
        new_signals = sorted(set(signals) - active)
        if new_signals:
            revision = sha256(canonical(self.training_history()))
            identifier = self.trace(event, "RETRAIN_REQUESTED", "QUEUED", {
                "trigger_evidence_id": check, "signals": new_signals, "data_version": revision,
                "label_cutoff": self.history[-1]["date"],
            })
            self.store.enqueue("retrain", self.scope, identifier,
                               {"event": event, "trigger": identifier, "signals": new_signals})
        self.set("drift_signals", signals)

    def retrain(self):
        while not self.stop.is_set():
            for row in self.store.rows("retrain", self.scope, pending=True):
                if self.stop.is_set():
                    break
                try:
                    self.train_request(row)
                except Exception as error:
                    LOGGER.error("Retraining worker error: %s", type(error).__name__)
            self.stop.wait(0.5)

    def train_request(self, row):
        request = json.loads(row["payload"])
        bars = self.training_history()
        revision = sha256(canonical(bars))
        previous = self.get(f"retrain_attempt:{row['id']}")
        if previous == revision:
            return
        info = {"trigger_evidence_id": request["trigger"], "data_version": revision,
                "label_cutoff": bars[-1]["date"] if bars else None}
        event = request["event"]
        original = self.model
        self.trace(event, "TRAIN", "STARTED", info)
        try:
            if not bars:
                raise InsufficientData("No validated observations after the most recent gap")
            candidate = fit_model(bars, self.store, original, request["trigger"])
        except InsufficientData as error:
            self.trace(event, "TRAIN", "BLOCKED", {**info, "reason": str(error)})
            self.set(f"retrain_attempt:{row['id']}", revision)
            return
        except Exception as error:
            self.trace(event, "TRAIN", "FAILED", {**info, "error": type(error).__name__})
            self.metrics.retrains.labels("failed").inc()
            delay = min(300, 5 * 2 ** min(row["attempts"], 6))
            self.store.attempt(row, None, False, now().timestamp() + delay)
            return
        manifest = candidate.manifest
        evidence = {**info, "candidate": manifest}
        self.trace(event, "TRAIN", "COMPLETED", evidence)
        passed = manifest["gate"]["passed"]
        self.trace(event, "QUALITY_CHECK", "PASSED" if passed else "FAILED", evidence)
        if passed:
            self.model = activate(self.store, candidate, original)
            self.trace(event, "PROMOTE", "SERVING", {
                **evidence, "old_model_version": original.manifest["model_version"] if original else None,
                "old_model_sha256": original.manifest["model_sha256"] if original else None,
                "new_model_version": self.version, "new_model_sha256": self.model.manifest["model_sha256"],
                "serving": self.store.get("serving")["current"]["model_sha256"] == manifest["model_sha256"],
            })
            self.metrics.retrains.labels("promoted").inc()
        else:
            self.trace(event, "REJECT", "INCUMBENT_RETAINED", evidence)
            self.metrics.retrains.labels("rejected").inc()
        self.store.attempt(row, None, True, 0)

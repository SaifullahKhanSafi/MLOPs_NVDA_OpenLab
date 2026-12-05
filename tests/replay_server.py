
"""Loopback-only fixture used to drive the Compose stack in development."""
import json
from datetime import timedelta
from threading import Lock

from flask import Flask, jsonify, request

from nvda.config import Settings
from nvda.data import iso_date, read_csv
from nvda.store import now, utc


def demo(settings):
    history = read_csv(settings.dataset)[-750:]
    day = iso_date(history[-1]["date"])
    while True:
        day += timedelta(days=1)
        if day.weekday() < 5:
            break
    target = day
    while True:
        target += timedelta(days=1)
        if target.weekday() < 5:
            break
    app = Flask(__name__)
    lock = Lock()
    timestamp = None
    receipts = {}

    @app.before_request
    def authenticate():
        if request.headers.get("Authorization") != "Bearer fixture-only":
            return jsonify(error_code="UNAUTHORIZED", message="Fixture bearer required"), 401

    @app.post("/fixture/release")
    def release():
        nonlocal timestamp
        with lock:
            if timestamp is None:
                timestamp = now() + timedelta(seconds=90)
        return jsonify(deadline_utc=timestamp.isoformat())

    @app.get("/v1/session")
    def session():
        with lock:
            return jsonify(session_id="local-fixture", symbol="NVDA", mode="REPLAY",
                           phase="WAITING" if timestamp is None else "OPEN",
                           event_id="fixture-invalid" if timestamp else None,
                           as_of=day.isoformat() if timestamp else None,
                           next_session=target.isoformat() if timestamp else None,
                           deadline_utc=timestamp.isoformat() if timestamp else None, poll_seconds=1)

    @app.get("/v1/bars")
    def bars():
        limit = int(request.args["limit"])
        malformed = {**history[-1], "date": day.isoformat(), "close": None}
        return jsonify(session_id="local-fixture", event_id="fixture-invalid", as_of=day.isoformat(),
                       bars=[*history, malformed][-limit:])

    @app.post("/v1/predictions")
    @app.post("/v1/agent-events")
    def submit():
        payload = json.loads(request.data)
        evidence = request.path.endswith("agent-events")
        identifier = payload["evidence_id"] if evidence else payload["event_id"]
        key = (evidence, payload["roll_no"], identifier)
        with lock:
            if key in receipts:
                stored, receipt = receipts[key]
                if stored != request.data:
                    return jsonify(error_code="CONFLICT", message="Payload changed"), 409
                return jsonify(receipt), 200
            if payload["session_id"] != "local-fixture" or payload["event_id"] != "fixture-invalid":
                return jsonify(error_code="IDENTITY", message="Fixture identity mismatch"), 422
            if not evidence and (now() >= timestamp or payload["reason_code"] != "INVALID_DATA"):
                return jsonify(error_code="INVALID", message="Expected a timely abstention"), 422
            receipt = {"receipt_id": f"fixture-{len(receipts) + 1}", "accepted_at": utc(), "status": "ACCEPTED"}
            receipts[key] = (request.data, receipt)
            return jsonify(receipt), 201

    return app


if __name__ == "__main__":
    demo(Settings.environment()).run(host="127.0.0.1", port=8999)

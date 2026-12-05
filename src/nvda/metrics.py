
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram


class Metrics:
    def __init__(self):
        self.registry = CollectorRegistry()
        self.predictions = Counter("nvda_predictions_total", "Accepted prediction records", ["status"],
                                   registry=self.registry)
        self.invalid = Counter("nvda_data_validation_failures_total", "Invalid market snapshots",
                               registry=self.registry)
        self.drift = Gauge("nvda_drift_detected", "Current drift state", registry=self.registry)
        self.retrains = Counter("nvda_model_retrains_total", "Retraining outcomes", ["outcome"],
                                registry=self.registry)
        self.latency = Histogram("nvda_prediction_latency_seconds", "Decision process duration",
                                 registry=self.registry)
        self.failures = Counter("nvda_submission_failures_total", "Failed prediction POST attempts",
                                registry=self.registry)
        self.brier = Gauge("nvda_matured_brier", "Cumulative Brier score on visible valid outcomes",
                           registry=self.registry)
        self.accuracy = Gauge("nvda_matured_accuracy", "Cumulative matured direction accuracy",
                              registry=self.registry)
        self.matured = Gauge("nvda_matured_outcomes", "Accepted forecasts with visible outcomes",
                             registry=self.registry)
        for label in ("PREDICTED", "ABSTAINED"):
            self.predictions.labels(label)
        for label in ("promoted", "rejected", "failed"):
            self.retrains.labels(label)

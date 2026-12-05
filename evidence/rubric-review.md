# Requirements review

Reviewed the supplied Student pack v2.0 and current source on December 5, 2026.

| Rubric | Available evidence | Remaining work |
|---|---|---|
| Planning, 10 | Initial plan and incremental Git history, decisions | Individualized challenge is pending |
| Data, 10 | NVDA extraction, OHLCV validation, two retrievable DVC snapshots | Confirm supplied history and adjustment basis with instructor |
| ML, 15 | Causal features, chronological holdout, probabilities and baseline comparison | Private replay quality and coverage are unmeasured |
| Lifecycle, 10 | Two real MLflow runs, model hashes, promotion record and fallback tests | Lifecycle branch tests override gates, so they do not establish natural promotion and rejection under frozen thresholds |
| DevOps, 15 | Compose and GHCR workflow, first remote CI success | Verify latest remote workflow and deployed public endpoint |
| Agent, 15 | Listener, persistent outboxes, identity checks, retries, receipt and final-label tests | Broader transport and cutoff recovery tests required |
| Monitoring, 15 | Metrics, Grafana, Prometheus rules, valid Alertmanager configurations | Actual Slack delivery and redacted evidence pending |
| Tests, 5 | Executable validation, leakage, duplicate, contract and lifecycle checks | Expand scenario coverage |
| AI evidence, 5 | Prompt log and decisions | Prompt log does not yet capture all substantive follow-up interactions |
| Bonus | No Kubernetes deployment | Optional |

## Drift findings

Malformed snapshots cause INVALID_DATA abstentions and a SKIPPED drift trace. They must not initiate retraining or claim statistical drift. Corrected snapshots replace covered history, while raw received bytes remain archived. Added a regression for clearing a previous drift gauge after a malformed observation.

Feature drift uses 30 observations and KS effect/significance thresholds. Outcome drift requires 30 matured forecasts from the same serving version. Added minimum-sample and model-version tests for Brier degradation and signed bias.

Review findings and remaining verification before freeze:
- Fixed sustained-volume detection with a stable log-volume reference comparison and scenario test.
- Fixed short windows to report INSUFFICIENT_DATA.
- Fixed failed training jobs to remain retryable with capped exponential backoff; tested incumbent preservation.
- Rejected snapshot dates remain unsafe until repaired. Training and matured outcome scores exclude affected history.
- Clock skew against the authoritative server deadline and network backoff across event changes require dedicated tests.
- No statistical detector guarantees detection of every regime or zero false alarms. Clean stationary fixtures, isolated outliers, sustained return/volatility/volume shifts, repairs and delayed-label shifts need reproducible scenario evidence.

The market integration uses outbound polling and POST submissions. Slack incoming webhooks carry Alertmanager notifications. Instructor replay credentials remain pending.

# Requirements review

Reviewed the supplied Student pack v2.0 and current source on December 5, 2026.

| Rubric | Available evidence | Remaining work |
|---|---|---|
| Planning, 10 | Initial plan and incremental Git history, decisions | Individualized challenge is pending |
| Data, 10 | NVDA extraction, OHLCV validation, two retrievable DVC snapshots | Confirm supplied history and adjustment basis with instructor |
| ML, 15 | Causal features, chronological holdout, probabilities and baseline comparison | Private replay quality and coverage are unmeasured |
| Lifecycle, 10 | Two real MLflow runs, model hashes, promotion record and fallback tests | Frozen-threshold tests now demonstrate natural candidate acceptance and rejection; branch tests additionally cover serving replacement and retention |
| DevOps, 15 | Compose and GHCR workflow, first remote CI success | Remote CI succeeded for d205a6b and 10b58c3; final audit commit must also pass CI. Public hosting requested by student is pending |
| Agent, 15 | Listener, persistent outboxes, identity checks, retries, receipt and final-label tests | Server HTTP Date corrects prediction/evidence deadline budgets. Instructor replay delivery remains unverified |
| Monitoring, 15 | Metrics, Grafana, Prometheus rules, valid Alertmanager configurations | Actual Slack delivery and redacted evidence pending |
| Tests, 5 | Executable validation, leakage, duplicate, contract and lifecycle checks | Scenario suite covers corruption, shifts, bias, lifecycle and retries; final result recorded below |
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
- Added a two-hour clock-skew regression and HTTP Date correction with a one-second safety margin. Without a valid Date header, deadlines use the host clock.
- No statistical detector guarantees detection of every regime or zero false alarms. Scenario tests now cover stationary data, isolated outliers, abrupt/gradual/recurring feature shifts, actual OHLCV volatility shifts, label shift and corrupted values.

The market integration uses outbound polling and POST submissions. Slack incoming webhooks carry Alertmanager notifications. Instructor replay credentials remain pending.

## Final audit status

The new attachment repeats the mandatory requirements. The repository contains all required logical file paths. A Git archive check verified submission metadata paths, model and canonical data hashes, and the original API snapshot hash. Genuine initial and subsequent MLflow runs and two packaged DVC revisions are available.

Mandatory incomplete items:
- Slack channel membership, actual Alertmanager-to-Slack delivery and redacted evidence. SLACK_WEBHOOK_URL is currently unset.
- The individualized engineering exercise. challenge.md is a placeholder until the instructor supplies the prompt.
- Complete raw prompt/response history. Current prompts.jsonl contains selected actual prompts and response summaries; an export of this conversation is needed for full transcript compliance.
- Final repository URL and final SHA delivery through the instructor's designated submission channel.
- Later instructor replay results and receipts. Connection credentials are supplied only at that session.

Additional requested work and verification:
- Public hosting needs an account/VM destination. The mandatory deployment contract permits local Compose and outbound polling.
- Repository name currently MLOPs_NVDA_OpenLab differs from the specified nvda-22i-1334. Resolve the submission naming requirement with the instructor or rename the repository before final submission.
- Instructor read access is available through the public repository. Abdullah's collaborator invitation was sent. Hammad's exact GitHub username remains unverified.
- The supplied multi-stock CSV was filtered to NVDA. Its adjustment basis and match to the instructor's intended development file require confirmation.
- Kubernetes and scaling are optional bonus work.
- Predictive quality on hidden replay data cannot be established by local tests. The current development model's balanced accuracy is 0.50 on its recorded holdout.

This audit does not assign marks. The rubric awards marks for executed evidence, including later replay.

Final local suite result: 53 passed, with two upstream MLflow/Pydantic deprecation warnings.

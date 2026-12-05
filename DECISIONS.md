
# Engineering decisions

## Data and evaluation

- Select rows with `Name=NVDA` from the attachment and write the six contract columns, preserving its supplied price and volume values. Validate positive finite OHLC, OHLC bounds, nonnegative integer volume, strict ISO dates, order and uniqueness. Market gaps can represent holidays or weekends. The source's adjustment basis and its match to the instructor's intended file still require confirmation.
- Version a prefix ending 60 sessions earlier and a complete extract in DVC. The Git-packaged local remote allows the evaluator to fetch either version without storage credentials. SQLite and SHA-256 snapshot references provide lineage for autonomous replay data revisions.
- The six features use returns, rolling realized volatility, intraday range and movement, and relative log volume. Each uses observations through the current close. The last row features can be used for inference and its label remains unavailable. Ties are DOWN. Each training split leaves a gap between fit label cutoff and the first holdout feature date.
- Use fixed L2-regularized logistic regression with standardized features and C=0.1. It is CPU-cheap and suitable for limited and noisy training data. Report chronological holdout accuracy, balanced accuracy and Brier against a constant prior and a running prior. The running prior uses up to 60 matured transitions and clips to [0.05, 0.95]. After the gate, refit the deployable artifact through the latest visible label date. Evaluation metrics refer to the earlier fit. There is no claim of hidden replay skill.
- Holdout is up to 60 sessions with a 40-session minimum and at least 120 training feature rows. Candidate Brier may exceed the causal prior by at most 0.015. On at least 12 holdout dates strictly beyond incumbent training, check the same dates against the incumbent, with a maximum 0.01 Brier deterioration. This preserves a causal incumbent comparison while allowing early adaptation against the independent prior. The initial offline training creates the incumbent with its gate outcome recorded. Subsequent automated replacements require a passing gate and a verified SHA-256. The previous artifact is retained for a checksum-verified restart fallback.

## Monitoring and adaptation

- Compare the latest 30 feature rows with up to 250 reference rows using a two-sample KS test. Require a statistic of at least 0.30 and a p-value below 0.01/6. Rolling features violate strict independence, so the statistic is an operational heuristic with both an effect-size and a significance requirement.
- On the latest 30 matured forecasts from the currently serving version, also trigger if Brier exceeds that version's offline holdout by 0.06 or absolute mean probability-minus-outcome exceeds 0.23. Store corrected outcomes only when the authoritative adjacent dates match a recorded forecast's target. An invalid snapshot triggers a data-quality abstention. It cannot update training history or scores. If a later snapshot cannot repair the missing session, features and training start after that known gap.
- Queue every newly active signal for retraining, deduplicating repeated signals in a continuous episode. If labels or classes are insufficient, retry on a changed validated training snapshot. Background workers isolate fitting and evidence delivery from the replay listener. Valid shifts alone do not force abstention while a verified model can still produce valid probabilities.
- Every attempt is written to JSONL and tracked in SQLite. Retries use the serialized stored payload. Back off on transient errors, honor Retry-After, preserve accepted receipts and revisit prior unresolved attempts to recover missing receipts. Scaling the replay agent requires external ownership coordination. Use one app replica for this deployment.
- Model artifacts are trusted local files verified against the persisted manifest. Back up the evidence volume and export it for evaluation. Keep API and Slack credentials in runtime configuration and use a fresh volume for a new replay if the prior serving model was trained on a different session.

## Development results

| Snapshot | Rows | Holdout accuracy | Balanced accuracy | Brier | Causal-prior Brier |
|---|---:|---:|---:|---:|---:|
| Prefix through 2017-11-09 | 1,199 | 0.6000 | 0.5069 | 0.2481 | 0.2468 |
| Full through 2018-02-07 | 1,259 | 0.5667 | 0.5000 | 0.2388 | 0.2498 |

Both holdouts have 60 predictions. The second run passed with a 59-row incumbent comparison and became the development serving model. Its balanced accuracy of 0.50 limits evidence of direction skill. The Brier comparison on this holdout measures probability quality.

## Verification and debugging

- The initial Docker CLI check hit the filesystem sandbox's daemon access restriction. Running the Docker command with host access reached Docker Desktop.
- Default DVC dependency resolution selected pathspec 1.1.1, which removed an internal import used by DVC 3.63.0. Pinning pathspec 0.12.1 restored both snapshots in a clean clone.
- The first test pass caught NumPy scalar types in a synthetic fixture. The fixture now emits the built-in numeric types produced by JSON decoding.
- The Windows sandbox could see the workspace dependency directories but could not read the installed package contents. Native verification used host access to the workspace install. CI installs its own dependencies inside the Docker image.
- Local fixtures exercise authentication headers, exact retries, malformed data, snapshot mismatch, final outcome settlement and lifecycle transitions. The promotion and rejection branch test overrides gate margins only within that test while executing real fitting and MLflow logging. Published code retains the frozen margins above.

## Drift review corrections

Volume level is monitored as log(volume + 1) against the model's stored training reference, alongside the six prediction features. The Bonferroni denominator includes this seventh comparison. It is a monitoring input and does not change the classifier feature contract. Old verified artifacts recover this reference from their checksum-verified training snapshot.

Malformed snapshots clear the current drift gauge, emit SKIPPED and abstain. All parseable dates in a rejected snapshot remain unsafe until covered by validated authoritative data. Outcome scores exclude unsafe endpoints. Short distribution windows emit INSUFFICIENT_DATA. Failed training jobs retain their trigger and retry with exponential delay capped at 300 seconds. Insufficient-label attempts wait for a changed safe snapshot.

Verification passed 20 tests, including stationary reference data, an isolated volume outlier, sustained volume shift, minimum outcome counts, version-filtered bias, invalid-data separation, blocked retraining, transient failure recovery and durable retries.

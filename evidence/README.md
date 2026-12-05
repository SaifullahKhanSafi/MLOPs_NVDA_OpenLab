
# Open Lab evidence

The development snapshot revisions are preserved in the packaged DVC remote. The portable training export contains MLflow run metadata, the verified serving manifest, model artifacts and the corresponding canonical training snapshots. Paths in manifests are relative to this evidence directory. A live deployment writes separate SQLite, snapshots, traces and receipts to its mounted evidence volume.

The loopback HTTP smoke test is in `local-http/`. It records one accepted INVALID_DATA abstention, five accepted operational evidence envelopes, and the raw malformed response. The fixture snapshot and model paths resolve within `local-http/`. Its training snapshot is preserved in this directory's shared `training_data/` export. The test used the synthetic roll number `00000` and a loopback-only API. Real Slack delivery remains pending approved webhook access.

Only local fixture evidence belongs in source control during development. Collect instructor replay receipts and redacted Slack delivery evidence when the relevant infrastructure is available.

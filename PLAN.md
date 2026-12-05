# Initial Open Lab plan

1. Preserve the instructor contract. Inspect the supplied CSV, isolate and validate NVDA rows, and package two reproducible DVC revisions.
2. Build causal features and a CPU baseline model. Evaluate on chronological holdouts, log genuine MLflow runs, and verify artifact provenance.
3. Add the polling agent, durable prediction and evidence outboxes, authoritative snapshot reconciliation, and delayed outcomes.
4. Add monitored drift, background retraining, promotion gates, and restart-safe fallback.
5. Run local contract tests and the Compose stack; provision Prometheus, Grafana and Alertmanager. Build and publish a SHA-tagged GHCR image through CI.
6. Export evidence, document deployment, and complete the individualized challenge when issued.

Critical dependencies are the student's repository and roll number, Slack test access, and later replay credentials. Never contact the instructor API during development. Confirm the supplied multi-stock extract matches the instructor's intended adjustment basis and date range before graded replay.

## Plan updates

- Versioned a 60-session prefix difference within the supplied NVDA history. Both data revisions restored in a fresh clone using the packaged local DVC remote.
- Separated prediction polling, evidence delivery and candidate retraining so HTTP calls for one job do not hold up the others. Added a known-gap check after exercising unrepaired snapshots in a replay fixture.
- Ran two MLflow training runs and a loopback HTTP smoke test. Captured the exact abstention and operational receipts in the repository. The submission identity, GitHub publication, approved Slack delivery and individualized challenge still depend on external inputs.

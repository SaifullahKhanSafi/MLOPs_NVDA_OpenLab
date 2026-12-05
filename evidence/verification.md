
# Development verification

- Native Python run of `python -m pytest -q` passed **17 tests**. MLflow's dependency initialization emitted two Pydantic deprecation warnings.
- A new local Git clone restored both tracked CSV revisions via `dvc pull data/nvda.csv.dvc`. Both restored files matched the SHA-256 values in [development-data.json](development-data.json).
- Both training runs finished in MLflow. The full-data candidate passed the frozen gate over the causal prior and the eligible incumbent comparison, and the exported serving artifact matched the manifest checksum.
- The loopback replay fixture got HTTP 201 for a single invalid-data abstention and for five operational evidence submissions. The archived requests, receipt records, raw bars and serving artifact are in [local-http](local-http/).
- `docker compose config --quiet` passed using Docker Desktop. Full-stack verification requires the container downloads and build to finish. CI is configured to check the app, monitoring services, Grafana dashboard, Prometheus configuration and all tests.
- The GitHub publishing workflow, actual Slack receipt, instructor replay, and public HTTPS URL require the student's destination repository, approved webhook and instructor or hosting access.

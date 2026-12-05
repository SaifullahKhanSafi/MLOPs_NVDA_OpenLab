
# NVDA Market Intelligence

This Open Lab service estimates the probability that NVDA's next trading-session close exceeds the last completed close. The instructor's original requirements and API examples are in [SPECIFICATION.md](SPECIFICATION.md). Engineering choices and validation evidence are in [DECISIONS.md](DECISIONS.md) and [evidence/](evidence/).

## Start and check locally

Install Docker with Compose v2 and Python 3.12. From the repository root:

```sh
python -m pip install dvc==3.63.0 pathspec==0.12.1
dvc pull data/nvda.csv.dvc
cp .env.example .env
docker compose up --build -d
docker compose ps
curl http://localhost:8000/health
curl http://localhost:8000/ready
curl http://localhost:8000/agent/status
curl http://localhost:8000/metrics
```

On Windows PowerShell, use `Copy-Item .env.example .env` and `curl.exe`. If restoring the CSV from the user attachment, set `PYTHONPATH=src` for your shell and run `python scripts/prepare_data.py /path/to/all_stocks_5yr.csv` after installing requirements. The normal path uses the packaged DVC remote. At the initial DVC commit, `dvc pull` restores the 1,199-row prefix. At the changed DVC commit and later, it restores the full 1,259-row extract. Use a separate Git worktree or clone to inspect an earlier revision.

The app starts in offline mode with no central connections. It trains an initial model on first boot and reloads the verified serving artifact on later boots. `/prediction/latest` returns 404 until a replay prediction has been attempted. Prometheus is on port 9090, Alertmanager is on 9093 and Grafana is on 3000. The **NVDA Replay Operations** dashboard is provisioned automatically. Set an explicit Grafana password before sharing access.

```sh
docker compose run --rm --no-deps app python -m pytest -q
docker compose exec app python -m nvda.app train
docker compose restart app
```

In offline mode, the train command fits a development candidate and updates the serving pointer if the quality gate permits. Restarting loads the persisted pointer. During replay, the command can evaluate only the latest validated visible history and leaves deployment to the agent's automatic gate. Use `docker compose down` to stop the stack and retain named volumes.

## Replay

Set `DATA_MODE=replay`, `ROLL_NO`, `SESSION_ID`, `MARKET_API_URL` and `MARKET_API_TOKEN` in private `.env` using the instructor's values. Then run `docker compose up --build -d`. Preserve leading zeros in the roll number. `MARKET_API_URL` is the instructor's HTTPS base URL. The app uses the advertised poll interval with `POLL_SECONDS` as fallback. Set `BARS_LIMIT` between 1 and 1500. Keep `EVIDENCE_PATH=/evidence` for the supplied Compose deployment. A custom path requires a persistent mount writable by UID 10001.

The listener polls the session, verifies the snapshot identity, archives the raw response, validates canonical bars, settles visible outcomes, checks drift, and issues a forecast or an explicit abstention. SQLite preserves exact outbox payloads before POST. Independent workers deliver evidence and evaluate queued retraining. The operating states include STARTING, OFFLINE, LISTENING, WAITING, OPEN, CLOSED, FINISHED, AUTH_ERROR and IDENTITY_ERROR. The last action records the main decision or submission action. Event and evidence receipts are written separately.

Export runtime evidence from the volume after a run. For example, create a local ignored `runtime` folder and use `docker compose cp app:/evidence ./runtime/compose-evidence`. Retain SQLite, raw snapshots, prediction and agent receipt logs, training snapshots and model artifacts. Preserve the named volume until collection finishes.

## Slack delivery

The lab requires a real Prometheus data-quality or drift alert delivered through Alertmanager to Slack. It also requires redacted delivery evidence. The supplied rules are `NVDADataQuality` and `NVDAModelDrift`. Prometheus sends firing alerts to the Compose Alertmanager service.

1. Use the instructor-approved Slack destination or your own test workspace. In the Slack app settings, enable **Incoming Webhooks**, select **Add New Webhook to Workspace**, choose the intended channel, and authorize the webhook. Slack binds the webhook to the selected channel. [Slack incoming webhook setup](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/).
2. Put the approved webhook URL in the ignored `.env` as `SLACK_WEBHOOK_URL`. The Compose startup script passes it to Alertmanager through `api_url_file`. If the stack is already running, recreate Alertmanager with `docker compose up -d --force-recreate alertmanager`. The local-only receiver is used when the URL is unset.
3. Use the isolated fixture below to trigger `NVDADataQuality`. Let Prometheus scrape before releasing the invalid bar so the alert rule can observe the counter increase.
4. Confirm that `NVDADataQuality` is firing at `http://localhost:9090/alerts`, reaches `http://localhost:9093/#/alerts`, and appears in the chosen Slack channel. Save a redacted Slack screenshot or message export with the alert name and time visible under `evidence/`. Keep the webhook URL and private workspace information out of the evidence.

For an isolated Compose fixture run, set the following environment values for the demo shell and use a separate Compose project. Never point this fixture at an instructor session.

```sh
export DATA_MODE=replay ROLL_NO=00000 SESSION_ID=local-fixture
export MARKET_API_URL=http://127.0.0.1:8999 MARKET_API_TOKEN=fixture-only
export POLL_SECONDS=1
docker compose -p nvda-fixture up --build -d --wait
docker compose -p nvda-fixture exec -d app python tests/replay_server.py
sleep 10
docker compose -p nvda-fixture exec app python -c 'from urllib.request import Request, urlopen; print(urlopen(Request("http://127.0.0.1:8999/fixture/release", method="POST", headers={"Authorization":"Bearer fixture-only"})).read())'
```

Stop any stack already using the same host ports before starting the fixture project. After release, allow Prometheus and Alertmanager time to evaluate and route the alert. Check `/prediction/latest` for the accepted abstention and inspect `/api/v2/alerts` on Alertmanager. Stop the fixture with `docker compose -p nvda-fixture down`.

## A live deployment the instructor can check

Use a single Linux VM with persistent storage, such as a DigitalOcean Docker Droplet. Start with 2 vCPUs and 4 GB RAM as a sizing estimate for the four containers. Restore DVC data on the VM, configure private `.env` and use the same Compose command. Use an HTTPS reverse proxy with access control for any shared API URL and keep ports 3000, 9090 and 9093 on loopback. An SSH tunnel can expose the private dashboard or API during instructor inspection. Graded replay needs outbound HTTPS to the instructor and Slack. The instructor API does not need inbound access to the service. [Docker Compose production guide](https://docs.docker.com/compose/how-tos/production/), [DigitalOcean Docker Droplet](https://docs.digitalocean.com/products/marketplace/catalog/docker/).

GitHub Actions restores DVC data, runs the tests, builds the image, and smoke-tests Compose. After a successful main or version-tag build, it publishes an immutable SHA-tagged GHCR image using `GITHUB_TOKEN`. The deployment can use the recorded checkout and standard Compose build command.

## Limits

The supplied source is a multi-stock dataset. Its extracted NVDA history ends on February 7, 2018. Confirm its date range and adjustment basis against the instructor's intended file before replay. Historical holdout scores and replay coverage depend on the supplied data, subsequent market behavior and upstream availability. Probabilities can be wrong, especially after regime changes. The result is for simulated research and offers no guarantee of returns.


# NVDA Market Intelligence

This Open Lab service estimates the probability that NVDA's next trading-session close exceeds the last completed close. The instructor's original requirements and API examples are in [SPECIFICATION.md](SPECIFICATION.md). Engineering choices and validation evidence are in [DECISIONS.md](DECISIONS.md) and [evidence/](evidence/).

## Live deployment

The API for roll number `22i-1334` is hosted on Render.

| Endpoint | Link |
|---|---|
| API overview | [Open service](https://nvda-i221334.onrender.com/) |
| Process health | [Health](https://nvda-i221334.onrender.com/health) |
| Model readiness | [Readiness](https://nvda-i221334.onrender.com/ready) |
| Agent state | [Agent status](https://nvda-i221334.onrender.com/agent/status) |
| Latest attempted prediction | [Latest prediction](https://nvda-i221334.onrender.com/prediction/latest) |
| Prometheus metrics | [Metrics](https://nvda-i221334.onrender.com/metrics) |

On December 5, 2026, health, readiness and agent status returned HTTP 200, with the model ready and the agent in offline mode. The latest prediction endpoint returns 404 until the first prediction attempt. Instructor replay credentials and hosted monitoring/Slack alert integration remain pending. The API overview appears after the deployment includes commit `cae5df4`.

Set `PUBLIC_APP_URL=https://nvda-i221334.onrender.com` in the Render service environment to advertise this address in the API metadata.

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


## Guided setup on Windows

### Create the Slack destination

1. Sign in to Slack. Use the course workspace if one was provided. Otherwise create a workspace for the activity.
2. Create a channel named `nvda-22i-1334-alerts`.
3. Use the workspace invitation menu to invite `hammad.majeed@nu.edu.pk` and `abdullahbin.zahid@isb.nu.edu.pk`, then add them to the alerts channel. Pending invitations require acceptance by their recipients.
4. Open [Slack app management](https://api.slack.com/apps), create a new app and select that workspace. Name it `NVDA OpenLab Alerts`.
5. Open Incoming Webhooks, enable them, select Add New Webhook to Workspace, choose the alerts channel and authorize it. Workspace policy may require administrator approval.
6. Copy the webhook URL directly into `SLACK_WEBHOOK_URL` in the private `.env`. Set `ROLL_NO=22i-1334` and a private Grafana admin password there. Keep `DATA_MODE=offline` for ordinary development. The webhook is a secret. [Slack webhook instructions](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/), [workspace invitations](https://slack.com/help/articles/201330256-Invite-new-members-to-your-workspace).

Start Docker Desktop, then run from the repository root:

```powershell
docker compose up --build -d --wait
docker compose ps
curl.exe --fail http://localhost:8000/ready
docker compose exec alertmanager /bin/amtool check-config /etc/alertmanager/config/slack.yml
```

For the rubric's real data-quality alert demonstration, stop this standard stack with `docker compose down` and stop any standalone Python API using port 8000. Run:

```powershell
powershell -NoProfile -File scripts/Test-SlackAlert.ps1
```

The script starts a separate persistent fixture stack, releases an invalid observation and checks that Prometheus routes NVDADataQuality to Alertmanager. Verify the message in Slack and retain a redacted screenshot with alert name and time. This last visual check establishes actual channel delivery. The fixture stays running for inspection. Afterwards run `docker compose -p nvda-fixture down`, then start the standard offline stack again with `docker compose up -d --wait`.

### Deploy the activity

Local Docker Compose meets the activity's deployment contract. Keep the computer and Docker running during replay. Public hosting can provide continuous availability and remote inspection.

For a hosted deployment, provision an Ubuntu Linux VM with Docker and Compose, persistent disk and SSH access. A DigitalOcean Docker Marketplace Droplet is one option. A starting estimate is 2 vCPUs and 4 GB RAM. Provisioning incurs the provider's displayed charges. [DigitalOcean Docker image](https://docs.digitalocean.com/products/marketplace/catalog/docker/).

Connect with SSH, then run on the VM:

```sh
git clone https://github.com/SaifullahKhanSafi/MLOPs_NVDA_OpenLab.git
cd MLOPs_NVDA_OpenLab
python3 -m venv .venv
.venv/bin/pip install dvc==3.63.0 pathspec==0.12.1
.venv/bin/dvc pull data/nvda.csv.dvc
cp .env.example .env
nano .env
```

If Python venv support is absent, install `python3-venv` using Ubuntu's package manager. Set the roll number, Slack webhook and Grafana password in the VM's private `.env`, then run:

```sh
docker compose up --build -d --wait
docker compose run --rm --no-deps app python -m pytest -q
curl --fail http://localhost:8000/ready
```

The supplied ports bind to loopback. From your Windows terminal, open SSH tunnels, replacing VM_IP with the VM's address:

```powershell
ssh -L 8000:127.0.0.1:8000 -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 -L 9093:127.0.0.1:9093 root@VM_IP
```

Open localhost:8000/ready and localhost:3000 on your Windows browser while the tunnel is connected. A public browser URL additionally needs a domain and HTTPS reverse proxy pointing to the VM's loopback app port. Configure that once the VM and domain are chosen.

At the later replay session, set DATA_MODE=replay and the exact instructor-provided MARKET_API_URL, MARKET_API_TOKEN and SESSION_ID on the deployed machine, then recreate the app with `docker compose up -d --force-recreate app`. Outbound polling starts automatically. Preserve named volumes and export runtime evidence after replay.

## Public application address

Set the optional `PUBLIC_APP_URL` in private `.env` after deployment, for example `PUBLIC_APP_URL=https://nvda.example.org`. Compose passes it to the app. Recreate the service with `docker compose up -d --force-recreate app`. The `public_app_url` field appears in `/health` and `/agent/status`, or is null when unset. This is address metadata for instructor inspection. DNS, HTTPS and hosting must be configured for that address to become reachable. The existing `MARKET_API_URL` remains the instructor's market API connection setting. Use the deployed app address in any instructor registration form that requests it.

## DigitalOcean deployment from GHCR

Create a Docker Marketplace Droplet in your DigitalOcean account using the server size and price you approve. Once it exists, connect using `ssh root@DROPLET_IP`. The Docker Marketplace image includes Docker and Compose.

On the Droplet, clone this repository and check out the full commit corresponding to a successful GitHub Actions image publication. Each image tag is `sha-` followed by the full 40-character commit SHA. The repository configurations and container image should use the same revision.

```sh
git clone https://github.com/SaifullahKhanSafi/MLOPs_NVDA_OpenLab.git
cd MLOPs_NVDA_OpenLab
git checkout YOUR_SUCCESSFUL_FULL_COMMIT_SHA
python3 -m venv .venv
.venv/bin/pip install dvc==3.63.0 pathspec==0.12.1
.venv/bin/dvc pull data/nvda.csv.dvc
cp .env.example .env
chmod 600 .env
nano .env
```

If needed, install `git` and `python3-venv` through Ubuntu's package manager. Configure ROLL_NO=22i-1334, DATA_MODE=offline, the Slack webhook, a Grafana password and the following app image reference in the server's private .env:

```dotenv
APP_IMAGE=ghcr.io/saifullahkhansafi/mlops_nvda_openlab:sha-YOUR_SUCCESSFUL_FULL_COMMIT_SHA
```

A public Git repository does not determine GHCR package visibility. If the image is private, authenticate on the Droplet with `docker login ghcr.io -u SaifullahKhanSafi` and enter a token with read:packages permission at the password prompt. Alternatively, explicitly configure the package as public in GitHub package settings.

```sh
sh scripts/deploy-registry.sh
curl --fail http://127.0.0.1:8000/ready
```

The deployment script pulls the images and starts Compose without building the app. Named volumes store runtime evidence and monitoring state on the Droplet. The server continues operating while the laptop is off.

Public HTTPS access requires the Droplet IP and a chosen hostname, followed by a reverse proxy to 127.0.0.1:8000. Keep monitoring ports bound to loopback and use SSH tunnels for inspection. Set PUBLIC_APP_URL after the hostname is reachable. At instructor replay, set the provided connection configuration and recreate the app. Updates require a new verified image tag and matching repository revision.

## Render native Python build

For the Render Python web service, use this build command:

```sh
pip install -r requirements.txt dvc==3.63.0 pathspec==0.12.1 && python -m dvc pull data/nvda.csv.dvc
```

The tracked DVC configuration sets core.site_cache_dir to runtime/dvc-site-cache inside the project. This avoids Render's read-only /var/tmp/dvc during the build. The site cache is ignored by Git and is separate from both the packaged DVC remote and runtime model/evidence storage. Remove an obsolete DVC_SITE_CACHE_DIR environment override if it points to an unwritable location.

Use PYTHONPATH=src, APP_BIND_HOST=0.0.0.0, PORT=8000 and DATASET_PATH=data/nvda.csv, with start command `python -m nvda.app`. For durable operation, attach a paid persistent disk at /var/data and set EVIDENCE_PATH=/var/data. The build site cache stays in the writable checkout because runtime disks are unavailable during builds.

## Render Docker runtime

For a Render service built from Dockerfile, use DATASET_PATH=/data/nvda.csv, EVIDENCE_PATH=/var/data, APP_BIND_HOST=0.0.0.0 and PORT=8000. Use the Dockerfile's default command. The image includes the exact CSV referenced by data/nvda.csv.dvc, extracted from the packaged DVC cache and verified during the build.

The container entrypoint creates the configured evidence directory, assigns its directory ownership to UID/GID 10001 and then drops root privileges before starting the application. This supports root-owned mounted evidence directories. Existing evidence files must also belong to the application user.

For persistence, attach the paid Render disk at /var/data on this service. Without the persistent mount, a directory inside the container can be written but runtime state is ephemeral. The image's permission preparation does not provision storage.

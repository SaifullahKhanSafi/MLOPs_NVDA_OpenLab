# Run from the repository root after setting SLACK_WEBHOOK_URL in .env.
$ErrorActionPreference = 'Stop'
$taskVariables = @{
    DATA_MODE = 'replay'
    ROLL_NO = '22i-1334'
    SESSION_ID = 'local-fixture'
    MARKET_API_URL = 'http://127.0.0.1:8999'
    MARKET_API_TOKEN = 'fixture-only'
    POLL_SECONDS = '1'
}
$saved = @{}
foreach ($name in $taskVariables.Keys) {
    $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
function Invoke-FixtureCompose {
    docker compose -p nvda-fixture @args
    if ($LASTEXITCODE -ne 0) { throw 'Fixture Compose command failed.' }
}
try {
    if (!(Test-Path -LiteralPath '.env')) { throw 'Create the private .env first.' }
    $hasWebhook = [IO.File]::ReadAllLines((Join-Path $PWD '.env')) |
        Where-Object { $_ -match '^SLACK_WEBHOOK_URL=https://hooks.slack.com/services/\S+' }
    if (!$hasWebhook) { throw 'Set an approved Slack incoming webhook in .env first.' }
    foreach ($port in @(8000, 3000, 9090, 9093)) {
        if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
            throw "Port $port is occupied. Stop the existing lab stack or local API before the isolated fixture."
        }
    }
    foreach ($name in $taskVariables.Keys) {
        [Environment]::SetEnvironmentVariable($name, $taskVariables[$name], 'Process')
    }
    Invoke-FixtureCompose up --build -d --wait --wait-timeout 180
    Invoke-FixtureCompose exec -d app python tests/replay_server.py
    # Wait for fixture startup and two Prometheus samples before the counter changes.
    Start-Sleep -Seconds 15
    $releaseCode = @'
from urllib.request import Request, urlopen
urlopen(Request("http://127.0.0.1:8999/fixture/release", method="POST",
                headers={"Authorization": "Bearer fixture-only"})).read()
'@
    $releaseCode | docker compose -p nvda-fixture exec -T app python -
    if ($LASTEXITCODE -ne 0) { throw 'Fixture release failed.' }
    $observed = $false
    foreach ($attempt in 1..30) {
        Start-Sleep -Seconds 2
        $alerts = Invoke-RestMethod 'http://localhost:9093/api/v2/alerts' -TimeoutSec 5
        if ($alerts | Where-Object { $_.labels.alertname -eq 'NVDADataQuality' }) {
            $observed = $true
            break
        }
    }
    if (!$observed) { throw 'Alertmanager did not receive NVDADataQuality within 60 seconds.' }
    Invoke-RestMethod 'http://localhost:8000/prediction/latest' -TimeoutSec 5 |
        Select-Object event_id, status, reason_code, drift_detected
    Write-Host 'NVDADataQuality reached Alertmanager. Check the chosen Slack channel for delivery.'
    Write-Host 'Save a redacted screenshot with the alert name and time under evidence/.'
    Write-Host 'The fixture stack remains available for inspection. Stop it with docker compose -p nvda-fixture down.'
} finally {
    foreach ($name in $saved.Keys) {
        [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process')
    }
}


#!/bin/sh
set -eu
config=/etc/alertmanager/config/disabled.yml
if [ -n "$SLACK_WEBHOOK_URL" ]; then
  umask 077
  printf '%s' "$SLACK_WEBHOOK_URL" > /tmp/slack-webhook
  config=/etc/alertmanager/config/slack.yml
fi
unset SLACK_WEBHOOK_URL
exec /bin/alertmanager --config.file="$config" --storage.path=/alertmanager

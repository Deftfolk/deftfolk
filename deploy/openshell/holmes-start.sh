# HolmesGPT sandbox start (the command OpenShell runs with sh -c). Config and skills come read-only from admitted
# volumes (/etc/sre-agent/holmes, /etc/sre-agent/skills). OPENAI_API_KEY and OBSERVER_TOKEN are placeholders the
# supervisor resolves on their allowed endpoints only; HOLMES_API_KEY guards the API the bridge calls through the
# gateway's service URL.
set -eu
umask 077
mkdir -p /tmp/.holmes /tmp/tool-results /tmp/sre-secrets
cp /etc/sre-agent/holmes/config.yaml /tmp/.holmes/config.yaml
printf 'Authorization: Bearer %s' "$OBSERVER_TOKEN" > /tmp/sre-secrets/observer-header
cd /app
exec python -u server.py

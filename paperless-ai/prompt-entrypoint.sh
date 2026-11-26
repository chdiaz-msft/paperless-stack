#!/bin/bash
set -eu

# dotenv leaves an existing environment variable intact. Export the file's
# contents before Paperless-AI loads /app/data/.env, retaining the image's CMD.
if [ ! -r /app/prompt.txt ] || [ ! -s /app/prompt.txt ]; then
    echo "Paperless-AI: /app/prompt.txt must be readable and nonempty." >&2
    exit 1
fi
SYSTEM_PROMPT="$(tr -d '\r' < /app/prompt.txt)"
if [[ ! "$SYSTEM_PROMPT" =~ [^[:space:]] ]]; then
    echo "Paperless-AI: /app/prompt.txt must contain a prompt." >&2
    exit 1
fi
export SYSTEM_PROMPT
node /app/patch-dashboard.cjs
node /app/sync-prompt.cjs
echo "Paperless-AI: loaded SYSTEM_PROMPT from /app/prompt.txt."
exec "$@"

# Sync accounts for the local sync server: space-separated user:password pairs.
users := env("ANKI_DASHBOARD_DEV_USERS", "dev:pw dev2:pw2")
port := env("ANKI_DASHBOARD_PORT", "8000")
sync_port := env("ANKI_DASHBOARD_SYNC_PORT", "27701")
# Your Anki profile: `dev` serves its media for cards.
anki := env("ANKI_DASHBOARD_ANKI_PROFILE", home_directory() / "Library/Application Support/Anki2/User 1")

# Local sync server + web app on http://localhost:{{port}} (sign in with one of `users`).
dev:
    #!/usr/bin/env bash
    set -euo pipefail
    for port in {{port}} {{sync_port}}; do
      if lsof -iTCP:$port -sTCP:LISTEN >/dev/null 2>&1; then echo "port $port is already in use"; exit 1; fi
    done
    mkdir -p .data
    # A stable key, so sign-ins and stored sync keys survive restarts.
    grep -qs ANKI_DASHBOARD_SECRET_KEY .data/env || echo "ANKI_DASHBOARD_SECRET_KEY=$(uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')" >> .data/env
    set -a; . .data/env; set +a
    i=0; for u in {{users}}; do i=$((i + 1)); export SYNC_USER$i=$u; done
    SYNC_BASE=.data/syncbase SYNC_PORT={{sync_port}} SYNC_HOST=127.0.0.1 uv run -q python -m anki.syncserver &
    [ -n "${ANKI_DASHBOARD_MEDIA_DIR:-}" ] || [ ! -d "{{anki}}/collection.media" ] || export ANKI_DASHBOARD_MEDIA_DIR="{{anki}}/collection.media"
    ANKI_DASHBOARD_PORT={{port}} ANKI_DASHBOARD_SYNC_ENDPOINT=http://127.0.0.1:{{sync_port}}/ ANKI_DASHBOARD_DATA=.data/local uv run -q python -m server &
    trap 'pkill -P $$ 2>/dev/null; kill $(jobs -p) 2>/dev/null' EXIT INT TERM
    wait -n

# Run the tests.
test:
    uv run pytest

# Run the browser tests. Set ANKI_DASHBOARD_CHROMIUM to use your own Chromium (needed on NixOS).
test-browser:
    [ -n "${ANKI_DASHBOARD_CHROMIUM:-}" ] || uv run --group demo playwright install chromium
    ANKI_DASHBOARD_BROWSER_TESTS=1 uv run --group demo pytest tests/test_browser.py

# Re-record docs/demo.gif from seeded demo decks (needs ffmpeg).
demo:
    uv run --group demo playwright install chromium
    uv run --group demo python scripts/demo.py

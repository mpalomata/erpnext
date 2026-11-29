#!/usr/bin/env bash
# Runs inside the bench container: create the bench and test site once.
set -euo pipefail
SITE="${SITE:-test.local}"
FRAPPE_BRANCH="${FRAPPE_BRANCH:-develop}"
BENCH=~/data/frappe-bench
if [ ! -f "$BENCH/apps/frappe/pyproject.toml" ]; then
	rm -rf "$BENCH"
	bench init --frappe-branch "$FRAPPE_BRANCH" --skip-redis-config-generation --python python3.14 "$BENCH"
fi
cd "$BENCH"
bench set-config -g db_host db
bench set-config -g redis_cache redis://redis:6379
bench set-config -g redis_queue redis://redis:6379
bench set-config -g redis_socketio redis://redis:6379
[ "${STAGE:-}" = "init" ] && exit 0

./env/bin/python -m pip install -q -e apps/erpnext 2>/dev/null || uv pip install -q --python env/bin/python -e apps/erpnext
printf "frappe\nerpnext\n" > sites/apps.txt

if [ ! -d "sites/$SITE" ]; then
	bench new-site "$SITE" --db-root-password root --admin-password admin --mariadb-user-host-login-scope='%'
	bench --site "$SITE" install-app erpnext
	bench --site "$SITE" set-config allow_tests true
fi
bench use "$SITE"

#!/usr/bin/env bash
# Run ERPNext tests against this checkout in a throwaway Docker bench (MariaDB + Redis + Frappe).
#
#   scripts/local_test.sh                 # lint, then the client-proposal test suites
#   scripts/local_test.sh <module> ...    # e.g. erpnext.accounts.doctype.investment_transaction.test_investment_transaction
#   scripts/local_test.sh --all           # every ERPNext test (slow: hours)
#   scripts/local_test.sh --serve         # sync code, migrate and serve on http://localhost:8000
#                                         # (Administrator / admin; bookkeeper@ and reviewer@example.com / demo1234)
#   scripts/local_test.sh --down          # stop the containers (add --volumes to wipe the bench and database)
#
# The first run downloads images and builds the bench (~15 minutes). Later runs copy the
# working tree in, migrate, and run the tests. Lint uses the project venv (scripts/setup_venv.sh).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE=(docker compose -p "${COMPOSE_PROJECT:-erpnext-local}" -f "$ROOT/scripts/local/compose.yml")
SITE="${SITE:-test.local}"
VENV="${VENV:-$ROOT/.venv}"

PROPOSAL_MODULES=(
	erpnext.accounts.doctype.investment_transaction.test_investment_transaction
	erpnext.accounts.doctype.month_end_close.test_month_end_close
	erpnext.accounts.doctype.investment_company_settings.test_investment_company_settings
	erpnext.accounts.doctype.journal_import.test_journal_import
	erpnext.regional.philippines.test_philippines
	erpnext.accounts.doctype.accounting_period.test_accounting_period
)

in_bench() { "${COMPOSE[@]}" exec -T bench bash -c "cd ~/data/frappe-bench && $*"; }

lint() {
	if [ ! -x "$VENV/bin/ruff" ]; then
		echo "No venv yet; creating it (scripts/setup_venv.sh)"
		"$ROOT/scripts/setup_venv.sh"
	fi
	echo "== ruff"
	(cd "$ROOT" && "$VENV/bin/ruff" check erpnext/accounts/doctype/investment_* erpnext/accounts/doctype/month_end_close* \
		erpnext/accounts/doctype/journal_import* erpnext/accounts/report/investment_* erpnext/regional/philippines \
		erpnext/regional/doctype/philippines_* erpnext/regional/report/bir_* erpnext/patches/v16_0/setup_philippines_regional.py)
}

up() {
	"${COMPOSE[@]}" up -d
	"${COMPOSE[@]}" exec -T -u root bench bash -c 'chown frappe:frappe /home/frappe/data'
	if ! in_bench "test -f sites/apps.txt && test -d sites/$SITE" 2>/dev/null; then
		echo "== building bench (first run)"
		"${COMPOSE[@]}" cp "$ROOT/scripts/local/bench_setup.sh" bench:/tmp/bench_setup.sh
		# init the bench, copy this checkout into apps/erpnext, then create the site with ERPNext
		"${COMPOSE[@]}" exec -T -e SITE="$SITE" -e STAGE=init bench bash /tmp/bench_setup.sh
		sync_code
		"${COMPOSE[@]}" exec -T -e SITE="$SITE" -e STAGE=site bench bash /tmp/bench_setup.sh
	fi
}

sync_code() {
	"${COMPOSE[@]}" exec -T bench bash -c 'mkdir -p ~/data/frappe-bench/apps/erpnext'
	# Copy the working tree (uncommitted changes included); git history and node_modules stay out.
	(cd "$ROOT" && tar --exclude=.git --exclude=node_modules --exclude=.venv --exclude='*.pptx' -cf - .) |
		"${COMPOSE[@]}" exec -T bench bash -c 'cd ~/data/frappe-bench/apps/erpnext && tar -xf -'
}

migrate() {
	echo "== migrate"
	in_bench "bench --site $SITE migrate" | tr '\r' '\n' | grep -v 'Updating DocTypes' | tail -5
	in_bench "bench --site $SITE clear-cache"
}

run_tests() {
	local failed=0 rc
	for module in "$@"; do
		echo "== $module"
		rc=0
		in_bench "bench --site $SITE run-tests --module $module > /tmp/test.log 2>&1" || rc=$?
		in_bench "tr '\\r' '\\n' < /tmp/test.log" | grep -E '✔|✖|Error:|^Ran |^OK|^FAILED' || true
		if [ "$rc" -ne 0 ]; then
			failed=1
			echo "   full log: docker compose -p ${COMPOSE_PROJECT:-erpnext-local} exec bench cat /tmp/test.log"
		fi
	done
	[ "$failed" -eq 0 ] && echo "== all passed" || echo "== FAILURES above"
	return $failed
}

case "${1:-}" in
	--down)
		shift
		"${COMPOSE[@]}" down "$@"
		;;
	--serve)
		up
		sync_code
		migrate
		# JS dependencies of ERPNext (bench init only installs Frappe's); needed once per bench
		in_bench "test -d apps/erpnext/node_modules || bench setup requirements --node erpnext"
		in_bench "bench build --app erpnext"
		"${COMPOSE[@]}" cp "$ROOT/scripts/local/demo_setup.py" bench:/tmp/demo_setup.py
		in_bench "cd sites && ../env/bin/python /tmp/demo_setup.py"
		echo "== serving http://localhost:${ERPNEXT_PORT:-8000}; Ctrl-C to stop"
		echo "   Administrator / admin (sees everything), bookkeeper@example.com and reviewer@example.com / demo1234"
		# Stop a server or worker left from an earlier run, then start a worker for queued jobs
		# (e.g. the ledger posting of a Period Closing Voucher) and the web server.
		"${COMPOSE[@]}" exec -T bench bash -c "pkill -f '[f]rappe (worker|serve)' ; sleep 1; true"
		"${COMPOSE[@]}" exec -d bench bash -c "cd ~/data/frappe-bench && bench worker > /tmp/worker.log 2>&1"
		"${COMPOSE[@]}" exec -T bench bash -c "cd ~/data/frappe-bench && bench serve --host 0.0.0.0 --port 8000"
		;;
	--all)
		lint
		up
		sync_code
		migrate
		# ERPNext's own tests open trading reports that the investment-company settings disable.
		SETTINGS=erpnext.accounts.doctype.investment_company_settings.investment_company_settings
		in_bench "bench --site $SITE execute $SETTINGS.set_unused_analytics --args '[0]'"
		rc=0
		in_bench "bench --site $SITE run-tests --app erpnext" || rc=$?
		in_bench "bench --site $SITE execute $SETTINGS.set_unused_analytics --args '[1]'"
		exit $rc
		;;
	"")
		lint
		up
		sync_code
		migrate
		run_tests "${PROPOSAL_MODULES[@]}"
		;;
	*)
		up
		sync_code
		migrate
		run_tests "$@"
		;;
esac

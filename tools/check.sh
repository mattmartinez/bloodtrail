#!/bin/bash
# Runs every check a change must pass. The pre-push hook and CI both call it.
#
#	tools/check.sh
#
# Bandage compares with BANDAGE_BASE, or origin/main when that is unset, and fails only on new findings.
set -euo pipefail
cd "$(dirname "$0")/.."
# Git sets these for hooks, and they would point the Bandage clone at this repository.
unset $(git rev-parse --local-env-vars)
export PATH="$HOME/.blood/bin:$PATH"

echo "==> embedded HTML viewer"
python3 tools/embed_viewer.py --check

bandage_rev=2ebdeb69a04d80cc66ac1bede258b6f5dc120fa0
bandage=${XDG_CACHE_HOME:-$HOME/.cache}/blood-tools/bandage-$bandage_rev

if [ ! -x "$bandage" ]; then
	echo "==> build Bandage ${bandage_rev:0:7}"
	src=$(mktemp -d)
	trap 'rm -rf -- "$src"' EXIT
	git -C "$src" init -q
	git -C "$src" fetch -q --depth 1 https://github.com/anveld-dev/bandage.git "$bandage_rev"
	git -C "$src" checkout -q FETCH_HEAD
	(cd "$src" && blood pkg fetch && blood build --release -o "$src/bandage")
	install -D "$src/bandage" "$bandage"
fi

echo "==> blood check"
blood check --all-errors
echo "==> blood test"
blood test
echo "==> blood lint"
findings=$(blood --json lint | jq -r '.findings[] | "\(.def_name): \(.rule): \(.message)"')
if [ -n "$findings" ]; then
	echo "$findings"
	exit 1
fi
echo "ok: lint"
echo "==> bandage audit"
"$bandage" audit --base "${BANDAGE_BASE:-origin/main}" --fail-on warn ${GITHUB_ACTIONS:+--format github}

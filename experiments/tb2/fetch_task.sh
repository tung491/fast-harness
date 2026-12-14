#!/bin/bash
# Fetch one TB2 task (instruction.md, task.toml, tests/) at the pinned commit into experiments/tb2/tasks/<id>/.
set -euo pipefail
ID="$1"; C=2fd12b88aafdd04a52c298e3940bcb189f9766d6
D=/Users/tung491/orca/projects/fast_harness/experiments/tb2/tasks/$ID
mkdir -p "$D"
for f in $(gh api "repos/harbor-framework/terminal-bench-2/git/trees/$C?recursive=1" --jq '.tree[] | select(.type=="blob") | .path' | grep -E "^$ID/(instruction\.md|task\.toml|tests/)"); do
  rel="${f#$ID/}"; mkdir -p "$D/$(dirname "$rel")"
  curl -sfL "https://raw.githubusercontent.com/harbor-framework/terminal-bench-2/$C/$f" -o "$D/$rel"
done
echo "$C" > "$D/tb2_commit.txt"
test -f "$D/instruction.md" && test -f "$D/task.toml" && test -f "$D/tests/test.sh"

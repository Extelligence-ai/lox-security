#!/usr/bin/env bash
# Things that must never be in this repository, and copies that must stay the same. Runs in CI.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)" || exit 1
bad=0
no() { echo "check_tree: $1" >&2; bad=1; }
git ls-files | grep -E '\.(pem|key|p7s|p12|pfx)$|(^|/)\.env$' && no "key or secret files must not be committed"
git grep -nE 'BEGIN [A-Z ]*PRIVATE[ ]KEY' && no "a private key must not be committed"
git grep -nE '/User[s]/[a-z]+[a-z0-9._-]*/' && no "paths of somebody's home folder on a Mac must not be committed"
git ls-files | grep -iE '(^|/)lox(\.py$|/)' && no "nothing may be importable as lox: that name is another project's"
for part in release_proof/owner bagel_addon/addon; do
  for file in LICENSE NOTICE; do cmp "$file" "$part/$file" || no "$part/$file must be a copy of $file"; done
done
exit $bad

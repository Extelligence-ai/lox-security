#!/usr/bin/env bash
# Build the two published packages into a new folder, install each in a clean environment and run its commands.
# Uploads nothing. Usage: build_packages.sh NEW_FOLDER [PYTHON_VERSION]
set -euo pipefail
[ ! -e "$1" ] || { echo "$1 already exists" >&2; exit 1; }
mkdir -p "$1"; out=$(cd "$1" && pwd); python=${2:-3.12}
cd "$(dirname "$0")"
uv build -q --out-dir "$out" .
uv build -q --out-dir "$out" bagel_addon/addon
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
cd "$work" && mkdir lox   # away from the source, so that only the installed package can be found
try() { # expected exit code, then the command
  local want=$1 code=0; shift; "$@" > said 2>&1 || code=$?
  [ "$code" = "$want" ] || { cat said; echo "FAILED: exit $code, expected $want: $*" >&2; exit 1; }
}
for kind in py3-none-any.whl .tar.gz; do
  for name in lox_security lox_bagel; do
    uv venv -q --clear --python "$python" "$name"
    uv pip install -q --python "$name/bin/python" "$out/$name"-*"$kind"
    try 1 "$name/bin/python" -I -c 'import importlib.util as u, sys; sys.exit(u.find_spec("lox") is None)'
  done
  try 0 lox_security/bin/lox-verify --help
  try 0 lox_security/bin/lox-command-watch --help
  try 2 lox_security/bin/lox-command-watch check --dir lox   # nothing is watching there
  try 0 lox_bagel/bin/lox-bagel --lox-dir lox --check
done
ls "$out"
echo "Both packages install and run on Python $python, from the wheel and from the source archive."

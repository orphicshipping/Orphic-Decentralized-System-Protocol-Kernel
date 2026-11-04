#!/bin/sh
# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
# Draft a syscall list. Do not install it.
# Status: BLOCKED until a reviewed allowlist for this CPython build exists.
# Prerequisite: a human review of the traced set. This script never calls seccomp.
set -eu
OUT=${1:-/tmp/odsp-syscall-draft.txt}
if ! command -v strace >/dev/null 2>&1; then
  printf 'BLOCKED strace is not installed\n' >"$OUT"
  echo "BLOCKED strace is not installed" >&2
  exit 0
fi
strace -f -o "$OUT.raw" python3 -c 'print(1)' >/dev/null
# Names only. This is a draft, not a filter.
sed -n 's/^[0-9][0-9]* \([a-zA-Z_][a-zA-Z0-9_]*\)(.*/\1/p' "$OUT.raw" | sort -u >"$OUT"
echo "BLOCKED draft written to $OUT; not applied"

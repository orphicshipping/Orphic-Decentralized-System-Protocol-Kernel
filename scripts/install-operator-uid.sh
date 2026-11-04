#!/bin/sh
# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
# Create a separate operator account on the owner's host.
# This script does not grant the model a shell and does not change pins.
# Status: BLOCKED until the owner runs it on the host that holds the policy.
# Prerequisite: root on that host, and a policy file that the operator uid
# can read and the model uid cannot.
set -eu
OPERATOR_USER="${ODSP_OPERATOR_USER:-odsp-operator}"
POLICY_DIR="${ODSP_POLICY_DIR:-/var/lib/odsp/policy}"
if [ "$(id -u)" -ne 0 ]; then
  echo "BLOCKED separate operator uid: this process is not root on the owner's host (uid $(id -u))." >&2
  echo "Prerequisite: run scripts/install-operator-uid.sh as root on the host that stores the operator policy." >&2
  exit 2
fi
if ! id "$OPERATOR_USER" >/dev/null 2>&1; then
  useradd --system --create-home --shell /usr/sbin/nologin "$OPERATOR_USER"
fi
install -d -o "$OPERATOR_USER" -g "$OPERATOR_USER" -m 0750 "$POLICY_DIR"
echo "operator uid ready: $OPERATOR_USER policy dir $POLICY_DIR"
echo "The model uid must not be a member of this account. Same-uid shell access remains a residual until that split is in force."

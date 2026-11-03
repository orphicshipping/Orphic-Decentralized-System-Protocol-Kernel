#!/bin/sh
# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
# Install the flagged pyproj pin. No PROJ network grids are downloaded here;
# the wheel carries its own proj.db. The kernel refuses any other hash.
set -eu
PREFIX=${ODSP_PYPROJ_PREFIX:-"$HOME/.odsp-pin"}
python3 -m pip install --target "$PREFIX" 'pyproj==3.7.2'
echo "pinned pyproj 3.7.2 at $PREFIX"

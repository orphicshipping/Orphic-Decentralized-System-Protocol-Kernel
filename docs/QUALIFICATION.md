# Qualification

## Baseline

Current `main` after PR #2 and PR #3 merged.

| Merge | SHA |
|---|---|
| PR #3 into main (baseline) | `6b1060757418264df195bd458639c49395ef31df` |
| PR #2 into main | `9b0c9513c382bbfcf308708e8802f719dbd622de` |

Workstreams W1–W9 branch from `6b1060757418264df195bd458639c49395ef31df`. Receipts below name the commit that was actually run.

## Receipts

| Gate | Commit | Command | Result | Timestamp |
|---|---|---|---|---|
| Baseline main | `6b1060757418264df195bd458639c49395ef31df` | PR #2 and PR #3 merged | recorded | 2026-11-03T23:39:00Z |
| W1–W9 unit suite | `7d2b8e29b4665e2d22959f53c34601b7815b1106` | `PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests -t .` | 86 tests, OK, 3.708s | 2026-11-04T00:43:40Z |
| GitHub Actions | pending owner clearance | `.github/workflows/ci.yml` | startup_failure is an account block. The workflow installs pyproj 3.7.2 and psycopg2-binary==2.9.10. No green run is claimed. | 2026-11-04T01:12:00Z |
| C1 stage chain | `5feb04d` | operator stage records | retained records require record_type and operator.decision | 2026-11-04 |
| C2 capability map | `88b457d` | `capabilities_list` | ten families, status taken from the file | 2026-11-04 |
| C3 coordinator | `892355c` | `tests/test_coordinator.py` | SQLite fencing, outbox resume, Postgres behind ODSP_POSTGRES_DSN | 2026-11-04 |
| C4 intake | `38f5a4e` | `tests/test_intake.py` | canonical parse, freshness hold, drift quarantine | 2026-11-04 |
| C5 GaugeLink | `75574c7` | `tests/test_gaugelink.py` | journal and simulator; live device BLOCKED. A local NATS pull client is not production transport, so C5 stays BLOCKED. | 2026-11-04 |
| C6 projection | `ad2cc9c` | `tests/test_projection.py` | example material substitution stays held | 2026-11-04 |
| C7 panel | `bd32ac0` | `tests/test_panel.py` | map, graph, timeline; reviews are not resolved | 2026-11-04 |
| Python 3.12.3 suite | `14e270fb5db34db5a1d6ec41ded662daadadc2a6` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests -t .` | 139 tests, OK, 1 skipped, 4.077s. The skip is Postgres (`BLOCKED ODSP_POSTGRES_DSN is not set; Postgres is not contacted`). Cantera 3.2.0 is installed for this interpreter, so that test ran. | 2026-11-04 |
| Python 3.13.9 suite | `14e270fb5db34db5a1d6ec41ded662daadadc2a6` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin-313 PYTHONPATH=src /opt/python3.13/bin/python3.13 -W error::ResourceWarning -m unittest discover -s tests -t .` | 139 tests, OK, 2 skipped, 6.921s. Skips: Postgres (`BLOCKED ODSP_POSTGRES_DSN is not set; Postgres is not contacted`), and Cantera (`BLOCKED cantera==3.2.0 is not installed`). | 2026-11-04 |
| Invariants and provenance graph, Python 3.12.3 | `e11010446b023148da0d9eab9848bb17376fa423` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests -t .` | 165 tests, OK, 2 skipped, 4.422s. Skips: Postgres (`BLOCKED ODSP_POSTGRES_DSN is not set; Postgres is not contacted`), and nats-server (`BLOCKED nats-server release binary is not present. This is not production transport. C5 stays blocked.`). | 2026-11-04 |
| Invariants and provenance graph, Python 3.13.9 | `e11010446b023148da0d9eab9848bb17376fa423` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin-313 PYTHONPATH=src /opt/python3.13/bin/python3.13 -W error::ResourceWarning -m unittest discover -s tests -t .` | 165 tests, OK, 2 skipped, 7.207s. Same two skips. Cantera 3.2.0 is installed, so that test ran. Pre-existing unclosed sqlite warnings from operator commands still print. | 2026-11-04 |
| Invariants and provenance graph, Python 3.12.3 | `97dbb5611e0d6f88303b51b05ff3fb771e3b0ac1` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests -t .` | 167 tests, OK, 2 skipped, 4.190s. Skips: Postgres (`BLOCKED ODSP_POSTGRES_DSN is not set; Postgres is not contacted`), and nats-server (`BLOCKED nats-server release binary is not present. This is not production transport. C5 stays blocked.`). | 2026-11-04 |
| Invariants and provenance graph, Python 3.13.9 | `97dbb5611e0d6f88303b51b05ff3fb771e3b0ac1` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin-313 PYTHONPATH=src /opt/python3.13/bin/python3.13 -W error::ResourceWarning -m unittest discover -s tests -t .` | 167 tests, OK, 2 skipped, 7.030s. Same two skips. Cantera 3.2.0 is installed, so that test ran. Unclosed sqlite warnings stayed at the pre-existing 15. | 2026-11-04 |
| Release envelope, Python 3.12.3 | `02a920e32518b1e647ea16c5610f2fbb52f0a873` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests -t .` | 161 tests, OK, 2 skipped, 4.122s. Skips: Postgres (`BLOCKED ODSP_POSTGRES_DSN is not set; Postgres is not contacted`), and nats-server (`BLOCKED nats-server release binary is not present. This is not production transport. C5 stays blocked.`). | 2026-11-04 |
| Release envelope, Python 3.13.9 | `02a920e32518b1e647ea16c5610f2fbb52f0a873` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin-313 PYTHONPATH=src /opt/python3.13/bin/python3.13 -W error::ResourceWarning -m unittest discover -s tests -t .` | 161 tests, OK, 2 skipped, 7.186s. Same two skips. Cantera 3.2.0 is installed, so that test ran. Pre-existing unclosed sqlite warnings from operator commands still print. The sqlite-close follow-up is not in this stack. | 2026-11-04 |
| Release stamps and supersede, Python 3.12.3 | `dd31d1738eb8918e1648a87e61019b96224994af` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests -t .` | 164 tests, OK, 2 skipped, 4.467s. Same two skips: Postgres DSN unset, and nats-server binary absent. | 2026-11-04 |
| Release stamps and supersede, Python 3.13.9 | `dd31d1738eb8918e1648a87e61019b96224994af` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin-313 PYTHONPATH=src /opt/python3.13/bin/python3.13 -W error::ResourceWarning -m unittest discover -s tests -t .` | 164 tests, OK, 2 skipped, 7.176s. Same two skips. Cantera 3.2.0 is installed, so that test ran. Pre-existing unclosed sqlite warnings from operator commands still print. | 2026-11-04 |
| Release joins, Python 3.12.3 | `dbc6f58301c1f856c0ef1600f7f0002c065b8ede` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests -t .` | 165 tests, OK, 2 skipped, 4.550s. Same two skips: Postgres DSN unset, and nats-server binary absent. | 2026-11-04 |
| Release joins, Python 3.13.9 | `dbc6f58301c1f856c0ef1600f7f0002c065b8ede` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin-313 PYTHONPATH=src /opt/python3.13/bin/python3.13 -W error::ResourceWarning -m unittest discover -s tests -t .` | 165 tests, OK, 2 skipped, 7.833s. Same two skips. Cantera 3.2.0 is installed, so that test ran. Pre-existing unclosed sqlite warnings from operator commands still print. | 2026-11-04 |

## Qualified capabilities

These rows cite a local numeric receipt. They are not a green GitHub Actions run.

- `geo.radiometry` — Planck 10 µm / 300 K reference 9.924033330070701 in `tests/test_w3_ports.py`.
- `materials.thermochemical_benchmark` — `tests/test_w5_ports.py` on `tests/fixtures/pilot/materials-thermochemistry.json`.
- `math.covariance_propagation` — `tests.test_e2e.EndToEndTest.test_inspect_plan_admit_run_retain_compare_review` at `3ff6fda`. Identity trace of station A is 0.875. `scale_half` trace is 0.21875. The compare delta is -0.65625.

`geo.crs_reproject`, `materials.cantera_import`, and `materials.julia_import` are IMPLEMENTED-LOCAL. The unit workflow installs the pyproj pin, and the imports were observed on this machine. There is no green CI receipt.

`logistics.operational_records` is IMPLEMENTED-LOCAL. `tests.test_logistics_records.LogisticsRecordsTest.test_a_fixture_catalog_stays_synthetic_and_does_not_execute` uses an inline copy of the pilot catalog fixture and counts 2 definitions. `authorizes_execution` is false. The adapter contract commit is `217a09016116123a5be95544b870e990c895e142` from `src/ciw/logistics_profile.py` at `34361b98`. No live endpoint is opened.

`firm.release` is IMPLEMENTED-LOCAL. The manifest references that fixture result as the observation envelope and records unresolved uncertainty. `authorizes_equipment` is false.

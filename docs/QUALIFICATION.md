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
| Postgres fail-closed and clean wheel, Python 3.12.3 | `7c7463193fa62e6008eb08fe5690f7e21d165b5b` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests -t .` | 154 tests, OK, 2 skipped, 4.365s. Skips: Postgres (`BLOCKED ODSP_POSTGRES_DSN is not set; Postgres is not contacted`), and nats-server (`BLOCKED nats-server release binary is not present. This is not production transport. C5 stays blocked.`). A separate 3.13 virtualenv installed the built wheel and `scripts/wheel_smoke.py` printed `odsp wheel smoke ok`. | 2026-11-04 |
| Postgres fail-closed and clean wheel, Python 3.13.9 | `7c7463193fa62e6008eb08fe5690f7e21d165b5b` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin-313 PYTHONPATH=src /opt/python3.13/bin/python3.13 -W error::ResourceWarning -m unittest discover -s tests -t .` | 154 tests, OK, 2 skipped, 7.583s. Same two skips. Cantera 3.2.0 is installed, so that test ran. Pre-existing unclosed sqlite warnings from operator commands still print. | 2026-11-04 |
| Postgres fail-closed and clean wheel, Python 3.12.3 | `f345f21449cb6af3d8d7cda19f72ecf266f004ab` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests -t .` | 156 tests, OK, 2 skipped, 4.387s. Skips: Postgres (`BLOCKED ODSP_POSTGRES_DSN is not set; Postgres is not contacted`), and nats-server (`BLOCKED nats-server release binary is not present. This is not production transport. C5 stays blocked.`). The suite runs `scripts/wheel_smoke.py`, which printed `odsp wheel smoke ok` and imports the coordinator service. | 2026-11-04 |
| Postgres fail-closed and clean wheel, Python 3.13.9 | `f345f21449cb6af3d8d7cda19f72ecf266f004ab` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin-313 PYTHONPATH=src /opt/python3.13/bin/python3.13 -W error::ResourceWarning -m unittest discover -s tests -t .` | 156 tests, OK, 2 skipped, 7.206s. Same two skips. Cantera 3.2.0 is installed, so that test ran. Unclosed sqlite warnings stayed at the pre-existing 15. | 2026-11-04 |
| Postgres fail-closed and clean wheel, Python 3.12.3 | `4d314fccd94289852212ccecdea3f932765d50dc` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests -t .` | 156 tests, OK, 2 skipped, 4.383s. Same two skips. Commands are checked per job. | 2026-11-04 |
| Postgres fail-closed and clean wheel, Python 3.13.9 | `4d314fccd94289852212ccecdea3f932765d50dc` | `ODSP_PYPROJ_PREFIX=$HOME/.odsp-pin-313 PYTHONPATH=src /opt/python3.13/bin/python3.13 -W error::ResourceWarning -m unittest discover -s tests -t .` | 156 tests, OK, 2 skipped, 7.341s. Same two skips. Cantera 3.2.0 ran. Unclosed sqlite warnings stayed at 15. | 2026-11-04 |

## Qualified capabilities

These rows cite a local numeric receipt. They are not a green GitHub Actions run.

- `geo.radiometry` — Planck 10 µm / 300 K reference 9.924033330070701 in `tests/test_w3_ports.py`.
- `materials.thermochemical_benchmark` — `tests/test_w5_ports.py` on `tests/fixtures/pilot/materials-thermochemistry.json`.
- `math.covariance_propagation` — `tests.test_e2e.EndToEndTest.test_inspect_plan_admit_run_retain_compare_review` at `3ff6fda`. Identity trace of station A is 0.875. `scale_half` trace is 0.21875. The compare delta is -0.65625.

`geo.crs_reproject`, `materials.cantera_import`, and `materials.julia_import` are IMPLEMENTED-LOCAL. The unit workflow installs the pyproj pin, and the imports were observed on this machine. There is no green CI receipt.

`logistics.operational_records` is IMPLEMENTED-LOCAL. `tests.test_logistics_records.LogisticsRecordsTest.test_a_fixture_catalog_stays_synthetic_and_does_not_execute` uses an inline copy of the pilot catalog fixture and counts 2 definitions. `authorizes_execution` is false. The adapter contract commit is `217a09016116123a5be95544b870e990c895e142` from `src/ciw/logistics_profile.py` at `34361b98`. No live endpoint is opened.

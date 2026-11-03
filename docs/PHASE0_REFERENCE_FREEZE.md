# Phase 0 — reference freeze

Status: **PARTIAL**. The verified mirror of HEAD `34361b982537e1d9b9cbf7aad5ed9b99cff3887f` has been read. Tagging that SHA is still an owner step. Imagery, physical calibration, and LiDAR are not in this slice.

Pilot commit SHA: 34361b982537e1d9b9cbf7aad5ed9b99cff3887f

## How the SHA was read

The source is a verified mirror of `orphicsystems/Orphic-Decentralized-System-Pilot` at that SHA, read 2026-11-03 through the GitHub API. It is not a clone made by this workspace. Nothing was pushed, branched, or tagged on the pilot. Tag name still proposed for the owner: `odsp-pilot-extract`.

The pilot was first requested as `https://github.com/orphicsystems/Orphic-Decentralized-Systems-Protocol` and later renamed. Earlier unauthenticated reads of both URLs returned not-found. Those attempts did not invent a SHA. The mirror supersedes them.

On 2026-11-03 this workspace observed:

- Unauthenticated `GET` of the pilot URL returned HTTP 404.
- `git clone` and `git ls-remote` of that URL returned `repository not found`.
- `gh repo view orphicsystems/Orphic-Decentralized-Systems-Protocol` returned `Could not resolve to a Repository`.
- The renamed URL returned `repository not found` to `git ls-remote` and `gh repo view` on that earlier attempt. The later verified mirror is what the inventory below uses.
- The GitHub installation credential that can read this target repository also received HTTP 404 for the original pilot URL. The same credential can read `orphicsystems/Orphic-Decentralized-System-Protocol-1`.
- The organization page `https://github.com/orphicsystems` returned HTTP 200. That does not identify a commit.
- The target repository was not a copy of the pilot. Its `main` at the time of this attempt was `68bc2f6ef9c05cc8b682b60958d81281f711c4fb` (`Initial commit`), containing only a one-line README.
- No file named `principal_mcp.py` or `MCP_MODEL.md` was present on disk. A cancelled earlier run on another VM did not push a branch and did not record a pilot SHA either.

Prerequisite for closing Phase 0: read access to the pilot repository, followed by an owner tag of the revision that should be extracted. Do not invent a SHA to fill the line above.

## Inventory taken from the owner brief

The extraction map classifies 798 `src/` files: 17 KEEP, 33 ADAPT, 128 REFERENCE, 620 DROP/DEFER. `pilot_commit` in `src/odsp/pins.json` is the mirror SHA. Instrument `source_sha256` values are still hashes of this repository's files. `physical.covariance_propagate@1.0.1` / `scale_half` is not a pilot calibration.

### Kept, adapted, or dropped for this service

| Pilot path | Class | What this service did |
|---|---|---|
| `src/ciw/core/identities.py` | KEEP | Same canonical JSON rules (`sort_keys`, `separators`, `allow_nan=False`). Full `sha256:` of the canonical bytes. Event-kind set was not copied. |
| `src/ciw/core/covariance.py` | KEEP | Not copied as `covariance-artifact.v1`. Our captures store a 3×3 matrix on the observation. See divergences. |
| `src/ciw/core/records.py` | KEEP | Not copied as `run.v1`. Our result envelopes are content-addressed instrument results. |
| `src/ciw/retention.py` | ADAPT | Content-addressed blobs, no `release()`, no `$TMPDIR` root, `O_NOFOLLOW` without a zero fallback. |
| `src/ciw/audit_chain.py` | KEEP | Append-only SQLite plus JSONL. Not the pilot hash chain. |
| `src/ciw/principal_policy.py` | ADAPT | Principal bound at launch. `plan.admit` is operator-only and cannot mix with model grants. |
| `src/ciw/services.py` | ADAPT | Nested pin and identity fields are refused. The pilot `admit` checks only the top level. |
| `src/ciw/control_gateway.py` | ADAPT | Closed tool names. One refusal object. `plan_admit` is not an MCP tool. |
| `src/ciw/mcp_server.py` | KEEP | Newline-delimited stdio. Test client is `mcp==2.3.0`. |
| `src/net_geomatics/gis.py` | KEEP | `odsp.wgs84_enu` ports `_ecef` / `coordinates_enu` and the test vectors. Raster ops were not ported. |
| `src/ciw/spatial_records.py` | ADAPT | `local_frame_pipeline` is the pilot PROJ string. `uncertainty: not_propagated` was not copied. |
| `src/ciw/spatial_requests.py` | ADAPT | `_crs` is documented below. GNSS captures use a closed EPSG enum instead of `definition_ref`. |
| `src/ciw/polyglot_uncertainty.py` | ADAPT | `odsp.reference_check.jacobian_check` is the rational J C Jᵀ test. Native interop was not ported. |
| `src/ciw/fluid_experiment_statistics.py` | ADAPT | `chi_square_survival` and `critical_value` (lines 30–57) run inside `geo.control_reconcile`. Mahalanobis `compute` was not ported. |
| `src/ciw/adapters/gte_records.py` | REFERENCE | Held projection: status `held`, `reconciled_points_m` null. GTE correction limits were not copied. |
| `src/ciw/correction_journal.py` | ADAPT | Review resolve is the operator principal. Reviewer names are not caller-declared strings. |
| `src/ciw/adapters/subprocess.py` | ADAPT | Companion env is an allow-list, not a copy of `os.environ`. |
| `src/net_geomatics/earth_observation.py`, `radiometry.py`, `src/ciw/rs_operations.py` | ADAPT | Not this slice. |
| `src/ciw/calibration_inspection.py`, `calibration_status.py` | KEEP | Not this slice. Physical calibration stays later. |
| GNSS/RTK, LiDAR, cycle assessment | gap | No `src/` implementation in the pilot. Not invented here beyond the already-declared `geo.gnss_rtk` capture, which the map says must be written new. |

## Divergences (ours is stricter, or the pilot asset does not exist)

- **Canonical digest.** Pilot `evidence_id` hashes only `instrument, metadata, time_s, channels`. Ours hashes the full canonical record.
- **Retention ids.** Pilot ids are `sha256(envelope including owner and sequence)[:32]` and `release()` deletes them. Ours are full-content `sha256:` and are write-once.
- **Refusal envelope.** The pilot has three shapes (`error.code`, domain-read `reason`, exception text). Ours is one object: `final`, `code`, `message`. `artifact_id` is optional in the checked schema so a later field cannot repeat pilot C06.
- **plan.admit.** The pilot gates it with an `ncp://plans/` grant for any principal. Ours removes it from MCP and rejects a policy that also holds a model grant. Same-uid use of the operator CLI remains.
- **Run failure.** The pilot maps a non-ok non-readOnly call to `outcome_unknown`. Ours keeps the specific final code.
- **CRS declaration.** `spatial_requests._crs` requires `definition_ref` and `datum_ref` content ids. The mirror has no retained CRS-definition corpus, so GNSS captures allow only `EPSG:4326` and `EPSG:3857`.
- **Reprojection.** The pilot PROJ pipeline is local ENU and records uncertainty as unavailable. Ours keeps EPSG:4326 to EPSG:3857 because the map says no CRS-to-CRS covariance source exists. The Web Mercator scale is cross-checked with the rational congruence test. ENU is a separate reference port of `gis.py`, checked against the pilot vectors and pyproj 3.7.2.
- **Hold.** `gte_records` marks a result `eligible` when no correction limit fires, and then copies projected points into `reconciled_points_m`. Ours always stays `held` with `reconciled_points_m` null until the operator resolves the review. The reviewer is the operator principal, not a declared name.
- **Covariance artifact.** `covariance-artifact.v1` (quantity ids, basis, provenance) is not our capture schema. Station and ENU matrices stay on the observation.
- **numpy.** The pilot pins numpy 2.4.3. This kernel does not import it. The chi-square and ENU ports are the pilot math without NumPy.

## Gaps recorded, not filled

- No GNSS/RTK implementation. `spatial_records.py:140` says the demo run is not GNSS data.
- No LiDAR module under `src/`. `pdal` is listed as planned.
- No cycle-assessment module was identified.
- The GSC local-frame worker revision is caller-supplied. It is not pinned here.
- Imagery and RS (`rs_operations`, provider pin `056dd42cce3131d772273aa41ad232e79ac3e729`) are not in this slice.

| Brief item | Internal disposition |
|---|---|
| PrincipalPolicy + single MCP facade. Principal bound at launch. | Kept. `Policy` plus `Facade.call`. Model arguments cannot change principal, grants, paths, endpoints, or policy. |
| Evidence retention: sessions, envelopes, digests. One internal namespace. | Kept in reduced form. Content-addressed blobs, receipts, SQLite index. Multi-tenant onboarding dropped. |
| Computation runner, pinned subprocesses, refusal and hold. | Kept. Pinned instruments run only inside a scrubbed user/mount/pid/net namespace. |
| MCP contract reduced to the closed tool list in the brief. | Kept under those names. Pilot `ncp_*` names were not readable and were not copied. Admission is an operator command, not a model tool. |
| Domain read / ODRP geographic and metrology inspection. | PARTIAL. `odsp.geographic_capture.v1` / `geo.metrology` and `odsp.gnss_rtk_capture.v1` / `geo.gnss_rtk` are internal shapes. Pilot GIS files were not readable, so these were not reconciled against them. No live map service. |
| Covariance / calibration record shapes. | PARTIAL. The internal propagation and the GNSS ENU covariance are not a pilot calibration. Pilot covariance files were not readable. |
| Live ROS / OPC UA / MQTT intake | Dropped. |
| Device Gateway actuation | Dropped. |
| Domain H hosted collection | Deferred. |
| Distributed coordinator | Dropped. |
| Native SP1 | Dropped. |
| Public ODRP | Dropped. |
| Server-side skill or workflow runner | Dropped. There is no general runner. |
| Operate-mode paths | Dropped. |
| Cloudflare Access stream | Designed in `docs/ARCHITECTURE.md` and stubbed in `src/odsp/transport_stub.py`. Not wired. |

## Licence

The extraction map records the pilot `LICENSE` as AGPL-3.0-or-later. This repository already ships that text. New source files carry `SPDX-License-Identifier: AGPL-3.0-or-later` and `Copyright (C) 2026 Orphic Systems`. The pilot licence file was not copied byte for byte.

## Owner step

Tag `odsp-pilot-extract` at `34361b982537e1d9b9cbf7aad5ed9b99cff3887f`. That tag is still an owner action. `pilot_commit` already records the SHA from the verified mirror.

FLAGGED: `physical.covariance_propagate@1.0.1` covers `canonical.py`. Propagation is unchanged. `geo.crs_reproject` now pins pyproj 3.7.2 / PROJ 9.5.1, the wheel `spatial_records.py` requires. The previous internal pin was 3.8.0 / PROJ 9.8.1.

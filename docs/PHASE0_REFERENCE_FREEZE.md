# Phase 0 — reference freeze

Status: **PARTIAL**. The inventory below is recorded. Reading a pilot revision is **BLOCKED**.

Pilot commit SHA: not observed

## What was attempted

The pilot corpus was first requested as `https://github.com/orphicsystems/Orphic-Decentralized-Systems-Protocol`.
It was later renamed to `https://github.com/orphicsystems/Orphic-Decentralized-System-Pilot`.
This environment did not receive a copy of either URL, and neither was modified. No branch, tag, or pull request was created there. Tagging that repository is an owner action. Proposed tag name, once a SHA can be read: `odsp-pilot-extract`. Pilot commit SHA: not observed.

On 2026-11-03 this workspace observed:

- Unauthenticated `GET` of the pilot URL returned HTTP 404.
- `git clone` and `git ls-remote` of that URL returned `repository not found`.
- `gh repo view orphicsystems/Orphic-Decentralized-Systems-Protocol` returned `Could not resolve to a Repository`.
- The renamed URL returned `repository not found` to `git ls-remote` and `gh repo view` as well. Pilot file paths (instruments, session envelopes, digests, covariance or calibration records, ODRP/GIS/metrology, `MCP_MODEL.md`, `ncp_*` tools, principal policy) were not observed.
- The GitHub installation credential that can read this target repository also received HTTP 404 for the original pilot URL. The same credential can read `orphicsystems/Orphic-Decentralized-System-Protocol-1`.
- The organization page `https://github.com/orphicsystems` returned HTTP 200. That does not identify a commit.
- The target repository was not a copy of the pilot. Its `main` at the time of this attempt was `68bc2f6ef9c05cc8b682b60958d81281f711c4fb` (`Initial commit`), containing only a one-line README.
- No file named `principal_mcp.py` or `MCP_MODEL.md` was present on disk. A cancelled earlier run on another VM did not push a branch and did not record a pilot SHA either.

Prerequisite for closing Phase 0: read access to the pilot repository, followed by an owner tag of the revision that should be extracted. Do not invent a SHA to fill the line above.

## Inventory taken from the owner brief

The brief is the authority for what this internal service keeps. None of the rows below were confirmed against pilot source, because that source was not readable. Instrument versions in `src/odsp/pins.json` are internal pins (`pilot_commit` is JSON `null`). They are not checksums extracted from the pilot, and `physical.covariance_propagate@1.0.1` / model `scale_half` is not a pilot calibration.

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

The brief names AGPL-3.0-or-later. No pilot `LICENSE` or `NOTICE` file was readable, so none was copied. `LICENSE` in this repository is the GNU AGPL-3.0 text. New source files carry `SPDX-License-Identifier: AGPL-3.0-or-later` and `Copyright (C) 2026 Orphic Systems`.

## Owner step

Tag the pilot revision this service should track, grant this repository's readers access to that tag, and then reconcile `src/odsp/pins.json` against the real instrument bytes. Until that happens, treat every pin here as internal.

FLAGGED: `physical.covariance_propagate` is now `@1.0.1`. The propagation was not changed. The companion copies `src/odsp/canonical.py` into the sandbox, and `src/odsp/pins.json` hashes that file as well as the instrument. This is not a pilot pin and not a calibration change.

# Internal ODSP

Models inside the firm are the only clients. They reach a principal-bound MCP facade. The facade is the only admission point. The model can read, propose a plan, run a held computation, or request human review. It does not write canonical evidence, admit an observation, or receive equipment or data-source authority.

```
model process
  -> MCP stdio (operator-launched) or a future private stream
  -> Facade.call   principal, grants, and policy are already bound
  -> evidence store (immutable blobs) + audit journal
  -> pinned instrument in a scrubbed companion namespace
```

## Bound principal

`scripts/odsp-launch POLICY EVIDENCE_ROOT` starts the facade with `env -i`. The policy file is `odsp.launch_policy.v1`. It names `principal_id`, `operator_id`, a subset of the closed grants, and a subset of the pinned instruments. A grant that is not on the closed surface, including any write grant, prevents the process from starting.

Tool arguments are screened before the grant check. A path, endpoint, `agent_id`, `owner`, `principal_id`, or grant field is a final refusal. The facade never reads those fields as authority.

## Evidence

Operator command `python -m odsp.operator retain` validates a geographic metrology capture and stores canonical JSON at a path derived from its sha256. The model supplies only that digest. Receipts record the operator id from the launch policy.

Results of an admitted run are stored the same way, bound to the principal that created the plan. Another principal with read grants can see host observations and cannot see those results.

Blobs are write-once. Admissions, runs, refusals, and reviews are appended to SQLite and to `journal/audit.jsonl`. Review state lives in the journal. Resolving a review is an operator command, not an MCP tool.

## The one capture and the one instrument

Capture `odsp.geographic_capture.v1`, type `geo.metrology`: source identity, EPSG code, UTC epoch, and up to 32 stations with a 3-vector mean (metres) and a symmetric 3×3 covariance (metres squared).

Instrument `physical.covariance_propagate@1.0.1` binds exactly one such capture. The plan selects `identity` (H = I) or `scale_half` (H = 0.5 I). The companion returns y = H x and P' = H P Hᵀ. The kernel retains that result. It does not recompute the propagation in-process and stamp a pass. `scale_half` is an internal verification model. It is not a pilot calibration. See `docs/PHASE0_REFERENCE_FREEZE.md`.

Capture `odsp.gnss_rtk_capture.v1`, type `geo.gnss_rtk`: source identity, subject class (`place`, `asset`, `infrastructure`, or `imagery`), CRS `EPSG:4326` or `EPSG:3857`, UTC epoch, and up to 32 points with a 3-vector, a fix quality, and a symmetric 3×3 ENU covariance. A person-identifying subject field or a subject class outside that set is `person_subject_forbidden`.

Instrument `geo.crs_reproject@1.0.0` reprojects one `EPSG:4326` capture to `EPSG:3857` with pinned pyproj 3.7.2 / PROJ 9.5.1 and `PROJ_NETWORK=OFF`. That is the pyproj version `spatial_records.py` requires. Horizontal covariance is scaled by sec(latitude). The rational J C Jᵀ check from `polyglot_uncertainty.reference_check` cross-checks that scale. A pipeline that names a grid is `grid_forbidden`. The coordinate check is the published PROJ webmerc example: longitude 2, latitude 49 maps to easting 222638.98 m and northing 6274861.39 m. The pilot's own PROJ string is local ENU (`spatial_records.pipeline`), ported in `odsp.wgs84_enu` and checked against `tests/test_geomatics_gis.py`. It is not this instrument, because the pilot has no CRS-to-CRS covariance source.

Instrument `geo.control_reconcile@1.0.1` binds a survey capture and a control capture, both `EPSG:3857`. It reports horizontal residuals and a chi-square statistic with 2 degrees of freedom. The critical value is `critical_value(0.05, 2)` from `fluid_experiment_statistics.py` lines 30–57, which rounds to the NIST/SEMATECH table entry 5.991. The result is `held` and `reconciled_points_m` is null until an operator resolves the review. That is stricter than the pilot `gte_records` eligible path. No pilot GNSS residual vector exists.

A plan is refused unless every input is a retained capture of the instrument's type and the instrument is in the launch policy. `compare` reads covariance-propagation results only.

## Closed MCP tools

`capabilities_list`, `evidence_list`, `evidence_get`, `capture_inspect`, `artifact_read`, `observe`, `plan_create`, `run_submit`, `run_get`, `compare`, `review_request`, `review_status`.

`plan_admit` is not on this surface. Admission is `python -m odsp.operator admit`. The policy loader rejects any policy that grants `plan.admit` together with `plan.create` or any other model grant, so a model-facing policy cannot also be an admission policy. `admit` still requires the exact digest and a principal other than the one that created the plan (`self_admission_forbidden` otherwise). `deploy/example-launch-policy.json` does not grant `plan.admit`. `deploy/example-operator-policy.json` grants only `plan.admit`. `run_submit` runs only an admitted plan, and only for the principal that created it.

This split is not fully fixed. A process with the same uid that can read the operator policy can launch `odsp.operator admit` on the same evidence root and admit a plan it created under another policy file. The kernel does not have a uid boundary between the model and the operator. That residual is the same-uid shell.

An attempt key is claimed with one atomic insert before the instrument starts. The claim records the owner's pid and the boot-relative start time from `/proc/<pid>/stat`. Concurrent callers with that key wait and then replay the single execution. A lost insert (`IntegrityError`) is the same replay, not a second execution. A plan may have at most 8 distinct attempt keys. A live owner is never taken over, however long the run has been claimed. A dead owner (pid gone, or the same pid with a different start time) is taken over. A claim that has no owner identity is taken over only after `CLAIM_TTL_SECONDS`, which is twice the probe-plus-instrument wall-clock ceiling plus margin. The 5 CPU-second rlimit does not bound wall time. Repeating `admit` for the same digest is one admission row.

Stdio is newline-delimited JSON-RPC: one JSON object per line, no embedded newlines, no `Content-Length` framing. The exchange tested in `tests/test_review_fixes.py` negotiates protocol version `2025-06-18`. A bad line, a non-object, a batch, excessive nesting, or non-object `params` returns a JSON-RPC error and the server keeps reading. An incoming response (an id and no method) gets no reply. `tests/test_mcp.py` also drives the same server with the official `mcp` Python SDK 2.3.0 stdio client (`requirements-test.txt`, test-only). That client is newline-delimited. It is not a kernel dependency.

`compare` reads two retained results and reports per-station covariance traces under the host policy `covariance_trace`. The model does not supply the comparison expression.

`review_request` returns a held receipt (`model_writable: false`). `review_status` reads it.

Refusal codes. Every code in the first table is final: the model must not treat it as a retryable transport error. `store_busy` is the exception and is listed separately.

| Code | When |
|---|---|
| `missing_grant` | Bound principal lacks the tool grant or the instrument. |
| `digest_mismatch` | Admit digest, claimed capture digest, blob, or receipt does not match. |
| `unadmitted_plan` | `run_submit` before admission. |
| `model_supplied_path` | A path or `..` segment in any argument. |
| `model_supplied_endpoint` | A `://` value or an endpoint field. |
| `write_forbidden` | A tool that would write evidence or resolve a review. |
| `actuation_forbidden` | Shell, skill, workflow, or equipment actuation. |
| `untrusted_identity_field` | `agent_id`, `owner`, `principal_id`, or `grants` in the arguments. |
| `isolation_unavailable` | The companion namespace cannot be shown, including a helper or mount failure. Nothing is retained and the attempt key is not consumed. |
| `self_admission_forbidden` | The principal that created the plan called `odsp.operator admit`. |
| `person_subject_forbidden` | A person-identifying subject field, or a subject class outside place, asset, infrastructure, and imagery. |
| `grid_forbidden` | The reprojection pipeline names a grid. Grids are not downloaded. |
| `journal_unavailable` | The audit journal could not be written. The instrument is not started, or a result already computed is not retained. |
| `outcome_unknown` | The instrument was dispatched and the outcome was not retained. Final. A busy store on the pre-retain audit takes this path. The attempt stays held and the same key does not run the instrument again. |
| `attempt_limit` | The plan already has 8 distinct attempt keys. |
| `internal_error` | An unexpected exception. It is audited as its type name. The model does not receive a traceback. |
| `release_unsealed` | Attest or activate names a digest that is not a sealed release for that scope. |
| `release_already_sealed` | The manifest digest is already sealed. The operator command exits 2 and writes no audit row. |
| `release_grade` | A grade skips a step, or activation asks for a grade the digest does not hold. |
| `release_evidence` | A member or a grade cites a digest that is not retained, or independent verification has no verification record from that principal. |
| `release_verifier` | The sealing principal attests `independently_verified`. |

Retryable refusal:

| Code | When |
|---|---|
| `store_busy` | The SQLite primary code is `SQLITE_BUSY` (5) or `SQLITE_LOCKED` (6), including extended codes such as 261, 262, 517, 518, and 773. Not final. The caller may retry only when nothing has executed yet. The transaction is rolled back, so no partial write and no audit row of that write are kept. The refusal itself is not audited while the lock is still held, because the journal row cannot be written at that moment. This path does not retry the journal write after the lock clears, so the row is still absent once the lock is released. A classified busy error raised when the lock is not held is audited. A busy store after `run_submit` has already run the instrument is `outcome_unknown`, not `store_busy`. |

## Companion isolation

Every `run_submit` writes an audit intent, claims the attempt, then runs a probe in a new user, mount, pid, and net namespace. The probe must be uid 0 inside that user namespace, pid 1, see only `lo`, fail to create a file under `/usr`, show `CapEff` and `CapBnd` clear, have `NoNewPrivs` set, and fail to see host canary paths. Canaries live under a mode `0700` directory in the evidence root and use random names. A second companion then runs the instrument. `unshare --kill-child` plus killing the process group is what a timeout uses, so the child does not stay behind. The companion `pivot_root`s into a minimal read-only root: the running `pythonX.Y` (from `sys.version_info`), its standard library, and the loader and libraries those need (`libc`, `libm`, `libz`, `libexpat`, `libcrypto`). Missing interpreter paths fail closed. It does not mount the rest of `/usr`, the evidence store, the home directory, or the repository. The job is a copy of the retained capture. Resource limits are 5 CPU seconds, 512 MiB address space, 16 MiB file size, and 16 processes. A second audit record is written before the result blob is published. If that pre-retain audit finds the store busy, the result is not retained, the attempt stays held, and the model receives final `outcome_unknown`. The claim is not released. `store_busy` is returned only when the busy error happens before the instrument runs. If either audit write fails for another reason, the result is not retained.

Helper and mount failures are `isolation_unavailable` even when the requested entrypoint is the instrument. Only an instrument result marked `origin: instrument` is a worker failure.

If pivot, capability drop, or the minimal root cannot be built, the run is refused. There is no in-process fallback.

Seccomp is not applied. It is BLOCKED on a reviewed syscall allowlist for this CPython build. A guessed filter would either break the instrument or look tighter than it is. No new package is added for it.

This boundary is a user namespace and a pivot_root, not a VM. The interpreter and the standard library are still the host's files, mounted read-only.

## Stream transport (stubbed)

Stdio is the only transport that starts. A private stream would work as follows, and is not implemented:

1. The edge authenticates the connection (Cloudflare Access or an equivalent). The model process does not hold a service token.
2. The host reads the authenticated subject.
3. A host-owned table maps that subject to one launch policy and one evidence root. The subject string is not itself a principal, and it is not taken from the model's tool arguments.
4. The host starts the same facade the stdio launcher starts.

`odsp.transport_stub.serve_private_stream` refuses with `stream_transport_not_enabled`. It does not listen and does not verify a JWT. Do not deploy this mapping until the owner approves the subject table.

## Operator commands

```sh
python3 -m odsp.operator retain --policy deploy/example-launch-policy.json \
  --evidence-root /var/odsp/evidence --payload capture.json
python3 -m odsp.operator admit --policy deploy/example-operator-policy.json \
  --evidence-root /var/odsp/evidence --plan-id sha256:... --digest sha256:...
python3 -m odsp.operator review-resolve --policy POLICY --evidence-root ROOT \
  --review-id sha256:... --outcome accepted --note "checked"
python3 -m odsp.operator audit --policy POLICY --evidence-root ROOT
python3 -m odsp.operator release-seal --policy POLICY --evidence-root ROOT --body release.json
python3 -m odsp.operator release-attest --policy POLICY --evidence-root ROOT \
  --digest sha256:... --grade attested --evidence sha256:...
python3 -m odsp.operator release-activate --policy POLICY --evidence-root ROOT \
  --scope movement.logistics --digest sha256:... --minimum-grade sealed
scripts/odsp-launch POLICY EVIDENCE_ROOT
scripts/qualify.sh
```

The evidence root and the launch policy stay outside the model. `deploy/example-launch-policy.json` is a model principal and does not include `plan.admit`. Admission uses `deploy/example-operator-policy.json`, which grants only `plan.admit`, on the same evidence root. `scripts/odsp-launch` runs `python3 -I -P` after `cd /`, so a package named `odsp` in the caller's working directory cannot shadow the server. Same-uid access to that operator policy is still enough to admit; see the closed-tool section.

## Phase status

| Phase | Status |
|---|---|
| 0 Reference freeze | PARTIAL. Inventory is in `docs/PHASE0_REFERENCE_FREEZE.md`. `pins.json` `pilot_commit` is `34361b982537e1d9b9cbf7aad5ed9b99cff3887f` (`odsp-pilot-extract`). The GSC local-frame commit remains an owner input. |
| 1 Kernel and facade | Geographic capture inspect, cross-principal admit, isolated covariance run, retain. An intent audit is written before spawn and again before the result blob. |
| 2 Closed MCP surface | Twelve model tools, newline-delimited JSON-RPC at protocol `2025-06-18`, and the reference client. `plan_admit` is operator-only (`odsp.operator admit`) and is not listed. Admission separation is PARTIAL: the loader rejects a policy that mixes `plan.admit` with model grants, and the creating principal cannot admit, but a same-uid process that can read the operator policy can still admit. |
| 3 Geographic core | PARTIAL. One GNSS slice runs inspect, plan, operator admit, isolated reproject or reconcile, retain, and a held review. Pilot reconciliation uses `pilot_commit` above. Physical and molecular ports are local instruments. |
| 4 Operator durability | Local checkpoint and recovery are in place. `tests/test_operator_durability.py` restores a checkpoint to the same digest and chain and holds a dead owner in `recovery_hold`. `tests/test_mutation_checks.py` covers recovery release, abandon, and refusal of a release that is not held. The panel is a read-only view. Hosted failover is not provisioned. |

## Release

A release sits at the decision end of the stage chain. It names content-addressed evidence and results that are already retained. It does not create source truth. The manifest records scope, member digests, schema and identity decisions (`resolved` or `UNRESOLVED`), an observation envelope (a reference to a member plus origin, time, clock status, frame, calibration, and uncertainty), the list of unresolved uncertainty fields, lineage, coverage, known limits, redistribution bounds, the predecessor digest, and the sealing principal. `authorizes_equipment` is false. A release confers no equipment authority. `digest_of` is one sha256 over that canonical manifest. Any field change changes the digest. Grades `sealed` < `attested` < `independently_verified` are rows on the digest, not on the release name. `independently_verified` requires a verification stage from a principal other than the sealer. One activation pointer per scope is what a later read will serve. Seal, attest, and activate are operator commands with separate grants, audited in the hash-chained journal. The model surface has no seal, attest, or activate tool.

Scopes are `movement.logistics`, `market.risk`, and `land.legal`. The first fixture member is a retained `logistics.operational_records` result from an inline catalog. No live endpoint is opened. Release rows live in the evidence store. The coordinator Postgres path is unchanged and stays skipped without `ODSP_POSTGRES_DSN`.

## Journey coverage

| Journey | Coverage |
|---|---|
| J1 Durable coordinator, retention, cold restore | Local SQLite coordinator and operator checkpoint. Hosted failover is not provisioned. |
| J2 Authorized offline intake | Canonical intake on fixtures. Live feeds are not opened. |
| J3 GaugeLink | Recorded journal and simulator. A live device is BLOCKED. |
| J4 Cross-domain held projection | The example material substitution stays held. An authorized join between releases is a later change. |
| J5 Operator panel | Read-only map, graph, and timeline. The page does not resolve reviews. |
| Release seal, grade, and activation | `tests/test_release.py` seals the logistics fixture with an observation envelope. `authorizes_equipment` is false. |
| Release stamps and supersession | `tests/test_release_serve.py` stamps every read. Supersede uses the provenance graph. A pinned session becomes stale and is not upgraded. |
| Release joins | `tests/test_release_join.py` leaves a cross-scope join UNRESOLVED until an operator authorizes a mapping with evidence digests. Identities are not collapsed. `authorizes_equipment` stays false. |

## Owner decisions and steps

1. CI is blocked on the owner. GitHub Actions fails with `startup_failure` at the account. `.woodpecker.yml` is the self-hosted path and stays idle until the owner runs a Woodpecker server and a GitHub OAuth app (`WOODPECKER_GITHUB_CLIENT`, `WOODPECKER_GITHUB_SECRET`).
2. Separate OS identities are BLOCKED. This host's operator uid is root, and a same-privilege process that can write a policy file can call `odsp.operator`. That is not an MCP-only bypass. Prerequisite: root on the host that stores the operator policy, an operator account whose home and policy are mode `0700`, and a model uid that cannot read them. `scripts/install-operator-uid.sh` exits unless that root step is run. Do not treat the sample split (`model.survey` for MCP, `operator.admit` for `odsp.operator admit`) as a completed uid boundary. Self-admission is refused, and a policy that mixes `plan.admit` with a model grant is refused.
3. Seccomp is BLOCKED. `docs/SECCOMP_DRAFT.txt` is an unapplied strace draft. Prerequisite: a reviewed syscall allowlist for this CPython build, applied by root. Do not load the draft into the companion. Stage and job invariants are listed in `docs/INVARIANTS.md`.
4. The GSC local-frame commit is an owner input. `orphicsystems/Notations-FrameMapper-RunTime` at `056dd42cce3131d772273aa41ad232e79ac3e729` supplies `tools/ciw-rs` only.
5. GaugeLink live OPC UA / SensorThings stays BLOCKED pending a named, authorized device.
6. PlanetScale and hosted failover stay SPECIFIED. Nothing is provisioned.
7. The Postgres coordinator test stays skipped until `ODSP_POSTGRES_DSN` is set. The DSN stays out of the source tree.
8. C5 stays BLOCKED on the named device and on physical clocks, ARM/SBC, production transport, and native SP1. C6 stays BLOCKED on a prior-art comparison and a decision-accuracy benchmark; the projection is example data and writes no decision. C7 stays BLOCKED on a hosted panel and Cloudflare Access. The panel does not clear a hold.
9. HOOMD 7.2.0 is BLOCKED. PyPI reports `No matching distribution found for hoomd==7.2.0 (from versions: none)`.
10. Choose the production evidence root and launch policy outside this repository. A plan allows 8 attempt keys. A live claim owner is never taken over. A claim with no recorded owner is eligible only after `CLAIM_TTL_SECONDS` (currently 90). Do not deploy this service and do not provision paid infrastructure for it.

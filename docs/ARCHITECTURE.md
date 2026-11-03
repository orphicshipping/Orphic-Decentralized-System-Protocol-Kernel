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

Instrument `physical.covariance_propagate@1.0.0` binds exactly one such capture. The plan selects `identity` (H = I) or `scale_half` (H = 0.5 I). The companion returns y = H x and P' = H P Hᵀ. The kernel retains that result. It does not recompute the propagation in-process and stamp a pass. `scale_half` is an internal verification model. It is not a pilot calibration. See `docs/PHASE0_REFERENCE_FREEZE.md`.

## Closed MCP tools

`capabilities_list`, `evidence_list`, `evidence_get`, `capture_inspect`, `artifact_read`, `observe`, `plan_create`, `plan_admit`, `run_submit`, `run_get`, `compare`, `review_request`, `review_status`.

`plan_create` stores a proposed plan whose digest includes the bound principal. `plan_admit` requires the `plan.admit` grant, the exact digest, and a principal other than the one that created the plan (`self_admission_forbidden` otherwise). `deploy/example-launch-policy.json` does not grant `plan.admit`. `deploy/example-operator-policy.json` is a separate principal that does. `run_submit` runs only an admitted plan, and only for the principal that created it.

An attempt key is claimed with one atomic insert before the instrument starts. Concurrent callers with that key wait and then replay the single execution. A lost insert (`IntegrityError`) is the same replay, not a second run. A plan may have at most 8 distinct attempt keys. A claim left in `claimed` for more than 30 seconds may be taken over. Repeating `plan_admit` for the same digest is one admission row.

Stdio is newline-delimited JSON-RPC: one JSON object per line, no embedded newlines, no `Content-Length` framing. The exchange tested in `tests/test_review_fixes.py` negotiates protocol version `2025-06-18`. A bad line, a non-object, a batch, or excessive nesting returns a JSON-RPC error and the server keeps reading.

`compare` reads two retained results and reports per-station covariance traces under the host policy `covariance_trace`. The model does not supply the comparison expression.

`review_request` returns a held receipt (`model_writable: false`). `review_status` reads it.

Final refusal codes the model must not treat as retryable transport errors:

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
| `self_admission_forbidden` | The principal that created the plan called `plan_admit`. |
| `journal_unavailable` | The audit journal could not be written. The instrument is not started, or a result already computed is not retained. |
| `attempt_limit` | The plan already has 8 distinct attempt keys. |
| `internal_error` | An unexpected exception. It is audited as its type name. The model does not receive a traceback. |

## Companion isolation

Every `run_submit` writes an audit intent, claims the attempt, then runs a probe in a new user, mount, pid, and net namespace. The probe must be uid 0 inside that user namespace, pid 1, see only `lo`, fail to create a file under `/usr`, show `CapEff` and `CapBnd` clear, have `NoNewPrivs` set, and fail to see host canary paths. Canaries live under a mode `0700` directory in the evidence root and use random names. A second companion then runs the instrument. `unshare --kill-child` plus killing the process group is what a timeout uses, so the child does not stay behind. The companion `pivot_root`s into a minimal read-only root: `python3.12`, the standard library, and the loader and libraries those need (`libc`, `libm`, `libz`, `libexpat`, `libcrypto`). It does not mount the rest of `/usr`, the evidence store, the home directory, or the repository. The job is a copy of the retained capture. Resource limits are 5 CPU seconds, 512 MiB address space, 16 MiB file size, and 16 processes. A second audit record is written before the result blob is published. If either audit write fails, the result is not retained.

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
python3 -m odsp.operator review-resolve --policy POLICY --evidence-root ROOT \
  --review-id sha256:... --outcome accepted --note "checked"
python3 -m odsp.operator audit --policy POLICY --evidence-root ROOT
scripts/odsp-launch POLICY EVIDENCE_ROOT
scripts/qualify.sh
```

The evidence root and the launch policy stay outside the model. `deploy/example-launch-policy.json` is a model principal and does not include `plan.admit`. Admission uses `deploy/example-operator-policy.json`, a different principal, on the same evidence root. `scripts/odsp-launch` runs `python3 -I -P` after `cd /`, so a package named `odsp` in the caller's working directory cannot shadow the server.

## Phase status

| Phase | Status |
|---|---|
| 0 Reference freeze | PARTIAL. Inventory is in `docs/PHASE0_REFERENCE_FREEZE.md`. Pilot SHA is BLOCKED (no read access). |
| 1 Kernel and facade | Geographic capture inspect, cross-principal admit, isolated covariance run, retain. An intent audit is written before spawn and again before the result blob. |
| 2 Closed MCP surface | The 13 tools, newline-delimited JSON-RPC at protocol `2025-06-18`, and the reference client. Earlier text that treated Content-Length framing as the MCP transport, or that let the creating principal admit its own plan, was wrong. Those are fixed here. Phase 2 is this surface, not a general model runtime. |
| 3 Remaining domains | Not started. Needs Phase 0 closed so further pins can be taken from the pilot rather than invented. Molecular / Cantera, polymer, and fluid paths are not included. |
| 4 Operator durability | Not started. No checkpoint/restore and no separate operator view beyond the journal CLI. |

## Owner decisions and steps

1. Grant read access to `orphicsystems/Orphic-Decentralized-Systems-Protocol` and tag the revision to extract. Reconcile pins after that. Do not treat `scale_half` as a pilot calibration.
2. Keep `plan.admit` on a principal that does not create the plans. The sample split is `model.survey` and `operator.admit`. The code refuses self-admission even if the creator's policy lists the grant.
3. Approve a Cloudflare Access (or equivalent) subject-to-policy map before any stream is wired. Leave the stub unwired until then.
4. Seccomp for the companion is BLOCKED until there is a reviewed syscall allowlist for this CPython build. The companion already uses a minimal read-only root rather than all of `/usr`.
5. The instrument source hash changed when the duplicate canonical encoder was removed. Version `1.0.0` and the propagation did not. It is still an internal pin, not a pilot calibration.
6. Choose the production evidence root and launch policy outside this repository. A plan allows 8 attempt keys, and a stuck claim expires after 30 seconds.
7. Phases 3 and 4 remain. Do not deploy this service and do not provision paid infrastructure for it.

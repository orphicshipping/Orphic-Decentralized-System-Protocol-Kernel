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

`plan_create` stores a proposed plan whose digest includes the bound principal. `plan_admit` requires the `plan.admit` grant and the exact digest. The admitter may be a second launch (an operator principal) sharing the evidence root. `run_submit` runs only an admitted plan, and only for the principal that created it. The same `attempt_key` returns the same run and does not execute again.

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
| `isolation_unavailable` | The companion namespace cannot be shown. Nothing is retained. |

## Companion isolation

Every `run_submit` first runs a probe in a new user, mount, pid, and net namespace. The probe must be uid 0 inside that user namespace, pid 1, see only `lo`, fail to write `/usr`, and fail to see host canary paths. The instrument process is a second companion. Its environment is an allowlist. The private root bind-mounts `/usr`, `/lib`, and `/lib64` read-only so the interpreter can start, and does not mount the evidence store, the home directory, or the repository. The job is a copy of the retained capture, not a host path.

If any of that is unavailable, the run is refused with `isolation_unavailable`. There is no in-process fallback.

A dedicated companion rootfs, instead of the host interpreter tree, is an owner decision. This boundary is a namespace and chroot for a pinned script, not a VM.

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

The evidence root and the launch policy stay outside the model. `deploy/example-launch-policy.json` is a sample, not a production binding. It includes `plan.admit` so a single principal can complete the qualification flow. A production model policy can omit `plan.admit` and a second operator launch can admit the digest.

## Phase status

| Phase | Status |
|---|---|
| 0 Reference freeze | PARTIAL. Inventory is in `docs/PHASE0_REFERENCE_FREEZE.md`. Pilot SHA is BLOCKED (no read access). |
| 1 Kernel and facade | Implemented: geographic capture inspect, physical covariance plan, admit, isolated run, retain. |
| 2 Closed MCP surface | Implemented: the tool list above, reference client `odsp.model_client`, refusal tests. |
| 3 Remaining domains | Not started. Needs Phase 0 closed so further pins can be taken from the pilot rather than invented. Molecular / Cantera, polymer, and fluid paths are not included. |
| 4 Operator durability | Not started. No checkpoint/restore and no separate operator view beyond the journal CLI. |

## Owner decisions and steps

1. Grant read access to `orphicsystems/Orphic-Decentralized-Systems-Protocol` and tag the revision to extract. Reconcile pins after that. Do not treat `scale_half` as a pilot calibration.
2. Choose, per launch, whether the model principal holds `plan.admit` or only an operator principal does.
3. Approve a Cloudflare Access (or equivalent) subject-to-policy map before any stream is wired. Leave the stub unwired until then.
4. Decide whether the companion should keep bind-mounting the host `/usr` tree or move to a dedicated rootfs.
5. Choose the production evidence root and launch policy outside this repository.
6. Phases 3 and 4 remain. Do not deploy this service and do not provision paid infrastructure for it.

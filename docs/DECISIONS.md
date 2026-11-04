# Decisions

## D1. Hash chain sits on the existing journal

Decision: each audit line carries `previous_hash` and `record_hash`, and `journal/anchor.json` stores the head. SQLite and JSONL still commit together, and a failed commit truncates the line and restores the previous anchor.

Alternatives: replace the journal with the pilot `AuditChain` file alone; or leave the journal unhashed.

Reason: the mandate asks for the pilot chain and also for the audit-before-side-effects and SQLite/JSONL guarantees already fixed in PR #2. One log satisfies both.

Reversibility: the extra fields are additive. Verifiers that only read `seq` still work.

## D2. NumPy stays out of the kernel

Decision: run.v1 and covariance-artifact checks are pure Python. Cholesky replaces `numpy.linalg.eigvalsh` for the correlation matrix.

Alternatives: pin numpy 2.4.3 in the kernel; or skip the PSD check.

Reason: the pilot pin is numpy 2.4.3, but the kernel has not needed it, and the covariance rule (no repair, symmetry, PSD) does not require NumPy. The pin is flagged as not imported.

Reversibility: a later numerical instrument can add numpy as a flagged pin.

## D3. Operation ids accept both grammars

Decision: `name.vN` and `name@x.y.z` are both valid. The pilot `default_registry` is not loaded.

Alternatives: reject `@` ids; or drop the pilot `.vN` form.

Reason: the pilot regex rejects current instrument ids (map N10). Loading `default_registry` would pull oscillator, polymer, and manufacturing workflows that are out of scope.

Reversibility: the registry is additive and does not replace the pinned instrument runner.

## D4. Finance, trade, ODRP, and actuation captures are refused

Decision: `validate_observation` refuses capture types or domains whose first token is `finance`, `trade`, `odrp`, or `actuation`, with code `domain_forbidden`. Operator `retain` is the intake path.

Alternatives: drop the payload with a generic validation error; or accept the bytes and refuse only at plan time.

Reason: `domain_read_profile` keeps GIS and metrology and drops finance and trade. Intake is operator-only. A distinct code makes the refusal testable.

Reversibility: the set is a constant in `records.py`.

## D5. GSC local-frame revision stays BLOCKED

Decision: do not invent a commit for the external GSC local-frame worker.

Alternatives: pin a guessed SHA; or vendor an empty worker.

Reason: the extraction map says the revision is caller-supplied (`--gsc-revision`) and no in-repo pin was found. Prerequisite: the owner names the GSC local-frame commit to pin.

Reversibility: add the pin in `pins.json` when the SHA is known.

## D6. New geographic gap instruments are flagged and small

Decision: `geo.epoch_change@1.0.0`, `geo.band_index@1.0.0` (NDVI only), and `geo.cloud_qa@1.0.0` are new because the pilot has no GNSS epoch logic, no executed CRS-to-CRS covariance, and no LiDAR module. UTM zones `EPSG:32601–32660` and `EPSG:32701–32760`, plus `LOCAL:ENU`, are accepted on captures. Optional `crs_declaration` follows `spatial_requests._crs` and requires content-addressed definition refs. Web Mercator remains the reproject instrument. Aggregate chi-square on control reconciliation uses `df = 2 * points`.

Alternatives: port all of `earth_observation.py` and `rs_operations.py` and block on the external GSC checkout; or refuse UTM until a grid is bundled.

Reason: those modules need the external provider at `056dd42cce3131d772273aa41ad232e79ac3e729`, which is not in this environment. The NDVI formula and the ASCII PLY reader do not.

Reversibility: the instruments are separate pinned files.

## D7. Physical calibration status is ported; the RCI runtime is BLOCKED

Decision: port `calibration_status` only. Do not clone or execute RCI at `f863bdd69d49224e0cdc871943bbb052e5b0a975`.

Alternatives: vendor the external metrology adapter; or skip the status function.

Reason: the function is pure and in the mirror. The adapter repository is not. Prerequisite for execution: a read-only checkout of that pin in this environment.

Reversibility: an adapter can be registered later without changing the status function.

## D8. Cycle assessment stays a gap

Decision: do not invent a cycle-assessment module.

Alternatives: build one from residual norms without a published vector.

Reason: the extraction map found no `src/` module and no reference vector. A statistic without a vector would be an invented expected value.

Reversibility: add the module when a vector exists.

## D9. Molecular runtimes are BLOCKED; the benchmark request is checked only

Decision: validate the closed A→B thermochemical request and refuse to treat it as evidence. Do not install or run Cantera, HOOMD, or Julia 1.10.12. Polymer modules stay deferred.

Alternatives: pip-install those runtimes and hope the pins resolve; or port the full RK4 driver without a stored reference trajectory.

Reason: this environment has no qualified Cantera, HOOMD, or Julia 1.10.12 install, and the mandate says to mark the runtime BLOCKED rather than pretend it ran. The request bounds are in the mirrored module. Prerequisite: install those runtimes at the pilot pins and re-run their qualification.

Reversibility: an adapter can be added behind the same request check.

## D10. Cross-domain plans bind ordered retained captures

Decision: a pin may list `capture_types` in evidence order. `geo.scene_control@1.0.0` requires a raster then a GNSS capture. It does not fuse them. A reversed pair or a missing instrument grant is refused.

Alternatives: allow any multiset of types; or keep one capture type per instrument.

Reason: the mandate allows a cross-domain plan only when every input is retained and every instrument is granted. Order makes the binding testable.

Reversibility: drop `capture_types` and the example instrument.

## D11. Restart recovery is an operator hold, not a second execution

Decision: `odsp.operator recover` sets a claimed run to `recovery_hold`. `claim_run` then refuses it. Opening a second `Store` does not do this by itself, so a live owner's claim is unchanged. Checkpoint is a tar of blobs, receipts, and the journal. The review page is a static HTML file with no resolve control.

Alternatives: convert every dead claim to `recovery_hold` inside `Store.__init__`; or keep automatic takeover as the only recovery.

Reason: automatic conversion on every open would freeze claims that the N1 protocol still owns in-process. A crash is recovered by the operator, and that action is audited. Two-uid separation is BLOCKED until a second account exists. Prerequisite: an operator uid that cannot be read by the facade uid.

Reversibility: `Store.__init__` can call the same hold for dead owners later without changing the refusal code.

## D12. Seccomp stays BLOCKED until the draft is reviewed

Decision: `scripts/trace-seccomp.sh` records a syscall draft with `strace` and does not install a filter. The companion does not call seccomp.

Alternatives: apply the raw strace output as an allowlist; or ship a guessed CPython filter.

Reason: a guessed filter either breaks the instrument or looks tighter than it is. Prerequisite: a reviewed allowlist for this CPython build, produced from the draft and checked against the pinned instruments.

Reversibility: the helper can load a reviewed allowlist later. The draft script stays.

## D13. CI is the unittest suite on a GitHub-hosted runner

Decision: `.github/workflows/ci.yml` runs the unit suite on `ubuntu-latest` with Python 3.12 and `requirements-test.txt`. No paid service is provisioned.

Alternatives: a self-hosted runner; or skip CI because this environment cannot start GitHub Actions.

Reason: the mandate asks for fresh CI. This workspace cannot observe a GitHub Actions run of a workflow that is not on `main`. The workflow file is the gate definition. Prerequisite for a green CI receipt: the workflow runs on GitHub after the branch is pushed.

Reversibility: the workflow is one file.

## D14. Heavy runtimes are qualified only when the pin installs

Decision: Cantera 3.2.0 imports and reports that version. Julia 1.10.12 from the official linux tarball reports `julia version 1.10.12`. HOOMD 7.2.0 stays BLOCKED. The exact installer error is `ERROR: No matching distribution found for hoomd==7.2.0 (from versions: none)`. The thermochemical RK4 benchmark and the in-process molecular references do not call those runtimes. NumPy 2.4.3 is installed because Cantera requires it. The kernel covariance path still does not import NumPy.

Alternatives: treat a missing wheel as a reason to skip the pin; or vendor HOOMD.

Reason: the mandate says to install the pilot pins and to keep a runtime blocked only when installation fails, with the exact error.

Reversibility: a later wheel can clear the HOOMD block without changing the reference functions.

## D15. The GSC local-frame revision is not in the mirror

Decision: the RS worker pin is `056dd42cce3131d772273aa41ad232e79ac3e729` in `orphicsystems/Notations-FrameMapper-RunTime`, `tools/ciw-rs`. That checkout is the NDVI worker. `docs/GIS_RS_EXECUTION.md` tells the operator to pass `--gsc-revision FULL_PINNED_COMMIT`. No concrete local-frame SHA is in the mirror. `pins.json` records the renamed repositories `orphicsystems/Notations-Metrology-Adapter` at `f863bdd69d49224e0cdc871943bbb052e5b0a975`, `orphicsystems/Notations-FrameMapper-RunTime` at `056dd42cce3131d772273aa41ad232e79ac3e729` (`tools/ciw-rs`), and `orphicsystems/Notations-Sensitivity-Testbed` at `d910f5a1d7f6dd5f2dd87dfca66990f714f97b18`.

Alternatives: copy the RS SHA into the local-frame field; or invent a revision.

Reason: the two workers are different operations. A copied SHA would be a false pin.

Reversibility: record the SHA when a readable checkout names it.

## D17. The 404 names were renames, and the attached mirrors are the pins

Decision: record flagged pin changes in `pins.json` for `orphicsystems/Notations-Metrology-Adapter` at `f863bdd69d49224e0cdc871943bbb052e5b0a975`, `orphicsystems/Notations-Sensitivity-Testbed` at `d910f5a1d7f6dd5f2dd87dfca66990f714f97b18`, and `orphicsystems/Notations-FrameMapper-RunTime` at `056dd42cce3131d772273aa41ad232e79ac3e729` (`tools/ciw-rs`). The linear calibration and the first-order covariance push are ported and qualified against those mirrors. The NDVI kernel is qualified on the synthetic 4 by 4 window from `tools/ciw-rs/fixture.py` (mean 6/13). GeoTIFF byte IO is not executed. `geo.control_reconcile@1.0.0` still hashes to `c87a19c1c9535abc2cf6917628231c355f1dc6227745d1a8c7e150a179e3594b`, so its version is not bumped. The local-frame worker is not in the attached subset. The tree list names these unread paths: `src/lib/geo.ts`, `src/lib/spatial/engine.types.ts`, `src/lib/spatial/geodesicMedian.ts`, `src/lib/spatial/registry.ts`, `src/lib/spatial/simulated.ts`, `src/lib/spatial/spatial.test.ts`, and `docs/MANUFACTURING_FRAME.md`. No local-frame SHA is invented. The uploaded archives had no `.files.sha256` or `.MANIFEST.sha256` beside them.

Alternatives: keep the old 404 strings; or copy `056dd42` into a local-frame field.

Reason: the mirrors supply calibration, sensitivity, and the RS worker. They do not supply the local-frame bytes.

## D18. control_reconcile is @1.0.1

Decision: bump `geo.control_reconcile` from `@1.0.0` to `@1.0.1` and flag it. main `6b10607` pinned source `b4d061cf3dab86b29fb48f649fbc9673a6d44314821ce37c6042ecec00a283f6`. This head's source is `a69aa21e035555fe167428c8aaa34c49e63876321c51b7b551023f763554e522`. The result adds `aggregate_chi_square`, `aggregate_degrees_of_freedom`, and `aggregate_critical`. The seven-file FrameMapper supplement (`src/lib/geo.ts`, `src/lib/spatial/*`, `docs/MANUFACTURING_FRAME.md`) names no GSC local-frame revision, so that pin stays an owner input.

Alternatives: leave the old id on the new bytes.

Reason: a source change without a version bump hides the pin change.

## D23. A release is one digest at the decision end of the stage chain

Decision: a release is a canonical manifest of already retained artifact and stage digests. One sha256 covers scope, members, schema and identity decisions (including `UNRESOLVED`), lineage, coverage, known limits, rights, the predecessor, and the sealing principal. Grades `sealed` < `attested` < `independently_verified` are rows on that digest. `independently_verified` requires a verification stage from a principal other than the sealer. One activation pointer per scope is what serving will read. Seal, attest, and activate are `python -m odsp.operator` commands. Each requires its own grant on the authenticated principal. Payload `agent_id`, `owner`, and principal fields are ignored. The fixture member is `logistics.operational_records` from an inline catalog. Nothing live is contacted. Release state stays in the evidence store.

Alternatives: key grades by release name; serve the latest compiled manifest; let the model seal.

Reason: a name can be reused. Serving the latest compiled manifest would hide which digest a caller read. The model does not write canonical state.

Reversibility: a later change can add response stamps, supersession, and joins without changing the digest rule.

## D24. A release carries the observation envelope and no equipment authority

Decision: the release manifest includes `observation_envelope`. That object references one member digest and records origin, time, clock status, frame, calibration, and uncertainty. `unresolved_uncertainty` names exactly the envelope fields whose value is `UNRESOLVED`. `authorizes_equipment` is false. A payload that sets it true is refused. Changing any envelope field changes the digest.

Alternatives: seal a release that only names member digests; or let a release set equipment authority.

Reason: a digest that omits unresolved uncertainty hides the limits of the observations it serves. A release is not a grant to operate equipment.

Reversibility: a later read can stamp this same manifest. The equipment flag stays false.

## D25. Supersede notifies holders the provenance graph marks affected

Decision: a read served from the activation pointer is stamped with `release_id`, `digest`, `grade`, and `activated_at`, and a retrieval row records principal, session, digest, and time. Supersede builds a provenance graph whose decision node is the active release and whose inputs are its members. Holders who retrieved the release or a member the graph connects to that release are written to `release_notices` and the audit journal. Sessions pinned to those digests become stale. Their next read is refused with the successor digest. Recall clears the pointer and uses the same notice path with a null successor. Notices are internal records. They are not sent on the network.

Alternatives: notify only sessions that read the release digest; or silently serve the successor to a pinned session.

Reason: a member digest is part of the release. A session that read that member is affected. Upgrading it in place would hide which digest it held. A read with no session id is not itself pinned. It is served the successor only when that principal does not already hold a stale session. A session id is first-come: the first principal to pin it owns it, and another principal is refused with `release_unbound` rather than `release_stale`. A principal who holds a stale session stays stale until an operator runs `release-session-clear` with `operator.release_session_clear`, including when a later read omits the session id. That command deletes only that principal's stale rows. It leaves other principals' stale sessions and the same principal's active sessions in place. A clear that matches no stale row is refused and writes no audit row. The active minimum grade is fixed at activation. A later activate cannot lower it and cannot raise it. Supersede copies the predecessor's minimum onto the successor and does not raise the floor. Supersede and recall re-read the active pointer and its closed status inside the write, and refuse when either has changed. A served read re-reads the pointer in the same transaction as its retrieval rows and session pin. If the pointer moved, the session is pinned stale, a notice is written, and the read is refused, so the next read stays refused until an operator clears it. A duplicate seal is `release_already_sealed` and writes no audit row, including a second seal of the same manifest through the operator command. A duplicate attest is a refusal with no audit row. A principal who already holds a stale session is refused with `release_stale` even when the read omits the session id, including when the supersede lands in the same window as that read. A recalled or superseded release cannot be attested. A read with no session id is not pinned; if the pointer moves before that read is recorded, the read is served from the release that is active then, and a recall that clears the pointer leaves the read unstamped. A notice written for a read that raced a recall is labeled `recall`. After the store's busy timeout, a SQLite primary code of `SQLITE_BUSY` or `SQLITE_LOCKED`, including extended codes 261, 262, 517, 518, and 773, is `store_busy` and is not a final refusal, so the caller may retry, but only when nothing has executed yet. A busy store during `run_submit`'s pre-retain audit is after the instrument has run. That path returns `outcome_unknown`, which is final, and leaves the attempt held. It does not release the claim, so the same attempt key does not run the instrument again. `store_busy` is not audited while the lock is still held, because the journal row cannot be written at that moment. This path does not retry the journal write after the lock clears, so the refusal row is still absent once the lock is released. A classified busy error raised when the lock is not held is audited. A message that merely contains the letters busy, such as `no such table: busy_jobs`, stays `internal_error`. Raising the floor requires a scope with no active pointer.

Reversibility: the notice table can later feed a transport. This decision does not open one.

## D26. A cross-scope join is UNRESOLVED without an authorized mapping

Decision: `join_releases` returns `UNRESOLVED` unless an operator with `operator.release_join` has recorded a mapping that carries retained evidence digests. The two release digests are both returned. They are not collapsed into one identity. `authorizes_equipment` stays false. The model surface has no join tool. An ungraded release, one with no grade row, cannot be joined. Sealing writes the sealed grade in the same transaction as the release, so a sealed release is not ungraded. A repeated join, including the left and right swapped, is a Refusal and writes no audit row. The stored key is the digest pair in canonical order, so `(B, A)` cannot insert a second row beside `(A, B)`. Each join's evidence set must contain retained evidence belonging to both releases: at least one retained member of the left release and at least one retained member of the right. A digest that is a member of both manifests satisfies both sides. Evidence split across the two releases is valid. Evidence that belongs to only one release is refused, and a digest that is a member of neither is refused.

Alternatives: merge the scopes when the member digests match; or let the model authorize the mapping.

Reason: shared fixture bytes are not an identity. A join is an operator decision with evidence.

Reversibility: a later view can read the mapping. It still must not collapse the digests.

## D16. Bubblewrap is an optional argv, not the instrument sandbox

Decision: `ProcessPolicy` can build a `bwrap --unshare-all` argument list. `resolve` still reports `sandbox: pivot_root`. If `bwrap` is absent, bubblewrap mode raises `bubblewrap_missing`.

Alternatives: replace the companion with bubblewrap; or omit the argv.

Reason: the mandate keeps pivot_root as the default and asks for optional bubblewrap.

Reversibility: a reviewed host can select bubblewrap later without changing the companion default.

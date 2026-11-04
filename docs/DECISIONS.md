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

## D20. An operator state change and its audit commit together

Decision: `admit`, `retain`, `review-resolve`, `decide`, `checkpoint`, recovery release, and recovery abandon write the state change and the audit event in one SQLite transaction. The journal append happens before commit. A failure of either rolls both back. The checkpoint tar is built inside the cleanup path, so a failure while building it removes `.partial`. The checkpoint file is replaced only after that commit. A failure before the commit deletes the partial and leaves the previous archive. If the replace fails after the commit, the archive is restored only from a `.previous` this call created, and that backup is removed. A `.previous` left by an earlier crash is not copied over the current archive. Known limit: a publish failure after the commit leaves the checkpoint audit row for a digest that was not published. Restore a file only when its digest matches that row. The output path is chosen by the caller, so opening the store does not look for `.previous`. If the process dies after the archive is renamed to `.previous` and before the partial takes its place, the operator moves `.previous` back onto the archive path. A repeated admit of the same plan is one admission row.

Alternatives: commit the admission, then write the audit; or write the audit first and leave it if the admission insert fails.

Reason: a committed admission with a failed command is an outcome the caller was told did not happen. An audit row without the admission is a record of an event that is not in the store.

Reversibility: the same transaction can later include the coordinator job row. This decision does not join those databases.

## D16. Bubblewrap is an optional argv, not the instrument sandbox

Decision: `ProcessPolicy` can build a `bwrap --unshare-all` argument list. `resolve` still reports `sandbox: pivot_root`. If `bwrap` is absent, bubblewrap mode raises `bubblewrap_missing`.

Alternatives: replace the companion with bubblewrap; or omit the argv.

Reason: the mandate keeps pivot_root as the default and asks for optional bubblewrap.

Reversibility: a reviewed host can select bubblewrap later without changing the companion default.

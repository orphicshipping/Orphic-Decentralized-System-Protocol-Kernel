# ODSP kernel design

Owner-issued 2026-11-04 (t31u), recorded here with a gap table against `main` at `174cdc7`. This document does not change runtime behavior. Lie groups, topology, and fuzzy sets are not part of the kernel.

The Program Charter remains in force. Where this file and the charter both speak, the stage chain and the closed operator boundary still apply.

## Design

1. Evidence and state. Retain source bytes, observations, identities, revisions, admission decisions, and holds. Each observation needs its origin, time and clock status, units or coordinate frame, calibration where applicable, and uncertainty. Use a small common envelope with domain-specific content.
2. Authority. Bind the principal at a trusted entry point. The model can inspect and propose. A separately protected operator can admit. An execution grant binds the approved plan, inputs, instrument, policy, and resource limits. Identity must not come from a model-supplied argument.
3. Execution and recovery. One durable job state machine connects admission, dispatch, isolated execution, result retention, verification, and recovery. Idempotency and fencing stop a retry or a stale worker from silently producing a second authoritative outcome. An uncertain outcome stays held.
4. Instruments. GIS, covariance, chemistry, and other engines are versioned workers with declared inputs, outputs, runtime, limits, and uncertainty treatment. A successful exit is not proof that a result is physically valid.
5. Projections and decisions. The workbench, map, graph, and timeline are views of retained records. A decision records the evidence and the unresolved uncertainty it relied on. A projection or a model does not receive authority to operate equipment.

Keep outside the kernel: the domain algorithms themselves, live-device adapters, visualization, LLM reasoning, and real-time machine protection.

## Gap table

Status is from the files on `main` at `174cdc7` only. Open F1–F4 branches are not in this tree. They do not close the §3 gap: coordinator dispatch and facade execution are still separate databases.

| Section | Evidence | Status |
|---|---|---|
| §1 Common observation envelope | GNSS/RTK capture requires `source_identity`, `crs`, `epoch`, and a covariance (`src/odsp/records.py:24`, `src/odsp/records.py:89`). Geographic covariance capture is a different schema (`src/odsp/instruments/covariance.py` via `validate_capture`). GaugeLink's journal reading is `device_id`, `calibration_ref`, `unit`, `clock`, `uncertainty`, `value` (`src/odsp/gaugelink.py:24`). The example projection checks `unit`, `clock`, and `uncertainty` per role (`src/odsp/projection.py:20`) and does not parse those captures. Intake registration is another shape (`src/odsp/intake.py:27`). | PARTIAL |
| §1 Clock status | GaugeLink records a clock string and states physical clocks are BLOCKED (`src/odsp/gaugelink.py:20`). Capture epoch is a timestamp, not a clock-status enum. | PARTIAL |
| §2 Principal at the entry point | Facade tools use the launch policy. Argument keys must be on the allow-list (`src/odsp/screening.py:80`), which refuses `agent_id`, `owner`, and `principal` before a grant check. Stage records refuse the same names (`src/odsp/stages.py:45`). The plan digest uses the launch-policy principal (`src/odsp/facade.py:236`). | MET |
| §2 Operator admit, model propose | Admission is `Facade.admit_plan` (`src/odsp/facade.py:266`), not an MCP tool. The plan digest is `principal_id`, `instrument_id`, `evidence_ids`, and `parameters` (`src/odsp/facade.py:236`). | MET for the split. PARTIAL for the grant contents below. |
| §2 Execution grant binds plan, inputs, instrument, policy, and limits as one digest | The plan digest does not include the policy file or the rlimits. Limits are applied later in the companion (`src/odsp/ns_helper.py:192`). | PARTIAL |
| §2 Separate OS identity for the operator | Same-uid shell can still read the operator policy. Documented BLOCKED. Seccomp is not applied (`docs/ARCHITECTURE.md` owner steps 2 and 3). | MISSING |
| §3 One state machine from admission through recovery | Stage records are separate content-addressed rows (`src/odsp/stages.py:53`). Coordinator jobs are a second database (`src/odsp/coordinator/service.py` `submit` / `resume`). Isolated execution is `run_instrument` (`src/odsp/isolation.py:150`). Nothing advances one job row across all six. | MISSING |
| §3 Retry or stale worker cannot emit a second authoritative outcome | Submit refuses a reused key with a different request digest (`src/odsp/coordinator/service.py` conflict path). `recover_lost` does not call `submit`. Coordinator results set `authorizes_execution` false (`src/odsp/coordinator/service.py:40`). Facade attempt keys fence a live owner. These are separate mechanisms, not one machine. | PARTIAL |
| §3 Uncertain outcome stays held | Reviews stay pending until an operator resolves them. The example projection does not clear a hold. A lost coordinator intent becomes `failed` with `worker_lost` and is not re-executed. | MET for those paths |
| §4 Instrument declares runtime, limits, and uncertainty treatment | Pins name id, version, and models (`src/odsp/pins.py`). CPU, address-space, file-size, and process limits are one companion policy (`src/odsp/ns_helper.py:192`), not a per-instrument declaration. Uncertainty treatment is inside each worker, not a required pin field. | PARTIAL |
| §4 Successful exit is not validity | A run result is retained as a held result. `authorizes_execution` stays false on logistics reads (`src/odsp/instruments/logistics_records.py:125`) and on coordinator receipts. Nothing promotes exit code 0 to admitted evidence. | MET |
| §5 Decision records the evidence it used | A decision must cite result and verification digests (`src/odsp/stages.py:72`). | MET for citations |
| §5 Decision records unresolved uncertainty | The decision body has no required uncertainty field (`src/odsp/stages.py:81`). | MISSING |
| §5 Views do not operate equipment | The panel returns map, graph, and timeline and does not resolve reviews (`src/odsp/panel.py`). | MET |
| Keep outside: domain algorithms | Reference math and instrument adapters are in `src/odsp` (covariance, free-energy, logistics fixture). Live collection is not. | PARTIAL |
| Keep outside: live-device adapters | GaugeLink simulates and reads a journal. No live device session is opened (`src/odsp/gaugelink.py`). | MET for live adapters. The simulator is in tree. |
| Keep outside: visualization | The panel is a static derived view, not a renderer (`src/odsp/panel.py`). | MET |
| Keep outside: LLM reasoning | The facade does not call a model. | MET |
| Keep outside: real-time machine protection | No protection runtime is linked. | MET |
| Keep outside: Lie groups, topology, fuzzy sets | No such module is in `src/odsp`. | MET |

## Journey plan (not implemented)

This is the plan for review step 3. It is not a build.

The journey is one admitted plan, then durable dispatch, isolated execution, a retained result, fenced completion, and crash plus restore. It has to be a single test.

Execution-grant digest, design §2. The grant's canonical digest must cover the approved plan id, the input digests, the instrument id and source digest, the policy digest, and the resource limits that the companion will apply. Today's plan digest stops at principal, instrument, evidence ids, and parameters (`src/odsp/facade.py:236`). Policy and `src/odsp/ns_helper.py:192` limits stay outside it. The journey adds that digest and refuses a run whose companion limits differ from the grant.

Single state machine, design §3. One job row must move admission → dispatch → isolated execution → retained result → verification → recovery. Today the coordinator database and the evidence-store facade do not share that row. The journey test crashes after dispatch and after the instrument starts, restores, and shows one receipt rather than a second execution. NATS in this tree is an ephemeral local pull. It is not durable delivery. The journey must not treat a NATS publish as the durable step. The durable step is the store row and the outbox record that restore can replay.

Held outcome. If the instrument exits non-zero, times out, or the audit journal fails, the job stays held or failed. It does not become admitted evidence. A retry with the same grant replays. A retry with a different grant is refused. `authorizes_execution` stays false.

### Runtime worker contract (t35u, plan only)

Do not build this yet.

Each runtime declares its interface, pinned environment, isolation level, resource limits, and uncertainty treatment. Each run yields a receipt with the input digests, the code or instrument digest, and the runtime identity and version. That receipt is bound to the execution-grant digest. The output is a result to assess. It is not an admitted fact.

The first runtime to prove end to end is the existing Python subprocess path (`src/odsp/isolation.py:150` and `src/odsp/ns_helper.py:192`). The second is Julia 1.10.12, and only after a recorded run at a commit on a named host. Importing Julia, or skipping a test because the binary is absent, does not prove that runtime. Rust, C/C++, and GIS use the same contract later. Godot and other renderers stay read-only derived views. They do not execute a grant.

### Example journey (t36u, not a build)

Port dataset, satellite image, and a recorded facility measurement enter. Each source is identified and checked. Versions are retained. A spatial or statistical comparison produces a finding with evidence, uncertainty, and limits. An analyst decides.

| Step | Where it stands on `main` |
|---|---|
| Identified source, retained version | Intake can register a GNSS or scene-request source and quarantine drift (`src/odsp/intake.py:27`, `src/odsp/intake.py:59`). It is not a registry for a port dataset, a satellite image, and a facility measurement together. |
| Spatial or statistical comparison | Covariance propagation and CRS reprojection run as pinned instruments. They are not this three-source comparison. |
| Finding with evidence, uncertainty, and limits | The example projection keeps unit, clock, and uncertainty and stays held (`src/odsp/projection.py:20`). It is example data. |
| Analyst decision | Operator `decide` cites result and verification digests (`src/odsp/stages.py:72`). Unresolved uncertainty is not a required field. |
| Releases (R1–R3) | Not on this tree. The open release work composes already retained fixture digests. It does not create source truth and does not authorize equipment. A later manifest has to reference the observation envelope and unresolved uncertainty. |
| Provenance (P1) | Not on this tree. The following PR adds a read-only graph from retained records so a changed source digest can name affected results and decisions. |
| `logistics.operational_records` | Fixture read only (`src/odsp/instruments/logistics_records.py:139`). `executionAuthorized` must be false (`src/odsp/instruments/logistics_records.py:125`). No live logistics feed. |

Scope for that journey is places, assets, infrastructure, and imagery. Person-oriented fields are refused (`src/odsp/intake.py:157`, `src/odsp/instruments/logistics_records.py:106`).

The likely next build, not started here, is a source registry: a source is an instrument, and drift or staleness opens a hold plus an impact review. Intake's quarantine hold is the closest piece and does not yet review downstream impact.

Separate OS identities and seccomp stay BLOCKED. Both need root. This plan does not claim either.

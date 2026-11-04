# Capability map

Status is the value in `capabilities/families.json`. `capabilities_list` returns that file. It does not promote a status.

## Counts

- IMPLEMENTED-LOCAL: 15
- OUT-OF-SCOPE: 4
- QUALIFIED: 3
- SPECIFIED: 6

## Families

### Data and intelligence

- `data.shape_and_domain_read` — IMPLEMENTED-LOCAL. Evidence: tests/test_w2_ports.py at c26c90d. Pilot: `src/ciw/agent_tools.py`.
- `data.person_collection` — OUT-OF-SCOPE. Evidence: tests/test_geo.py person-subject refusal. Pilot: `none`.

### Geographic and remote sensing

- `geo.control_reconcile` — IMPLEMENTED-LOCAL. Evidence: geo.control_reconcile@1.0.1 flagged; tests/test_geo.py aggregate chi-square; main @1.0.0 was b4d061cf. Pilot: `src/ciw/fluid_experiment_statistics.py`.
- `geo.crs_reproject` — IMPLEMENTED-LOCAL. Evidence: tests/test_geo.py Web Mercator vector; CI startup_failure is an owner account block, so this is not a green-CI receipt. Pilot: `src/ciw/spatial_records.py`.
- `geo.radiometry` — QUALIFIED. Evidence: tests/test_w3_ports.py Planck 9.924033330070701 at 7faa109. Pilot: `src/net_geomatics/radiometry.py`.
- `geo.rs_worker` — IMPLEMENTED-LOCAL. Evidence: tests/test_external_pins.py synthetic window mean 6/13; COG byte IO not executed. Pilot: `src/ciw/rs_operations.py`.

### Logistics and trade

- `logistics.operational_records` — IMPLEMENTED-LOCAL. Evidence: tests/test_logistics_records.py catalog record_count 2; authorizes_execution false. Pilot: `src/ciw/logistics_profile.py`.
- `logistics.trade_capture` — OUT-OF-SCOPE. Evidence: tests/test_domain_scope.py domain_forbidden. Pilot: `none`.

### Physical systems and metrology

- `physical.dcc_inspection` — IMPLEMENTED-LOCAL. Evidence: tests/test_w4_ports.py DCC 3.3.0 at 661f0dd. Pilot: `src/ciw/calibration_inspection.py`.
- `physical.drift` — IMPLEMENTED-LOCAL. Evidence: tests/test_w4_ports.py slope 2.0. Pilot: `none`.
- `physical.live_instrument` — SPECIFIED. Evidence: docs/PROGRAM_CHARTER.md J3; no authorized device. Pilot: `none`.

### Engineering and design

- `engineering.clearance_inspection` — IMPLEMENTED-LOCAL. Evidence: tests/test_w4_ports.py inspection.json. Pilot: `src/ciw/metrology_clearance.py`.
- `engineering.native_design_execution` — SPECIFIED. Evidence: Notations-Metrology-Adapter@f863bdd is the calibration adapter and has no design executor. Pilot: `src/ciw/identified_design.py`.

### Control and automation

- `control.proposal` — IMPLEMENTED-LOCAL. Evidence: plan_create refuses actuation; tests/test_refusals.py. Pilot: `none`.
- `control.opcua_sensorthings` — SPECIFIED. Evidence: docs/PROGRAM_CHARTER.md section 2.6; no named device. Pilot: `none`.

### Materials and molecular

- `materials.thermochemical_benchmark` — QUALIFIED. Evidence: tests/test_w5_ports.py materials-thermochemistry.json at 2ae73f1. Pilot: `src/ciw/thermochemical_benchmark.py`.
- `materials.cantera_import` — IMPLEMENTED-LOCAL. Evidence: tests/test_runtime_qualification.py local import of cantera 3.2.0; no green CI receipt. Pilot: `src/ciw/native-interop-runtimes.json`.
- `materials.julia_import` — IMPLEMENTED-LOCAL. Evidence: tests/test_runtime_qualification.py local julia version 1.10.12; no green CI receipt. Pilot: `src/ciw/native-interop-runtimes.json`.
- `materials.hoomd` — SPECIFIED. Evidence: tests/fixtures/runtime-qualification.json Could not find a version that satisfies hoomd==7.2.0. Pilot: `src/ciw/hoomd_contract.py`.
- `materials.polymer` — OUT-OF-SCOPE. Evidence: owner set Bespoke Polymer aside. Pilot: `none`.

### Mathematics, inference and optimization

- `math.covariance_propagation` — QUALIFIED. Evidence: tests.test_e2e.EndToEndTest.test_inspect_plan_admit_run_retain_compare_review at 3ff6fda: identity trace 0.875, scale_half trace 0.21875, delta -0.65625. Pilot: `src/ciw/covariance_artifact checks`.
- `math.free_energy_reference` — IMPLEMENTED-LOCAL. Evidence: tests/test_w5_ports.py Joseph mean 0.5. Pilot: `src/ciw/free_energy_math.py`.

### Software and computation

- `software.pivot_root_sandbox` — IMPLEMENTED-LOCAL. Evidence: tests/test_e2e.py isolated instrument. Pilot: `src/ciw/process_policy.py`.
- `software.seccomp` — SPECIFIED. Evidence: docs/SECCOMP_DRAFT.txt unapplied. Pilot: `none`.
- `software.generic_shell` — OUT-OF-SCOPE. Evidence: closed MCP surface; tests/test_refusals.py. Pilot: `none`.

### Firm operations

- `firm.operator_decision` — IMPLEMENTED-LOCAL. Evidence: tests/test_stages.py operator.decision grant; a model policy cannot decide. Pilot: `none`.
- `firm.release` — IMPLEMENTED-LOCAL. Evidence: tests/test_release.py seals the logistics fixture with an observation envelope; tests/test_release_serve.py stamps reads and supersedes through the provenance graph. authorizes_equipment is false. Pilot: `none`.
- `firm.procurement_link` — SPECIFIED. Evidence: docs/PROGRAM_CHARTER.md section 2.10. Pilot: `none`.

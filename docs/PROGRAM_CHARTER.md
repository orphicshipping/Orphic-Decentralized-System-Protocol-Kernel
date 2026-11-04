<!-- Owner-issued 2026-11-03. Committed unchanged aside from this repository path. -->

# ODSP Program Charter (owner-issued 2026-11-03)

## Core distinction (invariant across every domain)
Evidence → admitted state → representation → computation → result → verification → decision.
Each stage has its own identity, permissions and evidence. A model's output can inform a decision. It never becomes a measurement or an authorized action.

## 1. Common substrate
- ODSP: the execution and authority substrate. It binds principal, tool, inputs, policy, runtime and retained result. It refuses anything out of bounds and keeps uncertain outcomes unresolved.
- NSL: the governed state and evidence ledger. It records admission, provenance, revisions, conflicts, supersession and decision history. Observations and proposed state stay distinct from accepted state.
- NCP/NET: the operator workbench. It composes tools, investigations and workflows without inheriting the authority to admit evidence or operate equipment.
- ODRP: controlled reference access: what is available, what it means, who can inspect it and which version was used.
- GaugeLink: read-only acquisition. Calibration, units, clocks, uncertainty and device identity are carried into evidence.
- Distributed coordinator: durable jobs, leases, fencing, idempotency, checkpoints, outbox and recovery. PostgreSQL and NATS are candidates; their presence alone does not prove correctness. PlanetScale Postgres is a possible host, subject to compatibility and recovery qualification. That is an owner decision, and nothing is provisioned.
- Policy and evidence plane: principal-bound permissions, resource scope, holds, audit, source rights, version pins and independently verifiable receipts. Observability supports the record and doesn't replace it.
Several of these exist only in bounded or local form today. The published checkpoint is not a qualified hosted system.

## 2. Instrument families (complete capability map)
1. Data and intelligence: Domain H profiles for collection, pipelines, analysis, database design, database operations and mining. Every source is treated as an instrument: rights and collection method registered, freshness and schema tested, drift quarantined, exact inputs and outputs retained. Person-oriented collection, stealth and spoofing are out of scope.
2. Geographic and remote sensing: CRS, frames and epochs; imagery, radar and lidar intake; feature extraction; change detection; routing and exposure. Every mapped result carries source, resolution, time and uncertainty.
3. Logistics and trade: assets, facilities, routes, shipments, custody, rates, capacity, disruptions and evidence. Outputs are versioned operational records and constrained scenarios. GS1 EPCIS informs the event model.
4. Physical systems and metrology: instruments, calibration applicability, uncertainty, equipment state, procedures, traceable standards and verification. The gateway path is recorded journal → simulator → one authorized read-only instrument.
5. Engineering and design: requirements, CAD/BIM, assemblies, BOMs, interfaces, tolerances, material properties, simulations and verification. A graph carries the analytical model. 3D is a representation, not the authority.
6. Control and automation: plant and sensor models, state estimation, control-design analysis, simulation and comparison. ODSP prepares and evaluates proposals. Qualified controllers and independent protections own real-time operation. OPC UA and OGC SensorThings are the interop boundaries.
7. Materials and molecular: chemical and material identity, composition, processing, test methods, properties, kinetics and simulation. Molecular identity, supplier SKU, formulation and production lot are kept distinct. Results carry their assumptions and validity range.
8. Mathematics, inference and optimization: Rust/C++ kernels where justified, Python, Julia, and versioned solver contracts. Uncertainty propagation, Bayesian updating, state estimation, graph analysis, constrained optimization and sensitivity analysis, each with applicability limits and reproducible inputs.
9. Software and computation: repository and dependency inspection, reproducible builds, test evidence, GPU qualification, scheduling and bounded execution. Agents get named capabilities, never a generic shell.
10. Firm operations: investigations are linked to procurement, supplier evidence, costs, commitments and decisions. Permissions and commercial data stay separate from engineering truth.

## 3. One workbench, many representations
The same retained entity can be inspected as a map, graph, timeline, assembly, material record or computation history. A visual twin is a view of the record, not proof. OpenUSD and FMI are for representation and exchange; they do not validate geometry or physics.

## 4. Research direction
The goal is reconstructable cross-domain state that doesn't collapse identities, clocks, units, uncertainty or authority. The reference investigation is a material substitution: measured property → test conditions → design tolerance → supplier lot → facility capability → route exposure. It must show what is known, inferred and in conflict, and which decision remains with the operator. This is not a breakthrough claim until there is a prior-art comparison and a benchmark: decision accuracy, time to a justified answer, traceability, missed constraints and real outcomes.

## 5. Qualification sequence (connected journeys)
J1. Durable coordinator, retention and cold restore; then hosted failover and owned restore.
J2. One or two real, authorized offline intake flows with receipts and drift holds.
J3. Recorded sensor journal → simulator → one specifically authorized read-only instrument.
J4. One cross-domain workflow producing a held projection for human review.
J5. Operator panel and recovery runbooks; then more domain packs and multi-party access.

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

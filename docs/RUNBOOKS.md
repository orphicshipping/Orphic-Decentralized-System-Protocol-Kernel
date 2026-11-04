# Recovery runbooks

These steps are operator actions. They do not admit evidence, actuate equipment, or apply an unreviewed seccomp filter.

## Held review

1. Run `python -m odsp.operator review-view` and read the static page. It has no form.
2. Decide outside the page.
3. Record the decision with `python -m odsp.operator review resolve` or `review-resolve`.
4. Read `review_status` as the model. Do not treat the page as the write path.

## Stage chain

1. Run `python -m odsp.operator panel --output views.json`.
2. Read `map`, `graph`, and `timeline`. A computation result is not evidence.
3. Write a decision only as the operator, citing retained result and verification identities.

## Quarantine after drift

1. Read the source registration receipt.
2. If drift status is `quarantine`, do not admit the payload.
3. Keep the file. Request a fresh capture or an explicit operator override recorded as a decision.

## Coordinator cold restore

1. Take `Coordinator.checkpoint()`. On a SQLite file this writes `<database>.receipt.json` beside the database. Keep that file with the operator. It is the trusted digest. In-memory SQLite and Postgres write no receipt file. The caller has to supply the receipt.
2. After a crash, open a new coordinator and `restore(snapshot, receipt)`. Pass the receipt yourself. Restore does not read `<database>.receipt.json`. The digest inside the snapshot is not authority. A receipt with the wrong schema, or a digest that is not `sha256:` and 64 hex characters, is refused before any write.
3. A mismatch refuses before any write. A failure while writing rolls the transaction back. Confirm `verify_chain()` equals the receipt `chain_head`.
4. Resume an intent that has no receipt with `resume`. Do not submit a second execution for the same idempotency key.
5. Hosted failover and PlanetScale are specified only. Do not provision them from this runbook.

## Seccomp

Status: BLOCKED. Separate OS identities and seccomp need root and a reviewed syscall allowlist. `docs/SECCOMP_DRAFT.txt` is an unapplied strace draft. Do not load it into the companion, and do not claim the companion is seccomp-confined.

## Separate operator uid

Status: BLOCKED. This needs root on the host that stores the operator policy. `scripts/install-operator-uid.sh` exits unless root runs it there. A same-privilege shell that can write a policy file can still call the operator commands. Prerequisite: an operator account whose home and policy are mode `0700`, and a model uid that cannot read them.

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

1. Take `Coordinator.checkpoint()` before maintenance.
2. After a crash, open a new store and `restore` the checkpoint.
3. Confirm `verify_chain()` equals `chain_head` and the checkpoint digest matches.
4. Resume an intent that has no receipt with `resume`. Do not submit a second execution for the same idempotency key.
5. Hosted failover and PlanetScale are specified only. Do not provision them from this runbook.

## A stale release principal

A pinned session stays stale after that release is superseded or recalled. A read that presents no session id is not pinned, and after supersede that caller receives the successor. A principal who already holds a stale session is still refused when a later read omits `session`. Presenting another principal's session id does not clear the pin. The first principal to use a session id owns it.

Recovery is an operator command, not an automatic upgrade:

```sh
python3 -m odsp.operator release-session-clear --policy OPERATOR_POLICY --evidence-root ROOT \
  --principal PRINCIPAL
```

The policy needs `operator.release_session_clear`. The command deletes that principal's stale session rows and writes an audit event. It does not delete another principal's sessions or this principal's active sessions. A principal with no stale row is refused and no audit row is written. The principal's next read can pin the release that is active then. Do not clear the pin from a model tool.

## Seccomp

Status: BLOCKED. `docs/SECCOMP_DRAFT.txt` is an unapplied strace draft. Do not load it into the companion. Prerequisite: a reviewed allowlist for this CPython build.

## Separate operator uid

Status: BLOCKED on the owner's host. `scripts/install-operator-uid.sh` exits unless root runs it there. Prerequisite: root on the host that stores the operator policy, and a model uid that cannot read that policy.
